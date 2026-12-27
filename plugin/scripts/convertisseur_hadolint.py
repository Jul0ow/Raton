"""Résultats d'hadolint sur les Dockerfiles : du JSON de l'outil au rapport `raton/rapport/v0`.

hadolint ne donne qu'une ligne ; la preuve est l'instruction entière, car un RUN en occupe
souvent plusieurs. Ce qu'une autre exigence couvre déjà est écarté.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from pathlib import Path

import dockerfiles
from convertisseur_opengrep import masquer_extrait
from convertisseur_trivy import _Lecteur
from raton_formats import ErreurFormat
from rapport_kubernetes import absence, constat, preuve_des_lignes, rapport, valeurs_secretes

SANS_VERSION = {"DL3013", "DL3016", "DL3028", "DL3062", "DL3068", "DL3069"}  # pip, npm, gem, go, composer, pecl
ECARTEES = {
    "DL3002": "utilisateur root : vu par Trivy",
    "DL3006": "étiquette de l'image : vérifiée par Raton",
    "DL3007": "étiquette de l'image : vérifiée par Raton",
    "DL3026": "registre de l'image : vérifié par Raton, qui remplace les variables",
    "DL3057": "Kubernetes n'utilise pas HEALTHCHECK",
    "DL3059": "deux RUN de suite : sans effet sur la sécurité ni sur le fonctionnement",
    "DL3064": "secret dans ENV ou ARG : vu par Trivy",
}
ILLISIBLE = "DL1000"
LIEUX_MAX = 1200  # caractères de la liste des règles, dans la description


def _alertes(sortie, copies):
    if not isinstance(sortie, list):
        raise ErreurFormat("sortie d'hadolint inattendue : liste attendue")
    for a in sortie:
        if not isinstance(a, dict) or not isinstance(a.get("code"), str) or not isinstance(a.get("line"), int) or a.get("file") not in copies:
            raise ErreurFormat("sortie d'hadolint inattendue : code, line ou file")
    return sortie


def brut_hadolint(sortie: list, copies: dict[str, str]) -> list:
    """Sortie d'hadolint, avec les chemins du dépôt et sans secret."""
    return [{**a, "file": copies[a["file"]], "message": masquer_extrait(str(a.get("message", "")), False)} for a in _alertes(sortie, copies)]


def _lieux(alertes, copies):
    """« DL3008 : api/Dockerfile ligne 4 ; … », coupé."""
    par_regle: dict[str, dict] = {}
    for a in alertes:
        par_regle.setdefault(a["code"][:20], {})[f"{copies[a['file']]} ligne {a['line']}"] = None
    res = ""
    for regle, lieux in sorted(par_regle.items()):
        suivant = f"{' ; ' if res else ''}{regle} : {', '.join(lieux)}"
        if len(res) + len(suivant) > LIEUX_MAX:
            return res + (" ; …" if res else suivant[:LIEUX_MAX] + "…")
        res += suivant
    return res


def rapport_hadolint(depot: Path, commit: str, version: str, sortie: list, copies: dict[str, str], ignores: Sequence[tuple[str, str]] = (),
                     supplementaires: Sequence[dict] = (), connus: Collection[str] = (), date: str | None = None) -> dict:
    """Rapport depuis la sortie JSON d'hadolint. `copies` : fichier donné à hadolint → Dockerfile du
    dépôt ; `ignores` : (élément, motif) de ce qui ne lui a pas été donné."""
    lecteur, alertes = _Lecteur(depot), _alertes(sortie, copies)
    illisibles = {copies[a["file"]]: a["line"] for a in alertes if a["code"] == ILLISIBLE}
    instructions = {}
    for fichier in copies.values():
        try:
            instructions[fichier] = dockerfiles.lire(depot, fichier).instructions
        except dockerfiles.ErreurDockerfile:
            instructions[fichier] = ()

    def preuve(a):
        fichier = copies[a["file"]]
        debut, fin = next(((i.ligne, i.derniere) for i in instructions[fichier] if i.ligne <= a["line"] <= i.derniere), (a["line"], a["line"]))
        connues = [*connus, *valeurs_secretes(instructions[fichier])]
        return preuve_des_lignes(lecteur, fichier, debut, fin, connues) or absence(
            [f"règle {a['code'][:20]} suivie à la ligne {a['line']}"], None, fichier)

    retenues = [a for a in alertes if a["code"] not in ECARTEES and a["code"] != ILLISIBLE]
    paquets = [a for a in retenues if a["code"] in SANS_VERSION]
    autres = [a for a in retenues if a["code"] not in SANS_VERSION]
    trouves = [
        constat("hadolint:paquet-sans-version", "version_non_epinglee", "moyenne", "Paquet installé sans version par un Dockerfile", (
            "Chaque construction peut installer une autre version, et ce paquet n'est dans aucun lockfile : ni la recherche de failles ni celle "
            "de paquets malveillants ne le voient. L'ajouter aux dépendances du projet, ou au moins fixer sa version."), map(preuve, paquets)),
        constat("hadolint:bonnes-pratiques", "deploiement", "basse", "Bonnes pratiques non suivies dans un Dockerfile", (
            "Règles d'hadolint, chacune expliquée sur https://github.com/hadolint/hadolint/wiki (celles en SC sur "
            f"https://www.shellcheck.net/wiki). {_lieux(autres, copies)}."), map(preuve, autres)),
    ]
    lus = [f for f in copies.values() if f not in illisibles]
    vide = "aucun Dockerfile lisible" if copies else "aucun Dockerfile dans le dépôt"
    non_verifie = [*ignores, *((f, f"hadolint ne sait pas le lire (ligne {n})") for f, n in illisibles.items()),
                   ("paquets installés avec une version par un Dockerfile", "ils ne sont pas comparés aux failles connues")]
    return rapport(("hadolint", version), commit, "H", [c for c in trouves if c] + [dict(c) for c in supplementaires], lus or [vide], non_verifie, None, date)
