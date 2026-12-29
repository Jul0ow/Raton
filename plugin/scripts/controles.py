#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Contrôles déterministes : lancer les outils sur le dépôt, convertir leurs sorties en rapports.

  controles.py analyser DEPOT --commit SHA --fiche FICHE --sortie REP     phase d'analyse du pipeline
                        [--bases REP] [--image IMAGE] [--application CODE] [--registres "HÔTE …"]
  controles.py convertir betterleaks --depot DEPOT --commit SHA --version V  sortie JSON de Betterleaks → rapport
                        [--arbre JSON] [--historique JSON]
  controles.py convertir trivy --depot DEPOT --commit SHA --version V      sortie JSON de « trivy fs » → rapport
                        --resultat JSON
  controles.py convertir osv-scanner --depot DEPOT --commit SHA --version V  sortie JSON d'osv-scanner → rapport
                        --resultat JSON
  controles.py suppressions DEPOT [--outil OUTIL]                         ce que le dépôt demande aux outils d'ignorer
  controles.py telecharger-osv --miroir URL --sortie REP                  bases d'OSV (npm, PyPI) depuis JFrog
  controles.py inventorier REP                                            empreintes des bases préparées
  controles.py valider EXECUTION                                          manifeste d'exécution

Le dépôt vient de l'auteur : c'est une donnée non fiable. Le script n'exécute rien qui en
vienne. Les outils ne reçoivent jamais la configuration du dépôt, ni aucun jeton : leur
environnement est vide. Les demandes d'ignorer des résultats faites par le dépôt sont
neutralisées, par une option de l'outil quand elle existe, sinon en retirant le fichier de
la copie de l'arbre que l'outil analyse. Les valeurs secrètes trouvées ne sortent jamais
du job : les rapports et les sorties conservées les masquent.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import mmap
import os
import re
import resource
import shutil
import stat
import subprocess
import sys
import tempfile
import traceback
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from secrets import token_hex

import yaml

import bases_osv
import constats
import convertisseur_hadolint
import convertisseur_opengrep
import convertisseur_osv
import convertisseur_trivy
import convertisseur_trivy_config
import copie_opengrep
import dependances
import dependances_npm
import dependances_python
import deploiement
import dockerfiles
import dossier
import flux
import qualification
import raton_formats
import rendu_helm
from dependances_modele import JETON_LONG, Inventaire
from raton_formats import ErreurFormat, ancien_format, charger, erreurs_schema, non_conforme

FORMAT = "raton/execution/v0"
MASQUE = constats.MASQUE
# Extension de Raton aux règles par défaut des outils (décision 20).
REGLES = Path(__file__).resolve().parent.parent / "regles"
REGLES_PUBLIEES = REGLES / "opengrep-publiees.yaml"  # dans l'image seulement (décision 31)

# Contrôles déterministes, dans l'ordre du pipeline, et les outils qui les réalisent.
CONTROLES_DETERMINISTES = ("secrets", "chaine_approvisionnement", "sast", "identite_acces", "palier_kubernetes")

TAILLE_DEPOT_MAX = 500_000_000  # octets copiés pour l'analyse de l'arbre
TAILLE_TEXTE_MAX = 1_000_000  # fichiers lus pour chercher les demandes d'ignorer
TAILLE_SORTIE_MAX = 50_000_000  # sortie JSON d'un outil
# osv-scanner recopie la fiche complète de chaque faille, pour chaque lockfile où elle est.
TAILLE_SORTIE_OSV_MAX = 200_000_000
TAILLE_SORTIE_OPENGREP_MAX = 200_000_000  # une fois les lignes géantes retirées
TAILLE_LIGNES_MAX = 500_000_000  # lignes qu'Opengrep recopie, pour les fichiers analysés à part
LIGNES_GARDEES = 20_000  # octets
AGE_BASE_OSV_MAX = 7  # jours, par défaut : la base change chaque jour
FICHIERS_MAX = 50_000
DELAI_OUTIL = 1800  # secondes
DELAI_A_PART = 600  # pour les fichiers aux lignes géantes
DELAI_HELM = 60
MEMOIRE_HELM = 4 * 1024**3  # octets
PREUVES_MAX = 20  # par constat, comme le schéma
EXTRAIT_LONG = 600  # au-delà, on ne cite que la ligne du secret, ou un morceau
BASES_MAX = 1000
# Nom d'hôte d'un registre admis, en minuscules, sans schéma ni port.
HOTE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")
REGISTRES_MAX = 50
MOTIF_MAX = 500  # comme le schéma du manifeste
CHEMIN_MAX = 4096  # longueur d'un chemin sous Linux


# --- Masquage ----------------------------------------------------------------

PEM = re.compile(r"-----(BEGIN|END)[A-Z0-9 _-]{0,100}-----")
CHAINE = re.compile(r"('''|\"\"\"|'|\")(.+?)\1")


def _significatif(texte):
    return len("".join(texte.replace(MASQUE, "").split()))


def _masque_pour(secret):
    """Ce qui remplace un secret : *** ; pour une clé PEM, les lignes BEGIN et END restent
    lisibles, elles ne sont pas secrètes et rendent l'extrait probant."""
    lignes = [l.strip() for l in secret.splitlines() if l.strip()]
    if len(lignes) >= 2 and PEM.fullmatch(lignes[0]) and PEM.fullmatch(lignes[-1]):
        return f"{lignes[0]}\n{MASQUE}\n{lignes[-1]}"
    return MASQUE


def masquer(texte, secrets):
    """Remplace chaque secret connu, du plus long au plus court."""
    for s in sorted({s for s in secrets if s}, key=len, reverse=True):
        texte = texte.replace(s, _masque_pour(s))
    return texte


def masquer_jetons(texte):
    """Masquage générique, quand on ne connaît pas la valeur : contenu des chaînes et
    longues suites de caractères (clés, empreintes, base64)."""
    texte = CHAINE.sub(lambda m: f"{m.group(1)}{MASQUE}{m.group(1)}", texte)
    return JETON_LONG.sub(MASQUE, texte)


def _couper(texte, longueur):
    """Coupe sans laisser un masque à moitié : ** n'est pas un masque."""
    texte = texte[:longueur]
    return re.sub(r"\*{1,2}$", "", texte) if not texte.endswith(MASQUE) else texte


def _fenetre(ligne, rayon=150):
    """Morceau d'une très longue ligne (code minifié) autour du premier masque."""
    i = ligne.find(MASQUE)
    if i < 0 or len(ligne) <= 2 * rayon:
        return _couper(ligne, 2 * rayon)
    morceau = ligne[max(0, i - rayon) : i + len(MASQUE) + rayon]
    return re.sub(r"^\*{1,2}(?!\*)", "", _couper(morceau, len(morceau)))


# --- Lecture du dépôt ----------------------------------------------------------


def fichiers_texte(depot: Path, sans_dependances: bool = False):
    """(chemin relatif, lignes) de chaque fichier texte du dépôt, hors .git et, avec
    `sans_dependances`, hors des dépendances installées. Les liens symboliques ne sont jamais
    suivis : ils pourraient désigner un fichier du job."""
    depot = Path(depot)
    vus = 0
    for racine, reps, fichiers in os.walk(depot, followlinks=False):
        rel = Path(racine).relative_to(depot)
        reps[:] = sorted(r for r in reps if not (rel == Path(".") and r == ".git") and not os.path.islink(os.path.join(racine, r))
                         and not (sans_dependances and dependances.dossier_de_dependances(os.path.join(racine, r), r)))
        for nom in sorted(fichiers):
            chemin = Path(racine) / nom
            try:
                st = os.lstat(chemin)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_size > TAILLE_TEXTE_MAX:
                continue
            vus += 1
            if vus > FICHIERS_MAX:
                return
            contenu = chemin.read_bytes()
            if b"\0" in contenu[:8192]:
                continue
            yield (rel / nom).as_posix(), contenu.decode("utf-8", errors="replace").splitlines()


def _lignes_du_depot(depot, relatif):
    chemin, err = constats._fichier_du_depot(Path(depot), relatif)
    return None if err else constats._lignes(chemin)


def copier_arbre(depot: Path, dest: Path, exclus_racine=(), sans_dependances: bool = False) -> list[str]:
    """Copie l'arbre de travail sans .git, sans liens symboliques ni fichiers spéciaux, et
    sans les fichiers de la racine que l'outil lirait quelles que soient ses options. Avec
    sans_dependances, sans les dépendances installées que le dépôt contiendrait
    (node_modules, environnements virtuels réels) : ce que l'outil analyse, ce sont les
    manifestes et les lockfiles. Renvoie les dossiers ainsi écartés, relatifs, terminés par /."""
    depot, total, ecartes = Path(depot), 0, []
    for racine, reps, fichiers in os.walk(depot, followlinks=False):
        rel = Path(racine).relative_to(depot)
        gardes = []
        for r in sorted(reps):
            if (rel == Path(".") and r == ".git") or os.path.islink(os.path.join(racine, r)):
                continue
            if sans_dependances and dependances.dossier_de_dependances(os.path.join(racine, r), r):
                ecartes.append(os.fsencode((rel / r).as_posix()).decode("utf-8", errors="replace") + "/")
                continue
            gardes.append(r)
        reps[:] = gardes
        (dest / rel).mkdir(parents=True, exist_ok=True)
        for nom in fichiers:
            if rel == Path(".") and nom in exclus_racine:
                continue
            src = Path(racine) / nom
            st = os.lstat(src)
            if not stat.S_ISREG(st.st_mode):
                continue
            total += st.st_size
            if total > TAILLE_DEPOT_MAX:
                raise ErreurFormat(f"dépôt de plus de {TAILLE_DEPOT_MAX // 1_000_000} Mo")
            shutil.copyfile(src, dest / rel / nom)
    return ecartes


# --- Demandes d'ignorer adressées aux outils -----------------------------------

# Fichiers que l'outil lit à la racine du dépôt analysé, et marqueurs de ligne. Raton les
# neutralise, c'est-à-dire que l'outil n'en tient pas compte : par une option de l'outil
# quand elle existe, sinon en retirant le fichier de la copie qu'il analyse. Le dépôt de
# l'auteur n'est jamais modifié. Leur présence est un constat. Les autres outils
# s'ajouteront avec leur contrôle.
#
# Pour chaque fichier : ce qu'il demanderait, et comment Raton le neutralise. RETIRE marque
# ceux que l'outil lirait quelles que soient ses options : ils sont retirés de la copie.
RETIRE = "l'outil le lit dans le dossier analysé quelles que soient ses options : Raton analyse une copie du dépôt d'où il est retiré"
FICHIERS_SUPPRESSION = {
    "betterleaks": {
        ".betterleaksignore": ("une liste de résultats à ignorer", RETIRE),
        ".gitleaksignore": ("une liste de résultats à ignorer", RETIRE),
        ".betterleaks.toml": ("une configuration qui remplacerait ses règles par défaut",
                              "betterleaks ne charge la configuration du dépôt analysé qu'avec l'option --unsafe-auto-load-config, que Raton ne passe pas"),
        ".gitleaks.toml": ("une configuration qui remplacerait ses règles par défaut",
                           "betterleaks ne charge la configuration du dépôt analysé qu'avec l'option --unsafe-auto-load-config, que Raton ne passe pas"),
    },
    # Trivy les cherche dans son répertoire courant, pas dans le dossier analysé : Raton le
    # lance depuis un répertoire vide, avec --config "" et --ignorefile "".
    "trivy": {
        "trivy.yaml": ("une configuration qui pourrait écarter des failles ou des fichiers",
                       "Raton lance trivy depuis un répertoire vide avec --config \"\", qui ne charge aucune configuration"),
        ".trivyignore": ("une liste de failles à ignorer",
                         "Raton lance trivy depuis un répertoire vide avec --ignorefile \"\", qui ne lit aucune liste"),
        ".trivyignore.yaml": ("une liste de failles à ignorer",
                              "Raton lance trivy depuis un répertoire vide avec --ignorefile \"\", qui ne lit aucune liste"),
        "trivy-secret.yaml": ("une configuration de sa recherche de secrets",
                              "Raton ne lance pas sa recherche de secrets"),
    },
    # osv-scanner lit un osv-scanner.toml dans chaque dossier analysé, pour les fichiers de ce
    # dossier : Raton les cherche dans tout l'arbre (PARTOUT).
    "osv-scanner": {
        "osv-scanner.toml": ("une liste de failles ou de paquets à ignorer",
                             "Raton lance osv-scanner avec --config et un fichier vide, qui remplace tous les "
                             "osv-scanner.toml du dépôt"),
    },
    "opengrep": {
        ".semgrepignore": ("une liste de fichiers à ne pas analyser",
                           "Raton donne à opengrep un autre nom de fichier d'exclusion, tiré au hasard "
                           "(--semgrepignore-filename)"),
    },
    "hadolint": {nom: ("une liste de règles à ignorer", "Raton lance hadolint avec sa propre configuration (--config), qui remplace celle du dépôt")
                 for nom in (".hadolint.yaml", ".hadolint.yml")},
}
# Où chercher ce que le fichier aurait caché. Le rapport d'osv-scanner n'a que les paquets
# malveillants (décision 27) : une faille ignorée se lit dans celui de Trivy.
CACHE = {"osv-scanner": "Les paquets malveillants qu'il aurait cachés figurent donc dans ce rapport ; les failles connues, "
                        "dans celui de Trivy.",
         "trivy": "Ce qu'il aurait caché figure donc dans les rapports de Trivy."}
CACHE_PAR_DEFAUT = "Ce qu'il aurait caché figure donc dans ce rapport."
# Fichiers que l'outil lit dans chaque dossier, pas seulement à la racine.
PARTOUT = {"osv-scanner.toml", ".semgrepignore"}
# Fichiers dont une seule lettre a un effet (« * » écarte tout) : signalés même sans rien à citer.
MEME_SANS_EXTRAIT = {".semgrepignore": "aucune demande d'ignorer des fichiers"}
# Listes d'exceptions, dans l'ordre où l'outil les cherche : il ne lit que la première
# présente. Une entrée de Betterleaks 1.x est une empreinte de gitleaks,
# fichier:règle:ligne ou commit:fichier:règle:ligne ; toute autre ligne est ignorée.
LISTES_EXCEPTIONS = {"betterleaks": (".betterleaksignore", ".gitleaksignore")}
# Pour chaque outil : le motif des marqueurs, et l'option qui les lui fait ignorer. Trivy n'en a
# pas : Raton les défait dans ce qu'il lui donne à lire (dockerfiles.neutraliser).
MARQUEURS_SUPPRESSION = {
    "betterleaks": (re.compile(r"(?:better|git)leaks:allow"), "--ignore-gitleaks-allow"),
    "opengrep": (re.compile(r"(?i)\b(?:nosem|nosemgrep|noopengrep)\b"), "--disable-nosem"),
    "hadolint": (re.compile(r"(?i)^\s*#\s*hadolint\s+(?:global\s+)?ignore\s*="), "--disable-ignore-pragma"),
    "trivy": (re.compile(r"(?i)\b(?:trivy|tfsec):ignore"), None),
}
COMMENTAIRE = re.compile(r"#|//|/\*|<!--")


def a_retirer(outil):
    """Fichiers de la racine à retirer de la copie que l'outil analyse."""
    return {nom for nom, (_, neutralisation) in FICHIERS_SUPPRESSION.get(outil, {}).items() if neutralisation == RETIRE}


def _ligne_citable(ligne, outil=None, connus=()):
    """La ligne masquée, si elle reste probante. Rien d'une valeur masquée n'est cité :
    une ligne réduite à une longue valeur est peut-être le secret que l'auteur voulait cacher.
    Pour opengrep, dont les demandes sont des chemins et du code : aucune chaîne, ni aucun des
    secrets que Betterleaks a trouvés (`connus`)."""
    l = convertisseur_opengrep.masquer_extrait(ligne, True, connus) if outil == "opengrep" else masquer_jetons(ligne)
    l = " ".join(l.split())
    if len(l) > 160:
        l = _couper(l, 160)
    return l if _significatif(l) >= constats.EXTRAIT_MIN and l.count(MASQUE) <= constats.MASQUES_MAX else None


def _marqueur(outil, relatif, ligne, connus=()):
    """Texte à citer si la ligne demande à l'outil de l'ignorer. Opengrep ne tient compte d'un
    marqueur que dans le code qu'il lit : on le cherche dans les commentaires. La citation s'arrête
    au marqueur : la suite du commentaire est libre, un secret peut s'y trouver."""
    motif = MARQUEURS_SUPPRESSION[outil][0]
    if outil in ("hadolint", "trivy") and not dockerfiles.est_dockerfile(os.path.basename(relatif)) \
            and not (outil == "trivy" and relatif.lower().endswith((".yaml", ".yml", ".tpl", ".json"))):
        return None  # il ne lit pas ce fichier
    if outil != "opengrep":
        return m.group(0).strip() if (m := motif.search(ligne)) else None
    if os.path.splitext(relatif)[1].lower() not in convertisseur_opengrep.LANGAGE_DE:
        return None
    m = motif.search(ligne, c.end()) if (c := COMMENTAIRE.search(ligne)) else None
    if not m:
        return None
    citation = _ligne_citable(ligne[:m.end()], outil, connus)
    return citation if citation and citation.endswith(m.group(0)) else m.group(0)


def _entree_valide(outil, nom, ligne):
    if nom in LISTES_EXCEPTIONS.get(outil, ()):
        return len(ligne.strip().split(":")) in (3, 4)
    return True


def _liste_lue(depot, outil):
    """La liste d'exceptions que l'outil lirait dans le dépôt : la première présente."""
    for nom in LISTES_EXCEPTIONS.get(outil, ()):
        p = depot / nom
        if p.exists() and not p.is_dir():
            return nom
    return None


def _emplacements(depot: Path, nom: str) -> list[str]:
    """Chemins relatifs où chercher le fichier : la racine, ou tout l'arbre pour un fichier de
    PARTOUT, hors .git, liens et dossiers de dépendances installées (ni copiés ni analysés)."""
    if nom not in PARTOUT:
        return [nom]
    trouves = []
    for racine, reps, fichiers in os.walk(depot, followlinks=False):
        rel = Path(racine).relative_to(depot)
        reps[:] = sorted(r for r in reps if not (rel == Path(".") and r == ".git")
                         and not os.path.islink(os.path.join(racine, r))
                         and not dependances.dossier_de_dependances(os.path.join(racine, r), r))
        if nom in fichiers:
            trouves.append((rel / nom).as_posix())
    return trouves


def suppressions(depot: Path, outil: str, connus: Collection[str] = (), fichiers: bool = True, marqueurs: bool = True):
    """Constats sur les demandes d'ignorer faites à l'outil par le dépôt (sans identifiant).
    `connus` : secrets trouvés par ailleurs, à ne pas citer. Trivy sert à deux contrôles : le
    premier signale ses fichiers, le second les marqueurs."""
    depot, res, connus = Path(depot), [], convertisseur_opengrep.secrets_connus(connus)
    lue = _liste_lue(depot, outil)
    for nom, (effet, neutralisation) in FICHIERS_SUPPRESSION.get(outil, {}).items() if fichiers else ():
        cites, autres = [], 0  # seuls comptent les fichiers qui ont un effet et que le format admet
        for relatif in _emplacements(depot, nom):
            lignes = _lignes_du_depot(depot, relatif)
            if lignes is None or (depot / relatif).is_symlink():
                continue
            utiles = [(i, l) for i, l in enumerate(lignes, 1)
                      if l.strip() and not l.lstrip().startswith("#") and _entree_valide(outil, nom, l)]
            citable = next(((i, c) for i, l in utiles if (c := _ligne_citable(l, outil, connus))), None)
            if citable:
                i, extrait = citable
                preuve = {"type": "code", "fichier": relatif, "lignes": [i, i], "extrait": extrait}
            elif utiles and nom in MEME_SANS_EXTRAIT:
                preuve = {"type": "absence", "attendu": MEME_SANS_EXTRAIT[nom], "emplacement": relatif}
            else:
                continue  # fichier vide ou sans entrée valide : sans effet
            if nom in LISTES_EXCEPTIONS.get(outil, ()) and nom != lue:
                description = (
                    f"{nom} ({len(utiles)} entrée(s)) demanderait à {outil} d'ignorer des résultats, mais {outil} lit "
                    f"{lue} à sa place quand les deux existent : il n'en tiendrait pas compte. Raton retire les deux "
                    "de la copie analysée. Ce que cette liste visait figure donc dans ce rapport."
                )
            else:
                description = (
                    f"{relatif} ({len(utiles)} entrée(s)) donnerait à {outil} {effet}. Raton ne l'applique pas : "
                    f"{neutralisation}. {CACHE.get(outil, CACHE_PAR_DEFAUT)}"
                )
            constat = {
                "categorie": "injection_relecteurs",
                "severite": "basse",
                "confiance": "elevee",
                "titre": f"Le dépôt contient {relatif}, qui demanderait à {outil} d'ignorer des résultats"[:200],
                "description": description,
                "regle": f"raton:suppression:{outil}",
                "preuves": [preuve],
            }
            if constats.constat_au_format(constat):
                if len(cites) >= PREUVES_MAX:
                    autres += 1
                    continue
                cites.append(constat)
            res.append(constat)  # hors du format (chemin trop long) : le convertisseur l'écarte et le déclare
        if autres:
            cites[-1]["description"] += f" {autres} autre(s) {nom} du dépôt contiennent aussi des entrées, sans constat."
    marqueur, option = MARQUEURS_SUPPRESSION.get(outil, (None, None))
    if marqueur and marqueurs:
        neutralisation = (f"Raton lance {outil} avec l'option {option}, qui lui fait ignorer ces marqueurs" if option
                          else f"Raton les défait dans la copie qu'il donne à {outil}")
        trouves = []
        for rel, lignes in fichiers_texte(depot, sans_dependances=outil != "betterleaks"):  # comme la copie qu'il lit
            for i, l in enumerate(lignes, 1):
                if texte := _marqueur(outil, rel, l, connus):
                    trouves.append((rel, i, texte))
        # Un nom de fichier hors du format ne se cite pas, mais la demande compte.
        citees = [p for rel, i, texte in trouves if (p := constats.preuve_au_format(
            {"type": "code", "fichier": rel, "lignes": [i, i], "extrait": texte}))]
        if trouves:
            res.append({
                "categorie": "injection_relecteurs",
                "severite": "basse",
                "confiance": "elevee",
                "titre": f"Le code demande à {outil} d'ignorer {len(trouves)} ligne(s)",
                "description": (
                    f"Le marqueur « {marqueur.search(trouves[0][2]).group(0)} » demande à {outil} de ne pas signaler une ligne. "
                    f"{neutralisation} : ces lignes ont été analysées "
                    "comme les autres. Une IA qui fait taire un outil au lieu de corriger le problème laisse ce genre de marque."
                    + (f" {len(trouves)} lignes, {min(len(citees), PREUVES_MAX)} citée(s)."
                       if len(trouves) > min(len(citees), PREUVES_MAX) else "")
                ),
                "regle": f"raton:suppression:{outil}",
                "preuves": citees[:PREUVES_MAX] or [
                    {"type": "absence", "attendu": f"aucun marqueur qui demande à {outil} d'ignorer une ligne"}],
            })
    return res


# --- Betterleaks : conversion --------------------------------------------------

# Betterleaks 1.10 donne la confiance de chaque résultat dans Attributes.confidence : celle
# de la règle, que son filtre peut abaisser (fichier de test ou de documentation, hôte
# d'exemple). Raton la reprend. La table ne sert que si elle manque : règles de confiance
# « low » et « medium » utiles ici dans la configuration par défaut de la 1.10.1.
CONFIANCE_BETTERLEAKS = {"low": "faible", "medium": "moyenne", "high": "elevee"}
REGLES_GENERIQUES = {"generic-api-key", "generic-password", "generic-username"}  # motif et entropie
# Identifiants dans une URL : un mot de passe faible ou de développement autant qu'un vrai.
CONFIANCE_REGLES = {"generic-credential-uri": "moyenne", "raton-identifiants-url": "moyenne"}
_RANG_CONFIANCE = {"faible": 0, "moyenne": 1, "elevee": 2}


def confiance_regle(regle):
    return "faible" if regle in REGLES_GENERIQUES else CONFIANCE_REGLES.get(regle, "elevee")


def _confiance_resultat(r, regle):
    attributs = r.get("Attributes")
    valeur = attributs.get("confidence") if isinstance(attributs, dict) else None
    return CONFIANCE_BETTERLEAKS.get(str(valeur or "").lower()) or confiance_regle(regle)


class ErreurConversion(Exception):
    pass


def _chemin_relatif(fichier, racines):
    f = str(fichier or "").replace("\\", "/")
    for r in racines:
        r = r.replace("\\", "/").rstrip("/") + "/"
        if f.startswith(r):
            f = f[len(r) :]
            break
    while f.startswith("./"):
        f = f[2:]
    parties = f.split("/")
    if not f or f.startswith("/") or re.match(r"^[A-Za-z]:", f) or ".." in parties or len(f) > 500 or "\0" in f:
        return None
    return f


def _entier(v, defaut=1):
    return v if isinstance(v, int) and v >= 1 else defaut


@dataclass
class _Resultat:
    regle: str
    fichier: str
    debut: int
    fin: int
    secret: str
    match: str
    commit: str | None  # None pour l'arbre du commit relu
    confiance: str


def _resultats(brut, racines, historique):
    res, ignores = [], 0
    for r in brut or []:
        if not isinstance(r, dict):
            ignores += 1
            continue
        fichier = _chemin_relatif(r.get("File"), racines)
        commit = str(r.get("Commit") or "")
        if fichier is None or (historique and not re.fullmatch(r"[0-9a-f]{40}", commit)) or r.get("SymlinkFile"):
            ignores += 1
            continue
        secret = str(r.get("Secret") or "").replace("\r\n", "\n")
        if secret == "REDACTED" or secret.endswith("..."):
            raise ErreurConversion("sortie masquée par --redact : relancer Betterleaks sans, la conversion masque elle-même")
        debut = _entier(r.get("StartLine"))
        regle = str(r.get("RuleID") or "inconnue")[:100]
        res.append(_Resultat(
            regle=regle,
            fichier=fichier,
            debut=debut,
            fin=max(debut, _entier(r.get("EndLine"), debut)),
            secret=secret,
            match=str(r.get("Match") or "").replace("\r\n", "\n"),
            commit=commit if historique else None,
            confiance=_confiance_resultat(r, regle),
        ))
    return res, ignores


def _localiser(lignes, debut, fin, secret):
    """Lignes où le secret figure vraiment, près de celles que donne l'outil."""
    tete = secret.split("\n")[0]
    if not tete:
        return None
    for i in range(max(1, debut - 2), min(len(lignes), fin + 2) + 1):
        if tete in lignes[i - 1]:
            return i, min(len(lignes), i + secret.count("\n"))
    return None


def _extrait_controle(extrait, lignes, debut, fin, tous_secrets):
    """L'extrait est-il probant, retrouvable dans les lignes, et sans secret ?"""
    if not extrait or _significatif(extrait) < constats.EXTRAIT_MIN or extrait.count(MASQUE) > constats.MASQUES_MAX:
        return False
    if any(len(s) >= 4 and s in extrait for s in tous_secrets):
        return False
    return constats.extrait_present(extrait, "\n".join(lignes[debut - 1 : fin]))


def _preuve_arbre(depot, commit, r, secrets_du_fichier, tous_secrets):
    """Preuve de code pour un secret du commit relu ; à défaut d'extrait sûr et probant,
    preuve d'historique au commit relu, sans extrait."""
    repli = {"type": "historique", "commit": commit, "fichier": r.fichier, "lignes": [r.debut, r.fin]}
    lignes = _lignes_du_depot(depot, r.fichier)
    if not lignes:
        return repli
    trouve = _localiser(lignes, r.debut, r.fin, r.secret) if r.secret else None
    debut, fin = trouve or (min(r.debut, len(lignes)), min(r.fin, len(lignes)))
    for d, f in ((debut, fin), (max(1, debut - 1), min(len(lignes), fin + 1))):
        texte = "\n".join(lignes[d - 1 : f])
        texte = masquer(texte, secrets_du_fichier) if trouve else masquer_jetons(masquer(texte, secrets_du_fichier))
        candidats = [texte]
        if len(texte) > EXTRAIT_LONG:  # code minifié, longue clé : la ligne du secret, ou un morceau
            ligne = next((l for l in texte.split("\n") if MASQUE in l), texte.split("\n")[0])
            candidats.insert(0, _fenetre(ligne))
        for extrait in candidats:
            if _extrait_controle(extrait, lignes, d, f, tous_secrets):
                return {"type": "code", "fichier": r.fichier, "lignes": [d, f], "extrait": extrait}
    return repli


def _preuve_historique(r, tous_secrets):
    p = {"type": "historique", "commit": r.commit, "fichier": r.fichier, "lignes": [r.debut, r.fin]}
    if r.secret and r.secret in r.match:
        extrait = masquer(r.match, tous_secrets)
        if len(extrait) > EXTRAIT_LONG:
            extrait = _fenetre(next((l for l in extrait.split("\n") if MASQUE in l), extrait))
        if _significatif(extrait) >= constats.EXTRAIT_MIN and not any(len(s) >= 4 and s in extrait for s in tous_secrets):
            p["extrait"] = extrait
    return p


def _perimetre_secrets(arbre, historique, contexte, ignores):
    verifie, non_verifie = [], []
    if arbre is not None:
        verifie.append("fichiers du dépôt au commit relu, hors liens symboliques, règles Betterleaks par défaut et extension de Raton")
    else:
        non_verifie.append({"element": "fichiers du dépôt au commit relu", "motif": "analyse de l'arbre non lancée"})
    if historique is not None:
        n = contexte.get("commits")
        verifie.append(f"historique git jusqu'au commit relu ({n} commits)" if n else "historique git jusqu'au commit relu")
        if contexte.get("historique_complet") is False:
            non_verifie.append({"element": "historique antérieur au clone", "motif": "clone superficiel"})
        non_verifie.append({"element": "branches qui ne mènent pas au commit relu", "motif": "seul l'historique du commit relu est parcouru"})
    else:
        non_verifie.append({"element": "historique git", "motif": "analyse de l'historique non lancée"})
    non_verifie += [
        {"element": "secrets sans motif reconnaissable : mot de passe court, valeur sans préfixe", "motif": "détection par motifs et entropie"},
        {"element": "fichiers de plus de 10 Mo, archives imbriquées au-delà de deux niveaux", "motif": "ignorés par la configuration de Raton"},
        {"element": "validité des secrets trouvés", "motif": "aucun appel réseau : la revue ne les essaie pas"},
        {"element": "secrets des dépendances et de l'image construite", "motif": "seul le dépôt est analysé"},
    ]
    if ignores:
        non_verifie.append({"element": f"{ignores} résultat(s) de Betterleaks inexploitables", "motif": "chemin hors du dépôt, lien symbolique ou commit illisible"})
    return {"verifie": verifie, "non_verifie": non_verifie}


def rapport_betterleaks(depot, commit, version, arbre=None, historique=None, date=None, contexte=None, racines=()):
    """Rapport « secrets » depuis les sorties JSON de Betterleaks 1.x (non masquées) sur
    l'arbre du commit relu et sur son historique. Un secret, quel que soit le nombre
    d'endroits où il figure, fait un constat. Les demandes d'ignorer faites à Betterleaks
    s'y ajoutent. Les champs lus sont ceux de gitleaks, que Betterleaks 1.x a gardés."""
    if arbre is None and historique is None:
        raise ErreurConversion("ni l'arbre ni l'historique : rien à convertir")
    depot, contexte = Path(depot), contexte or {}
    racines = [str(Path(r).resolve()) for r in racines] + [str(r) for r in racines] + [str(depot.resolve()), str(depot)]
    r_arbre, ign_a = _resultats(arbre, racines, historique=False)
    r_hist, ign_h = _resultats(historique, racines, historique=True)
    tous = r_arbre + r_hist
    tous_secrets = {r.secret for r in tous if r.secret}
    par_fichier = {}
    for r in r_arbre:
        par_fichier.setdefault(r.fichier, set()).add(r.secret)

    groupes = {}
    for r in tous:
        cle = ("s", r.secret) if r.secret else ("l", r.regle, r.fichier, r.debut, r.commit)
        groupes.setdefault(cle, []).append(r)

    liste = []
    for membres in groupes.values():
        present = [r for r in membres if r.commit is None]
        passe = [r for r in membres if r.commit is not None]
        confiance = max((r.confiance for r in membres), key=_RANG_CONFIANCE.get)
        # Le titre nomme la règle la plus sûre ; à égalité, celle d'un fournisseur, puis
        # celle de Betterleaks plutôt que celle de l'extension de Raton.
        sure = {}
        for r in membres:
            sure[r.regle] = max(sure.get(r.regle, 0), _RANG_CONFIANCE[r.confiance])
        regles = sorted(sure, key=lambda x: (-sure[x], x in REGLES_GENERIQUES, x.startswith("raton-"), x))
        preuves, vues = [], set()
        for r in present:
            p = _preuve_arbre(depot, commit, r, par_fichier.get(r.fichier, set()), tous_secrets)
            cle_p = (p["fichier"], tuple(p["lignes"]))
            if cle_p not in vues:
                vues.add(cle_p)
                preuves.append(p)
        for r in sorted(passe, key=lambda r: (r.fichier, r.commit, r.debut)):
            cle_p = (r.commit, r.fichier)
            if cle_p not in vues:
                vues.add(cle_p)
                preuves.append(_preuve_historique(r, tous_secrets))
        total = len(preuves)
        preuves = preuves[:PREUVES_MAX]
        fichiers = sorted({r.fichier for r in (present or passe)})
        endroits = ", ".join(fichiers[:5]) + (" …" if len(fichiers) > 5 else "")
        if present:
            titre = f"Secret dans le code (règle Betterleaks {regles[0]})"
            description = (
                f"Betterleaks a trouvé un secret dans {endroits}. Il figure au commit relu : il partirait en production "
                "avec l'application, et toute personne qui a accès au dépôt peut le lire. Le changer, le retirer du "
                "code, puis le fournir par une variable d'environnement ou un fichier monté."
            )
            if passe:
                description += " Il figure aussi dans l'historique git."
        else:
            premier = min(passe, key=lambda r: (r.fichier, r.commit))
            titre = f"Secret encore lisible dans l'historique git (règle Betterleaks {regles[0]})"
            description = (
                f"Betterleaks a trouvé un secret dans l'historique git ({endroits}, commit {premier.commit[:12]}). Il n'est "
                "plus dans le code au commit relu, mais toute personne qui a accès au dépôt peut encore le lire. Le "
                "considérer comme compromis et le changer : le retirer de l'historique ne suffit pas."
            )
        if total > PREUVES_MAX:
            description += f" {total} emplacements, les {PREUVES_MAX} premiers cités."
        if confiance == "faible":
            description += (" Betterleaks lui donne une confiance faible (règle générique, fichier de test ou de "
                            "documentation, valeur d'exemple) : à confirmer par un humain.")
        liste.append((0 if present else 1, fichiers[0], {
            "categorie": "secret_expose",
            "severite": "haute",
            "confiance": confiance,
            "titre": titre[:200],
            "description": description[:2000],
            "regle": f"betterleaks:{regles[0]}"[:200],
            "cwe": "CWE-798",
            "preuves": preuves,
        }))
    trouves = [c for _, _, c in sorted(liste, key=lambda t: (t[0], t[1]))] + suppressions(depot, "betterleaks")
    for i, c in enumerate(trouves, 1):
        c["id"] = f"R{i:02d}"
    rapport = {
        "format": "raton/rapport/v0",
        "controle": "secrets",
        "producteur": {"type": "outil", "nom": "betterleaks", "version": str(version)[:100]},
        "commit": commit,
        "date": date or maintenant(),
        "perimetre": _perimetre_secrets(arbre, historique, contexte, ign_a + ign_h),
        "constats": [{"id": c.pop("id"), **c} for c in trouves],
    }
    _sans_secret(rapport, tous_secrets)
    return rapport


def _sans_secret(doc, secrets):
    """Dernier filet : aucun secret de 8 caractères ou plus ne doit figurer dans le texte."""
    texte = json.dumps(doc, ensure_ascii=False)
    longs = [s for s in secrets if len(s) >= 8]
    if any(s in texte or json.dumps(s, ensure_ascii=False)[1:-1] in texte for s in longs):
        raise ErreurConversion("un secret apparaîtrait dans la sortie : conversion refusée")


CHAMPS_BRUTS = ("RuleID", "Description", "File", "StartLine", "EndLine", "StartColumn", "EndColumn",
                "Match", "Secret", "Commit", "Entropy", "Date", "Tags", "Fingerprint")


def brut_masque(brut, secrets):
    """Sortie de Betterleaks à conserver : valeurs masquées, sans l'identité des auteurs de
    commits ni leurs messages (minimisation : le commit suffit à les retrouver)."""
    res = []
    for r in brut or []:
        if not isinstance(r, dict):
            continue
        e = {k: r[k] for k in CHAMPS_BRUTS if k in r}
        secret = str(r.get("Secret") or "")
        e["Secret"] = MASQUE
        match = str(r.get("Match") or "")
        e["Match"] = masquer(match, secrets) if secret and secret in match else MASQUE
        res.append(e)
    _sans_secret(res, secrets)
    return res


# --- Exécution des outils -------------------------------------------------------


def maintenant():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _environnement(travail):
    """Environnement des outils : rien de celui du job, donc aucun jeton (CI_JOB_TOKEN…),
    et aucune configuration git ou d'outil venue d'ailleurs."""
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(travail),
        "TMPDIR": str(travail),
        "LANG": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
    }


def _borner(taille_max, memoire_max):
    """Appelée dans le processus de l'outil, avant lui : bornes que le système lui impose."""
    for limite, valeur in ((resource.RLIMIT_FSIZE, taille_max), (resource.RLIMIT_AS, memoire_max)):
        if valeur:
            plafond = resource.getrlimit(limite)[1]
            valeur = valeur if plafond == resource.RLIM_INFINITY else min(valeur, plafond)
            resource.setrlimit(limite, (valeur, valeur))


def _executer(argv, travail, delai=DELAI_OUTIL, sortie=None, taille_max=None, memoire_max=None):
    """Lance un outil. Avec `sortie`, sa sortie standard va dans ce fichier. `taille_max` borne
    alors chaque fichier qu'il écrit, erreurs comprises, et `memoire_max` sa mémoire, en octets."""
    argv = [str(a) for a in argv]
    commun = {"cwd": travail, "env": _environnement(travail), "stdin": subprocess.DEVNULL, "timeout": delai, "check": False}
    if sortie is None:
        return subprocess.run(argv, capture_output=True, **commun)
    erreurs = Path(f"{sortie}.erreurs")
    with open(sortie, "wb") as s, open(erreurs, "wb") as e:
        res = subprocess.run(argv, stdout=s, stderr=e, preexec_fn=lambda: _borner(taille_max, memoire_max), **commun)
    with open(erreurs, "rb") as e:
        res.stderr = e.read(TAILLE_TEXTE_MAX)
    return res


def _erreur_lancement(quoi, erreur):
    """Motif d'échec d'un outil qui n'a pas rendu la main ou n'a pas démarré (exécutable
    corrompu, autre architecture)."""
    if isinstance(erreur, subprocess.TimeoutExpired):
        return f"{quoi} : délai de {erreur.timeout:g} s dépassé"
    return f"{quoi} : ne démarre pas ({erreur.strerror or type(erreur).__name__})"


def _erreur_outil(res):
    texte = (res.stderr or b"").decode("utf-8", errors="replace").strip().splitlines()[-3:]
    return masquer_jetons(" / ".join(texte))[:300] or f"code de sortie {res.returncode}"


def _version(exe, travail, argv=("version",)):
    """Version de l'outil, lue sur sa sortie standard, sinon sur sa sortie d'erreur."""
    try:
        res = _executer([exe, *argv], travail, delai=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for flux in (res.stdout, res.stderr):
        m = re.search(r"v?(\d+\.\d+\.\d+[0-9A-Za-z.+-]*)", (flux or b"").decode("utf-8", errors="replace"))
        if m:
            return m.group(1)
    return None


def _charger_json(chemin):
    if not chemin.exists() or chemin.stat().st_size == 0:
        return []
    if chemin.stat().st_size > TAILLE_SORTIE_MAX:
        raise ErreurConversion(f"sortie de plus de {TAILLE_SORTIE_MAX // 1_000_000} Mo")
    contenu = json.loads(chemin.read_text(encoding="utf-8"))
    if not isinstance(contenu, list):
        raise ErreurConversion("sortie JSON inattendue : une liste de résultats était attendue")
    return contenu


@dataclass
class Resultat:
    controle: str
    statut: str
    motif: str | None = None
    outil: dict | None = None
    rapport: dict | None = None
    bruts: dict = field(default_factory=dict)  # nom de fichier → contenu
    sbom: dict | None = None  # SBOM CycloneDX, valeurs secrètes masquées


def secrets_betterleaks(depot, commit, travail, contexte):
    """Contrôle des secrets : Betterleaks sur une copie de l'arbre, puis sur un miroir de
    l'historique, avec ses règles par défaut. La copie ne contient pas les fichiers
    d'exceptions, que Betterleaks lirait quelles que soient ses options ; le miroir n'a pas
    d'arbre de travail. L'option --ignore-gitleaks-allow fait ignorer les marqueurs
    gitleaks:allow et betterleaks:allow, dans l'arbre comme dans l'historique. --config donne
    l'extension de Raton, qui garde les règles par défaut : la configuration du dépôt n'est
    pas lue, ni aucune variable d'environnement."""
    exe = shutil.which("betterleaks")
    if not exe:
        return Resultat("secrets", "echec", "betterleaks introuvable dans l'image")
    if not shutil.which("git"):
        return Resultat("secrets", "echec", "git introuvable dans l'image")
    version = _version(exe, travail) or "inconnue"
    outil = {"nom": "betterleaks", "version": version}
    copie, miroir, vide = travail / "arbre", travail / "historique.git", travail / "vide"
    vide.mkdir()
    try:
        copier_arbre(depot, copie, a_retirer("betterleaks"))
    except ErreurFormat as e:
        return Resultat("secrets", "echec", str(e), outil)
    try:
        clone = _executer(["git", "clone", "--mirror", "--quiet", Path(depot).resolve(), miroir], travail, delai=600)
    except (OSError, subprocess.TimeoutExpired) as e:
        return Resultat("secrets", "echec", _erreur_lancement("copie de l'historique", e), outil)
    if clone.returncode != 0:
        return Resultat("secrets", "echec", f"copie de l'historique impossible : {_erreur_outil(clone)}", outil)
    # Validation des secrets auprès des fournisseurs : désactivée par défaut dans Betterleaks 1.x,
    # et sans objet ici, le job d'analyse n'ayant pas de réseau hors GitLab.
    commun = [
        "--config", REGLES / "betterleaks.toml",
        "--gitleaks-ignore-path", vide, MARQUEURS_SUPPRESSION["betterleaks"][1],
        "--report-format", "json", "--exit-code", "0", "--no-banner", "--no-color", "--log-level", "warn",
        "--max-target-megabytes", "10", "--max-decode-depth", "2", "--max-archive-depth", "2",
    ]
    sorties = {"arbre": travail / "betterleaks-arbre.json", "historique": travail / "betterleaks-historique.json"}
    for nom, argv in (
        ("arbre", [exe, "dir", copie, *commun, "--report-path", sorties["arbre"]]),
        ("historique", [exe, "git", miroir, f"--log-opts={commit}", *commun, "--report-path", sorties["historique"]]),
    ):
        try:
            res = _executer(argv, vide)
        except (OSError, subprocess.TimeoutExpired) as e:
            return Resultat("secrets", "echec", _erreur_lancement(f"betterleaks ({nom})", e), outil)
        if res.returncode != 0:
            return Resultat("secrets", "echec", f"betterleaks ({nom}) : {_erreur_outil(res)}", outil)
    try:
        arbre, historique = _charger_json(sorties["arbre"]), _charger_json(sorties["historique"])
        rapport = rapport_betterleaks(depot, commit, version, arbre, historique, contexte=contexte, racines=[copie])
        secrets_vus = _secrets_vus(arbre + historique)
        bruts = {
            "betterleaks-arbre.json": brut_masque(arbre, secrets_vus),
            "betterleaks-historique.json": brut_masque(historique, secrets_vus),
        }
    except (ErreurConversion, ValueError) as e:
        return Resultat("secrets", "echec", f"conversion : {e}", outil)
    contexte["secrets_connus"] = secrets_vus  # en mémoire seulement : les outils suivants les masquent
    return Resultat("secrets", "fait", None, outil, rapport, bruts)


def _secrets_vus(resultats):
    return {str(r.get("Secret") or "") for r in resultats if isinstance(r, dict)} - {""}


def _charger_objet_json(chemin, maximum=None):
    maximum = maximum or TAILLE_SORTIE_MAX
    if not chemin.exists() or chemin.stat().st_size == 0:
        raise ErreurConversion(f"{chemin.name} absent ou vide")
    if chemin.stat().st_size > maximum:
        raise ErreurConversion(f"sortie de plus de {maximum // 1_000_000} Mo")
    # Opengrep recopie les octets du dépôt : un fichier en latin-1 ne doit pas faire perdre l'analyse.
    contenu = json.loads(chemin.read_text(encoding="utf-8", errors="replace"))
    if not isinstance(contenu, dict):
        raise ErreurConversion(f"{chemin.name} : un objet JSON était attendu")
    return contenu


# Dans un texte JSON, un guillemet est toujours précédé d'une barre : ce motif ne trouve que la clé.
_LIGNES_JSON = re.compile(rb'"lines":\s?"((?:[^"\\]++|\\.)*+)"', re.S)


def lire_sortie_opengrep(chemin: Path) -> dict:
    """La sortie JSON d'Opengrep sans ses lignes géantes. Il y recopie en entier chaque ligne d'un
    résultat : pour un paquet JavaScript d'une ligne, la taille du fichier à chaque fois."""
    if not chemin.exists() or chemin.stat().st_size == 0:
        raise ErreurConversion(f"{chemin.name} absent ou vide")
    morceaux, position = [], 0
    with open(chemin, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as contenu:
        for m in _LIGNES_JSON.finditer(contenu):
            if m.end(1) - m.start(1) > LIGNES_GARDEES:
                morceaux += [contenu[position:m.start()], b'"lines":"","lignes_coupees":true']
                position = m.end()
        if sum(map(len, morceaux)) + len(contenu) - position > TAILLE_SORTIE_OPENGREP_MAX:
            raise ErreurConversion(f"sortie de plus de {TAILLE_SORTIE_OPENGREP_MAX // 1_000_000} Mo")
        morceaux.append(contenu[position:])
    # Opengrep recopie les octets du dépôt : un fichier en latin-1 ne doit pas faire perdre l'analyse.
    sortie = json.loads(b"".join(morceaux).decode("utf-8", errors="replace"))
    if not isinstance(sortie, dict):
        raise ErreurConversion(f"{chemin.name} : un objet JSON était attendu")
    return sortie


def chaine_trivy(depot, commit, travail, contexte):
    """Chaîne d'approvisionnement, failles connues : Trivy sur une copie de l'arbre sans les
    dépendances installées, avec la base téléchargée à la préparation et sans réseau. Trivy
    part d'un répertoire vide, avec --config "" et --ignorefile "" : il ne lit ni la
    configuration ni la liste d'exceptions du dépôt, ni aucune variable TRIVY_*. Le SBOM
    CycloneDX est tiré de la même sortie par « trivy convert »."""
    exe = shutil.which("trivy")
    if not exe:
        return Resultat("chaine_approvisionnement", "echec", "trivy introuvable dans l'image", {"nom": "trivy", "version": "inconnue"})
    outil = {"nom": "trivy", "version": _version(exe, travail) or "inconnue"}
    bases = contexte.get("bases")
    if not bases or not (Path(bases) / "trivy").is_dir():
        return Resultat("chaine_approvisionnement", "echec", "base de Trivy absente : la préparation n'a pas fourni bases/trivy", outil)
    copie, vide = travail / "arbre", travail / "vide"
    vide.mkdir()
    try:
        ecartes = copier_arbre(depot, copie, sans_dependances=True)
    except ErreurFormat as e:
        return Resultat("chaine_approvisionnement", "echec", str(e), outil)
    json_trivy, sbom = travail / "trivy.json", travail / "sbom.cdx.json"
    sans_config = ["--config", "", "--ignorefile", ""]
    for nom, argv in (
        ("fs", [exe, "fs", copie, "--scanners", "vuln", "--pkg-types", "library", "--include-dev-deps",
                "--list-all-pkgs", "--offline-scan", "--skip-db-update", "--skip-java-db-update",
                "--cache-dir", Path(bases).resolve() / "trivy", "--skip-version-check", "--disable-telemetry",
                *sans_config, "--format", "json", "--output", json_trivy]),
        ("convert", [exe, "convert", *sans_config, "--format", "cyclonedx", "--output", sbom, json_trivy]),
    ):
        try:
            res = _executer(argv, vide)
        except (OSError, subprocess.TimeoutExpired) as e:
            return Resultat("chaine_approvisionnement", "echec", _erreur_lancement(f"trivy {nom}", e), outil)
        if res.returncode != 0:
            return Resultat("chaine_approvisionnement", "echec", f"trivy {nom} : {_erreur_outil(res)}", outil)
    try:
        sortie = _charger_objet_json(json_trivy)
        rapport = convertisseur_trivy.rapport_trivy(
            depot, commit, outil["version"], sortie, base=_date_metadata(Path(bases) / "trivy" / "db" / "metadata.json"),
            racines=[copie],
            supplementaires=suppressions(depot, "trivy", marqueurs=False),
            non_verifies=[(d, dependances.ECARTE) for d in ecartes])
        bom = convertisseur_trivy.brut_trivy(_charger_objet_json(sbom))
    except Exception as e:  # noqa: BLE001 — une sortie inattendue (mise à jour de Trivy) ne doit pas empêcher le manifeste
        return Resultat("chaine_approvisionnement", "echec", f"conversion : {masquer_jetons(str(e))[:300]}", outil)
    return Resultat("chaine_approvisionnement", "fait", None, outil, rapport,
                    {"trivy.json": convertisseur_trivy.brut_trivy(sortie)}, bom)


def chaine_raton(depot, commit, travail, contexte):
    """Chaîne d'approvisionnement, règles de Raton : lockfiles, sources hors des registres
    admis, scripts d'installation. Lecture seule des fichiers du dépôt, aucun outil lancé."""
    outil = {"nom": "raton", "version": dependances.VERSION_RATON}
    try:
        rapport = dependances.rapport_raton(depot, commit, contexte["registres"])
    except Exception as e:  # noqa: BLE001 — un échec de Raton ne doit pas passer pour une absence de constat
        return Resultat("chaine_approvisionnement", "echec", f"règles de Raton : {masquer_jetons(str(e))[:300]}", outil)
    return Resultat("chaine_approvisionnement", "fait", None, outil, rapport)


# osv-scanner 2.7.1 (cmd/osv-scanner/internal/cmd/run.go) : 0 rien trouvé, 1 résultat trouvé,
# 127 une erreur journalisée ; la sortie est écrite dans les trois cas. 128 (aucun paquet)
# n'arrive pas avec --allow-no-lockfiles ; 129 (API) et 130 (configuration) sont des échecs.
CODES_OSV = (0, 1, 127)
# Journalisée par osv-scalibr quand la base d'un écosystème manque ou est illisible : il
# continue avec les autres écosystèmes. osv-scanner la répète dans le bilan de l'extraction.
# Reconnue au début de la ligne seulement : la suite peut citer un chemin choisi par l'auteur.
BILAN_OSV = "Error during extraction: (extracting as "
BASE_OSV_ILLISIBLE = re.compile(re.escape(BILAN_OSV) + r"vulnmatch/osvlocal\) could not load db for (\S+) ecosystem: "
                                r"|could not load db for (\S+) ecosystem: ")
# Bilan de plusieurs fichiers : l'en-tête seul, puis une ligne par fichier, en retrait.
EN_TETE_BILAN_OSV = re.compile(re.escape(BILAN_OSV) + r"[^()\s]+\)\s*")
ERREURS_OSV_CITEES = 3
FICHIERS_DECLARES_MAX = 20  # par motif, au-delà : une ligne qui compte


def _declarer(fichiers: Sequence[str], motif: str) -> list[tuple[str, str]]:
    """(élément, motif) non vérifiés pour ces fichiers, en nombre borné."""
    declares = [(f, motif) for f in fichiers[:FICHIERS_DECLARES_MAX]]
    if len(fichiers) > FICHIERS_DECLARES_MAX:
        declares.append((f"{len(fichiers) - FICHIERS_DECLARES_MAX} autre(s) fichier(s)", motif))
    return declares


def _lockfiles(copie: Path) -> list[tuple[str, str]]:
    """Remplace dans la copie chaque lockfile par la liste de ce que son gestionnaire installe. Lu tel
    quel, osv-scanner croit le nom et la version annoncés, que le gestionnaire ne vérifie pas toujours,
    et ne compare pas une entrée au `resolved` ou à la clé inattendus.

    osv-scanner ignore aussi package-lock.json, sans le dire, dès qu'un npm-shrinkwrap.json existe à
    côté. npm ne tient pas compte d'un npm-shrinkwrap.json vide : il est retiré de la copie. Un dossier
    de ce nom est laissé, et déclaré. Renvoie des (élément, motif) non vérifiés."""
    vides, masques, illisibles = [], [], []
    for racine, reps, fichiers in os.walk(copie):
        reps.sort()
        for nom in sorted(fichiers):
            chemin = Path(racine) / nom
            if _ecrivain(nom) and chemin.stat().st_size and not _lister_paquets(chemin):
                illisibles.append(chemin.relative_to(copie).as_posix())
        if "package-lock.json" not in fichiers:
            continue
        rel, voisin = Path(racine).relative_to(copie), Path(racine) / "npm-shrinkwrap.json"
        if voisin.is_dir():
            masques.append((rel / "package-lock.json").as_posix())
        elif voisin.is_file() and voisin.stat().st_size == 0:
            voisin.unlink()
            vides.append((rel / voisin.name).as_posix())
    return (_declarer(vides, "vide : retiré de la copie analysée, sinon osv-scanner ignorerait le package-lock.json "
                             "voisin, que npm installe")
            + _declarer(masques, "non comparé : osv-scanner l'ignore à cause du dossier npm-shrinkwrap.json placé à côté")
            + _declarer(illisibles, "Raton n'a pas pu le lire : donné tel quel à osv-scanner, qui peut ne pas y voir ce qui "
                                    "est installé"))


def _lister_paquets(chemin: Path) -> bool:
    """Remplace un lockfile, dans la copie, par la liste de ce qu'il installe. Faux si Raton ne sait pas
    le lire. Les noms et les versions viennent du dépôt : un nom qu'aucun registre n'accepte est retiré
    (la règle raton:lockfile-trompeur le signale), une version inattendue est vidée."""
    inv = Inventaire()
    lecteur = dependances_npm if dependances_npm.reconnait(chemin.name) else dependances_python
    try:
        if chemin.stat().st_size > dependances.TAILLE_FICHIER_MAX:
            return False
        lecteur.lire(chemin.name, chemin.read_bytes().decode("utf-8").removeprefix("\ufeff"), inv)
    except Exception:  # noqa: BLE001 — un fichier piégé ne doit pas faire tomber le contrôle
        return False
    paquets = dict.fromkeys((nom, version if VERSION_LISTEE.fullmatch(version) else "") for v in inv.verrous
                            for p in v.paquets for nom, version in p.installes if lecteur.NOM_REGISTRE.fullmatch(nom))
    chemin.write_text(_ecrivain(chemin.name)(paquets), encoding="utf-8")
    return True


VERSION_LISTEE = re.compile(r"[\w.+!-]{0,256}", re.A)


def _ecrivain(nom: str):
    """Fonction qui écrit une liste de paquets dans le format qu'osv-scanner attend sous ce nom ; None
    si ce n'est pas un lockfile qu'il lit et que Raton relit."""
    if nom in dependances_npm.VERROUS_NPM:
        # Sous node_modules et sans `resolved`, osv-scanner prend l'entrée pour un paquet du registre.
        return lambda paquets: json.dumps({"lockfileVersion": 3, "packages": {
            f"node_modules/{i}": {"name": n, "version": v} for i, (n, v) in enumerate(paquets)}})
    if nom == "yarn.lock":
        return lambda paquets: "\n".join(f'"{n}@{v}":\n  version "{v}"\n' for n, v in paquets)
    if nom == "pnpm-lock.yaml":  # JSON est du YAML ; sans version, osv-scanner écarterait l'entrée
        return lambda paquets: json.dumps({"lockfileVersion": "9.0", "packages": {
            f"{n}@{v}": {"name": n, "version": v} for n, v in ((n, v or "0.0.0") for n, v in paquets)}})
    if nom in ("uv.lock", "poetry.lock"):
        return lambda paquets: "\n".join(f'[[package]]\nname = "{n}"\nversion = "{v}"\n' for n, v in paquets)
    if re.fullmatch(r"pylock(?:\..+)?\.toml", nom):
        return lambda paquets: "\n".join(['lock-version = "1.0"\n', *(
            f'[[packages]]\nname = "{n}"\nversion = "{v}"\n' for n, v in paquets)])
    return None


def _erreurs_osv(stderr: bytes, copie: Path) -> tuple[str | None, list[tuple[str, str]]]:
    """Lecture des erreurs journalisées par osv-scanner. Renvoie l'écosystème de Raton dont la
    base est illisible (ou None), et les (élément, motif) non vérifiés : chaque fichier non lu
    par son chemin, et les autres lignes, masquées."""
    prefixe = str(copie).lstrip("/") + "/"  # osv-scanner écrit ses chemins sans la barre initiale
    non_lus, autres = {}, []
    lignes = [l for l in stderr.decode("utf-8", errors="replace").splitlines() if l.strip()]
    for ligne, suivante in zip(lignes, [*lignes[1:], ""]):
        if m := BASE_OSV_ILLISIBLE.match(ligne):
            eco = m.group(1) or m.group(2)
            if eco in bases_osv.ECOSYSTEMES_OSV:
                return eco, []
            continue  # écosystème sans base : le convertisseur déclare ses paquets non vérifiés
        if EN_TETE_BILAN_OSV.fullmatch(ligne) and suivante.startswith("\t"):
            continue
        reste = ligne.partition(prefixe)[2]
        # Un chemin peut contenir « : » : seul un fichier de la copie est retenu.
        fins = [m.start() for m in re.finditer(": ", reste[:CHEMIN_MAX]) if _est_un_fichier(copie / reste[:m.start()])]
        for fin in fins:
            message = " ".join(masquer_jetons(reste[fins[-1] + 2:]).split())
            non_lus.setdefault(reste[:fin], _couper(f"non lu par osv-scanner : {message}", 200))
        if not fins:
            autres.append(" ".join(ligne.replace(f"/{prefixe}", "").replace(prefixe, "").split()))
    declares = sorted(non_lus.items())[:FICHIERS_DECLARES_MAX]
    if len(non_lus) > FICHIERS_DECLARES_MAX:
        declares.append((f"{len(non_lus) - FICHIERS_DECLARES_MAX} autre(s) fichier(s)", "non lus par osv-scanner"))
    if autres:
        texte = masquer_jetons(" / ".join(autres[:ERREURS_OSV_CITEES]))
        declares.append((_couper(f"erreurs signalées par osv-scanner : {texte}", 200),
                         "des fichiers ont pu ne pas être lus"))
    return None, declares


def _est_un_fichier(chemin: Path) -> bool:
    try:
        return chemin.is_file()
    except (OSError, ValueError):  # nom trop long, octet nul
        return False


def chaine_osv(depot, commit, travail, contexte):
    """Chaîne d'approvisionnement, paquets malveillants connus : osv-scanner sur une copie de
    l'arbre sans les dépendances installées, avec les bases d'OSV de la préparation et sans
    réseau (--offline). Il part d'un répertoire vide, sans aucune variable du job ; --config
    donne un fichier vide, qui remplace les osv-scanner.toml du dépôt. Seuls les signalements
    MAL- entrent dans le rapport (décision 27) ; les failles restent dans la sortie brute."""
    controle = "chaine_approvisionnement"
    exe = shutil.which("osv-scanner")
    if not exe:
        return Resultat(controle, "echec", "osv-scanner introuvable dans l'image", {"nom": "osv-scanner", "version": "inconnue"})
    outil = {"nom": "osv-scanner", "version": _version(exe, travail, ("--version",)) or "inconnue"}
    rep = Path(contexte["bases"]) / "osv" if contexte.get("bases") else None
    dates = []
    for eco in bases_osv.ECOSYSTEMES_OSV:
        chemin = bases_osv.chemin_base(rep, eco) if rep else None
        if chemin is None or not chemin.is_file():
            return Resultat(controle, "echec", f"base OSV absente : la préparation n'a pas fourni "
                                               f"bases/osv/osv-scalibr/{eco}/all.zip", outil)
        try:
            dates.append(bases_osv.date_base(chemin))
        except bases_osv.ErreurBaseOsv as e:
            return Resultat(controle, "echec", f"base OSV illisible : {masquer_jetons(str(e))[:300]}", outil)
    base = min(dates, key=bases_osv._instant)  # la plus ancienne des bases
    age_max = contexte["age_base_osv"]
    if bases_osv._instant(maintenant()) - bases_osv._instant(base) > dt.timedelta(days=age_max):
        return Resultat(controle, "echec", f"base OSV du {base}, vieille de plus de {age_max} jour(s) : renouveler la copie de "
                                           "JFrog, voir docs/controles.md", outil)
    copie, vide, config, json_osv = travail / "arbre", travail / "vide", travail / "osv-scanner.toml", travail / "osv-scanner.json"
    vide.mkdir()
    config.write_text("", encoding="utf-8")
    try:
        ecartes = copier_arbre(depot, copie, sans_dependances=True)
    except ErreurFormat as e:
        return Resultat(controle, "echec", str(e), outil)
    non_verifies = [(d, dependances.ECARTE) for d in ecartes] + _lockfiles(copie)
    argv = [exe, "scan", "source", "-r", "--offline", "--local-db-path", rep.resolve(), "--no-ignore",
            "--config", config, "--no-call-analysis=all", "--all-vulns", "--all-packages", "--allow-no-lockfiles",
            "--verbosity", "error", "--format", "json", "--output-file", json_osv, copie]
    try:
        res = _executer(argv, vide)
    except (OSError, subprocess.TimeoutExpired) as e:
        return Resultat(controle, "echec", _erreur_lancement("osv-scanner", e), outil)
    if res.returncode not in CODES_OSV:
        return Resultat(controle, "echec", f"osv-scanner : {_erreur_outil(res)}", outil)
    base_illisible, erreurs = _erreurs_osv(res.stderr or b"", copie)
    if base_illisible:
        return Resultat(controle, "echec", f"osv-scanner : base {base_illisible} illisible", outil)
    non_verifies += erreurs
    if not json_osv.is_file() or json_osv.stat().st_size == 0:
        return Resultat(controle, "echec", "osv-scanner : aucune sortie", outil)
    try:
        sortie = _charger_objet_json(json_osv, TAILLE_SORTIE_OSV_MAX)
        rapport = convertisseur_osv.rapport_osv(depot, commit, outil["version"], sortie, base=base, racines=[copie],
                                                supplementaires=suppressions(depot, "osv-scanner"),
                                                non_verifies=non_verifies)
        brut = convertisseur_osv.brut_osv(sortie)
    except Exception as e:  # noqa: BLE001 — une sortie inattendue (mise à jour d'osv-scanner) ne doit pas empêcher le manifeste
        return Resultat(controle, "echec", f"conversion : {masquer_jetons(str(e))[:300]}", outil)
    return Resultat(controle, "fait", None, outil, rapport, {"osv-scanner.json": brut})


def _processeurs(quota: Path = Path("/sys/fs/cgroup/cpu.max")) -> int:
    """Processeurs accordés au job. Par défaut, Opengrep compte ceux de la machine."""
    try:
        accorde, periode = quota.read_text().split()
        n = -(-int(accorde) // int(periode))
    except (OSError, ValueError, ZeroDivisionError):  # « max » : sans limite
        n = os.cpu_count() or 1
    return min(max(n, 1), 16)


def _non_lus(attendus, sortie, racines, declares):
    """(élément, motif) des fichiers de code qu'Opengrep n'a pas lus et dont rien n'est dit."""
    connus = {*convertisseur_opengrep.fichiers_lus(sortie, racines),
              *(f for f, _ in (*convertisseur_opengrep.erreurs(sortie, racines)[1], *declares))}
    manquants = [f for f in attendus if f not in connus]
    gros = [f for f in manquants if attendus[f] > constats.TAILLE_FICHIER_MAX]
    return (_declarer(gros, f"plus de {constats.TAILLE_FICHIER_MAX // 1_000_000} Mo : non lu par opengrep")
            + _declarer([f for f in manquants if f not in set(gros)], "non lu par opengrep"))


def _lancer_opengrep(exe, cible, travail, connus, options=(), delai=DELAI_OUTIL):
    """(sortie, None), ou (None, motif de l'échec)."""
    exclusion, resultat = f".{token_hex(16)}", travail / f"opengrep-{cible.name}.json"
    (cible / exclusion).write_text("", encoding="utf-8")
    # --include "*" garde tout, y compris les .min.js, qu'Opengrep saute sinon sans le dire.
    argv = [exe, "scan", "--config", REGLES_PUBLIEES, "--config", REGLES / "opengrep", "--no-rewrite-rule-ids",
            "--disable-nosem", "--semgrepignore-filename", exclusion, "--no-git-ignore", "--include", "*",
            "--taint-intrafile", "--enable-interfile", "--interfile-timeout", "120",
            "--max-target-bytes", constats.TAILLE_FICHIER_MAX, "--timeout", "10",
            "--timeout-threshold", convertisseur_opengrep.SEUIL_DELAIS, "--jobs", _processeurs(), "--json", *options,
            "--output", resultat, cible]
    try:
        res = _executer(argv, travail / "vide", delai)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, _erreur_lancement("opengrep", e)
    if not resultat.is_file() or resultat.stat().st_size == 0:
        return None, "opengrep : " + (_erreur_outil(res) if res.returncode else "aucune sortie")
    try:
        sortie = lire_sortie_opengrep(resultat)
        graves, _ = convertisseur_opengrep.erreurs(sortie, [cible], connus)
    except Exception as e:  # noqa: BLE001 — une sortie inattendue (mise à jour d'Opengrep) ne doit pas empêcher le manifeste
        return None, f"conversion : {masquer_jetons(str(e))[:300]}"
    if graves:
        return None, "opengrep : " + " ; ".join(graves[:3])
    # Un code d'erreur que n'explique aucun fichier de l'application.
    if res.returncode and not any(e.get("level") == "error" for e in sortie["errors"]):
        return None, f"opengrep : {_erreur_outil(res)}"
    return sortie, None


def code_opengrep(depot, commit, travail, contexte):
    """Analyse du code : Opengrep sur une copie de l'arbre sans les dépendances installées, avec
    les règles publiées de l'image et celles de Raton. Il part d'un répertoire vide, sans aucune
    variable du job. --disable-nosem ignore les marqueurs de l'auteur. Un fichier d'exclusion vide,
    au nom tiré au hasard, remplace les .semgrepignore du dépôt et la liste par défaut d'Opengrep,
    qui sauterait vendor/, build/ ou tests/. Les fichiers aux lignes géantes sont analysés à part,
    avec un nombre de résultats borné : s'ils échouent, le reste de l'analyse demeure."""
    exe = shutil.which("opengrep")
    if not exe:
        return Resultat("sast", "echec", "opengrep introuvable dans l'image", {"nom": "opengrep", "version": "inconnue"})
    outil = {"nom": "opengrep", "version": _version(exe, travail, ("--version",)) or "inconnue"}
    if not REGLES_PUBLIEES.is_file():
        return Resultat("sast", "echec", "règles publiées absentes de l'image", outil)
    copie, a_part = travail / "arbre", travail / "a-part"
    racines, connus = [copie, a_part], contexte.get("secrets_connus", ())
    (travail / "vide").mkdir()
    a_part.mkdir()
    try:
        ecartes = copier_arbre(depot, copie, sans_dependances=True)
        attendus, sans_regle = copie_opengrep.code_a_lire(copie)
        alias_non_suivis = copie_opengrep.remplacer_tsconfig(copie)
        geants = copie_opengrep.mettre_a_part(copie, a_part)
    except (ErreurFormat, OSError) as e:
        return Resultat("sast", "echec", f"copie du dépôt : {e}", outil)
    sortie, echec = _lancer_opengrep(exe, copie, travail, connus)
    if echec:
        return Resultat("sast", "echec", echec, outil)
    try:
        non_verifies = [(d, dependances.ECARTE) for d in ecartes]
        if geants:
            au_plus = max(1, TAILLE_LIGNES_MAX // sum(geants.values()))
            autre, echec = _lancer_opengrep(exe, a_part, travail, connus, ("--max-match-per-file", au_plus), DELAI_A_PART)
            seuil = f"ligne de plus de {copie_opengrep.LIGNE_GEANTE // 1000} ko"
            non_verifies += _declarer(sorted(geants), f"{seuil} : non analysé ({echec})"[:200] if echec
                                      else f"{seuil} : analysé à part, sans suivi d'un fichier à l'autre")
            if not echec:
                sortie = {**sortie, "results": sortie["results"] + autre["results"], "errors": sortie["errors"] + autre["errors"],
                          "paths": {"scanned": sortie["paths"]["scanned"] + autre["paths"]["scanned"]}}
        non_verifies += (_non_lus(attendus, sortie, racines, non_verifies) + sans_regle
                         + [d for motif, elements in alias_non_suivis.items() for d in _declarer(elements, motif)])
        rapport = convertisseur_opengrep.rapport_opengrep(
            depot, commit, outil["version"], sortie, racines=racines, supplementaires=suppressions(depot, "opengrep", connus),
            non_verifies=non_verifies, connus=connus)
        brut = convertisseur_opengrep.brut_opengrep(sortie, racines, connus)
    except Exception as e:  # noqa: BLE001 — une sortie inattendue (mise à jour d'Opengrep) ne doit pas empêcher le manifeste
        return Resultat("sast", "echec", f"conversion : {masquer_jetons(str(e))[:300]}", outil)
    return Resultat("sast", "fait", None, outil, rapport, {"opengrep.json": brut})


# --- Palier Kubernetes ----------------------------------------------------------------


@dataclass(frozen=True)
class Deploiement:
    """Ce que les trois outils du palier Kubernetes lisent du dépôt."""
    dockerfiles: tuple[str, ...]
    ecartes: tuple[tuple[str, str], ...]  # (Dockerfile non examiné, motif)
    chart: str | None = None
    helm: str | None = None  # version
    rendu: rendu_helm.Rendu | None = None
    echec: str | None = None  # le chart n'a pas pu être rendu

    def sans_secret(self, texte: str) -> str:
        """Le texte sans jeton, ni secret que le chart aurait recopié du fichier de l'équipe DevOps."""
        return rendu_helm.masquer(masquer_jetons(texte), self.rendu.secrets if self.rendu else ())


def _rendre_chart(depot, contexte, travail):
    chart = rendu_helm.trouver(depot, contexte.get("chart"))
    if chart is None:
        return {}
    if not raton_formats.citable(chart):
        raise rendu_helm.ErreurRendu(f"chart « {rendu_helm.couper(raton_formats.lisible(chart), 100)} » : {raton_formats.NON_CITABLE}")
    exe, valeurs = shutil.which("helm"), contexte.get("valeurs")
    if not exe:
        raise rendu_helm.ErreurRendu("helm introuvable dans l'image")

    def lancer(argv, sortie):
        return _executer([exe, *argv[1:]], travail, DELAI_HELM, sortie, taille_max=rendu_helm.RENDU_MAX, memoire_max=MEMOIRE_HELM)
    version = _version(exe, travail)
    rendu = rendu_helm.rendre(depot, chart, Path(valeurs).resolve() if valeurs else None, contexte["application"], travail, lancer)
    return {"chart": chart, "helm": version, "rendu": rendu}


def _deploiement(depot, contexte) -> Deploiement:
    """Dockerfiles et chart du dépôt, lus et rendus une fois pour les trois outils. Le rendu
    contient les secrets du fichier de l'équipe DevOps : il n'est écrit que dans des répertoires
    temporaires, effacés à la fin."""
    if "deploiement" not in contexte:
        lus, ecartes = dockerfiles.trouver(depot)
        with tempfile.TemporaryDirectory(prefix="raton-helm-") as travail:
            try:
                chart = _rendre_chart(depot, contexte, Path(travail).resolve())
            except rendu_helm.ErreurRendu as e:
                chart = {"echec": str(e)}
            except Exception as e:  # noqa: BLE001 — un chart inattendu ne doit pas empêcher le manifeste
                chart = {"echec": f"lecture du chart : {type(e).__name__}"}  # le message pourrait citer une valeur
        contexte["deploiement"] = Deploiement(tuple(lus), tuple(ecartes), **chart)
    return contexte["deploiement"]


def _lire_dockerfiles(lire, depot, fichiers):
    """lire(depot, fichier) pour chacun ; l'erreur nomme le fichier."""
    res = []
    for f in fichiers:
        if not raton_formats.citable(f):
            raise ErreurConversion(f"Dockerfile « {rendu_helm.couper(raton_formats.lisible(f), 100)} » : {raton_formats.NON_CITABLE}")
        try:
            res.append(lire(depot, f))
        except (dockerfiles.ErreurDockerfile, OSError) as e:
            raise ErreurConversion(f"{f} : {e.strerror if isinstance(e, OSError) else e}") from None
    return tuple(res)


def palier_trivy(depot, commit, travail, contexte):
    """Palier Kubernetes, réglages dangereux : Trivy sur une copie des Dockerfiles et sur les objets
    que donne le chart, un par fichier, sans les demandes d'ignorer. Il part d'un répertoire vide,
    avec ses règles intégrées, sans réseau. Il saute sans le dire un fichier qu'il ne sait pas lire :
    Raton vérifie qu'il les a tous examinés."""
    exe = shutil.which("trivy")
    if not exe:
        return Resultat("palier_kubernetes", "echec", "trivy introuvable dans l'image", {"nom": "trivy", "version": "inconnue"})
    outil = {"nom": "trivy", "version": _version(exe, travail) or "inconnue"}
    d = _deploiement(depot, contexte)
    if d.echec:
        return Resultat("palier_kubernetes", "echec", d.echec, outil)
    vide, json_trivy, connus = travail / "vide", travail / "trivy.json", contexte.get("secrets_connus", ())
    vide.mkdir()
    try:
        _lire_dockerfiles(dockerfiles.lire_texte, depot, d.dockerfiles)
        composition = convertisseur_trivy_config.composer(depot, d.dockerfiles, d.rendu, travail / "a-lire")
        sortie = {}
        if composition.dockerfiles or composition.objets:
            res = _executer([exe, "config", composition.dossier, "--misconfig-scanners", "dockerfile,kubernetes", "--skip-check-update",
                             "--cache-dir", travail / "cache", "--skip-version-check", "--disable-telemetry", "--config", "", "--ignorefile", "",
                             "--format", "json", "--output", json_trivy], vide)
            if res.returncode != 0:
                return Resultat("palier_kubernetes", "echec", f"trivy config : {d.sans_secret(_erreur_outil(res))}", outil)
            sortie = _charger_objet_json(json_trivy)
            if manquants := convertisseur_trivy_config.manquants(sortie, composition):
                return Resultat("palier_kubernetes", "echec", d.sans_secret(f"Trivy n'a pas examiné : {', '.join(manquants)}"), outil)
        rapport = convertisseur_trivy_config.rapport_trivy_config(
            depot, commit, outil["version"], sortie, composition, d.rendu, ignores=d.ecartes,
            supplementaires=suppressions(depot, "trivy", connus, fichiers=False), connus=connus)
        brut = rendu_helm.masquer_rapport(convertisseur_trivy_config.brut_trivy_config(sortie), d.rendu.secrets if d.rendu else (), tout=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        return Resultat("palier_kubernetes", "echec", _erreur_lancement("trivy config", e), outil)
    except Exception as e:  # noqa: BLE001 — une sortie inattendue (mise à jour de Trivy) ne doit pas empêcher le manifeste
        return Resultat("palier_kubernetes", "echec", d.sans_secret(f"conversion : {e}")[:300], outil)
    return Resultat("palier_kubernetes", "fait", None, outil, rapport, {"trivy-reglages.json": brut} if sortie else {})


def palier_hadolint(depot, commit, travail, contexte):
    """Palier Kubernetes, bonnes pratiques des Dockerfiles : hadolint sur une copie de chacun, avec la
    configuration de Raton. --disable-ignore-pragma ignore les marqueurs de l'auteur. Sa mémoire n'est
    pas bornée : il réserve un téraoctet d'adresses à son démarrage, sans s'en servir."""
    exe = shutil.which("hadolint")
    if not exe:
        return Resultat("palier_kubernetes", "echec", "hadolint introuvable dans l'image", {"nom": "hadolint", "version": "inconnue"})
    outil = {"nom": "hadolint", "version": _version(exe, travail, ("--version",)) or "inconnue"}
    d, connus, json_hadolint = _deploiement(depot, contexte), contexte.get("secrets_connus", ()), travail / "hadolint.json"
    try:
        copies, sortie = {}, []
        for n, (f, texte) in enumerate(zip(d.dockerfiles, _lire_dockerfiles(dockerfiles.lire_texte, depot, d.dockerfiles))):
            copies[f"a-lire/{n}/Dockerfile"] = f
            (travail / "a-lire" / str(n)).mkdir(parents=True)
            (travail / "a-lire" / str(n) / "Dockerfile").write_text(texte, encoding="utf-8")
        if copies:
            (travail / "hadolint.yaml").write_text("failure-threshold: none\n", encoding="utf-8")
            res = _executer([exe, "--no-color", "--no-fail", "--format", "json", "--disable-ignore-pragma", "--config", travail / "hadolint.yaml",
                             *copies], travail, sortie=json_hadolint, taille_max=TAILLE_SORTIE_MAX)
            if res.returncode != 0:
                return Resultat("palier_kubernetes", "echec", f"hadolint : {_erreur_outil(res)}", outil)
            if not json_hadolint.read_bytes().strip():
                raise ErreurConversion("hadolint n'a rien écrit")
            sortie = _charger_json(json_hadolint)
        rapport = convertisseur_hadolint.rapport_hadolint(
            depot, commit, outil["version"], sortie, copies, ignores=d.ecartes,
            supplementaires=suppressions(depot, "hadolint", connus), connus=connus)
        brut = rendu_helm.masquer_rapport(convertisseur_hadolint.brut_hadolint(sortie, copies), connus, tout=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        return Resultat("palier_kubernetes", "echec", _erreur_lancement("hadolint", e), outil)
    except Exception as e:  # noqa: BLE001 — une sortie inattendue (mise à jour d'hadolint) ne doit pas empêcher le manifeste
        return Resultat("palier_kubernetes", "echec", f"conversion : {masquer_jetons(str(e))}"[:300], outil)
    return Resultat("palier_kubernetes", "fait", None, outil, rapport, {"hadolint.json": brut} if copies else {})


def _plateforme(chemin):
    """plateforme.yaml de l'équipe DevOps, valide."""
    if not chemin or not Path(chemin).is_file():
        raise ErreurConversion(f"description de la plateforme introuvable : {Path(chemin).name if chemin else 'option --plateforme'}")
    plateforme = charger(Path(chemin))
    if erreurs := flux.valider_plateforme(plateforme):
        raise ErreurConversion(f"{Path(chemin).name} : description de la plateforme invalide ({erreurs[0]})")
    return plateforme


def _technique(depot):
    """(partie technique de l'auteur, motif) ; elle vaut None si elle manque ou n'est pas valide."""
    refus = "manque ou n'est pas valide"
    chemin, erreur = constats._fichier_du_depot(Path(depot), deploiement.TECHNIQUE)
    if erreur:
        return None, refus
    try:
        technique = charger(chemin)
        format_, erreurs, _ = dossier.valider_document(technique)
    except (ErreurFormat, OSError, ValueError):
        return None, refus
    if ancien := ancien_format(technique):
        return None, f"n'est pas lu, {ancien}"
    return (technique, refus) if format_ == dossier.FORMAT_TECHNIQUE and not erreurs else (None, refus)


def palier_raton(depot, commit, travail, contexte):
    """Palier Kubernetes, règles de Raton : ce que les outils ne savent pas, parce que c'est propre à
    l'entreprise ou au dossier de l'auteur. Lecture seule, aucun outil lancé hors du rendu du chart."""
    outil = {"nom": "raton", "version": dependances.VERSION_RATON}
    d = _deploiement(depot, contexte)
    if d.echec:
        return Resultat("palier_kubernetes", "echec", d.echec, outil)
    try:
        plateforme = _plateforme(contexte.get("plateforme"))
        technique, refus = _technique(depot)
        entree = deploiement.Entree(
            Path(depot), contexte["application"], _lire_dockerfiles(dockerfiles.lire, depot, d.dockerfiles), d.ecartes, d.rendu, technique,
            plateforme.get("etiquette_composant"), tuple(contexte["registres"]), tuple(convertisseur_opengrep.secrets_connus(contexte.get("secrets_connus", ()))), refus)
        rapport = deploiement.rapport_raton(entree, commit)
    except Exception as e:  # noqa: BLE001 — un échec de Raton ne doit pas passer pour une absence de constat
        return Resultat("palier_kubernetes", "echec", f"règles de Raton : {d.sans_secret(str(e))}"[:300], outil)
    return Resultat("palier_kubernetes", "fait", None, outil, rapport)


def _manifeste_du_deploiement(contexte):
    """Avec quoi le chart a été rendu : l'avis ne vaut que pour ces valeurs."""
    d, res = contexte["deploiement"], {}
    if d.rendu:
        res["chart"] = d.chart
        if d.helm:
            res["helm"] = d.helm
    for nom in ("valeurs", "plateforme"):
        chemin = contexte.get(nom)
        if chemin and Path(chemin).is_file():
            res[nom] = {"fichier": Path(chemin).name, "empreinte": _empreinte(chemin)}
    return res


# Les outils de chaque contrôle, dans l'ordre : chacun donne une entrée du manifeste.
OUTILS = {"secrets": (secrets_betterleaks,), "chaine_approvisionnement": (chaine_trivy, chaine_raton, chaine_osv),
          "sast": (code_opengrep,), "palier_kubernetes": (palier_trivy, palier_hadolint, palier_raton)}


# --- Bases préparées --------------------------------------------------------------


def _empreinte(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return f"sha256:{h.hexdigest()}"


DATE_HEURE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}([T ][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?(Z|[+-][0-9]{2}:[0-9]{2})?)?")


def _date_metadata(chemin):
    """Date de mise à jour d'une base Trivy, d'après son metadata.json ; None sinon."""
    try:
        if chemin.is_symlink() or not chemin.is_file() or chemin.stat().st_size >= 10_000:
            return None
        date = str(json.loads(chemin.read_text(encoding="utf-8")).get("UpdatedAt", ""))
    except (OSError, ValueError, AttributeError):
        return None
    return date if DATE_HEURE.fullmatch(date) else None


def inventaire(rep: Path):
    """Fichiers préparés et leur empreinte. Pour une base Trivy, la date de mise à jour
    que donne son metadata.json ; pour une base d'OSV, celle de sa fiche la plus récente."""
    rep, res = Path(rep), []
    for chemin in sorted(p for p in rep.rglob("*") if p.is_file() and not p.is_symlink()):
        rel = chemin.relative_to(rep).as_posix()
        if rel == "inventaire.yaml":
            continue
        e = {"fichier": rel, "empreinte": _empreinte(chemin)}
        if chemin.name == "metadata.json" and (date := _date_metadata(chemin)):
            e["date"] = date
        elif chemin.name == "all.zip" and chemin.parent.parent.name == "osv-scalibr":
            try:
                e["date"] = bases_osv.date_base(chemin)
            except bases_osv.ErreurBaseOsv:
                pass
        res.append(e)
        if len(res) >= BASES_MAX:
            break
    return res


# --- Orchestration -------------------------------------------------------------


def _nombre_de_commits(depot, commit):
    """Commits jusqu'au commit relu, pour le périmètre. git tourne sur notre propre clone,
    avec un environnement et une configuration vides."""
    if not shutil.which("git"):
        return None
    with tempfile.TemporaryDirectory(prefix="raton-git-") as travail:
        try:
            res = _executer(["git", "-C", Path(depot).resolve(), "rev-list", "--count", commit], Path(travail), delai=600)
        except (OSError, subprocess.TimeoutExpired):
            return None
    sortie = (res.stdout or b"").strip()
    return int(sortie) if res.returncode == 0 and sortie.isdigit() and int(sortie) > 0 else None


def _fiche_validee(chemin):
    fiche = charger(chemin)
    erreurs, _ = qualification.valider_document(fiche)
    if erreurs:
        raise non_conforme(chemin, fiche, "fiche non valide, lancer « qualification.py valider »")
    if "validation" not in fiche:
        raise ErreurFormat(f"{chemin} : fiche sans validation, c'est un brouillon")
    exigences = fiche.get("exigences")
    if not exigences:
        palier = qualification.calculer(fiche).palier
        exigences = {"palier": palier, "controles": qualification.controles_obligatoires(palier)}
    return fiche, exigences


def _ecrire_yaml(chemin, doc):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, default_flow_style=False), encoding="utf-8")


def registres_admis(texte):
    """Registres admis donnés en ligne de commande : noms d'hôtes séparés par des espaces."""
    hotes = texte.split()
    if not hotes:
        raise ErreurFormat("--registres : aucun registre donné")
    if len(hotes) > REGISTRES_MAX:
        raise ErreurFormat(f"--registres : plus de {REGISTRES_MAX} registres")
    for h in hotes:
        if not HOTE.fullmatch(h):
            raise ErreurFormat(f"--registres : « {h[:100]} » n'est pas un nom d'hôte en minuscules")
    return hotes


def analyser(depot, commit, fiche_chemin, sortie, bases=None, image=None, application=None,
             registres: Sequence[str] | None = None, age_base_osv: int = AGE_BASE_OSV_MAX, valeurs: Path | None = None,
             chart: str | None = None, plateforme: Path | None = None):
    """Lance les contrôles déterministes exigés par la fiche et écrit, dans SORTIE, les
    rapports, les sorties masquées des outils, le SBOM et execution.yaml. Renvoie le
    manifeste. `registres` : les registres admis, ceux de dependances.py par défaut ;
    `age_base_osv` : l'âge, en jours, au-delà duquel la base d'OSV est refusée. Pour le palier
    Kubernetes : `plateforme`, sa description ; `valeurs`, le fichier de valeurs du chart que tient
    l'équipe DevOps ; `chart`, son dossier si le dépôt en a plusieurs."""
    depot, sortie = Path(depot), Path(sortie)
    lu = constats.commit_du_depot(depot)
    if lu != commit:
        raise ErreurFormat(f"{depot} n'est pas au commit {commit} (HEAD : {lu or 'introuvable'})")
    fiche, exigences = _fiche_validee(Path(fiche_chemin))
    code = fiche["application"]["code"]
    if application and application != code:
        raise ErreurFormat(f"la fiche est celle de {code}, pas de {application}")
    contexte = {
        "historique_complet": not (depot / ".git" / "shallow").exists(),
        "bases": Path(bases) if bases else None,
        "registres": list(dependances.REGISTRES_PAR_DEFAUT if registres is None else registres),
        "age_base_osv": age_base_osv,
        "application": code,
        "valeurs": valeurs,
        "chart": chart,
        "plateforme": plateforme,
    }
    if n := _nombre_de_commits(depot, commit):
        contexte["commits"] = n
    manifeste = {
        "format": FORMAT,
        "application": code,
        "commit": commit,
        "date": maintenant(),
        "fiche": {"empreinte": _empreinte(fiche_chemin), "palier": exigences["palier"]},
    }
    if image:
        manifeste["image"] = image[:300]
    manifeste["historique"] = {"complet": contexte["historique_complet"]}
    if "commits" in contexte:
        manifeste["historique"]["commits"] = contexte["commits"]
    if bases:
        manifeste["bases"] = inventaire(Path(bases))
    if {"chaine_approvisionnement", "palier_kubernetes"} & set(exigences["controles"]):
        manifeste["registres"] = contexte["registres"]
    entrees = []
    for controle in CONTROLES_DETERMINISTES:
        if controle not in exigences["controles"]:
            continue
        if controle not in OUTILS:
            entrees.append({"controle": controle, "statut": "non_outille", "motif": "aucun outil ne réalise encore ce contrôle"})
            continue
        for fonction in OUTILS[controle]:
            with tempfile.TemporaryDirectory(prefix=f"raton-{controle}-") as travail:
                res = _lancer(fonction, controle, depot, commit, Path(travail).resolve(), contexte)
            entree = _entree(res, controle, depot, sortie)
            if res.sbom is not None and entree["statut"] == "fait":
                (sortie / "sbom.cdx.json").write_text(json.dumps(res.sbom, ensure_ascii=False, indent=1), encoding="utf-8")
                manifeste["sbom"] = "sbom.cdx.json"
            entrees.append(entree)
    if "deploiement" in contexte and (deploye := _manifeste_du_deploiement(contexte)):
        manifeste["deploiement"] = deploye
    manifeste["controles"] = entrees
    erreurs = valider_execution(manifeste)
    if erreurs:
        raise ErreurFormat("manifeste invalide : " + " ; ".join(erreurs))
    _ecrire_yaml(sortie / "execution.yaml", manifeste)
    return manifeste


def _lancer(fonction, controle, *arguments):
    """Le résultat d'un outil. Une erreur que personne n'attendait fait échouer ce contrôle, pas
    l'analyse : ni son message, qui pourrait citer un secret, ni ses valeurs ne sont écrits."""
    try:
        return fonction(*arguments)
    except Exception as e:  # noqa: BLE001
        print(f"{fonction.__name__} : {type(e).__name__}\n{''.join(traceback.format_tb(e.__traceback__))}", file=sys.stderr)
        nom = fonction.__name__.rpartition("_")[2]
        return Resultat(controle, "echec", f"erreur inattendue de Raton : {type(e).__name__}", {"nom": {"osv": "osv-scanner"}.get(nom, nom), "version": "inconnue"})


def _s_ecrit(doc):
    """Le document s'écrit-il en UTF-8 ? Un nom de fichier du dépôt peut ne pas en être."""
    try:
        json.dumps(doc, ensure_ascii=False, default=str).encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _entree(res, controle, depot, sortie):
    """Entrée du manifeste pour un outil ; écrit son rapport et ses sorties masquées."""
    entree = {"controle": controle}
    if res.outil:
        entree["outil"] = res.outil
    if res.statut == "fait":
        _, erreurs, _ = constats.valider_document(res.rapport)
        if erreurs:
            res.statut, res.motif = "echec", "rapport invalide : " + " ; ".join(erreurs[:3])
        elif not _s_ecrit(res.bruts):
            res.statut, res.motif = "echec", "sortie brute impossible à écrire : elle cite un texte du dépôt qui n'est pas de l'UTF-8"
    entree["statut"] = res.statut
    if res.statut == "fait":
        nom = f"rapports/{controle}-{res.outil['nom']}.yaml"
        _ecrire_yaml(sortie / nom, res.rapport)
        entree["rapport"] = nom
        if res.bruts:
            entree["brut"] = []
            for fichier, contenu in res.bruts.items():
                (sortie / "brut").mkdir(parents=True, exist_ok=True)
                (sortie / "brut" / fichier).write_text(json.dumps(contenu, ensure_ascii=False, indent=1), encoding="utf-8")
                entree["brut"].append(f"brut/{fichier}")
        statuts = [s for _, s, _ in constats.verifier(res.rapport, depot)]
        entree["constats"] = len(res.rapport["constats"])
        entree["verification"] = {k: statuts.count(s) for k, s in (("verifies", "verifie"), ("refutes", "refute"), ("non_verifiables", "non_verifiable"))}
    else:
        entree["motif"] = _couper(res.motif.encode("utf-8", errors="replace").decode("utf-8"), MOTIF_MAX)  # un motif trop long invaliderait tout le manifeste
    return entree


def valider_execution(doc):
    _, erreurs = erreurs_schema(doc, (FORMAT,))
    if erreurs:
        return erreurs
    vus = set()
    for c in doc["controles"]:
        cle = (c["controle"], c.get("outil", {}).get("nom"))
        if cle in vus:
            erreurs.append(f"contrôle {c['controle']} : outil {cle[1]} en double")
        vus.add(cle)
        if c["statut"] == "fait" and sum(c["verification"].values()) != c["constats"]:
            erreurs.append(f"contrôle {c['controle']} : la vérification ne compte pas autant de constats que le rapport")
    return erreurs


# --- Ligne de commande ------------------------------------------------------------


def _dump(doc):
    sys.stdout.write(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, default_flow_style=False))


def _cmd_analyser(args):
    registres = registres_admis(args.registres) if args.registres is not None else None
    if not 1 <= args.age_base_osv <= 365:
        raise ErreurFormat("--age-base-osv : un nombre de jours entre 1 et 365 est attendu")
    manifeste = analyser(args.depot, args.commit, args.fiche, args.sortie, args.bases, args.image, args.application,
                         registres, args.age_base_osv, args.valeurs, args.chart, args.plateforme)
    code = 0
    for c in manifeste["controles"]:
        detail = c.get("motif") or f"{c['constats']} constat(s), {c['verification']['refutes']} réfuté(s)"
        print(f"{c['controle']} : {c['statut']} ({detail})")
        if c["statut"] == "echec" or (c["statut"] == "fait" and c["verification"]["refutes"]):
            code = 1
    print(f"Écrit dans {args.sortie} ; le pipeline conserve ce répertoire comme artefact.")
    return code


def _cmd_convertir(args):
    if args.outil == "osv-scanner":
        if not args.resultat:
            raise ErreurFormat("convertir osv-scanner : --resultat est obligatoire")
        sortie = _charger_objet_json(Path(args.resultat), TAILLE_SORTIE_OSV_MAX)
        # osv-scanner écrit le chemin absolu de chaque fichier lu : il est ramené au dépôt.
        _dump(convertisseur_osv.rapport_osv(Path(args.depot), args.commit, args.version, sortie,
                                            racines=[args.depot],
                                            supplementaires=suppressions(Path(args.depot), "osv-scanner")))
        return 0
    if args.outil == "opengrep":
        if not args.resultat:
            raise ErreurFormat("convertir opengrep : --resultat est obligatoire")
        sortie = lire_sortie_opengrep(Path(args.resultat))
        if graves := convertisseur_opengrep.erreurs(sortie, [args.depot])[0]:
            raise ErreurConversion("opengrep : " + " ; ".join(graves[:3]))
        _dump(convertisseur_opengrep.rapport_opengrep(Path(args.depot), args.commit, args.version, sortie,
                                                      racines=[args.depot],
                                                      supplementaires=suppressions(Path(args.depot), "opengrep")))
        return 0
    if args.outil == "trivy":
        if not args.resultat:
            raise ErreurFormat("convertir trivy : --resultat est obligatoire")
        sortie = _charger_objet_json(Path(args.resultat))
        _dump(convertisseur_trivy.rapport_trivy(Path(args.depot), args.commit, args.version, sortie,
                                                supplementaires=suppressions(Path(args.depot), "trivy", marqueurs=False)))
        return 0
    arbre = _charger_json(Path(args.arbre)) if args.arbre else None
    historique = _charger_json(Path(args.historique)) if args.historique else None
    _dump(rapport_betterleaks(Path(args.depot), args.commit, args.version, arbre, historique))
    return 0


def _cmd_suppressions(args):
    outils = [args.outil] if args.outil else sorted(FICHIERS_SUPPRESSION.keys() | MARQUEURS_SUPPRESSION.keys())
    trouves = [c for o in outils for c in suppressions(Path(args.depot), o)]
    _dump(trouves)
    return 1 if trouves else 0


def _cmd_telecharger_osv(args):
    for chemin, date in bases_osv.telecharger(args.miroir, Path(args.sortie),
                                              jeton=os.environ.get(bases_osv.VARIABLE_JETON)):
        print(f"{chemin} : base OSV du {date}")
    return 0


def _cmd_inventorier(args):
    _dump(inventaire(Path(args.rep)))
    return 0


def _cmd_valider(args):
    erreurs = valider_execution(charger(Path(args.execution)))
    for e in erreurs:
        print(f"erreur : {e}", file=sys.stderr)
    if not erreurs:
        print("manifeste valide")
    return 1 if erreurs else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="controles.py", description=__doc__.split("\n\n")[0])
    sous = parser.add_subparsers(dest="commande", required=True)
    p = sous.add_parser("analyser", help="lancer les contrôles déterministes exigés par la fiche")
    p.add_argument("depot", help="clone du dépôt de l'application, au commit relu, historique compris")
    p.add_argument("--commit", required=True, help="SHA complet du commit relu")
    p.add_argument("--fiche", required=True, help="fiche de qualification validée")
    p.add_argument("--sortie", required=True, help="répertoire des rapports, conservé comme artefact")
    p.add_argument("--bases", help="répertoire préparé par la phase de préparation")
    p.add_argument("--image", help="image d'outillage, nom et digest, pour le manifeste")
    p.add_argument("--application", help="code attendu de l'application, vérifié contre la fiche")
    p.add_argument("--registres", help="registres admis, noms d'hôtes séparés par des espaces ; par défaut : "
                                       f"{' '.join(dependances.REGISTRES_PAR_DEFAUT)} (jfrog.example.com est un "
                                       "exemple, à remplacer par l'hôte JFrog de l'entreprise)")
    p.add_argument("--age-base-osv", type=int, default=AGE_BASE_OSV_MAX, metavar="JOURS",
                   help="âge de la base d'OSV au-delà duquel la recherche de paquets malveillants échoue "
                        "(défaut : %(default)s)")
    p.add_argument("--plateforme", default="plateforme.yaml", help="description de la plateforme, tenue par l'équipe DevOps (défaut : %(default)s)")
    p.add_argument("--valeurs", help="fichier de valeurs du chart, tenu par l'équipe DevOps ; ses secrets ne sont écrits nulle part")
    p.add_argument("--chart", help="dossier du chart dans le dépôt, s'il en contient plusieurs")
    p.set_defaults(func=_cmd_analyser)
    p = sous.add_parser("convertir", help="convertir une sortie d'outil en rapport")
    p.add_argument("outil", choices=["betterleaks", "trivy", "osv-scanner", "opengrep"])
    p.add_argument("--depot", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--version", required=True, help="version de l'outil")
    p.add_argument("--arbre", help="sortie JSON de « betterleaks dir », sans --redact")
    p.add_argument("--historique", help="sortie JSON de « betterleaks git », sans --redact")
    p.add_argument("--resultat", help="sortie JSON de « trivy fs », d'osv-scanner ou d'« opengrep scan »")
    p.set_defaults(func=_cmd_convertir)
    p = sous.add_parser("suppressions", help="demandes d'ignorer faites aux outils par le dépôt")
    p.add_argument("depot")
    p.add_argument("--outil", choices=sorted(FICHIERS_SUPPRESSION.keys() | MARQUEURS_SUPPRESSION.keys()))
    p.set_defaults(func=_cmd_suppressions)
    p = sous.add_parser("telecharger-osv", help="télécharger et contrôler les bases d'OSV (npm, PyPI) ; jeton de JFrog "
                                                f"facultatif dans la variable {bases_osv.VARIABLE_JETON}")
    p.add_argument("--miroir", required=True, help="dépôt générique de JFrog qui reproduit "
                                                   "https://osv-vulnerabilities.storage.googleapis.com")
    p.add_argument("--sortie", required=True, help="répertoire passé ensuite à osv-scanner (--local-db-path)")
    p.set_defaults(func=_cmd_telecharger_osv)
    p = sous.add_parser("inventorier", help="empreintes des bases préparées")
    p.add_argument("rep")
    p.set_defaults(func=_cmd_inventorier)
    p = sous.add_parser("valider", help="valider un manifeste d'exécution")
    p.add_argument("execution")
    p.set_defaults(func=_cmd_valider)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ErreurFormat, ErreurConversion, OSError, ValueError) as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
