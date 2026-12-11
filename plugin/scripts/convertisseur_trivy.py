#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Conversion de la sortie JSON de `trivy fs` (Trivy 0.76.1) en rapport de la chaîne
d'approvisionnement : un constat par paquet et par version vulnérables.

Les champs lus ont été vérifiés sur le code de Trivy 0.76.1 : `Results[].Target`, `Type`,
`Packages[].{ID, Name, Version, Dev, Locations}` et `Vulnerabilities[].{VulnerabilityID,
PkgID, PkgName, InstalledVersion, FixedVersion, Severity, Title, CweIDs}`.

La sortie de Trivy décrit un dépôt non fiable : elle est validée avant d'être lue, ses
chemins sont ramenés au dépôt ou ignorés, et les identifiants écrits dans une URL sont
masqués, dans le rapport comme dans la copie conservée (`brut_trivy`).
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Sequence

import constats
from dependances_modele import masquer_identifiants_url, normaliser_nom

SEVERITES = {"CRITICAL": "haute", "HIGH": "haute", "MEDIUM": "moyenne", "LOW": "basse", "UNKNOWN": "basse"}
UN_CRAN_PLUS_BAS = {"haute": "moyenne", "moyenne": "basse", "basse": "info"}
RANG_TRIVY = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1, "UNKNOWN": 0}
RANG_RATON = {"critique": 5, "haute": 4, "moyenne": 3, "basse": 2, "info": 1}

ECOSYSTEMES: dict[str, str] = {
    **dict.fromkeys(("npm", "yarn", "pnpm", "bun", "node-pkg"), "npm"),
    **dict.fromkeys(("pip", "pipenv", "poetry", "uv", "pylock", "python-pkg"), "pypi"),
    **dict.fromkeys(("gomod", "gobinary"), "go"),
    **dict.fromkeys(("cargo", "rust-binary"), "cargo"),
    "composer": "composer",
    **dict.fromkeys(("bundler", "gemspec"), "rubygems"),
    **dict.fromkeys(("nuget", "dotnet-core", "packages-props"), "nuget"),
    **dict.fromkeys(("pom", "gradle", "jar", "sbt"), "maven"),
}

PREUVES_MAX = 20
LIGNES_CHERCHEES = 50  # au-delà de StartLine, pour retrouver la ligne qui nomme le paquet
TAILLE_LUE_MAX = constats.TAILLE_FICHIER_MAX  # au-delà, la vérification des preuves ne lirait pas le fichier
_CWE = re.compile(r"^CWE-[0-9]{1,5}$")


class ErreurTrivy(ValueError):
    """Sortie de Trivy inattendue : le contrôle est en échec."""


# --- Validation -----------------------------------------------------------------------


def _resultats(sortie) -> list[dict]:
    if not isinstance(sortie, dict):
        raise ErreurTrivy("sortie de Trivy : objet JSON attendu")
    if "Results" not in sortie:
        # Trivy omet la clé quand il n'a rien trouvé ; une sortie sans en-tête n'en est pas une.
        if "SchemaVersion" in sortie or "ArtifactName" in sortie:
            return []
        raise ErreurTrivy("sortie de Trivy sans Results ni en-tête")
    resultats = sortie["Results"]
    if not isinstance(resultats, list):
        raise ErreurTrivy("Results : liste attendue")
    for r in resultats:
        if not isinstance(r, dict) or not isinstance(r.get("Target", ""), str):
            raise ErreurTrivy("Results : chaque entrée doit être un objet avec un Target")
        for cle in ("Packages", "Vulnerabilities"):
            valeur = r.get(cle, [])
            if not isinstance(valeur, list) or not all(isinstance(x, dict) for x in valeur):
                raise ErreurTrivy(f"Results[].{cle} : liste d'objets attendue")
        for v in r.get("Vulnerabilities", []):
            if not isinstance(v.get("VulnerabilityID"), str) or not isinstance(v.get("PkgName"), str):
                raise ErreurTrivy("Vulnerabilities : VulnerabilityID et PkgName attendus")
    return resultats


def _chemin_du_depot(target: str, racines: Sequence[str]) -> str | None:
    """Target ramené au dépôt ; None s'il en sort (absolu, « .. », URL)."""
    t = target.replace("\\", "/")
    for racine in sorted({r.replace("\\", "/").rstrip("/") for r in racines if r}, key=len, reverse=True):
        if t.startswith(racine + "/"):
            t = t[len(racine) + 1:]
            break
    while t.startswith("./"):
        t = t[2:]
    if not t or t.startswith("/") or re.match(r"^[A-Za-z]:", t) or "://" in t or ".." in t.split("/"):
        return None
    return t


# --- Lignes citées --------------------------------------------------------------------


class _Lecteur:
    """Lignes des fichiers du dépôt, lues une fois, sans sortir du dépôt."""

    def __init__(self, depot: Path):
        self.depot, self.cache, self.textes = Path(depot), {}, {}

    def nomme(self, relatif, paquet) -> bool:
        """Le fichier nomme-t-il le paquet, comme la vérification le cherchera ?"""
        if relatif not in self.textes:
            lignes = self.lignes(relatif)
            self.textes[relatif] = None if lignes is None else _nom_paquet("\n".join(lignes))
        texte = self.textes[relatif]
        return texte is not None and _nom_paquet(paquet) in texte

    def lignes(self, relatif):
        if relatif not in self.cache:
            chemin, err = constats._fichier_du_depot(self.depot, relatif)
            lignes = None
            if not err:
                try:
                    with open(chemin, "rb") as f:
                        octets = f.read(TAILLE_LUE_MAX + 1)
                    if len(octets) <= TAILLE_LUE_MAX:
                        lignes = octets.decode("utf-8", errors="replace").splitlines()
                except OSError:
                    lignes = None
            self.cache[relatif] = lignes
        return self.cache[relatif]


def _nom_paquet(nom):
    """Comme constats._nom_paquet, qui vérifiera la preuve."""
    return re.sub(r"[-_.]+", "-", nom.lower())


def _ligne_citee(lecteur: _Lecteur, fichier, paquet, entree):
    """Ligne du lockfile qui nomme le paquet, à partir de Locations[0] ; None si Trivy n'en
    donne pas ou si aucune ligne proche ne le nomme : la preuve ne doit pas être réfutée."""
    lieux = entree.get("Locations") if isinstance(entree, dict) else None
    if not isinstance(lieux, list) or not lieux or not isinstance(lieux[0], dict):
        return None
    debut, fin = lieux[0].get("StartLine"), lieux[0].get("EndLine")
    if not isinstance(debut, int) or isinstance(debut, bool) or debut < 1:
        return None
    fin = fin if isinstance(fin, int) and not isinstance(fin, bool) and fin >= debut else debut
    lignes = lecteur.lignes(fichier)
    if lignes is None:
        return None
    nom = _nom_paquet(paquet)
    for n in range(debut, min(fin, debut + LIGNES_CHERCHEES, len(lignes)) + 1):
        if nom in _nom_paquet(lignes[n - 1]):
            return n
    return None


# --- Conversion -----------------------------------------------------------------------


def _groupes(resultats, racines):
    """{(écosystème, nom normalisé, version): groupe} et nombre de résultats ignorés."""
    groupes, ignores = {}, 0
    for r in resultats:
        failles = r.get("Vulnerabilities", [])
        if not failles:
            continue
        fichier = _chemin_du_depot(r.get("Target", ""), racines)
        if fichier is None:
            ignores += 1
            continue
        eco = ECOSYSTEMES.get(str(r.get("Type", "")), "autre")
        par_id = {p.get("ID"): p for p in r.get("Packages", []) if isinstance(p.get("ID"), str)}
        par_nom = {(p.get("Name"), p.get("Version")): p for p in r.get("Packages", [])}
        for f in failles:
            nom, version = f["PkgName"], str(f.get("InstalledVersion") or "")
            entree = par_id.get(f.get("PkgID")) or par_nom.get((nom, version)) or {}
            g = groupes.setdefault((eco, normaliser_nom(eco, nom), version), {
                "nom": nom, "version": version, "eco": eco, "failles": {}, "lieux": {}})
            g["failles"].setdefault(f["VulnerabilityID"], f)
            g["lieux"].setdefault(fichier, (nom, entree))
    return groupes, ignores


def _faille_la_plus_grave(failles):
    return min(failles.values(), key=lambda f: (-RANG_TRIVY.get(str(f.get("Severity", "")).upper(), 0),
                                                f["VulnerabilityID"]))


def _ligne_de_faille(f):
    severite = str(f.get("Severity") or "UNKNOWN").upper()
    titre = str(f.get("Title") or "sans titre").strip()
    corrigee = f.get("FixedVersion")
    suite = f"corrigée en {corrigee}" if isinstance(corrigee, str) and corrigee.strip() else "aucune version corrigée"
    return f"- {f['VulnerabilityID']} ({severite} pour Trivy) : {titre} ; {suite}"


def _constat(g, lecteur):
    failles = g["failles"]
    grave = _faille_la_plus_grave(failles)
    dev = all(e.get("Dev") is True for _, e in g["lieux"].values())
    severite = max((SEVERITES.get(str(f.get("Severity", "")).upper(), "basse") for f in failles.values()),
                   key=RANG_RATON.get)
    if dev:
        severite = UN_CRAN_PLUS_BAS[severite]
    nom, version, eco = g["nom"], g["version"], g["eco"]
    en_tete = [f"Failles connues de {nom} {version} ({eco}), d'après la base de Trivy. Corriger : passer à une "
               "version corrigée, puis régénérer le lockfile."]
    if dev:
        en_tete.append("Dépendance de développement dans tous les lockfiles où elle figure : elle ne part pas en "
                       "production, mais s'installe sur la machine qui construit l'application. Sévérité abaissée "
                       "d'un cran.")
    ordre = sorted(failles.values(), key=lambda f: (-RANG_TRIVY.get(str(f.get("Severity", "")).upper(), 0),
                                                     f["VulnerabilityID"]))
    description = "\n".join(en_tete + [_ligne_de_faille(f) for f in ordre])
    if len(description) > 2000:
        description = description[:1999].rstrip() + "…"
    preuves = []
    for fichier in sorted(g["lieux"]):
        paquet, entree = g["lieux"][fichier]
        p = {"type": "dependance", "ecosysteme": eco, "paquet": paquet[:200]}
        if version:
            p["version"] = version[:100]
        # Le fichier n'est cité que s'il nomme le paquet tel que Trivy l'écrit : pom.xml sépare
        # groupId et artifactId, et la vérification réfuterait la preuve.
        if len(fichier) <= 500 and lecteur.nomme(fichier, paquet):
            p["fichier"] = fichier
            ligne = _ligne_citee(lecteur, fichier, paquet, entree)
            if ligne is not None:
                p["ligne"] = ligne
        p = constats.preuve_au_format(p)
        if p is not None:
            preuves.append(p)
    c = {
        "categorie": "dependance_vulnerable",
        "severite": severite,
        "confiance": "elevee",
        "titre": f"{nom} {version} : {len(failles)} faille(s) connue(s), dont {grave['VulnerabilityID']}"[:200],
        "description": description,
        "regle": grave["VulnerabilityID"][:200],
    }
    cwe = next((x for x in grave.get("CweIDs") or [] if isinstance(x, str) and _CWE.match(x)), None)
    if cwe:
        c["cwe"] = cwe
    c["preuves"] = preuves[:PREUVES_MAX]
    return c


def _perimetre(base, ignores, non_verifies=(), ecartes=()):
    verifie = [f"failles connues des paquets à version exacte (lockfiles, requirements épinglés), "
               f"base Trivy du {base or 'jour de la préparation (date inconnue)'}"[:200]]
    non_verifie = [
        {"element": "dépendances indirectes d'un manifeste sans lockfile", "motif": "Trivy ne voit que les versions "
                                                                                   "exactes"},
        {"element": "failles publiées après la date de la base, et celles qu'aucune base ne connaît",
         "motif": "base figée à la préparation, aucun appel réseau pendant l'analyse"},
        {"element": "appel effectif du code vulnérable par l'application", "motif": "Trivy compare des versions, il "
                                                                                   "ne suit pas le code"},
        {"element": "licences des dépendances", "motif": "écartées pour l'instant (décision 22)"},
    ]
    if ignores:
        non_verifie.append({"element": f"{ignores} résultat(s) de Trivy", "motif": "chemin hors du dépôt : ignoré(s)"})
    for regle in ecartes:
        non_verifie.append({"element": f"constat écarté : {regle}"[:200],
                            "motif": "valeur venue du dépôt hors du format des rapports"})
    non_verifie += [{"element": e[:200], "motif": m[:200]} for e, m in non_verifies]
    return {"verifie": verifie, "non_verifie": non_verifie}


def _masquer(valeur):
    if isinstance(valeur, str):
        return masquer_identifiants_url(valeur)
    if isinstance(valeur, list):
        return [_masquer(v) for v in valeur]
    if isinstance(valeur, dict):
        return {_masquer(k): _masquer(v) for k, v in valeur.items()}
    return valeur


def maintenant():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def rapport_trivy(depot: Path, commit: str, version: str, sortie: dict, date: str | None = None,
                  base: str | None = None, racines: Sequence[str] = (), supplementaires: Sequence[dict] = (),
                  non_verifies: Sequence[tuple[str, str]] = ()) -> dict:
    """Rapport `raton/rapport/v0` de la chaîne d'approvisionnement depuis la sortie JSON de
    `trivy fs`. `base` est la date de la base de Trivy ; `racines`, les préfixes absolus à
    retirer des Target ; `supplementaires`, des constats sans identifiant ajoutés à la fin ;
    `non_verifies`, des (élément, motif) que Trivy n'a pas vus (dossiers écartés de la copie)."""
    resultats = _resultats(sortie)
    racines = [str(Path(r).resolve()) for r in racines] + [str(r) for r in racines]
    groupes, ignores = _groupes(resultats, racines)
    lecteur = _Lecteur(depot)
    trouves, ecartes = [], []
    for g in groupes.values():
        c = _constat(g, lecteur)
        if c["preuves"] and constats.constat_au_format(c):
            trouves.append(c)
        else:
            ecartes.append(c["regle"])
    trouves.sort(key=lambda c: (-RANG_RATON[c["severite"]], c["preuves"][0]["paquet"].lower(),
                                c["preuves"][0].get("version", "")))
    trouves += [dict(c) for c in supplementaires]
    rapport = {
        "format": "raton/rapport/v0",
        "controle": "chaine_approvisionnement",
        "producteur": {"type": "outil", "nom": "trivy", "version": str(version)[:100]},
        "commit": commit,
        "date": date or maintenant(),
        "perimetre": _perimetre(base, ignores, non_verifies, sorted(ecartes)),
        "constats": [{"id": f"T{i:02d}", **{k: v for k, v in c.items() if k != "id"}} for i, c in enumerate(trouves, 1)],
    }
    return _masquer(rapport)


def brut_trivy(sortie: dict) -> dict:
    """Copie de la sortie de Trivy où chaque chaîne a ses identifiants d'URL masqués."""
    return _masquer(sortie)
