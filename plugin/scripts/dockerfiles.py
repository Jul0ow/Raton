"""Lecture des Dockerfiles de l'auteur, sans rien construire.

Deux usages : trouver ceux du dépôt, et en tirer les instructions et les images que la
construction téléchargerait. La lecture suit pas à pas celle de BuildKit (parser/parser.go pour
les directives, les lignes et les « heredocs », mots_dockerfile.py pour le reste) : une image que
Docker prendrait et que Raton ne verrait pas échapperait à la revue.

Le texte vient du dépôt relu : ce sont des données, jamais exécutées.
"""

from __future__ import annotations

import bisect
import json
import os
import re
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import dependances
import mots_dockerfile
import raton_formats
from mots_dockerfile import BLANCS, SEPARATEUR, ErreurMots

TAILLE_MAX = 1_000_000  # octets
DEVELOPPEMENT = "développement, essai ou modèle, d'après son nom : à ne pas construire en production"
SANS_FROM = "ce n'est pas un Dockerfile malgré son nom : Docker ne saurait pas le construire"
LIEN = "lien symbolique, que Raton ne suit pas : la commande « docker build », elle, construirait sa cible"

# Dockerfile, Dockerfile.api, Dockerfile-api, api.Dockerfile, api-Dockerfile. Après un tiret, pas de point : dockerfile_parser.py est du code.
_NOM = re.compile(r"(?i)^(?:(?:dockerfile|containerfile)(?:\.(?P<apres>.+)|[-_](?P<suite>[^.]+))?|(?:(?P<avant>.+)\.|(?P<debut>[^.]+)[-_])(?:dockerfile|containerfile))$")
# Ceux que personne ne doit construire en production, et ceux qui ne sont pas des Dockerfiles.
_ECARTE = re.compile(r"(?i)(?:^|[._-])(?:dev|devel|development|test|tests|local|ci|j2|jinja|tmpl|tpl|template|erb|md|txt|bak|orig)$")
_DIRECTIVE = re.compile(rf"[{BLANCS}]*([a-zA-Z][a-zA-Z0-9]*)[\t\n\f\r ]*=[\t\n\f\r ]*([^\t\n\f\r ].*)\Z")
_MARQUEUR = re.compile(r"(?i)(trivy|tfsec):")
AVEC_HEREDOC = ("RUN", "COPY", "ADD")
INSTRUCTIONS = {"ADD", "ARG", "CMD", "COPY", "ENTRYPOINT", "ENV", "EXPOSE", "FROM", "HEALTHCHECK", "LABEL", "MAINTAINER", "ONBUILD", "RUN", "SHELL",
                "STOPSIGNAL", "USER", "VOLUME", "WORKDIR"}


class ErreurDockerfile(ValueError):
    """Le Dockerfile ne se lit pas ; le message dit pourquoi."""


class PasUnDockerfile(ErreurDockerfile):
    """Docker refuserait ce fichier : il n'a pas de FROM, ou contient autre chose que des instructions."""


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


def trouver(depot: Path) -> tuple[list[str], list[tuple[str, str]]]:
    """(Dockerfiles à examiner, (chemin, motif) des autres), triés. Sont écartés ceux du
    développement et de la CI, les modèles et les notes, d'après leur nom ; ce qui n'est pas un
    Dockerfile malgré son nom, comme dockerfile.py ; les liens symboliques, sauf vers un fichier
    examiné. Ni .git, ni les dépendances installées ne sont lus."""
    depot, examines, ecartes, liens = Path(depot), [], [], []
    for racine, reps, fichiers in os.walk(depot, followlinks=False):
        rel = Path(racine).relative_to(depot)
        reps[:] = sorted(r for r in reps if not (rel == Path(".") and r == ".git") and not os.path.islink(os.path.join(racine, r))
                         and not dependances.dossier_de_dependances(os.path.join(racine, r), r))
        for nom in fichiers:
            m = _NOM.match(nom)
            if not m or not est_dockerfile(nom):
                continue
            chemin, mode = (rel / nom).as_posix(), os.lstat(os.path.join(racine, nom)).st_mode
            marque = next(filter(None, m.groups()), "")
            if _ECARTE.search(marque) or ".devcontainer" in rel.parts:
                ecartes.append((raton_formats.lisible(chemin), DEVELOPPEMENT))
            elif stat.S_ISLNK(mode):
                liens.append(chemin)
            elif stat.S_ISREG(mode):
                if marque and _pas_un_dockerfile(depot, chemin):
                    ecartes.append((raton_formats.lisible(chemin), SANS_FROM))
                else:
                    examines.append(chemin)
    reels = {os.path.realpath(depot / f) for f in examines}
    ecartes += [(raton_formats.lisible(lien), LIEN) for lien in liens if os.path.realpath(depot / lien) not in reels]
    return sorted(examines), sorted(ecartes)


def _pas_un_dockerfile(depot, fichier):
    try:
        lire(depot, fichier)
    except PasUnDockerfile:
        return True
    except (ErreurDockerfile, OSError):
        pass  # illisible : le contrôle le dira
    return False


def neutraliser(texte: str) -> str:
    """Le même texte, où Trivy ne reconnaît plus aucune demande d'ignorer. Il les cherche sur
    toutes les lignes, commentaires ou non. Aucune ligne ni aucune colonne ne bouge."""
    return _MARQUEUR.sub(r"\1.", texte)


def _sans_guillemets(mot):
    return mot[1:-1] if len(mot) >= 2 and mot[0] == mot[-1] and mot[0] in "'\"" else mot


def affectations(instruction: Instruction) -> list[tuple[str, str | None]]:
    """(nom, valeur ou None) de chaque élément d'un ARG ou d'un ENV."""
    return [(nom, valeur if valeur is None else _sans_guillemets(valeur)) for nom, valeur in mots_dockerfile.paires(instruction.texte, instruction.nom == "ENV")]


def _directives(lignes: list[str], marque: str = "#") -> dict[str, tuple[str, int]]:
    """Directives de tête : {nom: (valeur, numéro de ligne)}. La première ligne qui n'en est pas
    une les arrête, même si c'est un commentaire."""
    res: dict[str, tuple[str, int]] = {}
    for n, ligne in enumerate(lignes, 1):
        m = _DIRECTIVE.match(ligne, len(marque)) if ligne.startswith(marque) else None
        if not m or m[1].lower() not in ("syntax", "escape", "check"):
            break
        if m[1].lower() in res:
            raise ErreurDockerfile(f"directive « {m[1].lower()} » donnée deux fois")
        res[m[1].lower()] = (m[2].rstrip("\t\n\f\r "), n)
    return res


def _syntaxe(lignes):
    """(image qui lira ce fichier à la place de Docker, ligne) ou None. BuildKit la cherche après
    un « #! », et aussi derrière « // »."""
    debut = 1 if lignes and lignes[0].startswith("#!") else 0
    for marque in ("#", "//"):
        if trouvee := _directives(lignes[debut:], marque).get("syntax"):
            return trouvee[0].split(" ")[0], trouvee[1] + debut
    return None


class _Fins:
    """Où finit un texte ouvert par « << » : un index, car un fichier peut en ouvrir des milliers."""

    def __init__(self, lignes):
        self.lignes, self.index = lignes, {}

    def __call__(self, debut, mot, sans_tabulation):
        """Indice de la première ligne égale à ce mot, à partir de `debut` ; None s'il n'y en a pas."""
        if sans_tabulation not in self.index:
            index: dict[str, list[int]] = {}
            for n, ligne in enumerate(self.lignes):
                index.setdefault(ligne.lstrip("\t") if sans_tabulation else ligne, []).append(n)
            self.index[sans_tabulation] = index
        places = self.index[sans_tabulation].get(mot, [])
        i = bisect.bisect_left(places, debut)
        return places[i] if i < len(places) else None


def _est_json(texte):
    """La forme ["sh", "-c", "…"], où « << » n'ouvre rien."""
    if not texte.lstrip(BLANCS).startswith("["):
        return False
    try:
        elements = json.loads(texte.strip(BLANCS))
    except (ValueError, RecursionError):
        return False
    return isinstance(elements, list) and all(isinstance(e, str) for e in elements)


def _nom_et_texte(ligne):
    """(instruction en majuscules, son texte)."""
    nom, *texte = SEPARATEUR.split(ligne.strip(BLANCS), maxsplit=1)
    return nom.upper(), texte[0] if texte else ""


def _se_lit_aussi_sans(lignes, echappement):
    """Ces lignes seraient-elles des instructions, si « << mot » n'ouvrait aucun texte ?"""
    try:
        return all(nom in INSTRUCTIONS for nom, *_ in _instructions(lignes, echappement, espace_permis=False))
    except (ErreurDockerfile, ErreurMots):
        return False


def _heredocs(ligne, echappement):
    """Textes que cette instruction ouvre."""
    if "<<" not in ligne:
        return []
    nom, texte = _nom_et_texte(ligne)
    if nom == "ONBUILD":
        nom, texte = _nom_et_texte(mots_dockerfile.options(texte, echappement)[1])
    if nom not in AVEC_HEREDOC or _est_json(mots_dockerfile.options(texte, echappement)[1]):
        return []
    return mots_dockerfile.heredocs(ligne)


def _instructions(lignes, echappement, espace_permis=True) -> Iterator[tuple[str, str, int, int]]:
    """(nom, texte, première ligne, dernière ligne) de chaque instruction."""
    e = re.escape(echappement)
    suite, fins = re.compile(rf"(?:(?<=[^{e}])|^){e}[ \t]*\Z"), _Fins(lignes)
    i = 0
    while i < len(lignes):
        ligne = lignes[i].lstrip(BLANCS)
        i += 1
        if not ligne or ligne.startswith("#"):
            continue
        debut, morceaux = i, []
        while True:
            m = suite.search(ligne)
            morceaux.append(ligne[:m.start()] if m else ligne)
            if not m:
                break
            while i < len(lignes) and lignes[i].lstrip(BLANCS)[:1] in ("", "#"):
                i += 1  # une ligne vide ou un commentaire ne coupe pas la suite
            if i == len(lignes):
                break
            ligne = lignes[i]
            i += 1
        entiere = "".join(morceaux)
        if not entiere.strip(BLANCS):
            continue
        nom, texte = _nom_et_texte(entiere)
        for mot, sans_tabulation, espace in _heredocs(entiere, echappement):
            if espace and not espace_permis:
                continue
            fin = fins(i, mot, sans_tabulation)
            if fin is None and espace:
                continue  # « 1 << 3 » : un calcul, pas un texte ; un BuildKit récent refuserait le fichier
            if fin is None:
                raise ErreurDockerfile(f"le texte ouvert par « <<{mot[:40]} », ligne {debut}, ne se ferme pas")
            if espace and _se_lit_aussi_sans(lignes[i:fin + 1], echappement):
                raise ErreurDockerfile(f"« << {mot[:40]} », ligne {debut}, ne se lit pas pareil selon la version de Docker : enlever l'espace")
            texte += "\n" + "\n".join(lignes[i:fin])
            i = fin + 1
        yield nom, texte, debut, i


def _images_citees(nom, texte, echappement):
    """(référence, origine) des images que l'instruction prend, hors FROM."""
    trouvees, reste = mots_dockerfile.options(texte, echappement)
    if nom == "ONBUILD":
        nom, texte = _nom_et_texte(reste)
        trouvees = mots_dockerfile.options(texte, echappement)[0]
    donnees = [(cle, valeur) for cle, _, valeur in (o[2:].partition("=") for o in trouvees)]
    if nom == "COPY":
        return [(valeur, "COPY --from") for cle, valeur in donnees if cle == "from"]
    if nom == "RUN":
        return [(v, "RUN --mount") for cle, valeur in donnees if cle == "mount" for champ, v in mots_dockerfile.champs_de_montage(valeur) if champ == "from"]
    return []


def _evaluer(mot, valeurs, echappement):
    """Le mot, ses variables remplacées ; tel quel si Docker le refuserait."""
    try:
        return mots_dockerfile.evaluer(mot, valeurs, echappement)
    except mots_dockerfile.ErreurVariables:
        raise
    except ErreurMots:
        return mot


def _propre(texte):
    """Le texte, où les octets illisibles sont remplacés : il ira dans un rapport."""
    return texte.encode("utf-8", errors="surrogateescape").decode("utf-8", errors="replace")


def _octets(depot, fichier):
    chemin = Path(depot) / fichier
    if chemin.stat().st_size > TAILLE_MAX:
        raise ErreurDockerfile("fichier de plus de 1 Mo")
    return chemin.read_bytes().removeprefix(b"\xef\xbb\xbf")


def lire_texte(depot: Path, fichier: str) -> str:
    return _octets(depot, fichier).decode("utf-8", errors="replace")


def lire(depot: Path, fichier: str) -> Dockerfile:
    """Instructions et images d'un Dockerfile du dépôt. Lève ErreurDockerfile s'il ne se lit pas."""
    # surrogateescape : les octets illisibles restent distincts, car BuildKit coupe certains mots à l'octet près.
    lignes = [ligne.rstrip("\r") for ligne in _octets(depot, fichier).decode("utf-8", errors="surrogateescape").split("\n")]
    try:
        return _lire(fichier, lignes)
    except ErreurMots as e:
        raise ErreurDockerfile(_propre(str(e))) from None
    except PasUnDockerfile:
        raise
    except ErreurDockerfile as e:
        raise ErreurDockerfile(_propre(str(e))) from None


def _pas_un(motif, syntaxe):
    """L'erreur d'un fichier que Docker ne comprendrait pas. L'image donnée par « syntax », elle, le peut."""
    if not syntaxe:
        return PasUnDockerfile(motif)
    return ErreurDockerfile(f"{motif} ; la directive « syntax » le fait lire par {_propre(syntaxe[0])[:200]}")


def _est_une_etape(reference, etape):
    return bool(re.fullmatch(r"[0-9]{1,6}", reference)) and int(reference) < max(etape, 1)


def _lire(fichier, lignes):
    images, instructions, etape = [], [], -1
    syntaxe = _syntaxe(lignes)
    if syntaxe:
        images.append(Image(_propre(syntaxe[0]), syntaxe[1], "# syntax="))
    echappement = _directives([ligne.lstrip(BLANCS) for ligne in lignes[:4]]).get("escape", ("\\", 0))[0]
    if echappement not in ("\\", "`"):
        raise ErreurDockerfile("la directive « escape » n'admet que \\ et `")
    globales, valeurs, noms = {}, {}, {}  # ARG d'avant le premier FROM ; ARG et ENV de l'étape ; étapes déjà lues
    for nom, brut, ligne, derniere in _instructions(lignes, echappement):
        if nom not in INSTRUCTIONS:
            raise _pas_un(f"ligne {ligne} : instruction inconnue de Docker", syntaxe)
        connues = valeurs if etape >= 0 else globales
        contenu = brut if nom == "RUN" else mots_dockerfile.remplacer(brut, globales if nom == "FROM" else connues, echappement)
        if nom == "FROM":
            etape, valeurs = etape + 1, {}
            arguments = [a for a in SEPARATEUR.split(mots_dockerfile.options(brut, echappement)[1].strip(BLANCS)) if a]
            if not arguments:
                raise ErreurDockerfile(f"FROM sans image, ligne {ligne}")
            base = _evaluer(arguments[0], globales, echappement)
            contenu = " ".join([base, *arguments[1:]])
            if base.lower() not in noms and base.lower() != "scratch":
                images.append(Image(_propre(base), ligne, "FROM"))
            if len(arguments) >= 3 and arguments[1].lower() == "as":
                noms[arguments[2].lower()] = etape
        elif nom in ("ARG", "ENV"):
            for cle, valeur in mots_dockerfile.paires(brut, nom == "ENV", echappement):
                valeur = globales.get(cle) if valeur is None else _evaluer(valeur, connues, echappement)
                if valeur is not None:
                    connues[cle] = valeur
        for reference, origine in _images_citees(nom, brut, echappement):
            reference = _evaluer(reference, connues, echappement)
            if reference.lower() not in noms and not _est_une_etape(reference, etape):
                images.append(Image(_propre(reference), ligne, origine))
        instructions.append(Instruction(nom, _propre(contenu), ligne, derniere, etape))
    if etape < 0:
        raise _pas_un("aucune étape : le fichier n'a pas de FROM", syntaxe)
    return Dockerfile(fichier, tuple(instructions), tuple(images), etape + 1)
