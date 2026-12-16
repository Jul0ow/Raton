#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Conversion de la sortie JSON d'osv-scanner (2.7.1) en rapport de la chaîne
d'approvisionnement : un constat par paquet et par version signalés malveillants.

Seuls les résultats dont l'identifiant, ou l'un des alias, commence par `MAL-` sont gardés :
ce sont les signalements de paquets malveillants du projet ossf/malicious-packages. Les
failles connues qu'osv-scanner trouve aussi restent dans sa sortie brute et n'entrent dans
aucun rapport : Trivy les donne déjà (décision 27 de docs/controles.md).

Les champs lus ont été vérifiés sur le code d'osv-scanner 2.7.1 (pkg/models/results.go) :
`results[].source.path`, `results[].packages[].package.{name, version, ecosystem}` et
`results[].packages[].vulnerabilities[].{id, aliases, summary}`. La sortie ne donne pas de
numéro de ligne : il est pris dans l'inventaire des règles de Raton.

La sortie d'osv-scanner décrit un dépôt non fiable : elle est validée avant d'être lue, ses
chemins sont ramenés au dépôt ou ignorés, et les identifiants écrits dans une URL sont
masqués, dans le rapport comme dans la copie conservée (`brut_osv`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import constats
import dependances
from convertisseur_trivy import _chemin_du_depot, _Lecteur, _masquer, _nom_paquet, maintenant
from dependances_modele import masquer_identifiants_url, normaliser_nom

# Écosystèmes des bases préparées (bases_osv.ECOSYSTEMES_OSV) → écosystèmes des preuves.
ECOSYSTEMES = {"npm": "npm", "PyPI": "pypi"}
PREFIXE = "MAL-"
PREUVES_MAX = 20
AUTRES_MAX = 20  # éléments non vérifiés pour les écosystèmes sans base, au-delà : une ligne qui compte
RESUME_MAX = 200
DESCRIPTION_MAX = 2000
CONCLUSION = ("Il s'exécute à l'installation, sur le poste de l'auteur comme sur la machine de construction : "
              "l'auteur l'a probablement déjà installé, et l'incident dépasse l'application. Corriger : retirer le "
              "paquet, régénérer le lockfile, et traiter le poste de l'auteur comme compromis.")
NON_VERIFIE = (
    ("paquets malveillants pas encore signalés", "la base ne connaît que les signalements publiés avant sa date"),
    ("paquets sans version exacte (manifeste sans lockfile)",
     "osv-scanner compare des versions exactes, sans résolution en ligne"),
    ("failles connues trouvées par osv-scanner",
     "écartées : Trivy les donne (décision 27) ; elles restent dans la sortie brute"),
    ("ce que fait le code des paquets", "rien n'est téléchargé ni exécuté"),
)


class ErreurOsv(ValueError):
    """Sortie d'osv-scanner inattendue : le contrôle est en échec."""


# --- Validation -----------------------------------------------------------------------


def _resultats(sortie) -> list[dict]:
    if not isinstance(sortie, dict):
        raise ErreurOsv("sortie d'osv-scanner : objet JSON attendu")
    if "results" not in sortie:
        # osv-scanner écrit toujours results ; une sortie sans en-tête n'en est pas une.
        if "experimental_config" in sortie:
            return []
        raise ErreurOsv("sortie d'osv-scanner sans results ni en-tête")
    resultats = sortie["results"]
    if not isinstance(resultats, list):
        raise ErreurOsv("results : liste attendue")
    for r in resultats:
        if not isinstance(r, dict) or not isinstance(r.get("source"), dict) \
                or not isinstance(r["source"].get("path", ""), str):
            raise ErreurOsv("results : chaque entrée doit être un objet avec une source")
        paquets = r.get("packages") or []
        if not isinstance(paquets, list) or not all(isinstance(p, dict) for p in paquets):
            raise ErreurOsv("results[].packages : liste d'objets attendue")
        for p in paquets:
            paquet = p.get("package")
            if not isinstance(paquet, dict) or not isinstance(paquet.get("name"), str) \
                    or not isinstance(paquet.get("version", ""), str) or not isinstance(paquet.get("ecosystem", ""), str):
                raise ErreurOsv("results[].packages[].package : name, version et ecosystem attendus")
            signalements = p.get("vulnerabilities") or []
            if not isinstance(signalements, list) or not all(
                    isinstance(s, dict) and isinstance(s.get("id"), str) for s in signalements):
                raise ErreurOsv("results[].packages[].vulnerabilities : objets avec un id attendus")
    return resultats


def _identifiants(signalement) -> list[str]:
    aliases = signalement.get("aliases")
    aliases = [a for a in aliases if isinstance(a, str)] if isinstance(aliases, list) else []
    return [signalement["id"], *aliases] if isinstance(signalement.get("id"), str) else aliases


def malveillant(signalement: dict) -> bool:
    """Le résultat est-il un signalement de paquet malveillant (identifiant ou alias MAL-) ?"""
    return any(i.startswith(PREFIXE) for i in _identifiants(signalement))


# --- Conversion -----------------------------------------------------------------------


def _groupes(resultats, racines):
    """{(écosystème, nom normalisé, version): groupe}, paquets des écosystèmes sans base par
    (fichier, écosystème), et nombre de résultats ignorés (chemin hors du dépôt)."""
    groupes, autres, ignores = {}, {}, 0
    for r in resultats:
        fichier = _chemin_du_depot(r["source"].get("path", ""), racines)
        if fichier is None:
            ignores += 1
            continue
        for p in r.get("packages") or []:
            paquet = p["package"]
            nom, version, eco_osv = paquet["name"], paquet.get("version", ""), paquet.get("ecosystem", "")
            eco = ECOSYSTEMES.get(eco_osv)
            if eco is None:
                cle = (fichier, eco_osv or "d'écosystème inconnu")
                autres[cle] = autres.get(cle, 0) + 1
                continue
            mal = [s for s in p.get("vulnerabilities") or [] if malveillant(s)]
            if not mal:
                continue
            g = groupes.setdefault((eco, normaliser_nom(eco, nom), version), {
                "nom": nom, "version": version, "eco": eco, "signalements": {}, "fichiers": {}})
            for s in mal:
                g["signalements"].setdefault(s["id"], s)
            g["fichiers"].setdefault(fichier, nom)
    return groupes, autres, ignores


def _index_des_lignes(depot):
    """{(fichier, écosystème, nom normalisé, version): ligne} : les paquets des lockfiles,
    puis les déclarations exactes des manifestes. Vide si l'inventaire échoue : les preuves
    restent vérifiables sans ligne."""
    index = {}
    try:
        inv = dependances.inventorier(depot)
    except Exception:  # noqa: BLE001 — l'inventaire lit des fichiers non fiables
        return index
    for v in inv.verrous:
        for p in v.paquets:
            index.setdefault((p.ligne.fichier, v.ecosysteme, normaliser_nom(v.ecosysteme, p.paquet), p.version),
                             p.ligne.ligne)
    for m in inv.manifestes:
        for d in m.declarations:
            if d.exacte:
                version = d.spec.strip().lstrip("=").strip()
                index.setdefault((d.ligne.fichier, d.ecosysteme, normaliser_nom(d.ecosysteme, d.paquet), version),
                                 d.ligne.ligne)
    return index


def _resume(signalement):
    """Résumé du signalement sur une ligne, identifiants d'URL masqués avant d'être borné."""
    resume = signalement.get("summary")
    resume = " ".join(masquer_identifiants_url(resume).split()) if isinstance(resume, str) else ""
    resume = resume or "sans résumé"
    return resume if len(resume) <= RESUME_MAX else resume[:RESUME_MAX - 1].rstrip() + "…"


def _description(g):
    nom, version, eco = g["nom"][:200], g["version"][:100], g["eco"]
    en_tete = f"{nom} {version} ({eco}) figure dans la base OSV des paquets malveillants." if version else \
        f"{nom} ({eco}) figure dans la base OSV des paquets malveillants."
    lignes, budget = [], DESCRIPTION_MAX - len(en_tete) - len(CONCLUSION) - 2
    signalements = sorted(g["signalements"].values(), key=lambda s: s["id"])
    for i, s in enumerate(signalements):
        ligne = f"- {s['id'][:100]} : {_resume(s)}"
        reste = len(signalements) - i - 1
        suite = f"- et {reste} autre(s) signalement(s)" if reste else ""
        if len(ligne) + 1 + (len(suite) + 1 if suite else 0) > budget:
            lignes.append(f"- et {len(signalements) - i} autre(s) signalement(s)")
            break
        lignes.append(ligne)
        budget -= len(ligne) + 1
    return "\n".join([en_tete, *lignes, CONCLUSION])


def _constat(g, lecteur, index):
    nom, version, eco = g["nom"], g["version"], g["eco"]
    regle = min(i for s in g["signalements"].values() for i in _identifiants(s) if i.startswith(PREFIXE))
    preuves = []
    for fichier in sorted(g["fichiers"]):
        paquet = g["fichiers"][fichier]
        p = {"type": "dependance", "ecosysteme": eco, "paquet": paquet[:200]}
        if version:
            p["version"] = version[:100]
        # Le fichier n'est cité que s'il nomme le paquet, comme la vérification le cherchera ;
        # la ligne, que si elle le nomme aussi.
        if len(fichier) <= 500 and lecteur.nomme(fichier, paquet):
            p["fichier"] = fichier
            ligne = index.get((fichier, eco, normaliser_nom(eco, paquet), version))
            lignes = lecteur.lignes(fichier)
            if ligne is not None and lignes is not None and 1 <= ligne <= len(lignes) \
                    and _nom_paquet(paquet) in _nom_paquet(lignes[ligne - 1]):
                p["ligne"] = ligne
        p = constats.preuve_au_format(p)
        if p is not None:
            preuves.append(p)
    titre = f"{nom} {version} : " if version else f"{nom} : "
    return {
        "categorie": "code_malveillant",
        "severite": "haute",
        "confiance": "elevee",
        "titre": f"{titre}paquet signalé malveillant ({regle})"[:200],
        "description": _description(g),
        "regle": regle[:200],
        "cwe": "CWE-506",
        "preuves": preuves[:PREUVES_MAX],
    }


def _perimetre(base, autres, ignores, non_verifies=(), ecartes=()):
    verifie = [f"paquets signalés malveillants (MAL-) parmi les paquets à version exacte, npm et PyPI, base OSV du "
               f"{base or 'jour de la préparation (date inconnue)'}"[:200]]
    non_verifie = [{"element": e, "motif": m} for e, m in NON_VERIFIE]
    cles = sorted(autres)
    for fichier, eco in cles[:AUTRES_MAX]:
        non_verifie.append({"element": f"{autres[(fichier, eco)]} paquet(s) {eco} de {fichier}"[:200],
                            "motif": "aucune base OSV préparée pour cet écosystème"})
    if len(cles) > AUTRES_MAX:
        non_verifie.append({"element": f"{len(cles) - AUTRES_MAX} autre(s) fichier(s) d'écosystèmes sans base OSV",
                            "motif": "aucune base OSV préparée pour ces écosystèmes"})
    if ignores:
        non_verifie.append({"element": f"{ignores} résultat(s) d'osv-scanner", "motif": "chemin hors du dépôt : ignoré(s)"})
    for regle in ecartes:
        non_verifie.append({"element": f"constat écarté : {regle}"[:200],
                            "motif": "valeur venue du dépôt hors du format des rapports"})
    non_verifie += [{"element": e[:200], "motif": m[:200]} for e, m in non_verifies]
    return {"verifie": verifie, "non_verifie": non_verifie}


def rapport_osv(depot: Path, commit: str, version: str, sortie: dict, date: str | None = None,
                base: str | None = None, racines: Sequence[str] = (), supplementaires: Sequence[dict] = (),
                non_verifies: Sequence[tuple[str, str]] = ()) -> dict:
    """Rapport `raton/rapport/v0` de la chaîne d'approvisionnement depuis la sortie JSON
    d'osv-scanner. `base` est la date des bases d'OSV ; `racines`, les préfixes absolus à
    retirer des chemins ; `supplementaires`, des constats sans identifiant ajoutés à la fin ;
    `non_verifies`, des (élément, motif) qu'osv-scanner n'a pas vus."""
    resultats = _resultats(sortie)
    racines = [str(Path(r).resolve()) for r in racines] + [str(r) for r in racines]
    groupes, autres, ignores = _groupes(resultats, racines)
    lecteur = _Lecteur(depot)
    index = _index_des_lignes(depot) if groupes else {}
    trouves, ecartes = [], []
    for g in groupes.values():
        c = _constat(g, lecteur, index)
        if c["preuves"] and constats.constat_au_format(c):
            trouves.append(c)
        else:
            ecartes.append(c["regle"])
    trouves.sort(key=lambda c: (c["preuves"][0]["paquet"].lower(), c["preuves"][0].get("version", "")))
    trouves += [dict(c) for c in supplementaires]
    rapport = {
        "format": "raton/rapport/v0",
        "controle": "chaine_approvisionnement",
        "producteur": {"type": "outil", "nom": "osv-scanner", "version": str(version)[:100]},
        "commit": commit,
        "date": date or maintenant(),
        "perimetre": _perimetre(base, autres, ignores, non_verifies, sorted(ecartes)),
        "constats": [{"id": f"O{i:02d}", **{k: v for k, v in c.items() if k != "id"}} for i, c in enumerate(trouves, 1)],
    }
    return _masquer(rapport)


def brut_osv(sortie: dict) -> dict:
    """Copie de la sortie d'osv-scanner, failles comprises, où chaque chaîne a ses
    identifiants d'URL masqués."""
    return _masquer(sortie)
