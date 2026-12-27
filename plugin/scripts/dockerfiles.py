"""Lecture des Dockerfiles de l'auteur, sans rien construire.

Deux usages : trouver ceux du dépôt, et en tirer les instructions et les images que la
construction téléchargerait. La lecture suit celle de BuildKit (directives de tête, suites de
lignes, « heredocs », variables ARG et ENV) : une image que Docker prendrait et que Raton ne
verrait pas échapperait à la revue.

Le texte vient du dépôt relu : ce sont des données, jamais exécutées.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

import dependances

TAILLE_MAX = 1_000_000  # octets
REMPLACE_MAX = 100_000  # caractères venus des variables, dans une instruction : au-delà, le fichier est piégé

# Dockerfile, Dockerfile.api, Dockerfile-api, api.Dockerfile, api-Dockerfile. Après un tiret, pas de point : dockerfile_parser.py est du code.
_NOM = re.compile(r"(?i)^(?:(?:dockerfile|containerfile)(?:\.(?P<apres>.+)|[-_](?P<suite>[^.]+))?|(?:(?P<avant>.+)\.|(?P<debut>[^.]+)[-_])(?:dockerfile|containerfile))$")
# Ceux que personne ne doit construire en production, et ceux qui ne sont pas des Dockerfiles.
_ECARTE = re.compile(r"(?i)(?:^|[._-])(?:dev|devel|development|test|tests|local|ci|j2|jinja|tmpl|tpl|template|erb|md|txt|bak|orig)$")
_DIRECTIVE = re.compile(r"^#\s*([a-zA-Z][a-zA-Z0-9]*)\s*=\s*(.+?)\s*$")
_VARIABLE = re.compile(r"\$\{(\w+)(?::([-+])([^{}]*))?\}|\$(\w+)")
_HEREDOC = re.compile(r"^\d*<<(-?)([^<]*)$")
_MARQUEUR = re.compile(r"(?i)(trivy|tfsec):")
AVEC_HEREDOC = ("RUN", "COPY", "ADD")


class ErreurDockerfile(ValueError):
    """Le Dockerfile ne se lit pas ; le message dit pourquoi."""


@dataclass(frozen=True)
class Instruction:
    nom: str  # en majuscules
    texte: str  # suites de lignes réunies ; variables remplacées, sauf dans RUN
    ligne: int
    derniere: int
    etape: int  # -1 avant le premier FROM


@dataclass(frozen=True)
class Image:
    reference: str  # une variable sans valeur connue y reste telle quelle
    ligne: int
    origine: str  # « FROM », « COPY --from », « RUN --mount » ou « # syntax= »


@dataclass(frozen=True)
class Dockerfile:
    fichier: str
    instructions: tuple[Instruction, ...]
    images: tuple[Image, ...]
    etapes: int


def est_dockerfile(nom: str) -> bool:
    """Ce nom de fichier est-il celui d'un Dockerfile, à examiner ou non ?"""
    return bool(_NOM.match(nom)) and not nom.lower().endswith(".dockerignore")


def trouver(depot: Path) -> tuple[list[str], list[str]]:
    """(Dockerfiles à examiner, Dockerfiles écartés), chemins relatifs triés. Sont écartés, par
    leur nom, ceux du développement et de la CI, les modèles et les notes. Ni les liens
    symboliques, ni .git, ni les dépendances installées ne sont suivis."""
    depot, examines, ecartes = Path(depot), [], []
    for racine, reps, fichiers in os.walk(depot, followlinks=False):
        rel = Path(racine).relative_to(depot)
        reps[:] = sorted(r for r in reps if not (rel == Path(".") and r == ".git") and not os.path.islink(os.path.join(racine, r))
                         and not dependances.dossier_de_dependances(os.path.join(racine, r), r))
        for nom in fichiers:
            m = _NOM.match(nom)
            if not m or not est_dockerfile(nom) or not stat.S_ISREG(os.lstat(os.path.join(racine, nom)).st_mode):
                continue
            ecarte = _ECARTE.search(next(filter(None, m.groups()), "")) or ".devcontainer" in rel.parts
            (ecartes if ecarte else examines).append((rel / nom).as_posix())
    return sorted(examines), sorted(ecartes)


def neutraliser(texte: str) -> str:
    """Le même texte, où Trivy ne reconnaît plus aucune demande d'ignorer. Il les cherche sur
    toutes les lignes, commentaires ou non. Aucune ligne ni aucune colonne ne bouge."""
    return _MARQUEUR.sub(r"\1.", texte)


def mots(texte: str) -> list[str]:
    """Le texte coupé aux espaces hors des guillemets, guillemets gardés."""
    res, courant, ouvert, saut = [], "", None, False
    for c in texte:
        if saut:
            courant, saut = courant + c, False
        elif c == "\\" and ouvert != "'":
            courant, saut = courant + c, True
        elif ouvert:
            courant += c
            ouvert = None if c == ouvert else ouvert
        elif c in "'\"":
            courant, ouvert = courant + c, c
        elif c.isspace():
            if courant:
                res.append(courant)
            courant = ""
        else:
            courant += c
    return res + [courant] if courant else res


def _sans_guillemets(mot):
    return mot[1:-1] if len(mot) >= 2 and mot[0] == mot[-1] and mot[0] in "'\"" else mot


def _remplacer(texte, valeurs):
    """Le texte, ses variables remplacées par leur valeur connue ; les autres restent."""
    ajoutes = 0

    def valeur(m):
        nonlocal ajoutes
        nom, operateur, autre = m[1] or m[4], m[2], m[3]
        connue = valeurs.get(nom)
        if operateur == "-":
            res = connue or autre
        elif operateur == "+":
            res = autre if connue else ""
        else:
            res = m[0] if connue is None else connue
        ajoutes += len(res)
        if ajoutes > REMPLACE_MAX:
            raise ErreurDockerfile("variables qui se citent en grossissant")
        return res
    return _VARIABLE.sub(valeur, texte)


def affectations(texte: str) -> list[tuple[str, str | None]]:
    """(nom, valeur ou None) de chaque élément d'un ARG ou d'un ENV."""
    elements = mots(texte)
    if len(elements) > 1 and "=" not in elements[0]:  # ancienne forme : ENV NOM valeur
        return [(elements[0], texte.split(None, 1)[1])]
    return [(nom, _sans_guillemets(valeur) if egal else None) for nom, egal, valeur in (e.partition("=") for e in elements)]


def _directives(lignes):
    """Directives de tête : {nom: (valeur, numéro de ligne)}. Elles s'arrêtent à la première
    ligne qui n'en est pas une."""
    res, debut = {}, 1 if lignes and lignes[0].startswith("#!") else 0
    for n, ligne in enumerate(lignes[debut:], debut + 1):
        m = _DIRECTIVE.match(ligne)
        if not m:
            break
        res.setdefault(m[1].lower(), (m[2], n))
    return res


def _lire_heredoc(lignes, i, mot):
    """Contenu d'un « heredoc » qui commence à la ligne d'indice i, et indice de la ligne suivante."""
    m = _HEREDOC.match(mot)
    fin = m[2].replace("'", "").replace('"', "")
    for j in range(i, len(lignes)):
        if (lignes[j].lstrip("\t") if m[1] else lignes[j]) == fin:
            return "\n".join(lignes[i:j]), j + 1
    raise ErreurDockerfile(f"le texte ouvert par « <<{fin[:40]} » ne se ferme pas")


def _instructions(lignes, echappement):
    """(nom, texte, première ligne, dernière ligne) de chaque instruction."""
    suite = re.compile(re.escape(echappement) + r"[ \t]*$")
    i = 0
    while i < len(lignes):
        if not lignes[i].strip() or lignes[i].lstrip().startswith("#"):
            i += 1
            continue
        debut, morceaux = i, []
        while i < len(lignes):
            ligne = lignes[i]
            i += 1
            if morceaux and (not ligne.strip() or ligne.lstrip().startswith("#")):
                continue  # une ligne vide ou un commentaire ne coupe pas la suite
            m = suite.search(ligne)
            morceaux.append(ligne[:m.start()] if m else ligne)
            if not m:
                break
        nom, _, texte = " ".join(morceaux).strip().partition(" ")
        nom, *reste = nom.split("\t", 1)
        nom, texte = nom.upper(), (reste[0] + " " if reste else "") + texte.strip()
        porteuse = texte.split(None, 1)[0].upper() if nom == "ONBUILD" and texte else nom
        if porteuse in AVEC_HEREDOC:
            for mot in [m for m in mots(texte) if _HEREDOC.match(m)]:
                contenu, i = _lire_heredoc(lignes, i, mot)
                texte += "\n" + contenu
        yield nom, texte, debut + 1, i


def _option(texte, nom):
    """Valeurs de l'option --nom=…, placée comme il se doit avant les arguments."""
    res = []
    for mot in mots(texte):
        if not mot.startswith("--"):
            break
        if mot.startswith(f"--{nom}="):
            res.append(_sans_guillemets(mot.split("=", 1)[1]))
    return res


def _images_citees(nom, texte):
    """(référence, origine) des images que l'instruction prend, hors FROM."""
    if nom == "ONBUILD":
        nom, _, texte = texte.partition(" ")
        nom = nom.upper()
    if nom == "COPY":
        return [(v, "COPY --from") for v in _option(texte, "from")]
    if nom == "RUN":
        return [(cle.partition("=")[2], "RUN --mount") for v in _option(texte, "mount") for cle in v.split(",") if cle.startswith("from=")]
    return []


def lire_texte(depot: Path, fichier: str) -> str:
    chemin = Path(depot) / fichier
    if chemin.stat().st_size > TAILLE_MAX:
        raise ErreurDockerfile("fichier de plus de 1 Mo")
    return chemin.read_bytes().decode("utf-8", errors="replace").removeprefix("\ufeff")


def lire(depot: Path, fichier: str) -> Dockerfile:
    """Instructions et images d'un Dockerfile du dépôt. Lève ErreurDockerfile s'il ne se lit pas."""
    lignes = [ligne.removesuffix("\r") for ligne in lire_texte(depot, fichier).split("\n")]
    directives = _directives(lignes)
    images, instructions, etape = [], [], -1
    if "syntax" in directives:
        images.append(Image(directives["syntax"][0].split()[0], directives["syntax"][1], "# syntax="))
    echappement = directives.get("escape", ("\\", 0))[0]
    globales, valeurs, noms = {}, {}, {}  # ARG d'avant le premier FROM ; ARG et ENV de l'étape ; étapes déjà lues
    for nom, brut, ligne, derniere in _instructions(lignes, "`" if echappement == "`" else "\\"):
        connues = valeurs if etape >= 0 else globales
        contenu = brut if nom == "RUN" else _remplacer(brut, globales if nom == "FROM" else connues)
        if nom == "FROM":
            etape, valeurs = etape + 1, {}
            arguments = [_sans_guillemets(m) for m in mots(contenu) if not m.startswith("--")]
            if not arguments:
                raise ErreurDockerfile(f"FROM sans image, ligne {ligne}")
            if arguments[0].lower() not in noms and arguments[0].lower() != "scratch":
                images.append(Image(arguments[0], ligne, "FROM"))
            if len(arguments) >= 3 and arguments[1].lower() == "as":
                noms[arguments[2].lower()] = etape
        elif nom in ("ARG", "ENV"):
            for cle, valeur in affectations(brut):
                valeur = globales.get(cle) if valeur is None else _remplacer(valeur, connues)
                if valeur is not None:
                    connues[cle] = valeur
        for reference, origine in _images_citees(nom, brut):
            reference = _remplacer(reference, connues)
            if reference.lower() not in noms and not (reference.isdigit() and int(reference) < max(etape, 1)):
                images.append(Image(reference, ligne, origine))
        instructions.append(Instruction(nom, contenu, ligne, derniere, etape))
    if etape < 0:
        raise ErreurDockerfile("aucune étape : le fichier n'a pas de FROM")
    return Dockerfile(fichier, tuple(instructions), tuple(images), etape + 1)
