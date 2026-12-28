"""Rendu du chart Helm de l'auteur : trouver le chart, compléter ses valeurs, lancer Helm et
relire les manifestes obtenus.

Le chart vient du dépôt relu. Helm travaille sur une copie sans liens symboliques, car il les
suit. Il est lancé par l'appelant (`lancer`), qui borne sa durée, sa mémoire et sa sortie et ne
lui donne aucune variable du job. Le rendu est fait deux fois, comme une installation puis comme
une mise à jour : un chart peut distinguer les deux.

Le YAML est lu comme par Helm (YAML 1.1 de Go), pas comme par PyYAML : `privileged: y` y vaut
vrai, et `2026-01-01` y reste un texte.
"""

from __future__ import annotations

import base64
import binascii
import bisect
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml

import dependances
import raton_formats
from dependances_modele import JETON_LONG, MASQUE, masquer_identifiants_url

RENDU_MAX = 10_000_000  # octets
NOEUDS_MAX = 200_000  # valeurs d'un document YAML, alias développés
NOEUDS_RENDU_MAX = 500_000  # valeurs de tout le rendu
FUSIONS_MAX = 100  # tables fusionnées à la fois par « << »
CHART_MAX = 50_000_000  # octets copiés
TEXTE_MAX = 1_000_000  # octets d'un modèle gardé pour les preuves
SECRET_MIN = 8  # caractères : en deçà, une valeur se retrouve partout
DEBUT_MIN = 4  # caractères d'un secret reconnus juste avant « … »
ERREUR_MAX = 300
NOM_MAX = 53  # caractères d'un nom que Helm accepte
LIENS_MAX = 20
DOCUMENTS_MAX = 100  # dans un fichier de valeurs
VALEURS, REVUE = "values.yaml", "values-revue.yaml"
INDISPENSABLES = {"Chart.yaml", "Chart.lock", "requirements.yaml", "requirements.lock", "values.schema.json", VALEURS, REVUE}

Lancer = Callable[[list, Path], subprocess.CompletedProcess]


class ErreurRendu(ValueError):
    """Le chart ne peut pas être rendu ou relu. Le message est le motif d'échec du contrôle."""


def couper(texte: str, longueur: int) -> str:
    """Le texte, coupé s'il est trop long. « … » le montre : `masquer` y cherche un secret entamé."""
    return texte if len(texte) <= longueur else texte[:longueur - 1] + "…"


@dataclass(frozen=True)
class Objet:
    doc: dict
    modele: str | None  # chemin, dans le dépôt, du fichier qui l'a produit
    mise_a_jour_seule: bool


@dataclass(frozen=True)
class Pod:
    objet: Objet
    etiquettes: dict
    spec: dict
    instances: int | None  # None : autant que de nœuds, ou nombre illisible


@dataclass(frozen=True)
class Rendu:
    chart: str
    objets: tuple[Objet, ...]
    fictives: tuple[str, ...]  # valeurs de values-revue.yaml que l'équipe DevOps n'a pas données
    ignorees: tuple[str, ...]  # celles que values.yaml donnait déjà
    devops: bool  # l'équipe DevOps a fourni un fichier de valeurs
    secrets: frozenset[str]  # à masquer dans tout ce qui sort
    textes: dict[str, str]  # modèles et values.yaml, par chemin dans le dépôt, pour les preuves
    archives: tuple[str, ...] = ()  # sous-charts compressés
    liens: tuple[str, ...] = ()  # liens symboliques que Helm aurait suivis
    nom: str | None = None  # celui donné à Helm, quand le code de l'application est trop long pour lui


# --- YAML lu comme par Helm ----------------------------------------------------


class _Chargeur(yaml.SafeLoader):
    yaml_implicit_resolvers: dict = {}
    noeuds = 0

    def compose_node(self, parent, index):
        self.noeuds += 1
        if self.noeuds > NOEUDS_MAX:
            raise ErreurRendu("trop gros une fois développé")
        return super().compose_node(parent, index)

    def flatten_mapping(self, node):
        for cle, valeur in node.value:
            if cle.tag == "tag:yaml.org,2002:merge" and isinstance(valeur, yaml.SequenceNode) and len(valeur.value) > FUSIONS_MAX:
                raise ErreurRendu("trop gros une fois développé")
        super().flatten_mapping(node)
        if len(node.value) > NOEUDS_MAX:
            raise ErreurRendu("trop gros une fois développé")

    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        res = {}
        for cle, valeur in node.value:
            # En texte tout de suite : pour Python, les clés 1 et vrai n'en font qu'une.
            res[_cle(self.construct_object(cle, deep=True))] = self.construct_object(valeur, deep=deep)
        return res


def _cle(cle):
    """Une clé est toujours un texte pour Kubernetes."""
    if isinstance(cle, bool):
        return "true" if cle else "false"
    return "null" if cle is None else str(cle)


def _nombre(chargeur, node):
    texte = chargeur.construct_scalar(node).replace("_", "")
    signe, chiffres = (texte[0], texte[1:]) if texte[:1] in "+-" else ("", texte)
    if re.fullmatch(r"0[0-7]+", chiffres):
        return int(signe + chiffres, 8)
    try:
        return int(texte, 0)
    except ValueError:
        return float(texte)


_VRAI = ("y", "yes", "true", "on")
_Chargeur.add_constructor("tag:yaml.org,2002:bool", lambda c, n: c.construct_scalar(n).lower() in _VRAI)
_Chargeur.add_constructor("tag:yaml.org,2002:int", _nombre)
_Chargeur.add_constructor("tag:yaml.org,2002:timestamp", lambda c, n: c.construct_scalar(n))
for _etiquette, _motif, _debuts in (
    ("bool", r"(?:y|Y|yes|Yes|YES|true|True|TRUE|on|On|ON|n|N|no|No|NO|false|False|FALSE|off|Off|OFF)$", "yYtToOnNfF"),
    ("null", r"(?:~|null|Null|NULL|)$", "~nN"),
    ("merge", r"<<$", "<"),
    ("int", r"[-+]?(?:0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+|[0-9][0-9_]*)$", "-+0123456789"),
    ("float", r"[-+]?(?:\.[0-9_]+|[0-9][0-9_]*(?:\.[0-9_]*)?)(?:[eE][-+]?[0-9]+)?$|[-+]?\.(?:inf|Inf|INF)$|\.(?:nan|NaN|NAN)$", "-+.0123456789"),
):
    _Chargeur.add_implicit_resolver(f"tag:yaml.org,2002:{_etiquette}", re.compile(_motif), [*_debuts, *([""] if _etiquette == "null" else [])])


def _compter(valeur) -> int:
    """Nombre de valeurs, alias développés. Refuse au-delà de NOEUDS_MAX : un petit fichier peut
    en décrire une énorme."""
    pile, vus = [valeur], 0
    while pile:
        v = pile.pop()
        vus += 1
        if vus > NOEUDS_MAX or len(pile) > NOEUDS_MAX:
            raise ErreurRendu("trop gros une fois développé")
        if isinstance(v, dict):
            pile.extend(v.values())
        elif isinstance(v, (list, tuple, set)):
            pile.extend(v)
    return vus


def lire_yaml(texte: str, lignes_avant: int = 0) -> list:
    """Documents d'un texte YAML, lus comme par Helm. `lignes_avant` : celles qui précèdent ce
    texte dans son fichier, pour situer une erreur."""
    try:
        documents = list(yaml.load_all(texte, _Chargeur))  # noqa: S506 — dérivé de SafeLoader
        _compter(documents)
        return documents
    except yaml.YAMLError as e:
        lieu = getattr(e, "problem_mark", None)
        raise ErreurRendu(couper(f"YAML invalide{f', ligne {lieu.line + 1 + lignes_avant}' if lieu else ''} : {getattr(e, 'problem', None) or 'illisible'}", 200)) from None
    except RecursionError:
        raise ErreurRendu("YAML trop imbriqué") from None
    except (ValueError, OverflowError) as e:
        raise e if isinstance(e, ErreurRendu) else ErreurRendu(f"YAML invalide : {type(e).__name__}") from None


# --- Chart et valeurs ----------------------------------------------------------


def _charts(depot):
    res = []
    for racine, reps, fichiers in os.walk(depot, followlinks=False):
        rel = Path(racine).relative_to(depot)
        ici = "Chart.yaml" in fichiers and stat.S_ISREG(os.lstat(os.path.join(racine, "Chart.yaml")).st_mode)
        reps[:] = sorted(r for r in reps if not (rel == Path(".") and r == ".git") and not (ici and r == "charts")
                         and not os.path.islink(os.path.join(racine, r)) and not dependances.dossier_de_dependances(os.path.join(racine, r), r))
        if ici:
            res.append(rel.as_posix())
    return sorted(res)


def trouver(depot: Path, choisi: str | None = None) -> str | None:
    """Dossier du chart à déployer, relatif au dépôt (« . » pour la racine) ; None s'il n'y en a
    pas. `choisi` départage quand il y en a plusieurs."""
    trouves = _charts(Path(depot))
    if choisi:
        if (normal := posixpath.normpath(choisi)) in trouves:
            return normal
        raise ErreurRendu(f"RATON_CHART désigne « {choisi[:100]} », qui n'est pas un chart du dépôt ; charts trouvés : "
                          f"{', '.join(trouves[:10]) or 'aucun'}")
    if len(trouves) > 1:
        raise ErreurRendu(f"plusieurs charts ({', '.join(trouves[:10])}) : la variable RATON_CHART doit désigner celui qui sera déployé")
    return trouves[0] if trouves else None


def _vide(valeur):
    return valeur is None or valeur in ("", {}, []) and not isinstance(valeur, (bool, int, float))


def completer(auteur: dict, revue: dict, chemin: str = "") -> tuple[dict, list[str]]:
    """(ce que values-revue.yaml ajoute à values.yaml, valeurs ignorées car déjà données). La
    revue complète, elle ne corrige pas : sinon l'auteur y mettrait un réglage plus sûr que le vrai."""
    complement, ignorees = {}, []
    for cle, valeur in revue.items():
        ici = f"{chemin}{cle}"
        if cle not in auteur or _vide(auteur[cle]):
            complement[cle] = valeur
        elif isinstance(valeur, dict) and isinstance(auteur[cle], dict):
            dessous, autres = completer(auteur[cle], valeur, ici + ".")
            ignorees += autres
            if dessous:
                complement[cle] = dessous
        elif valeur != auteur[cle]:
            ignorees.append(ici)
    return complement, ignorees


def fictives(complement: dict, devops: dict, chemin: str = "") -> list[str]:
    """Valeurs du complément que l'équipe DevOps n'a pas remplacées."""
    res = []
    for cle, valeur in complement.items():
        ici = f"{chemin}{cle}"
        if isinstance(valeur, dict) and valeur and isinstance(devops.get(cle, {}), dict):
            res += fictives(valeur, devops.get(cle, {}), ici + ".")
        elif cle not in devops:
            res.append(ici)
    return res


def _fusionner(a: dict, b: dict) -> dict:
    """Les valeurs de `a` et de `b`, qui l'emporte (MergeMaps, dans Helm)."""
    res = dict(a)
    for cle, v in b.items():
        res[cle] = _fusionner(res[cle], v) if isinstance(v, dict) and isinstance(res.get(cle), dict) else v
    return res


_FIN_DE_DOCUMENT = re.compile(r"(?m)^---[^\S\n]*(?:#.*)?$")


def _lire_valeurs(chemin: Path, nom: str) -> dict:
    """Les valeurs d'un fichier. Helm fusionne tous ses documents."""
    valeurs, noeuds, lignes = {}, 0, 0
    try:
        morceaux = _FIN_DE_DOCUMENT.split(chemin.read_bytes().decode("utf-8", errors="replace"))
        if len(morceaux) > DOCUMENTS_MAX:
            raise ErreurRendu(f"plus de {DOCUMENTS_MAX} documents")
        for morceau in morceaux:
            document = next(iter(lire_yaml(morceau, lignes)), None)
            lignes += morceau.count("\n")
            noeuds += _compter(document)
            if noeuds > NOEUDS_RENDU_MAX:
                raise ErreurRendu("trop gros une fois développé")
            if not isinstance(document, (dict, type(None))):
                raise ErreurRendu("table de valeurs attendue")
            valeurs = _fusionner(valeurs, document or {})
    except OSError as e:
        raise ErreurRendu(f"{nom} : illisible ({e.strerror or type(e).__name__})") from None
    except ErreurRendu as e:
        raise ErreurRendu(f"{nom} : {e}") from None
    except RecursionError:
        raise ErreurRendu(f"{nom} : YAML trop imbriqué") from None
    return valeurs


def _dans_le_chart(relatif: str) -> tuple[str, ...]:
    """Chemin d'un fichier dans le chart ou le sous-chart auquel il appartient."""
    parties = Path(relatif).parts
    while len(parties) > 2 and parties[0] == "charts":
        parties = parties[2:]
    return parties


def _rendu_par_helm(relatif: str) -> bool:
    """Ce fichier du chart change-t-il ce que Helm rend, au-delà de ce qu'un modèle va y lire ?"""
    parties = _dans_le_chart(relatif)
    return parties[0] in ("templates", "crds", "charts") or len(parties) == 1 and parties[0] in INDISPENSABLES


def _copier(source: Path, dest: Path) -> list[str]:
    """Copie le chart sans liens symboliques ni fichiers spéciaux : Helm suivrait un lien, et
    ferait entrer un fichier du job dans le rendu. Renvoie ces liens, hors des dépendances installées."""
    total, liens, installes = 0, [], set()
    for racine, reps, fichiers in os.walk(source, followlinks=False):
        rel = Path(racine).relative_to(source)
        if racine in installes or dependances.dossier_de_dependances(racine, os.path.basename(racine)):
            installes |= {os.path.join(racine, r) for r in reps}
        elif rel.parts[:1] != (".git",):
            liens += [(rel / nom).as_posix() for nom in [*reps, *fichiers] if os.path.islink(os.path.join(racine, nom))]
        reps[:] = [r for r in reps if not os.path.islink(os.path.join(racine, r)) and not (rel == Path(".") and r == ".git")]
        (dest / rel).mkdir(parents=True, exist_ok=True)
        for nom in fichiers:
            st = os.lstat(os.path.join(racine, nom))
            if not stat.S_ISREG(st.st_mode):
                continue
            total += st.st_size
            if total > CHART_MAX:
                raise ErreurRendu(f"chart de plus de {CHART_MAX // 1_000_000} Mo")
            shutil.copyfile(os.path.join(racine, nom), dest / rel / nom)
    return sorted(liens)


# --- Secrets à masquer -----------------------------------------------------------

_NOM_SECRET = re.compile(r"(?i)passw|passphrase|^pass$|pwd|mdp|mot_?de_?passe|secret|token|jeton|api[_-]?key|cle_?api|private[_-]?key|"
                         r"access[_-]?key|credential|identifiants|auth(?!or|eu)|bearer|signature|dsn")


def _textes(valeur, seulement_secrets, secret=False):
    """Valeurs simples d'une table, en texte ; avec `seulement_secrets`, celles données à un nom de secret."""
    if isinstance(valeur, dict):
        nomme = isinstance(valeur.get("name"), str) and _NOM_SECRET.search(valeur["name"])
        for cle, v in valeur.items():
            yield from _textes(v, seulement_secrets, secret or bool(_NOM_SECRET.search(str(cle))) or bool(nomme and cle == "value"))
    elif isinstance(valeur, list):
        for v in valeur:
            yield from _textes(v, seulement_secrets, secret)
    elif isinstance(valeur, (str, int, float)) and not isinstance(valeur, bool) and (secret or not seulement_secrets):
        yield str(valeur)


def _secrets_rendus(objets):
    for o in objets:
        if o.doc.get("kind") == "Secret":
            for valeur in _textes([o.doc.get("data"), o.doc.get("stringData")], False):
                yield valeur
                try:
                    yield base64.b64decode(valeur, validate=True).decode("utf-8")
                except (binascii.Error, ValueError):
                    pass


def _longs(valeurs: Iterable[str]) -> frozenset[str]:
    """Valeurs à masquer, sous les formes où elles ressortent : entières, comme un nom lisible, et
    ligne par ligne."""
    return frozenset(f for v in valeurs for f in (v, _sur_une_ligne(v), *(ligne.strip() for ligne in v.splitlines())) if len(f) >= SECRET_MIN)


class Secrets:
    """Secrets à masquer, rangés pour que le temps ne dépende pas de leur nombre : le chart de
    l'auteur peut en créer des centaines de milliers."""

    def __init__(self, valeurs: Iterable[str]):
        self.tous = {v for v in valeurs if v}
        self.tries = sorted(self.tous)
        longueurs: dict[str, set[int]] = {}
        for v in self.tous:
            longueurs.setdefault(v[:DEBUT_MIN], set()).add(len(v))
        self.longueurs = {debut: sorted(l, reverse=True) for debut, l in longueurs.items()}

    def _entame(self, debut: str) -> bool:
        """Un secret commence-t-il ainsi ?"""
        i = bisect.bisect_left(self.tries, debut)
        return i < len(self.tries) and self.tries[i].startswith(debut)

    def reperer(self, texte: str) -> Iterator[tuple[int, int]]:
        """(début, fin) de chaque secret du texte, et de chaque secret entamé juste avant « … »."""
        for i in range(len(texte)):
            for n in self.longueurs.get(texte[i:i + DEBUT_MIN], ()):
                if i + n <= len(texte) and texte[i:i + n] in self.tous:
                    yield i, i + n
                    break
        fin = texte.find("…")
        precedent = 0
        while fin >= 0:
            if (i := next((i for i in range(precedent, fin - DEBUT_MIN + 1) if self._entame(texte[i:fin])), None)) is not None:
                yield i, fin
            precedent, fin = fin + 1, texte.find("…", fin + 1)


def masquer(texte: str, secrets: Iterable[str] | Secrets) -> str:
    """Le texte sans aucun de ces secrets, ni le début de l'un d'eux là où le texte a été coupé."""
    secrets = secrets if isinstance(secrets, Secrets) else Secrets(secrets)
    zones: list[list[int]] = []
    for debut, fin in sorted(secrets.reperer(texte)):
        if zones and debut < zones[-1][1]:  # deux secrets qui se chevauchent
            zones[-1][1] = max(zones[-1][1], fin)
        else:
            zones.append([debut, fin])
    res, i = [], 0
    for debut, fin in zones:
        res += [texte[i:debut], MASQUE]
        i = fin
    return masquer_identifiants_url("".join(res) + texte[i:])


CHAMPS_LIBRES = {"titre", "description", "attendu", "extrait", "element", "motif", "verifie"}


def masquer_rapport(valeur, secrets: Iterable[str] | Secrets, libre: bool = False, tout: bool = False):
    """Le rapport sans aucun de ces secrets : le chart peut en recopier un dans le nom d'un objet.
    Les chemins et les identifiants restent tels quels, sauf avec `tout`, pour la sortie d'un outil."""
    secrets = secrets if isinstance(secrets, Secrets) else Secrets(secrets)
    if isinstance(valeur, dict):
        return {k: masquer_rapport(v, secrets, k in CHAMPS_LIBRES, tout) for k, v in valeur.items()}
    if isinstance(valeur, list):
        return [masquer_rapport(v, secrets, libre, tout) for v in valeur]
    return masquer(valeur, secrets) if (libre or tout) and isinstance(valeur, str) else valeur


# --- Manifestes --------------------------------------------------------------------

_SEPARATEUR = re.compile(r"(?m)^---[ \t]*")
_SOURCE = re.compile(r"\A\s*# Source: [^/\n]+/(.+?)[ \t]*$", re.M)


def _developper(doc, profondeur=0):
    """Les objets d'un document : une liste de Kubernetes en contient d'autres."""
    if isinstance(doc.get("kind"), str) and doc["kind"].endswith("List") and isinstance(doc.get("items"), list) and profondeur < 20:
        for element in doc["items"]:
            if isinstance(element, dict):
                yield from _developper(element, profondeur + 1)
    else:
        yield doc


def _archive_du_sous_chart(source, chart, fichiers):
    """Archive d'où vient un modèle, si une seule porte le nom du sous-chart : charts/postgresql-16.2.1.tgz."""
    m = re.match(r"charts/([^/]+)/", source)
    if not m:
        return None
    nom = re.compile(re.escape(posixpath.normpath(posixpath.join(chart, "charts", m[1]))) + r"-v?[0-9][^/]*\.(tgz|tar\.gz)")
    trouvees = [f for f in fichiers if nom.fullmatch(f)]
    return trouvees[0] if len(trouvees) == 1 else None


def lire_manifestes(texte: str, chart: str, fichiers: frozenset[str], mise_a_jour_seule: bool = False) -> list[Objet]:
    """Objets d'une sortie de « helm template ». `fichiers` : ceux du chart ; un commentaire
    « # Source » qui n'en désigne aucun est ignoré."""
    res, noeuds = [], 0
    for morceau in _SEPARATEUR.split(texte):
        m = _SOURCE.match(morceau)
        modele = posixpath.normpath(posixpath.join(chart, m[1])) if m else None
        if modele not in fichiers:
            modele = _archive_du_sous_chart(m[1], chart, fichiers) if m else None
        try:
            documents = lire_yaml(morceau)
            noeuds += _compter(documents)
            if noeuds > NOEUDS_RENDU_MAX:
                raise ErreurRendu("rendu trop gros une fois développé")
            for doc in documents:
                if doc is None:
                    continue
                if not isinstance(doc, dict):
                    raise ErreurRendu("un document n'est pas un objet")
                res += [Objet(d, modele, mise_a_jour_seule) for d in _developper(doc)]
        except ErreurRendu as e:
            raise ErreurRendu(f"manifeste illisible ({modele or 'modèle inconnu'}) : {e}") from None
    return res


def table(valeur) -> dict:
    """La table donnée, ou une table vide : le chart peut mettre n'importe quoi n'importe où."""
    return valeur if isinstance(valeur, dict) else {}


def _nombre_d_instances(spec, champ):
    n = spec.get(champ, 1)
    n = 1 if n is None else n
    return n if isinstance(n, int) and not isinstance(n, bool) else None


def pods(objets: Iterable[Objet]) -> list[Pod]:
    """Pods que ces objets créent, avec le nombre voulu."""
    res = []
    for o in objets:
        type_, spec = o.doc.get("kind"), table(o.doc.get("spec"))
        if type_ == "Pod":
            modele, instances = o.doc, 1
        elif type_ in ("Deployment", "StatefulSet", "ReplicaSet", "ReplicationController"):
            modele, instances = table(spec.get("template")), _nombre_d_instances(spec, "replicas")
        elif type_ == "DaemonSet":
            modele, instances = table(spec.get("template")), None
        elif type_ in ("Job", "CronJob"):
            tache = table(table(spec.get("jobTemplate")).get("spec")) if type_ == "CronJob" else spec
            modele, instances = table(tache.get("template")), _nombre_d_instances(tache, "parallelism")
        else:
            continue
        res.append(Pod(o, table(table(modele.get("metadata")).get("labels")), table(modele.get("spec")), instances))
    return res


def nom_lisible(valeur, longueur: int = 60) -> str:
    """Un nom choisi par l'auteur, sur une ligne, sans accent grave, coupé."""
    return couper(_sur_une_ligne(str(valeur if valeur is not None else "")) or "sans nom", longueur)


def _sur_une_ligne(texte: str) -> str:
    return " ".join(texte.replace("`", "'").split())


def designer(objet: Objet) -> str:
    """« Deployment api »."""
    return f"{nom_lisible(objet.doc.get('kind'), 40)} {nom_lisible(table(objet.doc.get('metadata')).get('name'))}"


# --- Rendu -------------------------------------------------------------------------


def non_verifies(rendu: Rendu) -> list[tuple[str, str]]:
    """(élément, motif) de ce que ce rendu ne dit pas de la production."""
    res = [(f"valeurs fictives du chart : {nom_lisible(cle, 150)}", "l'équipe DevOps doit donner la vraie, puis relancer le contrôle")
           for cle in rendu.fictives]
    res += [(f"valeurs de {REVUE} sans effet : {nom_lisible(cle, 140)}", f"{VALEURS} donne déjà cette valeur ; {REVUE} complète, il ne corrige pas")
            for cle in rendu.ignorees]
    if not rendu.devops:
        res.append(("valeurs de production du chart", "l'équipe DevOps n'a pas fourni son fichier de valeurs : celles de l'auteur ont servi"))
    res += [(archive, "sous-chart compressé : son rendu est examiné, pas ses modèles") for archive in rendu.archives]
    res += [(lien, "lien symbolique du chart, que Raton ne suit pas : un modèle qui lit ce fichier le croit absent") for lien in rendu.liens[:LIENS_MAX]]
    if (reste := len(rendu.liens) - LIENS_MAX) > 0:
        res.append((f"{reste} autres liens symboliques du chart", "Raton ne les suit pas"))
    nom = (f"rendu sous le nom « {rendu.nom} », car Helm refuse plus de {NOM_MAX} caractères ; namespace : le code de l'application" if rendu.nom
           else "rendu avec le code de l'application comme nom et comme namespace")
    return res + [("chart déployé sous un autre nom", nom)]


def _helm(lancer: Lancer, argv, sortie: Path, a_masquer) -> str:
    try:
        res = lancer(argv, sortie)
    except subprocess.TimeoutExpired as e:
        raise ErreurRendu(f"le chart ne se rend pas : délai de {e.timeout:g} s dépassé") from None
    except OSError as e:
        raise ErreurRendu(f"helm ne démarre pas ({e.strerror or type(e).__name__})") from None
    erreur = (res.stderr or b"").decode("utf-8", errors="replace")
    if "out of memory" in erreur[:2000]:
        raise ErreurRendu("le chart ne se rend pas : il demande plus de mémoire que Raton n'en accorde à Helm")
    if res.returncode != 0:
        lignes = [ligne.strip() for ligne in erreur.splitlines() if ligne.strip() and not ligne.startswith("Use --debug")]
        texte = JETON_LONG.sub(MASQUE, masquer(" / ".join(lignes).removeprefix("Error: "), a_masquer))
        raise ErreurRendu(f"le chart ne se rend pas : {texte[:ERREUR_MAX] or f'code de sortie {res.returncode}'}")
    # Helm rend 0 même quand l'écriture de sa sortie échoue : seule la taille le dit.
    if sortie.stat().st_size >= RENDU_MAX:
        raise ErreurRendu(f"le chart ne se rend pas : sortie de plus de {RENDU_MAX // 1_000_000} Mo")
    return sortie.read_bytes().decode("utf-8", errors="replace")


def rendre(depot: Path, chart: str, valeurs: Path | None, application: str, travail: Path, lancer: Lancer) -> Rendu:
    """Rend le chart avec les valeurs de l'auteur, celles de values-revue.yaml pour ce qui
    manque, puis celles de l'équipe DevOps. Lève ErreurRendu, dont le message ne contient aucune
    valeur de l'équipe DevOps."""
    copie = Path(travail) / "chart"

    def au_depot(relatif):
        return posixpath.normpath(posixpath.join(chart, relatif))
    liens = _copier(Path(depot) / chart, copie)
    if suivis := [raton_formats.lisible(au_depot(l)) for l in liens if _rendu_par_helm(l)]:
        raise ErreurRendu(f"{couper(', '.join(suivis), 200)} : lien symbolique, que Raton ne suit pas ; le remplacer par le fichier ou le dossier lui-même")
    en_place = {r: p for p in copie.rglob("*") if p.is_file() and _rendu_par_helm(r := p.relative_to(copie).as_posix())}
    if illisibles := [f for r in en_place if not raton_formats.citable(f := au_depot(r))]:
        raise ErreurRendu(f"{couper(raton_formats.lisible(illisibles[0]), 150)} : {raton_formats.NON_CITABLE}")
    fichiers = {au_depot(r): p for r, p in en_place.items()}

    def lues(nom):
        return _lire_valeurs(en_place[nom], au_depot(nom)) if nom in en_place else {}
    complement, ignorees = completer(lues(VALEURS), lues(REVUE))
    devops = _lire_valeurs(Path(valeurs), "fichier de valeurs de l'équipe DevOps") if valeurs else {}
    nom = application[:NOM_MAX].rstrip("-")
    argv = ["helm", "template", nom, str(copie), "--namespace", application, "--include-crds"]
    if complement:
        chemin = Path(travail) / "complement.yaml"
        chemin.write_text(json.dumps(complement), encoding="utf-8")  # du JSON : aucun texte n'y passe pour un booléen
        argv += ["--values", str(chemin)]
    if valeurs:
        argv += ["--values", str(valeurs)]
    a_masquer = _longs(_textes(devops, False))
    objets, vus, precedent = [], set(), None
    for numero, options in enumerate(([], ["--is-upgrade"])):
        texte = _helm(lancer, [*argv, *options], Path(travail) / f"rendu-{numero}.yaml", a_masquer)
        if texte == precedent:
            continue
        precedent = texte
        try:
            lus = lire_manifestes(texte, chart, frozenset(fichiers), mise_a_jour_seule=bool(options))
        except ErreurRendu as e:
            raise ErreurRendu(masquer(str(e), a_masquer)) from None
        for o in lus:
            cle = (o.modele, json.dumps(o.doc, sort_keys=True, default=str))
            if cle not in vus:
                vus.add(cle)
                objets.append(o)
    textes = {au_depot(r): p.read_bytes().decode("utf-8", errors="replace") for r, p in sorted(en_place.items())
              if ((parties := _dans_le_chart(r))[0] == "templates" or parties == (VALEURS,)) and p.stat().st_size <= TEXTE_MAX}
    return Rendu(chart, tuple(objets), tuple(fictives(complement, devops)), tuple(ignorees), bool(valeurs),
                 _longs([*_textes(devops, True), *_secrets_rendus(objets)]), textes,
                 tuple(au_depot(r) for r in sorted(en_place) if _dans_le_chart(r)[0] == "charts" and r.endswith((".tgz", ".tar.gz"))),
                 tuple(raton_formats.lisible(au_depot(l)) for l in liens), nom if nom != application else None)
