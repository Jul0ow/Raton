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

import posixpath
import re
from collections import Counter
from pathlib import Path
from typing import Sequence

import constats
import dependances
from convertisseur_trivy import _chemin_du_depot, _Lecteur, _masquer, _nom_paquet, maintenant
from dependances_modele import dossier_de, hors_du_depot, hote_url, masquer_identifiants_url, normaliser_nom

# Écosystèmes des bases préparées (bases_osv.ECOSYSTEMES_OSV) → écosystèmes des preuves.
ECOSYSTEMES = {"npm": "npm", "PyPI": "pypi"}
PREFIXE = "MAL-"
PREUVES_MAX = 20
AUTRES_MAX = 20  # éléments non vérifiés pour les écosystèmes sans base, au-delà : une ligne qui compte
RESUME_MAX = 200
DESCRIPTION_MAX = 2000
LIEUX_MAX = 3
DETAILS_MAX = 300
VERSIONS_MAX = 5
EXECUTION = ("Son code peut s'exécuter à l'installation ou à l'import, sur le poste de l'auteur comme sur la machine de "
             "construction. Corriger : retirer le paquet et régénérer le lockfile.")
COMPROMIS = ("Le signalement considère comme compromise toute machine où ce paquet est installé, et l'auteur l'a "
             "probablement déjà installé : l'incident dépasse l'application, traiter le poste de l'auteur comme compromis "
             "et changer les secrets qui s'y trouvent.")
A_LIRE = ("Le signalement ne parle pas de machine compromise : lire https://osv.dev/vulnerability/{} avant de conclure sur "
          "le poste de l'auteur, car une partie de la base vise du simple spam.")
NON_FIXEE = ("Aucun lockfile ni requirements lu ne fixe la version : la version installée n'est pas connue, et peut être "
             "saine. Corriger : fixer une version saine dans un lockfile, et vérifier celle que l'auteur a installée ; si "
             "elle est signalée, lire https://osv.dev/vulnerability/{}.")
HOMONYME = ("Origine dans ce dépôt : {}, et non directement un registre public ; un paquet interne du même nom et de la "
            "même version ne serait pas concerné, à vérifier.")
# Phrase type des signalements de paquets qui prennent le contrôle de la machine.
_COMPROMIS = re.compile(r"considered\s+(?:fully\s+)?compromised", re.I)
# Titres et séparateurs que le projet ossf/malicious-packages ajoute autour de chaque source.
_HABILLAGE = re.compile(r"^(?:-{3,}|_-=.*=-_|#+\s.*)$")
# Paquet épinglé dans un fichier au format pip : nom, extras, version, puis marqueur ou options.
_EPINGLE = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\[\]]*\]\s*)?={2,3}\s*([^\s;#,*\\]+)\s*(?:[;#\\].*|--.*)?$")
_ARCHIVE = re.compile(r"(?i)\.(?:whl|tar\.gz|tar\.bz2|tar\.xz|zip|tgz)$")
REGISTRES_PUBLICS = {"pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "registry.yarnpkg.com"}
# Manifestes qu'un lockfile remplace ; tout autre manifeste est au format pip.
MANIFESTES = {"package.json", "pyproject.toml", "setup.py", "setup.cfg"}
NON_VERIFIE = (
    ("paquets malveillants pas encore signalés", "la base ne connaît que les signalements publiés avant sa date"),
    ("paquets sans version exacte (manifeste sans lockfile)",
     "la version qui sera installée n'est pas connue : aucune résolution en ligne"),
    ("dépendances de package.json, pyproject.toml, setup.py et setup.cfg sans lockfile, même épinglées",
     "osv-scanner ne lit que les lockfiles et les fichiers requirements"),
    ("archives commitées dans le dépôt, et lockfiles que Raton ne lit pas (bun.lock, Pipfile.lock, pdm.lock…)",
     "comparés d'après le nom et la version annoncés : ce qui est installé peut être autre chose"),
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


def _fichier_lu(chemin: str, racines: Sequence[str]) -> str | None:
    """Chemin donné par osv-scanner, relatif au dépôt ; None s'il en sort. Sous une racine, tout
    nom de fichier de Linux est admis (`c:`, `a\\b`) : le format des rapports décide ensuite si
    une preuve peut le citer."""
    for racine in sorted({r.rstrip("/") for r in racines if r}, key=len, reverse=True):
        if chemin.startswith(racine + "/"):
            relatif = chemin[len(racine) + 1:]
            return relatif if relatif and ".." not in relatif.split("/") else None
    return _chemin_du_depot(chemin, racines)


def _groupes(resultats, racines):
    """{(écosystème, nom normalisé, version): groupe}, paquets des écosystèmes sans base par
    (fichier, écosystème), et nombre de résultats au chemin hors du dépôt. Un signalement y est
    gardé, sans fichier : osv-scanner ne lit que la copie du dépôt."""
    groupes, autres, ignores = {}, {}, 0
    for r in resultats:
        fichier = _fichier_lu(r["source"].get("path", ""), racines)
        if fichier is None:
            ignores += 1
        for p in r.get("packages") or []:
            paquet = p["package"]
            nom, version, eco_osv = paquet["name"], paquet.get("version", ""), paquet.get("ecosystem", "")
            eco = ECOSYSTEMES.get(eco_osv)
            if eco is None:
                if fichier is None:
                    continue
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


LOCAL = "local"


class _Depot:
    """Ce que l'inventaire de Raton sait des fichiers qu'osv-scanner a lus : lignes, versions
    fixées ou non, origine des paquets. Vide si l'inventaire échoue (`inv` vaut None) : les
    preuves restent vérifiables sans ligne."""

    def __init__(self, depot, lecteur):
        self.lecteur, self.lus = lecteur, set()
        self.paquets, self.declarations, self.inclus = {}, {}, {}
        try:
            self.inv = dependances.inventorier(depot)
        except Exception:  # noqa: BLE001 — l'inventaire lit des fichiers non fiables
            self.inv = None
            return
        for v in self.inv.verrous:
            for p in v.paquets:
                for nom, version in p.installes or ((p.paquet, p.version),):
                    cle = (p.ligne.fichier, v.ecosysteme, normaliser_nom(v.ecosysteme, nom), version)
                    self.paquets.setdefault(cle, []).append(p)
        for m in self.inv.manifestes:
            self.lus.add(m.fichier)
            for d in m.declarations:
                nom, version = _exigence(d)
                self.declarations.setdefault((d.ligne.fichier, d.ecosysteme, nom), []).append((version, d.ligne.ligne))
        for i in self.inv.inclusions:
            self.inclus.setdefault(i.ligne.fichier, []).append(dependances.fichier_inclus(i))

    def _portee(self, fichier):
        """Le fichier, puis ceux qu'il inclut, de proche en proche : osv-scanner attribue au
        premier les paquets des autres."""
        portee, vus = [fichier], {fichier}
        for f in portee:
            for inclus in self.inclus.get(f, ()):
                if inclus not in vus:
                    vus.add(inclus)
                    portee.append(inclus)
        return portee

    def _entrees(self, fichier, eco, nom, version):
        """(entrées du lockfile pour ce paquet, version fixée ?). Faute de version, controles._ecrivain
        donne 0.0.0 à osv-scanner."""
        if entrees := self.paquets.get((fichier, eco, nom, version)):
            return entrees, True
        return self.paquets.get((fichier, eco, nom, ""), []) if version == "0.0.0" else [], False

    def lieu(self, fichier, eco, nom, version):
        """(fichier qui nomme le paquet, ligne ou None, version fixée ?). Un lockfile donne
        toujours la version installée ; un fichier au format pip, seulement s'il l'épingle."""
        entrees, fixee = self._entrees(fichier, eco, nom, version)
        if entrees:
            return fichier, entrees[0].ligne.ligne, fixee
        trouvees = [(f, ligne, v) for f in self._portee(fichier) for v, ligne in self.declarations.get((f, eco, nom), ())]
        for f, ligne, v in trouvees:
            if v is not None and v == version:
                return f, ligne, True
        if trouvees:
            return trouvees[0][0], trouvees[0][1], False
        if not fichier.endswith(".txt"):
            return fichier, None, True
        # Une seule ligne illisible écarte tout le fichier de l'inventaire : l'épinglage y est
        # cherché directement.
        for i, texte in enumerate([] if fichier in self.lus else self.lecteur.lignes(fichier) or [], 1):
            if (m := _EPINGLE.match(texte)) and normaliser_nom(eco, m.group(1)) == nom and m.group(2) == version:
                return fichier, i, True
        return fichier, None, False

    def origine(self, fichier, eco, nom, version):
        """Origine du paquet dans un lockfile : None pour un registre public ou inconnue, LOCAL
        pour un dossier du dépôt, sinon son nom pour le lecteur."""
        origines = [self._origine(fichier, p) for p in self._entrees(fichier, eco, nom, version)[0]]
        if None in origines:
            return None
        # Un lockfile peut avoir deux entrées pour le même paquet : local, seulement si toutes le sont.
        return next((o for o in origines if o != LOCAL), LOCAL if origines else None)

    def _origine(self, fichier, p):
        if p.source is None:
            return None
        genre = dependances._genre_source(p.source, raccourci_github=False)
        if genre == "chemin":
            if _ARCHIVE.search(p.source):  # une archive commitée peut être le paquet signalé
                return "une archive locale"
            if hors_du_depot(dossier_de(fichier), p.source):
                return "un dossier hors du dépôt"
            return LOCAL if p.local else "un chemin du dépôt"
        if genre == "vcs":
            return "un dépôt git"
        hote = hote_url(p.source)
        return None if hote in REGISTRES_PUBLICS else hote or "une source inconnue"


def _exigence(d):
    """(nom normalisé, version exacte ou None) d'une déclaration, alias npm résolu."""
    nom, spec = d.paquet, d.spec.strip()
    if d.ecosysteme == "npm" and spec.startswith("npm:") and "@" in spec[5:]:
        nom, _, spec = spec[4:].rpartition("@")
    return normaliser_nom(d.ecosysteme, nom), spec.lstrip("=v " if d.ecosysteme == "npm" else "= ") if d.exacte else None


def _non_compares(inv, resultats, racines):
    """(élément, motif) des lockfiles absents de la sortie d'osv-scanner, et des dépendances à
    version exacte qu'elle ne contient pas."""
    lus, compares = set(), set()
    for r in resultats:
        lus.add(_fichier_lu(r["source"].get("path", ""), racines))
        for p in r.get("packages") or []:
            eco = ECOSYSTEMES.get(p["package"].get("ecosystem", ""))
            compares.add((eco, normaliser_nom(eco, p["package"]["name"]) if eco else None, p["package"].get("version", "")))
    manifestes = {m.fichier for m in inv.manifestes}
    trouves = []
    for v in inv.verrous:
        n = sum(1 for p in v.paquets if p.installes)  # un dossier du dépôt n'a rien à comparer
        if n and v.fichier not in lus and v.fichier not in manifestes:
            trouves.append((v.fichier, f"{n} paquet(s)",
                            "fichier absent de la sortie d'osv-scanner : non comparés"))
    for m in inv.manifestes:
        if posixpath.basename(m.fichier) in MANIFESTES and any(
                v.fichier in lus for v in dependances._verrous_couvrants(inv, m)):
            continue  # ce qui sera installé est dans le lockfile, qui a été comparé
        exactes = {(m.ecosysteme, *_exigence(d)) for d in m.declarations if d.exacte and d.source is None}
        if absentes := exactes - compares:
            trouves.append((m.fichier, f"{len(absentes)} dépendance(s) à version exacte",
                            "absentes de la sortie d'osv-scanner, qui ne lit que les lockfiles et les requirements : non "
                            "comparées"))
    trouves.sort()
    declares = [(f"{quoi} de {fichier}", motif) for fichier, quoi, motif in trouves[:AUTRES_MAX]]
    if len(trouves) > AUTRES_MAX:
        declares.append((f"{len(trouves) - AUTRES_MAX} autre(s) fichier(s) de dépendances", "non comparés par osv-scanner"))
    return declares


def _une_ligne(texte, maximum):
    """Texte du signalement sur une ligne, identifiants d'URL masqués avant d'être borné."""
    texte = " ".join(masquer_identifiants_url(texte).split()) if isinstance(texte, str) else ""
    return texte if len(texte) <= maximum else texte[:maximum - 1].rstrip() + "…"


def _resume(signalement):
    """Résumé du signalement, puis un extrait de ses détails, qui disent ce que fait le paquet."""
    details = signalement.get("details")
    if isinstance(details, str):
        details = "\n".join(l for l in details.splitlines() if not _HABILLAGE.match(l.strip()))
    extrait = _une_ligne(details, DETAILS_MAX)
    return (_une_ligne(signalement.get("summary"), RESUME_MAX) or "sans résumé") + (f" « {extrait} »" if extrait else "")


def _dit_compromis(signalement):
    return any(isinstance(v := signalement.get(c), str) and _COMPROMIS.search(v) for c in ("summary", "details"))


def _affectations(signalement, eco, nom):
    affectations = signalement.get("affected")
    for a in affectations if isinstance(affectations, list) else []:
        paquet = a.get("package") if isinstance(a, dict) else None
        if isinstance(paquet, dict) and ECOSYSTEMES.get(paquet.get("ecosystem")) == eco \
                and isinstance(paquet.get("name"), str) and normaliser_nom(eco, paquet["name"]) == nom:
            yield a


def _toutes_versions(signalement, eco, nom):
    """Le signalement vise-t-il toutes les versions du paquet : depuis « 0 », sans fin ?"""
    for a in _affectations(signalement, eco, nom):
        for plage in a.get("ranges") if isinstance(a.get("ranges"), list) else []:
            evenements = plage.get("events") if isinstance(plage, dict) else None
            if isinstance(evenements, list) and evenements == [{"introduced": "0"}]:
                return True
    return False


def _versions_signalees(signalements, eco, nom):
    versions = []
    for s in signalements:
        for a in _affectations(s, eco, nom):
            versions += [v for v in a.get("versions") if isinstance(v, str)] if isinstance(a.get("versions"), list) else []
    versions = list(dict.fromkeys(versions))
    if not versions:
        return ""
    return (f" Versions signalées : {', '.join(_une_ligne(v, 40) for v in versions[:VERSIONS_MAX])}"
            f"{f' et {len(versions) - VERSIONS_MAX} autre(s)' if len(versions) > VERSIONS_MAX else ''}.")


def _enumerer(fichiers):
    cites = ", ".join(" ".join(f.split())[:200] for f in fichiers[:LIEUX_MAX])
    reste = len(fichiers) - LIEUX_MAX
    return cites + (f" et {reste} autre(s) fichier(s)" if reste > 0 else "")


def _lieux(fichiers):
    """Phrase qui nomme les fichiers que les preuves ne citent pas."""
    return [f"Lu par osv-scanner dans : {_enumerer(fichiers)}."] if fichiers else []


def _description(g, regle, fixee, toutes, origines=(), non_cites=()):
    nom, version, eco = g["nom"][:200], g["version"][:100], g["eco"]
    signalements = sorted(g["signalements"].values(), key=lambda s: s["id"])
    cle = normaliser_nom(eco, g["nom"])
    if fixee:
        en_tete = f"{nom} {version} ({eco}) figure dans la base OSV des paquets malveillants."
    elif toutes:
        en_tete = f"{nom} ({eco}) figure dans la base OSV des paquets malveillants, pour toutes ses versions."
    else:
        en_tete = (f"{nom} ({eco}) figure dans la base OSV des paquets malveillants, pour certaines versions."
                   f"{_versions_signalees(signalements, eco, cle)}")
    if not fixee and not toutes:
        fin = [NON_FIXEE.format(regle)]
    else:
        fin = [EXECUTION, COMPROMIS if any(map(_dit_compromis, signalements)) else A_LIRE.format(regle)]
    if origines:
        fin.insert(0, HOMONYME.format(" et ".join(origines[:LIEUX_MAX])))
    fin = "\n".join([*_lieux(non_cites), *fin])
    lignes, budget = [], DESCRIPTION_MAX - len(en_tete) - len(fin) - 2
    for i, s in enumerate(signalements):
        ligne = f"- {s['id'][:100]} : {_resume(s)}"
        reste = len(signalements) - i - 1
        suite = f"- et {reste} autre(s) signalement(s)" if reste else ""
        if len(ligne) + 1 + (len(suite) + 1 if suite else 0) > budget:
            lignes.append(f"- et {len(signalements) - i} autre(s) signalement(s)")
            break
        lignes.append(ligne)
        budget -= len(ligne) + 1
    return "\n".join([en_tete, *lignes, fin])


def _constat(g, lecteur, connu, declares):
    """Constat d'un groupe ; None si tous ses fichiers le prennent dans un dossier du dépôt : ce
    n'est alors pas le paquet du registre, et `declares` en garde la trace."""
    nom, version, eco = g["nom"], g["version"], g["eco"]
    cle = normaliser_nom(eco, nom)
    regle = min(i for s in g["signalements"].values() for i in _identifiants(s) if i.startswith(PREFIXE))
    origines = {f: connu.origine(f, eco, cle, version) if f is not None else None for f in g["fichiers"]}
    if locaux := sorted(f for f, o in origines.items() if o == LOCAL):
        declares.append((f"{nom[:80]} {version[:20]} ({_enumerer(locaux)})",
                         "paquet local du dépôt, du même nom et de la même version qu'un paquet signalé malveillant "
                         f"({regle[:40]}) : écarté"))
    fichiers = sorted((f for f, o in origines.items() if o != LOCAL), key=lambda f: f or "")
    if not fichiers:
        return None
    lieux = {f: connu.lieu(f, eco, cle, version) if f is not None else (None, None, True) for f in fichiers}
    toutes = any(_toutes_versions(s, eco, cle) for s in g["signalements"].values())
    fixee = bool(version) and any(fixe for _, _, fixe in lieux.values())
    preuves, non_cites = [], []
    for source in fichiers:
        fichier, ligne, _ = lieux[source]
        paquet = g["fichiers"][source]
        p = {"type": "dependance", "ecosysteme": eco, "paquet": paquet[:200]}
        if fixee:
            p["version"] = version[:100]
        # Le fichier n'est cité que s'il nomme le paquet, comme la vérification le cherchera ;
        # la ligne, que si elle le nomme aussi.
        if fichier is not None and lecteur.nomme(fichier, paquet):
            p["fichier"] = fichier
            lignes = lecteur.lignes(fichier)
            if ligne is not None and lignes is not None and 1 <= ligne <= len(lignes) \
                    and _nom_paquet(paquet) in _nom_paquet(lignes[ligne - 1]):
                p["ligne"] = ligne
        p = constats.preuve_au_format(p)
        if p is not None and p not in preuves:
            preuves.append(p)
        if source is not None and (p is None or "fichier" not in p):
            non_cites.append(source)
    if fixee or toutes:
        titre = f"{nom} {version} : " if fixee else f"{nom} : "
        titre += f"paquet signalé malveillant ({regle})"
    else:
        titre = f"{nom} : version non fixée, et au moins une version signalée malveillante ({regle})"
    # L'homonymie n'est à vérifier que si aucun fichier ne le tire d'un registre public.
    ailleurs = sorted({origines[f] for f in fichiers}) if all(origines[f] for f in fichiers) else []
    return {
        "categorie": "code_malveillant",
        "severite": "haute",
        "confiance": "elevee" if fixee or toutes else "faible",
        "titre": titre[:200],
        "description": _description(g, regle[:100], fixee, toutes, ailleurs, non_cites),
        "regle": regle[:200],
        "cwe": "CWE-506",
        "preuves": preuves[:PREUVES_MAX],
    }


def _perimetre(base, autres, ignores, non_verifies=(), ecartes=()):
    verifie = [f"paquets signalés malveillants (MAL-), npm et PyPI, parmi ceux des lockfiles et des requirements lus par "
               f"osv-scanner, base OSV du {base or 'jour de la préparation (date inconnue)'}"[:200]]
    non_verifie = [{"element": e, "motif": m} for e, m in NON_VERIFIE]
    cles = sorted(autres)
    for fichier, eco in cles[:AUTRES_MAX]:
        non_verifie.append({"element": f"{autres[(fichier, eco)]} paquet(s) {eco} de {fichier}"[:200],
                            "motif": "aucune base OSV préparée pour cet écosystème"})
    if len(cles) > AUTRES_MAX:
        non_verifie.append({"element": f"{len(cles) - AUTRES_MAX} autre(s) fichier(s) d'écosystèmes sans base OSV",
                            "motif": "aucune base OSV préparée pour ces écosystèmes"})
    if ignores:
        non_verifie.append({"element": f"{ignores} résultat(s) d'osv-scanner",
                            "motif": "chemin hors du dépôt : seuls les paquets malveillants en sont repris"})
    for regle, n in sorted(Counter(ecartes).items()):
        non_verifie.append({"element": f"{f'{n} constats écartés' if n > 1 else 'constat écarté'} : {regle}"[:200],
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
    connu = _Depot(depot, lecteur)
    trouves, ecartes, declares = [], [], []
    for g in groupes.values():
        c = _constat(g, lecteur, connu, declares)
        if c is None:
            continue
        if c["preuves"] and constats.constat_au_format(c):
            trouves.append(c)
        else:
            ecartes.append(c["regle"])
    if connu.inv is None:
        declares.append(("fichiers de dépendances qu'osv-scanner n'aurait pas lus",
                         "inventaire de Raton impossible : non recherchés"))
    else:
        declares += _non_compares(connu.inv, resultats, racines)
    trouves.sort(key=lambda c: (c["preuves"][0]["paquet"].lower(), c["preuves"][0].get("version", "")))
    for c in supplementaires:  # bâtis sur des chemins et des extraits du dépôt
        if constats.constat_au_format(c):
            trouves.append(dict(c))
        else:
            ecartes.append(c["regle"])
    rapport = {
        "format": "raton/rapport/v0",
        "controle": "chaine_approvisionnement",
        "producteur": {"type": "outil", "nom": "osv-scanner", "version": str(version)[:100]},
        "commit": commit,
        "date": date or maintenant(),
        "perimetre": _perimetre(base, autres, ignores, [*non_verifies, *declares], ecartes),
        "constats": [{"id": f"O{i:02d}", **{k: v for k, v in c.items() if k != "id"}} for i, c in enumerate(trouves, 1)],
    }
    return _masquer(rapport)


def brut_osv(sortie: dict) -> dict:
    """Copie de la sortie d'osv-scanner, failles comprises, où chaque chaîne a ses
    identifiants d'URL masqués."""
    return _masquer(sortie)
