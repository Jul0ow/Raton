#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Contrôle de la chaîne d'approvisionnement : règles de Raton, ce que Trivy ne vérifie pas.

Trivy dit si une version est vulnérable. Ces règles disent si les versions sont figées
(lockfile présent et à jour), d'où viennent les paquets (registres admis), et ce qui
s'exécute à l'installation. Elles lisent les fichiers de dépendances du dépôt sans rien
exécuter, et produisent le rapport `chaine_approvisionnement-raton.yaml`.

Le dépôt est une donnée non fiable : les liens symboliques ne sont jamais suivis, les
fichiers trop gros ou illisibles comptent comme absents et sont déclarés non vérifiés, et
les identifiants écrits dans les URL sont masqués dès la lecture.
"""

from __future__ import annotations

import datetime as dt
import os
import posixpath
import re
import stat
from pathlib import Path
from typing import Sequence

import constats
import dependances_npm
import dependances_python
from dependances_modele import (
    LOCALE,
    MASQUE,
    Declaration,
    ErreurLecture,
    Inventaire,
    Ligne,
    Manifeste,
    Verrou,
    adresse_lue,
    dossier_de,
    hors_du_depot,
    hote_url,
    masquer_identifiants_url,
    normaliser_nom,
    normaliser_spec,
)

VERSION_RATON = "0.1.0"  # celle des rapports ; plugin.json n'en a pas, pour que chaque commit y soit une nouvelle version
REGISTRES_PAR_DEFAUT = ("pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "registry.yarnpkg.com",
                        "jfrog.example.com")
TAILLE_FICHIER_MAX = constats.TAILLE_FICHIER_MAX  # au-delà, la vérification des preuves ne lirait pas le fichier
TAILLE_TOTALE_MAX = 200_000_000
PREUVES_MAX = 20  # par constat, comme le schéma
EXTRAIT_MIN = 5  # caractères significatifs d'un extrait, comme constats.py
MASQUES_MAX = 10
DOSSIERS_IGNORES = {"node_modules"}
# Ce que venv et virtualenv créent à la racine d'un environnement virtuel.
ENTREES_ENVIRONNEMENT = {"pyvenv.cfg", "bin", "Scripts", "include", "Include", "lib", "lib64", "Lib", "share", "etc",
                         ".gitignore", "CACHEDIR.TAG"}
ECARTE = "dépendances recopiées dans le dépôt : contenu non lu"
LECTEURS = (dependances_python, dependances_npm)

REGLES = ("raton:lockfile-absent", "raton:lockfile-desynchronise", "raton:lockfile-trompeur", "raton:source-hors-registre",
          "raton:script-installation", "raton:script-installation-dependance")

ECARTS_CITES = 3  # entrées d'un lockfile trompeur citées dans la description

_VCS = re.compile(r"(?i)^(?:(?:git|hg|svn|bzr)\+|(?:git|ssh|github|gitlab|bitbucket|gist):)")
_SCHEMA = re.compile(r"(?i)^[a-z][a-z0-9+.-]*:")
_LECTEUR_DISQUE = re.compile(r"^[A-Za-z]:[\\/]")
_PREFIXE_CHEMIN = re.compile(r"(?i)^(?:link|portal):")
_RACCOURCI_GITHUB = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:#.*)?$")


# --- Parcours et lecture --------------------------------------------------------------


def _lecteur(chemin):
    return next((lecteur for lecteur in LECTEURS if lecteur.reconnait(chemin)), None)


def _dossier_reel(chemin):
    return os.path.isdir(chemin) and not os.path.islink(chemin)


def environnement_virtuel(chemin) -> bool:
    """Environnement virtuel Python commité : un fichier pyvenv.cfg, un site-packages, et rien
    d'autre que ce que venv ou virtualenv créent. Un pyvenv.cfg seul ne suffit pas : l'auteur
    cacherait aux contrôles tout dossier où il en poserait un."""
    cfg = os.path.join(chemin, "pyvenv.cfg")
    try:
        if not stat.S_ISREG(os.lstat(cfg).st_mode) or not set(os.listdir(chemin)) <= ENTREES_ENVIRONNEMENT:
            return False
    except OSError:
        return False
    if _dossier_reel(os.path.join(chemin, "Lib", "site-packages")):  # Windows
        return True
    for lib in ("lib", "lib64"):
        dossier = os.path.join(chemin, lib)
        if not _dossier_reel(dossier):
            continue
        try:
            noms = os.listdir(dossier)
        except OSError:
            continue
        if any(n.startswith("python") and _dossier_reel(os.path.join(dossier, n, "site-packages")) for n in noms):
            return True
    return False


def dossier_de_dependances(chemin, nom) -> bool:
    """Dépendances installées, que les contrôles ne lisent pas : node_modules, un
    environnement virtuel Python."""
    return nom in DOSSIERS_IGNORES or environnement_virtuel(chemin)


def _parcourir(depot: Path):
    """(fichiers reconnus, écartés) : chemins relatifs triés des fichiers de dépendances
    ordinaires, et (élément, motif) de ce qui n'est pas lu (dépendances commitées, liens
    symboliques). `.git` est ignoré ; un lien symbolique n'est jamais suivi."""
    fichiers, ecartes = [], []
    for racine, reps, noms in os.walk(depot, followlinks=False):
        rel = Path(racine).relative_to(depot).as_posix()
        rel = "" if rel == "." else rel
        gardes = []
        for rep in sorted(reps):
            chemin = os.path.join(racine, rep)
            relatif = posixpath.join(rel, rep)
            if rep == ".git" or os.path.islink(chemin):
                continue
            if dossier_de_dependances(chemin, rep):
                ecartes.append((relatif + "/", ECARTE))
                continue
            gardes.append(rep)
        reps[:] = gardes
        for nom in sorted(noms):
            relatif = posixpath.join(rel, nom)
            if _lecteur(relatif) is None:
                continue
            try:
                mode = os.lstat(os.path.join(racine, nom)).st_mode
            except OSError:
                ecartes.append((relatif, "illisible"))
                continue
            if stat.S_ISLNK(mode):
                ecartes.append((relatif, "lien symbolique : non suivi, non lu"))
            elif stat.S_ISREG(mode):
                fichiers.append(relatif)
    return sorted(fichiers), ecartes


def fichiers_dependances(depot: Path) -> list[str]:
    """Chemins relatifs, triés, des fichiers de dépendances reconnus ; liens symboliques
    et dossiers ignorés non suivis."""
    return _parcourir(Path(depot))[0]


def _lire_octets(chemin: Path, taille: int) -> bytes:
    fd = os.open(chemin, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as f:
        return f.read(taille + 1)


def _lire(depot: Path, relatif: str, inv: Inventaire, total: int, lire) -> int:
    """Lit un fichier du dépôt avec `lire(texte)` ; renvoie le total lu. Un fichier trop gros,
    mal encodé ou invalide compte comme absent, et va dans `non_verifies`."""
    chemin = depot / relatif
    try:
        taille = os.lstat(chemin).st_size
        if taille > TAILLE_FICHIER_MAX:
            inv.non_verifies.append((relatif, f"plus de {TAILLE_FICHIER_MAX // 1_000_000} Mo : non lu"))
            return total
        if total + taille > TAILLE_TOTALE_MAX:
            inv.non_verifies.append((relatif, f"au-delà de {TAILLE_TOTALE_MAX // 1_000_000} Mo de fichiers de "
                                              "dépendances : non lu"))
            return total
        total += taille
        octets = _lire_octets(chemin, TAILLE_FICHIER_MAX)
    except OSError:
        inv.non_verifies.append((relatif, "illisible"))
        return total
    if len(octets) > TAILLE_FICHIER_MAX:
        inv.non_verifies.append((relatif, f"plus de {TAILLE_FICHIER_MAX // 1_000_000} Mo : non lu"))
        return total
    try:
        texte = octets.decode("utf-8").removeprefix("\ufeff")
    except UnicodeDecodeError:
        inv.non_verifies.append((relatif, "encodage illisible : UTF-8 attendu"))
        return total
    try:
        lire(texte)
    except ErreurLecture as e:
        inv.non_verifies.append((relatif, (str(e) or "contenu invalide")[:200]))
    except Exception as e:  # noqa: BLE001 — un fichier piégé ne doit pas faire tomber le contrôle
        inv.non_verifies.append((relatif, f"lecture impossible ({type(e).__name__})"))
    return total


def _obstacle(depot: Path, relatif: str) -> str | None:
    """Pourquoi un fichier inclus ne se lit pas sans risque : lien symbolique sur le chemin,
    fichier absent ou spécial ; None s'il se lit."""
    courant = depot
    morceaux = relatif.split("/")
    for i, morceau in enumerate(morceaux):
        courant = courant / morceau
        try:
            mode = os.lstat(courant).st_mode
        except OSError:
            return "fichier absent"
        if stat.S_ISLNK(mode):
            return "lien symbolique : non suivi, non lu"
        if i < len(morceaux) - 1 and not stat.S_ISDIR(mode):
            return "fichier absent"
    return None if stat.S_ISREG(mode) else "pas un fichier ordinaire : non lu"


def fichier_inclus(inclusion) -> str:
    """Chemin, relatif au dépôt, du fichier qu'un `-r` ou un `-c` désigne."""
    cite = inclusion.chemin
    chemin = cite[5:] if cite.lower().startswith("file:") else cite
    return posixpath.normpath(posixpath.join(dossier_de(inclusion.ligne.fichier) or ".", chemin))


def _lire_inclusions(depot: Path, inv: Inventaire, lus: set, total: int) -> None:
    """Fichiers inclus par `-r` ou `-c`, quel que soit leur nom, lus au format pip, de proche
    en proche ; chacun une fois. Un fichier hors du dépôt, lié ou absent est non vérifié."""
    i = 0
    while i < len(inv.inclusions):
        inclusion = inv.inclusions[i]
        i += 1
        source, cite = inclusion.ligne.fichier, inclusion.chemin
        motif = f"inclus par {source}, ligne {inclusion.ligne.ligne}"
        if hors_du_depot(dossier_de(source), cite):
            inv.non_verifies.append((masquer_identifiants_url(cite)[:200], f"{motif} : hors du dépôt, non lu"))
            continue
        relatif = fichier_inclus(inclusion)
        if relatif in lus or relatif in (".", ""):
            continue
        lus.add(relatif)
        obstacle = _obstacle(depot, relatif)
        if obstacle:
            inv.non_verifies.append((relatif, f"{motif} : {obstacle}"))
            continue
        total = _lire(depot, relatif, inv, total,
                      lambda texte, r=relatif: dependances_python.lire(r, texte, inv, requirements=True))


def inventorier(depot: Path) -> Inventaire:
    """Lit chaque fichier de dépendances du dépôt, puis les fichiers qu'ils incluent. Un
    fichier trop gros, mal encodé ou invalide compte comme absent, et va dans `non_verifies`."""
    depot = Path(depot)
    fichiers, ecartes = _parcourir(depot)
    inv = Inventaire()
    inv.non_verifies += ecartes
    total = 0
    for relatif in fichiers:
        total = _lire(depot, relatif, inv, total,
                      lambda texte, r=relatif: _lecteur(r).lire(r, texte, inv))
    _lire_inclusions(depot, inv, set(fichiers), total)
    return inv


# --- Preuves --------------------------------------------------------------------------


def _nom_paquet(nom):
    """Comme constats._nom_paquet, qui vérifiera la preuve."""
    return re.sub(r"[-_.]+", "-", nom.lower())


def _preuve_code(ligne: Ligne):
    """Preuve `code` d'une ligne, si elle est assez longue pour être probante."""
    significatif = "".join(ligne.extrait.replace(MASQUE, "").split())
    if len(significatif) < EXTRAIT_MIN or ligne.extrait.count(MASQUE) > MASQUES_MAX or len(ligne.fichier) > 500:
        return None
    return {"type": "code", "fichier": ligne.fichier, "lignes": [ligne.ligne, ligne.ligne], "extrait": ligne.extrait}


def _preuve_dependance(ecosysteme, paquet, ligne: Ligne, version=None):
    preuve = {"type": "dependance", "ecosysteme": ecosysteme, "paquet": paquet[:200]}
    if version:
        preuve["version"] = version[:100]
    if len(ligne.fichier) <= 500:
        preuve["fichier"] = ligne.fichier
        # La ligne n'est citée que si le nom y figure : la vérification la relira.
        if _nom_paquet(paquet) in _nom_paquet(ligne.extrait):
            preuve["ligne"] = ligne.ligne
    return preuve


def _sans_doublon(preuves):
    vues, resultat = set(), []
    for p in preuves:
        cle = tuple(sorted((k, str(v)) for k, v in p.items()))
        if cle not in vues:
            vues.add(cle)
            resultat.append(p)
    return resultat


def _constat(regle, categorie, severite, titre, description, preuves, cwe=None):
    preuves = _sans_doublon([q for q in map(constats.preuve_au_format, preuves) if q is not None])
    total = len(preuves)
    if total > PREUVES_MAX:
        description += f" {total} emplacements, les {PREUVES_MAX} premiers cités."
    c = {"categorie": categorie, "severite": severite, "confiance": "elevee", "titre": titre[:200],
         "description": description[:2000], "regle": regle}
    if cwe:
        c["cwe"] = cwe
    c["preuves"] = preuves[:PREUVES_MAX]
    return c


# --- Couverture des manifestes par les lockfiles --------------------------------------


def _sous_dossier(dossier, parent):
    return dossier != parent and (parent == "" or dossier.startswith(parent + "/"))


def _verrous_couvrants(inv: Inventaire, manifeste: Manifeste) -> list[Verrou]:
    """Un lockfile couvre les manifestes du même écosystème dans son dossier, et ceux des
    sous-dossiers quand le manifeste de son dossier déclare un espace de travail."""
    dossier = dossier_de(manifeste.fichier)
    resultat = []
    for verrou in inv.verrous:
        if verrou.ecosysteme != manifeste.ecosysteme or verrou.d_une_branche:
            continue
        dv = dossier_de(verrou.fichier)
        espace = any(m.ecosysteme == verrou.ecosysteme and dossier_de(m.fichier) == dv and m.espace_de_travail
                     for m in inv.manifestes)
        if dv == dossier or (espace and _sous_dossier(dossier, dv)):
            resultat.append(verrou)
    return resultat


def _commande(manifeste: Manifeste):
    nom = posixpath.basename(manifeste.fichier)
    if manifeste.ecosysteme == "npm":
        return "`npm install` (ou `pnpm install`, `yarn install`), puis commiter le lockfile produit"
    if nom == "pyproject.toml":
        return "`uv lock` (ou `poetry lock`), puis commiter le lockfile produit"
    return ("`pip-compile --generate-hashes` (pip-tools) ou `uv pip compile --generate-hashes`, qui écrivent un "
            "requirements épinglé avec ses sommes, puis le commiter")


def _lockfile_absent(inv: Inventaire):
    resultat = []
    for m in sorted(inv.manifestes, key=lambda m: m.fichier):
        if not m.declarations or _verrous_couvrants(inv, m):
            continue
        libres = [d for d in m.declarations if not d.exacte]
        preuves = [{"type": "absence", "attendu": "lockfile", "emplacement": m.fichier}]
        preuves += [_preuve_dependance(d.ecosysteme, d.paquet, d.ligne) for d in libres]
        n, k = len(m.declarations), len(libres)
        description = (
            f"{m.fichier} déclare {n} dépendance(s), dont {k} sans version exacte, et aucun lockfile ne le couvre. "
            "Deux constructions du même commit peuvent installer des versions différentes, en particulier des "
            "dépendances indirectes : la revue ne porte plus sur ce qui partira en production, et Trivy ne voit que "
            "les versions exactes. Une dépendance indirecte compromise arriverait sans revue. "
            f"Corriger : {_commande(m)}."
        )
        resultat.append(_constat("raton:lockfile-absent", "version_non_epinglee", "haute",
                                 f"Aucun lockfile pour {m.fichier}", description, preuves))
    return resultat


class _Reglages:
    """Ce que le projet d'un lockfile, dans son dossier, décide pour tous les manifestes qu'il couvre."""

    def __init__(self, inv: Inventaire, verrou: Verrou):
        self.catalogues = {}  # (catalogue, paquet) → contrainte
        self.membres = set()  # dépendances que uv prend dans l'espace de travail
        # (paquet qui déclare la dépendance ou None, dépendance) → contraintes, références `$paquet` résolues
        self.remplacements = {}
        self.versions = {}  # paquet → versions verrouillées
        for p in verrou.paquets:
            self.versions.setdefault(normaliser_nom(verrou.ecosysteme, p.paquet), set()).add(p.version)
        for m in inv.manifestes:
            if m.ecosysteme != verrou.ecosysteme or dossier_de(m.fichier) != dossier_de(verrou.fichier):
                continue
            self.membres |= m.membres
            self.catalogues |= {(catalogue, nom): spec for (fichier, catalogue, nom), spec in m.catalogues.items()
                                if fichier == posixpath.basename(verrou.fichier)}
            directes = {d.paquet: d.spec for d in m.declarations if not d.pair}
            for parent, nom, valeur in m.remplacements:
                valeur = directes.get(valeur[1:], valeur) if valeur.startswith("$") else self.du_catalogue(nom, valeur)
                self.remplacements.setdefault((parent, nom), set()).add(valeur)

    def du_catalogue(self, nom, spec):
        return self.catalogues.get((spec[8:], nom), spec) if spec.startswith("catalog:") else spec


def _contrainte_ecrite(valeur, verrou: Verrou, manifeste: Manifeste):
    """La contrainte d'un remplacement ou d'un catalogue telle que le lockfile la recopie : pnpm écrit un
    dossier relativement au manifeste, Yarn 2 et suivants ajoutent `npm:`, que la lecture retire."""
    m = re.match(r"(link:|file:)(?!/)(.*)", valeur)
    if m and posixpath.basename(verrou.fichier) != "yarn.lock":
        chemin = posixpath.join("/", dossier_de(verrou.fichier), m.group(2))
        return m.group(1) + posixpath.relpath(chemin, posixpath.join("/", dossier_de(manifeste.fichier)))
    return normaliser_spec(valeur[4:] if valeur.startswith("npm:") and "@" not in valeur[4:] else valeur)


_VERSION_SIMPLE = r"\d{1,18}(?:\.\d{1,18}){0,20}"
VERSIONS_MAX = 20  # par paquet : aucun lockfile honnête n'en verrouille autant


def _respecte(version, spec) -> bool:
    """La version respecte-t-elle la contrainte (PEP 440) ? Vrai dans le doute : une préversion, une version
    locale ou une époque n'est pas comparée."""
    if not re.fullmatch(_VERSION_SIMPLE, version or ""):
        return True
    for clause in spec.split(","):
        m = re.fullmatch(rf"\s*(===|[=~!<>]=|[<>])\s*({_VERSION_SIMPLE})(\.\*)?\s*", clause)
        if not m:
            continue
        operateur, borne = m.group(1), [int(n) for n in m.group(2).split(".")]
        v = [int(n) for n in version.split(".")]
        v += [0] * (len(borne) - len(v))
        if m.group(3):
            tient = (v[:len(borne)] == borne) == (operateur != "!=")
        else:
            b = borne + [0] * (len(v) - len(borne))
            tient = {"==": v == b, "===": v == b, "!=": v != b, "<=": v <= b, ">=": v >= b, "<": v < b, ">": v > b,
                     "~=": v >= b and v[:len(borne) - 1] == borne[:-1]}[operateur]
        if not tient:
            return False
    return True


def _en_accord(verrou: Verrou, manifeste: Manifeste, declaration: Declaration, reglages: _Reglages) -> bool:
    """Le lockfile recopie-t-il la déclaration ? S'il recopie les contraintes du manifeste
    (importers de pnpm, racine de package-lock.json, descripteurs de yarn.lock), elles
    décident : un alias `npm:` y figure sous son nom, alors que le paquet installé porte le
    nom réel. Un réglage du projet (`overrides`, `resolutions`) peut remplacer la contrainte, et le lockfile
    recopie alors la nouvelle ; « - » retire la dépendance. uv écrit le dossier d'un membre de l'espace de
    travail au lieu de sa contrainte. Sinon, le paquet doit figurer dans le lockfile."""
    nom = normaliser_nom(declaration.ecosysteme, declaration.paquet)
    valeurs = reglages.remplacements.get((None, nom), set()) | reglages.remplacements.get((manifeste.nom, nom), set())
    if manifeste.fichier in verrou.sans_contraintes:
        # uv compare alors les noms et les versions verrouillées ; il n'écrit pas une dépendance dont la
        # condition n'est jamais vraie.
        dependances = verrou.sans_contraintes[manifeste.fichier]
        if nom not in dependances:
            return declaration.conditionnelle or "-" in valeurs
        versions = dependances[nom] or reglages.versions.get(nom, set())
        return len(versions) <= VERSIONS_MAX and (not versions or any(
            _respecte(version, spec) for version in versions for spec in valeurs - {"-"} or {declaration.spec}))
    recopie = verrou.recopie.get(manifeste.fichier, verrou.recopie.get("*"))
    if recopie is None:
        return nom in reglages.versions
    if declaration.ecosysteme == "pypi":  # uv y laisse la contrainte d'origine, même remplacée
        local = LOCALE in recopie.get(nom, ()) and (nom in manifeste.membres or nom in reglages.membres)
        return local or normaliser_spec(declaration.spec) in recopie.get(nom, ())
    if nom not in recopie:
        return "-" in valeurs
    if posixpath.basename(verrou.fichier) == "yarn.lock":  # pnpm recopie `catalog:` tel quel
        valeurs.add(reglages.du_catalogue(nom, declaration.spec))
    return normaliser_spec(declaration.spec) in recopie[nom] or any(
        _contrainte_ecrite(v, verrou, manifeste) in recopie[nom] for v in valeurs)


def _desynchronise(inv: Inventaire):
    reglages = {id(v): _Reglages(inv, v) for v in inv.verrous}
    couvrants = {id(m): _verrous_couvrants(inv, m) for m in inv.manifestes}
    # Membres d'un espace de travail, par lockfile : une dépendance entre membres est un lien
    # local, que Yarn 1 ne recopie pas dans yarn.lock.
    membres = {}
    for m in inv.manifestes:
        if m.nom:
            for v in couvrants[id(m)]:
                membres.setdefault(id(v), set()).add(normaliser_nom(m.ecosysteme, m.nom))
    resultat = []
    for m in sorted(inv.manifestes, key=lambda m: m.fichier):
        verrous = couvrants[id(m)]
        if not verrous:
            continue
        locaux = set().union(*(membres.get(id(v), set()) for v in verrous))
        # Une déclaration est à jour si un lockfile qui couvre le manifeste en est d'accord :
        # un dossier peut en garder un second, que l'installation n'utilise pas.
        ecarts = [d for d in m.declarations if d.source is None and not d.pair
                  and not d.spec.startswith("workspace:")
                  and normaliser_nom(d.ecosysteme, d.paquet) not in locaux
                  and not any(_en_accord(v, m, d, reglages[id(v)]) for v in verrous)]
        if not ecarts:
            continue
        cites = ", ".join(d.paquet for d in ecarts[:10]) + (" …" if len(ecarts) > 10 else "")
        lockfiles = ", ".join(v.fichier for v in verrous)
        description = (
            f"{m.fichier} déclare {len(ecarts)} dépendance(s) absente(s) de son lockfile ({lockfiles}), ou avec une "
            f"autre contrainte que celle qu'il recopie : {cites}. Le manifeste a changé sans que le lockfile soit "
            "régénéré : l'installation suit le lockfile, ou échoue (`npm ci`), et ce qui part en production n'est "
            f"pas ce que le manifeste annonce. Corriger : {_commande(m)}."
        )
        preuves = [_preuve_dependance(d.ecosysteme, d.paquet, d.ligne) for d in ecarts]
        resultat.append(_constat("raton:lockfile-desynchronise", "version_non_epinglee", "haute",
                                 f"Lockfile désynchronisé de {m.fichier}", description, preuves))
    return resultat


# --- Sources hors registre ------------------------------------------------------------


def _genre_source(source: str, raccourci_github: bool) -> str:
    """vcs, url, chemin ou autre."""
    s = adresse_lue(source)
    if _VCS.match(s) or (raccourci_github and _RACCOURCI_GITHUB.match(s)):
        return "vcs"
    if re.match(r"(?i)^https?://", s):
        return "url"
    if s.lower().startswith("file:") or _PREFIXE_CHEMIN.match(s) or _LECTEUR_DISQUE.match(s) or not _SCHEMA.match(s):
        return "chemin"
    return "autre"


def _variable(source: str) -> bool:
    """npm, pip et Yarn remplacent `${VAR}` par une variable d'environnement de la construction."""
    return "${" in source


def _hors_registre(genre: str, source: str, fichier: str, admis) -> bool:
    if _variable(source):
        return True  # l'adresse n'est connue qu'à la construction
    if genre == "url":
        return hote_url(source) not in admis
    if genre == "chemin":
        return hors_du_depot(dossier_de(fichier), _PREFIXE_CHEMIN.sub("", source.strip()))
    return True


GENRES = {"vcs": "dépôt git ou autre gestionnaire de versions", "url": "URL", "chemin": "chemin hors du dépôt",
          "autre": "source inconnue"}

VARIABLE = ("Son adresse dépend d'une variable d'environnement, remplacée à la construction : Raton ne peut pas dire "
            "vers quoi elle pointe. ")

RISQUE_SOURCE = (
    "Le code ne vient pas d'un registre admis : il échappe aux contrôles faits à l'entrée du registre de l'entreprise, "
    "et les bases de failles ne le connaissent pas sous ce nom et cette version. Une référence git qui n'est pas un "
    "commit peut changer sans que le dépôt change. "
)


def _gestionnaire(fichier):
    """Outil qui installe depuis ce lockfile."""
    nom = posixpath.basename(fichier)
    return {"yarn.lock": "Yarn", "uv.lock": "uv", "poetry.lock": "Poetry"}.get(
        nom, "pnpm" if nom.startswith("pnpm-lock.") else "l'installateur" if nom.startswith("pylock.") else "npm")


def _lockfile_trompeur(inv: Inventaire, admis):
    """Un constat par lockfile dont une entrée fait installer autre chose que ce qu'elle annonce : les
    outils, et l'humain, lisent l'annonce."""
    resultat, demandes = [], {}
    for m in inv.manifestes:
        for nom, demande in [*((d.paquet, d.source) for d in m.declarations if d.source), *m.resolutions]:
            demandes.setdefault((m.ecosysteme, nom), set()).update(dependances_npm.origines(demande))
    for v in inv.verrous:
        ecarts = []
        resolutions = set().union(*(m.resolutions for m in inv.manifestes if dossier_de(m.fichier) == dossier_de(v.fichier)))
        for p in v.paquets:
            ecart = p.ecart
            for nom, alias in p.remplaces:
                if ecart is None and not any((nom, a) in resolutions for a in alias):
                    ecart = f"remplacé par {p.installes[0][0][:80]} sans que « resolutions » de package.json le demande"
            # Ailleurs que sur un registre admis, l'adresse est déjà un constat.
            if ecart is None and p.adresse_opaque and _genre_source(p.source or "", False) == "url" and hote_url(p.source) in admis \
                    and not dependances_npm.origines(p.source) & demandes.get((v.ecosysteme, p.paquet), set()):
                ecart = "adresse de registre qui ne nomme pas le paquet annoncé"
            if ecart is not None:
                ecarts.append((p, ecart))
        if not ecarts:
            continue
        outil = _gestionnaire(v.fichier)
        cites = " ; ".join(f"{p.paquet[:80]} ({ecart})" for p, ecart in ecarts[:ECARTS_CITES])
        if len(ecarts) > ECARTS_CITES:
            cites += f" ; et {len(ecarts) - ECARTS_CITES} autre(s)"
        auteur = "l'outil qui l'a écrit" if outil == "l'installateur" else outil
        description = (f"Dans {v.fichier}, {outil} n'installe pas ce que l'entrée annonce, ou rien ne permet de le savoir : "
                       f"{cites}. Aucun outil n'écrit de telles entrées lui-même : elles peuvent cacher un paquet malveillant "
                       "ou vulnérable aux outils qui lisent le lockfile. Corriger : supprimer le lockfile, le régénérer "
                       f"avec {auteur} depuis le manifeste, et demander à l'auteur d'où vient l'entrée.")
        resultat.append(_constat("raton:lockfile-trompeur", "dependance_suspecte", "haute",
                                 f"{v.fichier[:100]} : {len(ecarts)} entrée(s) n'annoncent pas ce que {outil} installe", description,
                                 _preuves_lignes(inv, v.ecosysteme, [("dependance", p.paquet, p.ligne) for p, _ in ecarts]),
                                 cwe="CWE-345"))
    return resultat


def _sources_hors_registre(inv: Inventaire, admis):
    par_dependance, par_hote, registres = {}, {}, []
    for m in inv.manifestes:
        for d in m.declarations:
            if d.source is None:
                continue
            genre = _genre_source(d.source, raccourci_github=d.ecosysteme == "npm")
            if _hors_registre(genre, d.source, d.ligne.fichier, admis):
                groupe = par_dependance.setdefault((d.ecosysteme, normaliser_nom(d.ecosysteme, d.paquet)),
                                                   {"nom": d.paquet, "genres": set(), "lignes": [], "variable": False})
                groupe["genres"].add(genre)
                groupe["lignes"].append(("dependance", d.paquet, d.ligne))
                groupe["variable"] = groupe["variable"] or _variable(d.source)
    for v in inv.verrous:
        for p in v.paquets:
            if p.source is None:
                continue
            genre = _genre_source(p.source, raccourci_github=False)
            if not _hors_registre(genre, p.source, p.ligne.fichier, admis):
                continue
            cle = (v.ecosysteme, normaliser_nom(v.ecosysteme, p.paquet))
            if genre == "url" and cle not in par_dependance:
                # Un paquet ordinaire tiré d'un registre non admis : regroupé par lockfile et par hôte.
                groupe = par_hote.setdefault((v.fichier, hote_url(p.source) or "?"), {"ecosysteme": v.ecosysteme,
                                                                                      "lignes": []})
                groupe["lignes"].append(("dependance", p.paquet, p.ligne))
            else:
                groupe = par_dependance.setdefault(cle, {"nom": p.paquet, "genres": set(), "lignes": [],
                                                         "variable": False})
                groupe["genres"].add(genre)
                groupe["lignes"].append(("dependance", p.paquet, p.ligne))
                groupe["variable"] = groupe["variable"] or _variable(p.source)
    for r in inv.registres:
        if r.hote is not None:
            hors = r.hote not in admis
        else:
            hors = _hors_registre(_genre_source(r.url, False), r.url, r.ligne.fichier, admis)
        if hors:
            registres.append(r)

    resultat = []
    for (eco, _), groupe in sorted(par_dependance.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        preuves = _preuves_lignes(inv, eco, groupe["lignes"])
        genres = ", ".join(GENRES[g] for g in sorted(groupe["genres"]))
        description = (f"La dépendance {groupe['nom']} ({eco}) est prise ailleurs que dans un registre admis : "
                       f"{genres}. {VARIABLE if groupe['variable'] else ''}{RISQUE_SOURCE}Corriger : la publier dans "
                       "le registre de l'entreprise, ou la remplacer par un paquet du registre, à une version exacte.")
        resultat.append(_constat("raton:source-hors-registre", "dependance_suspecte", "moyenne",
                                 f"Dépendance {groupe['nom']} prise hors du registre ({genres})", description,
                                 preuves, cwe="CWE-829"))
    for (fichier, hote), groupe in sorted(par_hote.items()):
        n = len({nom for _, nom, _ in groupe["lignes"]})
        preuves = _preuves_lignes(inv, groupe["ecosysteme"], groupe["lignes"])
        description = (f"{fichier} fait télécharger {n} paquet(s) depuis {hote}, qui n'est pas dans la liste des "
                       f"registres admis. {RISQUE_SOURCE}Corriger : régénérer le lockfile en passant par le registre "
                       "de l'entreprise, ou faire ajouter cet hôte à la liste (entrée `registres` du composant) par "
                       "l'équipe DevOps.")
        resultat.append(_constat("raton:source-hors-registre", "dependance_suspecte", "moyenne",
                                 f"{n} paquet(s) de {fichier} téléchargé(s) depuis {hote}, registre non admis",
                                 description, preuves, cwe="CWE-829"))
    for r in sorted(registres, key=lambda r: (r.ligne.fichier, r.ligne.ligne)):
        preuve = _preuve_code(r.ligne)
        if preuve is None:
            inv.non_verifies.append((f"{r.ligne.fichier}, ligne {r.ligne.ligne}", "registre cité sur une ligne trop "
                                                                                    "courte pour servir de preuve"))
            continue
        cible = r.hote or r.url
        description = (f"{r.ligne.fichier} fait chercher des paquets sur {cible}, qui n'est pas dans la liste des "
                       f"registres admis. {VARIABLE if _variable(r.url) else ''}Les paquets qui en viennent échappent "
                       "aux contrôles du registre de "
                       "l'entreprise, et un index supplémentaire permet de substituer un paquet privé par un paquet "
                       "public du même nom. Corriger : passer par le registre de l'entreprise, ou faire ajouter ce "
                       "registre à la liste (entrée `registres` du composant) par l'équipe DevOps.")
        resultat.append(_constat("raton:source-hors-registre", "dependance_suspecte", "moyenne",
                                 f"Registre non admis dans {r.ligne.fichier} : {cible}", description, [preuve],
                                 cwe="CWE-829"))
    return resultat


def _preuves_lignes(inv, ecosysteme, lignes):
    preuves = []
    for _, paquet, ligne in lignes:  # manifestes d'abord, puis lockfiles, chacun dans l'ordre des fichiers
        preuves.append(_preuve_code(ligne) or _preuve_dependance(ecosysteme, paquet, ligne))
    return preuves


# --- Scripts d'installation -----------------------------------------------------------


def _scripts(inv: Inventaire):
    resultat = []
    lignes = sorted({s for m in inv.manifestes for s in m.scripts}, key=lambda s: (s.fichier, s.ligne))
    for ligne in lignes:
        preuve = _preuve_code(ligne)
        if preuve is None:
            inv.non_verifies.append((f"{ligne.fichier}, ligne {ligne.ligne}", "script d'installation sur une ligne "
                                                                              "trop courte pour servir de preuve"))
            continue
        description = (
            f"{ligne.fichier}, ligne {ligne.ligne} : ce code de l'application s'exécute à l'installation des "
            "dépendances, sur la machine qui construit l'application, avec ses droits et ses secrets. C'est parfois "
            "légitime (générer des fichiers, installer des crochets git). Les agents relecteurs le liront, et "
            "l'analyse dynamique observera ce qu'il fait. S'il n'est pas nécessaire, le retirer."
        )
        resultat.append(_constat("raton:script-installation", "script_installation", "basse",
                                 f"Code exécuté à l'installation ({ligne.fichier}, ligne {ligne.ligne})",
                                 description, [preuve]))
    return resultat


def _scripts_dependances(inv: Inventaire):
    groupes = {}
    for v in inv.verrous:
        for p in v.paquets:
            if p.script_installation:
                cle = (v.ecosysteme, normaliser_nom(v.ecosysteme, p.paquet), p.version)
                groupes.setdefault(cle, []).append(p)
    resultat = []
    for (eco, _, version), paquets in sorted(groupes.items()):
        nom = paquets[0].paquet
        preuves = [_preuve_dependance(eco, p.paquet, p.ligne, version=version) for p in paquets]
        description = (
            f"Le lockfile indique que {nom} {version} ({eco}) exécute du code à son installation : script "
            "d'installation npm, construction pnpm, ou paquet Python sans wheel, construit depuis ses sources. "
            "C'est courant et souvent légitime (compilation d'un module natif, téléchargement d'un binaire). Le "
            "constat ne compte pas dans la note : il signale à l'analyse dynamique quoi examiner."
        )
        resultat.append(_constat("raton:script-installation-dependance", "script_installation", "info",
                                 f"{nom} {version} exécute du code à son installation".replace("  ", " "),
                                 description, preuves))
    return resultat


# --- Règles et rapport ----------------------------------------------------------------


def _hotes_admis(registres: Sequence[str]) -> list[str]:
    """Noms d'hôtes admis, en minuscules, sans doublon, dans l'ordre donné."""
    return list(dict.fromkeys(h.strip().lower().rstrip(".") for h in registres if h and h.strip()))


def regles(inv: Inventaire, registres: Sequence[str]) -> list[dict]:
    """Constats des règles de Raton, sans identifiant, dans l'ordre des règles."""
    admis = set(_hotes_admis(registres))
    return (_lockfile_absent(inv) + _desynchronise(inv) + _lockfile_trompeur(inv, admis)
            + _sources_hors_registre(inv, admis) + _scripts(inv)
            + _scripts_dependances(inv))


NON_VERIFIE = (
    ("contenu de node_modules/ et des environnements virtuels commités", "dépendances recopiées dans le dépôt : "
                                                                          "non lues"),
    ("dépendances des autres écosystèmes (Go, Java, Rust…)", "les règles de Raton ne lisent que Python et "
                                                             "JavaScript ; Trivy cherche leurs failles"),
    ("ce que font réellement les scripts d'installation", "rien n'est exécuté : relève de l'analyse dynamique"),
    ("paquets inexistants, très récents ou au nom trompeur, et scripts d'installation que le lockfile ne montre "
     "pas", "filtrés par les processus de l'entreprise, hors de Raton (décision 26)"),
    ("paquets malveillants connus", "couverts par le rapport d'osv-scanner"),
    ("image de base", "troisième partie de la chaîne d'approvisionnement, à venir"),
    ("licences des dépendances", "écartées pour l'instant (décision 22)"),
)


def maintenant():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _masquer_partout(valeur):
    """Dernier filet : aucune chaîne du rapport ne garde d'identifiants dans une URL."""
    if isinstance(valeur, str):
        return masquer_identifiants_url(valeur)
    if isinstance(valeur, list):
        return [_masquer_partout(v) for v in valeur]
    if isinstance(valeur, dict):
        return {k: _masquer_partout(v) for k, v in valeur.items()}
    return valeur


def rapport_raton(depot: Path, commit: str, registres: Sequence[str], date: str | None = None) -> dict:
    """Rapport `raton/rapport/v0` des règles de Raton sur le dépôt, au commit relu."""
    inv = inventorier(Path(depot))
    trouves = []
    for c in regles(inv, registres):
        if c["preuves"] and constats.constat_au_format(c):
            trouves.append(c)
        else:
            inv.non_verifies.append((f"constat écarté : {c['regle']}", "valeur venue du dépôt hors du format des "
                                                                       "rapports"))
    admis = ", ".join(_hotes_admis(registres)) or "aucun"
    non_verifie = [{"element": e[:200], "motif": m[:200]} for e, m in inv.non_verifies]
    non_verifie += [{"element": e, "motif": m} for e, m in NON_VERIFIE]
    rapport = {
        "format": "raton/rapport/v0",
        "controle": "chaine_approvisionnement",
        "producteur": {"type": "outil", "nom": "raton", "version": VERSION_RATON},
        "commit": commit,
        "date": date or maintenant(),
        "perimetre": {
            "verifie": [
                "manifestes, lockfiles et configurations de pip, uv, Poetry, npm, pnpm et Yarn au commit relu, lus "
                "sans rien exécuter",
                f"registres admis : {admis}"[:200],
            ],
            "non_verifie": non_verifie,
        },
        "constats": [{"id": f"R{i:02d}", **c} for i, c in enumerate(trouves, 1)],
    }
    return _masquer_partout(rapport)
