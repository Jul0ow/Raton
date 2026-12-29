"""Lance opencode fermé : hors du dépôt relu, avec les seuls outils de Raton.

opencode charge les consignes du dossier où il s'ouvre et exécute ses extensions
(`.opencode/plugins/`). Il part donc ici d'un dossier vide, sans configuration de projet. Le
modèle ne voit le dépôt que par `serveur_mcp.py`.

Comportements d'opencode 1.19.6 sur lesquels ce module s'appuie, rejoués avec le vrai opencode
par ci/essayer_opencode.py :
- la dernière règle de permission qui correspond l'emporte, et celles de l'agent passent après
  celles de l'utilisateur ;
- un outil interdit n'est pas montré au modèle ;
- si l'agent demandé est introuvable, opencode prend celui de `default_agent`, sinon le sien, qui
  peut tout faire ;
- `{file:…}` et `{env:…}` sont remplacés dans la configuration : rien de l'auteur n'y entre ;
- `run` sans `--auto` refuse toute demande de permission, et lit son message sur l'entrée standard.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from masquage import masquer
from raton_formats import ErreurFormat, charger, erreurs_schema
from serveur_mcp import lire_etat

AGENT = "raton-relecteur"
PREFIXE = "raton_"  # opencode nomme un outil MCP <serveur>_<outil>
RELANCES = 3  # de suite, sans que rien n'avance
ENVIRONNEMENT = {
    "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE": "1",
    "OPENCODE_DISABLE_AUTOUPDATE": "1",
    "OPENCODE_EXPERIMENTAL_CODE_MODE": "false",  # sinon les outils passent par un seul, « execute »
}
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


@dataclass(frozen=True)
class Relecteurs:
    aveugle: tuple[str, ...]
    informe: tuple[str, ...]
    juge: str
    commande: str = "opencode"


def charger_relecteurs(chemin: Path) -> Relecteurs:
    doc = charger(chemin)
    _, erreurs = erreurs_schema(doc, ("raton/relecteurs/v0",))
    if erreurs:
        raise ErreurFormat(f"{chemin} : " + " ; ".join(erreurs))
    return Relecteurs(tuple(doc["aveugle"]), tuple(doc["informe"]), doc["juge"], doc.get("commande", "opencode"))


def configuration(modele: str, consigne: str, passe: Path, existante: str | None = None) -> str:
    """Configuration donnée à opencode, qui la fait passer après celle de l'utilisateur.
    `existante` : celle que le poste passe déjà par la même variable, dont on garde le reste."""
    try:
        config = json.loads(existante) if existante else {}
        if not isinstance(config, dict):
            raise ValueError
    except ValueError:
        raise ErreurFormat("OPENCODE_CONFIG_CONTENT, déjà présente sur ce poste, n'est pas un objet JSON") from None
    permission = {"*": "deny", f"{PREFIXE}*": "allow"}
    agents = config.get("agent") if isinstance(config.get("agent"), dict) else {}
    serveurs = config.get("mcp") if isinstance(config.get("mcp"), dict) else {}
    config.update({
        "default_agent": AGENT,
        "agent": {**agents, AGENT: {
            "description": "Relecteur de Raton", "mode": "primary", "prompt": consigne, "permission": permission,
        }},
        "permission": permission,
        "mcp": {**serveurs, "raton": {
            "type": "local", "enabled": True, "timeout": 60000,
            "command": [sys.executable, str(Path(__file__).resolve().parent / "serveur_mcp.py"), str(passe)],
        }},
        "small_model": modele,
        "share": "disabled",
        "autoupdate": False,
        "snapshot": False,
    })
    return json.dumps(config, ensure_ascii=False)


def version(commande: str) -> str | None:
    try:
        res = subprocess.run([commande, "--version"], capture_output=True, stdin=subprocess.DEVNULL, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"\d+\.\d+\.\d+[0-9A-Za-z.+-]*", res.stdout.decode("utf-8", errors="replace"))
    return m.group() if m else None


@dataclass(frozen=True)
class Bilan:
    statut: str  # fait, echec
    motif: str | None
    relances: int
    duree: float


@dataclass
class _Tour:
    session: str | None = None
    arret: str | None = None  # motif qui met fin à la passe
    erreur: str | None = None  # dernière erreur dite par opencode


def _court(texte) -> str:
    return masquer(" ".join(_ANSI.sub("", str(texte)).split()))[:300]


def _erreur(evenement) -> str:
    erreur = evenement.get("error")
    donnees = erreur.get("data") if isinstance(erreur, dict) else None
    message = donnees.get("message") if isinstance(donnees, dict) else None
    return _court(message or (erreur.get("name") if isinstance(erreur, dict) else erreur) or "erreur sans message")


def _outil_abouti(evenement) -> str | None:
    """Nom de l'outil dont l'appel a abouti. « invalid » est la réponse d'opencode à un appel mal
    formé : il ne fait rien."""
    partie = evenement.get("part")
    if evenement.get("type") != "tool_use" or not isinstance(partie, dict):
        return None
    etat = partie.get("state")
    if isinstance(etat, dict) and etat.get("status") == "error":
        return None
    nom = str(partie.get("tool"))
    return None if nom == "invalid" else nom


def _tuer(processus) -> None:
    """Arrête opencode et ce qu'il a lancé, dont le serveur d'outils."""
    try:
        os.killpg(processus.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


_en_cours: set[subprocess.Popen] = set()
_arret = threading.Event()


def arreter() -> None:
    """Arrête toutes les passes en cours et empêche les suivantes : Raton est interrompu. opencode
    tourne dans son propre groupe de processus, il continuerait sinon tout seul."""
    _arret.set()
    for processus in list(_en_cours):
        _tuer(processus)


def _tour(argv, message: str, passe: Path, env: dict, delai: float) -> _Tour:
    tour, entree, erreurs = _Tour(), passe / "message.txt", passe / "erreurs.txt"
    entree.write_text(message, encoding="utf-8")
    with open(entree, "rb") as e, open(erreurs, "wb") as err:
        try:
            processus = subprocess.Popen(
                argv, cwd=passe / "vide", env=env, stdin=e, stdout=subprocess.PIPE, stderr=err, start_new_session=True)
        except OSError as erreur:
            quoi = "est introuvable" if isinstance(erreur, FileNotFoundError) else f"ne démarre pas ({erreur.strerror})"
            return _Tour(arret=f"opencode {quoi} : « {argv[0]} »")
    _en_cours.add(processus)
    if _arret.is_set():  # arrivé entre le lancement et l'ajout
        _tuer(processus)
    depasse = threading.Event()
    minuteur = threading.Timer(max(delai, 0), lambda: (depasse.set(), _tuer(processus)))
    minuteur.start()
    try:
        for ligne in processus.stdout:
            try:
                evenement = json.loads(ligne)
            except ValueError:
                continue
            if not isinstance(evenement, dict):
                continue
            if isinstance(evenement.get("sessionID"), str):
                tour.session = evenement["sessionID"]
            if evenement.get("type") == "error":
                tour.erreur = _erreur(evenement)
            outil = _outil_abouti(evenement)
            if outil is not None and not outil.startswith(PREFIXE):
                tour.arret = f"opencode a exécuté « {_court(outil)} », un outil qui n'est pas de Raton : la passe n'était pas isolée"
                break
    finally:
        minuteur.cancel()
        _tuer(processus)
        processus.stdout.close()
        code = processus.wait()
        _en_cours.discard(processus)
    if depasse.is_set() and tour.arret is None:
        tour.arret = "délai dépassé"
    if code and tour.erreur is None and tour.arret is None:
        lignes = erreurs.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        tour.erreur = _court(lignes[-1]) if lignes else f"code de sortie {code}"
    return tour


def mener(commande: str, modele: str, consigne: str, ouverture: str, passe: Path, titre: str, delai: float) -> Bilan:
    """Mène une passe jusqu'à ce que le poste soit terminé. `passe` contient `passe.json`, que lit
    le serveur d'outils ; `delai` est en secondes, relances comprises. Un modèle s'arrête souvent
    trop tôt : la même session repart alors avec le bilan de ce qui reste."""
    debut, etat = time.monotonic(), passe / "etat.json"
    (passe / "vide").mkdir()
    env = {**os.environ, **ENVIRONNEMENT}
    env["OPENCODE_CONFIG_CONTENT"] = configuration(modele, consigne, passe, os.environ.get("OPENCODE_CONFIG_CONTENT"))
    argv = [commande, "run", "--agent", AGENT, "--model", modele, "--title", titre, "--format", "json"]
    session, message, relances, sans_progres = None, ouverture, 0, 0

    def fin(statut, motif=None):
        return Bilan(statut, motif, relances, time.monotonic() - debut)

    while True:
        if _arret.is_set():
            return fin("echec", "revue interrompue")
        avant = lire_etat(etat).get("progres", 0)
        reste = delai - (time.monotonic() - debut)
        tour = _tour([*argv, *(["--session", session] if session else [])], message, passe, env, reste)
        session = tour.session or session
        if tour.arret or _arret.is_set():
            return fin("echec", "revue interrompue" if _arret.is_set() else tour.arret)
        apres = lire_etat(etat)
        if apres.get("termine"):
            return fin("fait")
        if session is None:
            return fin("echec", f"opencode n'a pas ouvert de session : {tour.erreur or 'aucune erreur affichée'}")
        sans_progres = 0 if apres.get("progres", 0) > avant else sans_progres + bool(relances)
        if sans_progres == RELANCES:
            detail = f" ; dernière erreur d'opencode : {tour.erreur}" if tour.erreur else ""
            return fin("echec", f"le modèle s'arrête sans finir, et trois relances de suite n'ont rien fait avancer{detail}")
        relances += 1
        message = "La passe n'est pas terminée.\n\n" + (apres.get("bilan") or "Reprends où tu en étais, avec les outils raton_*.")
