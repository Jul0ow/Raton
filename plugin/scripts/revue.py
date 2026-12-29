#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Revue par agents : des modèles internes relisent l'application, dans un opencode fermé.

  revue.py essayer RELECTEURS     chaque modèle sait-il appeler un outil de Raton ?
  revue.py relire DEPOT --commit SHA --fiche FICHE --relecteurs RELECTEURS --sortie DOSSIER
                                  mène les passes que la fiche exige, puis le juge, et écrit
                                  leurs rapports et les divergences à trancher ;
                                  code 0 si tout est fait, 1 si une passe ou le juge a échoué

Le dépôt relu vient de l'auteur : c'est une donnée non fiable. Il ne faut jamais ouvrir opencode
dedans. Ici, opencode part d'un dossier vide et n'a que les outils de Raton (opencode.py).
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import tempfile
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import constats
import controles
import opencode
import passe
import questionnaire
from carnet import ROLES, pluriel
from lecture import fichier_du_dossier, hors_de_vue
from raton_formats import ErreurFormat, charger, maintenant

CONSIGNE_ESSAI = "Tu vérifies qu'un outil fonctionne. Tu n'as qu'un outil, raton_repondre."
OUVERTURE_ESSAI = "Appelle l'outil raton_repondre avec le mot « raton », puis arrête-toi."
DELAI_ESSAI = 180  # secondes
DELAI = 120  # minutes par passe
PARALLELES = 2
DOSSIER_ABSENT = "le dépôt n'a pas de .raton/intention.yaml : le relecteur informé n'a rien à confronter au code"


# --- Relire ------------------------------------------------------------------------


def _verifier_sortie(sortie: Path, depot: Path) -> None:
    if sortie.resolve().is_relative_to(depot.resolve()):
        raise ErreurFormat(f"{sortie} est dans le dépôt relu : ses rapports y seraient relus à leur tour")
    if sortie.exists() and (not sortie.is_dir() or any(sortie.iterdir())):
        raise ErreurFormat(f"{sortie} n'est pas vide : donne un dossier neuf, pour ne pas mêler deux revues")


def _entree(controle: str, nom: str, modele: str, numero: int, statut: str, motif: str | None, rapport: dict | None, chemin: str, depot: Path) -> dict:
    return {"controle": controle, "agent": {"nom": nom, "modele": modele, "passe": numero}, "statut": statut,
            **({"motif": controles.motif(motif)} if motif else {}), **({"rapport": chemin, **controles.verification(rapport, depot)} if rapport else {})}


def _ecrire_journal(sortie: Path, nom: str, journal: list[dict]) -> None:
    chemin = sortie / "journaux" / f"{nom}.jsonl"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in journal), encoding="utf-8")


def _echouee(role: str, numero: int, modele: str, motif: str, journal=()) -> passe.Issue:
    return passe.Issue(role, numero, modele, opencode.Bilan("echec", motif, 0, 0.0), None, None, list(journal))


def _inattendue(quoi: str, e: Exception) -> str:
    """Motif d'une erreur de Raton : ni son message ni ses valeurs, qui pourraient citer un secret."""
    print(f"{quoi} : {type(e).__name__}\n{''.join(traceback.format_tb(e.__traceback__))}", file=sys.stderr)
    return f"erreur inattendue de Raton : {type(e).__name__}"


def _ecrire(issue: passe.Issue, depot: Path, sortie: Path) -> dict:
    """Écrit ce que rend une passe, faite ou non, et rend son entrée du manifeste."""
    controle, agent = ROLES[issue.role]
    nom = f"{controle}-{issue.numero}"
    if issue.journal:
        _ecrire_journal(sortie, nom, issue.journal)
    if issue.rapport is not None:
        controles.ecrire_yaml(sortie / "rapports" / f"{nom}.yaml", issue.rapport)
    if issue.reconstruction is not None:
        controles.ecrire_yaml(sortie / "reconstructions" / f"{issue.role}-{issue.numero}.yaml", issue.reconstruction)
    return _entree(controle, agent, issue.modele, issue.numero, issue.bilan.statut, issue.bilan.motif, issue.rapport, f"rapports/{nom}.yaml", depot)


def _recevoir(p: tuple[str, int, str], future, depot: Path, sortie: Path) -> tuple[passe.Issue, dict]:
    try:
        issue = future.result()
        if erreurs := constats.valider_document(issue.rapport)[1]:
            issue = _echouee(*p, "rapport invalide : " + " ; ".join(erreurs[:3]), issue.journal)
        return issue, _ecrire(issue, depot, sortie)
    except Exception as e:
        issue = _echouee(*p, _inattendue(f"{p[0]} {p[1]}", e))
        return issue, _ecrire(issue, depot, sortie)


def _juger(issues: list[passe.Issue], comparer: bool, depot: Path, choix: opencode.Relecteurs, commit: str, application: str, delai: float, sortie: Path, travail: Path) -> dict:
    """Mène le juge, écrit son rapport, son jugement et les divergences, et rend son entrée."""
    try:
        verdict = questionnaire.juger(issues, comparer, depot, choix.commande, choix.juge, commit, application, delai, travail)
        if verdict.rapport is not None and (erreurs := constats.valider_document(verdict.rapport)[1]):
            raise ErreurFormat("rapport du juge invalide : " + " ; ".join(erreurs[:3]))
        rapports = [i.rapport for i in issues if i.bilan.statut == "fait"] + ([verdict.rapport] if verdict.rapport else [])
        divergences = questionnaire.rendre_divergences(verdict.jugement, rapports, hors_de_vue(depot))
        entree = _entree("juge", "juge", choix.juge, 1, verdict.statut, verdict.motif, verdict.rapport, "rapports/juge.yaml", depot)
    except ErreurFormat as e:
        return _entree("juge", "juge", choix.juge, 1, "echec", str(e), None, "", depot)
    except Exception as e:
        return _entree("juge", "juge", choix.juge, 1, "echec", _inattendue("juge", e), None, "", depot)
    if verdict.journal:
        _ecrire_journal(sortie, "juge", verdict.journal)
    if verdict.rapport is not None:
        controles.ecrire_yaml(sortie / "rapports" / "juge.yaml", verdict.rapport)
        controles.ecrire_yaml(sortie / "jugement.yaml", verdict.jugement)
        (sortie / "divergences.md").write_text(divergences, encoding="utf-8")
    return entree


def relire(depot: Path, commit: str, fiche: Path, relecteurs: Path, sortie: Path, delai: int = DELAI, paralleles: int = PARALLELES,
           suivre: Callable[[dict], None] = lambda entree: None) -> dict:
    """Mène les passes que la fiche exige, puis le juge, et écrit tout dans `sortie`. `suivre`
    reçoit l'entrée de chacun dès qu'il a fini. Rend le manifeste."""
    depot, sortie = Path(depot), Path(sortie)
    lu = constats.commit_du_depot(depot)
    if lu != commit:
        raise ErreurFormat(f"{depot} n'est pas au commit {commit} (HEAD : {lu or 'introuvable'})")
    contenu, exigences = controles.fiche_validee(Path(fiche))
    choix = opencode.charger_relecteurs(Path(relecteurs))
    _verifier_sortie(sortie, depot)
    version = opencode.version(choix.commande)
    if version is None:
        raise ErreurFormat(f"« {choix.commande} --version » ne répond pas : vérifie l'installation d'opencode, ou la commande de {relecteurs}")
    code = contenu["application"]["code"]
    passes = [(role, i, modele) for role, modeles in (("informe", choix.informe), ("aveugle", choix.aveugle))
              if ROLES[role][0] in exigences["controles"] for i, modele in enumerate(modeles, 1)]
    issues = {}
    if fichier_du_dossier(depot, "intention") is None:
        issues = {p: _echouee(*p, DOSSIER_ABSENT) for p in passes if p[0] == "informe"}
    entrees = {p: _ecrire(i, depot, sortie) for p, i in issues.items()}
    with tempfile.TemporaryDirectory(prefix="raton-") as travail, ThreadPoolExecutor(paralleles) as lanceur:
        try:
            futures = {lanceur.submit(passe.relire, *p, choix.commande, depot, commit, code, contenu, delai * 60, Path(travail)): p
                       for p in passes if p not in issues}
            for future in as_completed(futures):
                p = futures[future]
                issues[p], entrees[p] = _recevoir(p, future, depot, sortie)
                suivre(entrees[p])
            verdict = _juger([issues[p] for p in passes], any(p[0] == "aveugle" for p in passes), depot, choix, commit, code, delai * 60, sortie, Path(travail))
            suivre(verdict)
        except BaseException:  # interruption : les passes ne doivent pas continuer seules
            opencode.arreter()
            raise
    manifeste = {
        "format": controles.FORMAT, "application": code, "commit": commit, "date": maintenant(),
        "fiche": {"empreinte": controles.empreinte(fiche), "palier": exigences["palier"]}, "opencode": version,
        "controles": [*(entrees[p] for p in passes), verdict],
    }
    if erreurs := controles.valider_execution(manifeste):
        raise ErreurFormat("manifeste invalide : " + " ; ".join(erreurs))
    controles.ecrire_yaml(sortie / "execution.yaml", manifeste)
    return manifeste


# --- Ligne de commande ---------------------------------------------------------------


def montrer(entree: dict) -> None:
    agent = entree["agent"]
    nombre = pluriel(entree["constats"], "constat") if "constats" in entree else "aucun rapport"
    etat = f"fait, {nombre}" if entree["statut"] == "fait" else f"échec, {entree['motif']} ({nombre})"
    print(f"{entree['controle']} {agent['passe']} ({agent['modele']}) : {etat}", flush=True)


def _positif(texte: str) -> int:
    if not texte.isascii() or not texte.isdigit() or not int(texte):
        raise argparse.ArgumentTypeError("un nombre entier supérieur à zéro est attendu")
    return int(texte)


def ajouter_options(parseur: argparse.ArgumentParser) -> None:
    parseur.add_argument("--delai", type=_positif, default=DELAI, help=f"minutes par passe ({DELAI} par défaut)")
    parseur.add_argument("--paralleles", type=_positif, default=PARALLELES, help=f"passes menées en même temps ({PARALLELES} par défaut)")


def proteger(action: Callable[[], int]) -> int:
    """Lance une commande qui mène des passes : arrêtée, elle arrête aussi les siennes."""

    def interrompre(*_):
        raise KeyboardInterrupt

    for signal_ in (signal.SIGTERM, signal.SIGHUP):  # délai de l'outil shell, terminal fermé
        if signal.getsignal(signal_) != signal.SIG_IGN:  # nohup demande de continuer
            signal.signal(signal_, interrompre)
    try:
        return action()
    except KeyboardInterrupt:
        opencode.arreter()
        print("Interrompu : les passes en cours sont arrêtées.", file=sys.stderr)
        return 130
    except (ErreurFormat, OSError) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 2


def _cmd_relire(args):
    manifeste = relire(args.depot, args.commit, args.fiche, args.relecteurs, args.sortie, args.delai, args.paralleles, montrer)
    print(f"Écrit dans {args.sortie}")
    if (args.sortie / "jugement.yaml").exists():
        print(f"{pluriel(len(charger(args.sortie / 'jugement.yaml')['divergences']), 'divergence')} à trancher : {args.sortie / 'divergences.md'}")
    return int(any(c["statut"] != "fait" for c in manifeste["controles"]))


def _cmd_essayer(args):
    relecteurs = opencode.charger_relecteurs(args.relecteurs)
    version = opencode.version(relecteurs.commande)
    print(f"opencode : {version or 'version inconnue'}")
    if version and not version.startswith("1."):
        print("Raton est écrit pour opencode 1.x : la configuration a changé dans les autres versions.")
    code = 0
    with tempfile.TemporaryDirectory(prefix="raton-") as rep:
        for i, modele in enumerate(dict.fromkeys([*relecteurs.aveugle, *relecteurs.informe, relecteurs.juge]), 1):
            dossier = passe.preparer(Path(rep) / str(i), role="essai")
            bilan = opencode.mener(relecteurs.commande, modele, CONSIGNE_ESSAI, OUVERTURE_ESSAI, dossier, f"raton essai {i}", DELAI_ESSAI)
            if bilan.statut == "fait":
                print(f"{modele} : appelle les outils ({bilan.duree:.0f} s)")
            else:
                print(f"{modele} : échec, {bilan.motif}")
                code = 1
    return code


def main(argv=None):
    parseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commandes = parseur.add_subparsers(dest="commande", required=True)
    p = commandes.add_parser("essayer", help="chaque modèle sait-il appeler un outil de Raton ?")
    p.add_argument("relecteurs", type=Path, metavar="RELECTEURS")
    p.set_defaults(fonction=_cmd_essayer)
    p = commandes.add_parser("relire", help="mène les passes que la fiche exige, puis le juge")
    p.add_argument("depot", type=Path, metavar="DEPOT", help="clone du dépôt relu, au commit relu")
    p.add_argument("--commit", required=True, help="SHA complet du commit relu")
    p.add_argument("--fiche", type=Path, required=True, help="fiche de qualification validée")
    p.add_argument("--relecteurs", type=Path, required=True, help="les modèles, tenus par l'équipe DevOps")
    p.add_argument("--sortie", type=Path, required=True, help="dossier neuf, hors du dépôt relu")
    ajouter_options(p)
    p.set_defaults(fonction=_cmd_relire)
    args = parseur.parse_args(argv)
    return proteger(lambda: args.fonction(args))


if __name__ == "__main__":
    sys.exit(main())
