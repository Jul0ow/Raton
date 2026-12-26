#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Modèle commun aux lecteurs de fichiers de dépendances du contrôle de la chaîne
d'approvisionnement.

Un lecteur lit le texte d'un fichier du dépôt, sans rien exécuter, et remplit un
inventaire : les manifestes (ce que l'auteur déclare), les verrous (lockfiles : ce qui sera
installé), les registres configurés, et ce qui n'a pas pu être lu. Les règles de Raton
travaillent sur cet inventaire.

Le dépôt est une donnée non fiable. Les identifiants écrits dans une URL
(`https://utilisateur:jeton@hôte`) sont masqués dès la lecture : ils n'atteignent ni
l'inventaire ni les rapports.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field

EXTRAIT_MAX = 300
MASQUE = "***"

# Partie « autorité » d'une URL qui contient des identifiants : tout ce qui précède le
# dernier « @ » avant le chemin. Un « @ » du chemin (`/@types/node`) n'en fait pas partie.
# Des identifiants vides (`https://@hôte`) ne cachent rien : ils ne sont pas masqués, sinon
# l'extrait cité ne se retrouverait plus dans le fichier (« *** » y vaut au moins un caractère).
_IDENTIFIANTS = re.compile(r"(://)[^/?#\s\"'<>`,]+@")  # le schéma n'est pas lu : le chercher serait lent sur un texte piégé


# Longue suite de caractères : clé, empreinte ou base64, peut-être un secret.
JETON_LONG = re.compile(r"[A-Za-z0-9+/=_\-]{16,}")


class ErreurLecture(ValueError):
    """Fichier illisible ; le message est le motif, cité dans le périmètre non vérifié."""


@dataclass(frozen=True)
class Ligne:
    """Une ligne citable d'un fichier du dépôt."""

    fichier: str  # chemin relatif au dépôt, en / ; il sert aussi d'identifiant du fichier
    ligne: int  # à partir de 1
    extrait: str  # la ligne sans espaces aux bords, identifiants d'URL masqués


@dataclass(frozen=True)
class Declaration:
    """Dépendance déclarée dans un manifeste."""

    ecosysteme: str  # "pypi" ou "npm"
    paquet: str  # nom tel qu'écrit
    spec: str  # contrainte telle qu'écrite : "==2.1.8", "^14.2.24", "github:o/r#sha", ""
    ligne: Ligne  # ligne de la déclaration ; ligne 1 si introuvable
    exacte: bool  # version exacte
    source: str | None  # ce qui remplace le registre : URL, dépôt git ou chemin ; None sinon
    pair: bool = False  # npm `peerDependencies` : fournie par l'hôte, un lockfile ne la recopie pas toujours
    conditionnelle: bool = False  # Python : suivie d'une condition (`; python_version < "3.11"`)


@dataclass
class Manifeste:
    ecosysteme: str
    fichier: str
    declarations: list[Declaration]
    scripts: list[Ligne]  # code de l'application exécuté à l'installation
    espace_de_travail: bool  # déclare des membres (workspaces, [tool.uv.workspace])
    nom: str | None = None  # nom du paquet que le manifeste décrit (`name` de package.json)
    resolutions: set[tuple[str, str]] = field(default_factory=set)  # (paquet, valeur) de `resolutions` de package.json
    # `overrides` de pnpm, `resolutions`, `override-dependencies` de uv : (paquet qui déclare la dépendance ou None,
    # dépendance, nouvelle contrainte ; « - » la retire)
    remplacements: set[tuple[str | None, str, str]] = field(default_factory=set)
    # pnpm et Yarn 4 : (lockfile du gestionnaire, catalogue, paquet) → contrainte ; « » est celui de `catalog:`
    catalogues: dict[tuple[str, str, str], str] = field(default_factory=dict)
    membres: set[str] = field(default_factory=set)  # uv : dépendances que `[tool.uv.sources]` prend dans l'espace de travail


@dataclass(frozen=True)
class Paquet:
    """Entrée d'un lockfile."""

    paquet: str
    version: str
    ligne: Ligne  # dans le lockfile : la ligne de la clé du paquet
    source: str | None  # URL résolue, dépôt git ou chemin ; None si le lockfile n'en dit rien
    script_installation: bool
    local: bool = False  # le gestionnaire l'installe depuis un dossier, jamais depuis un registre
    # (nom, version) des paquets que le gestionnaire peut installer pour cette entrée, version vide
    # si rien ne la fixe ; vide pour un dossier, qui ne vient d'aucun registre
    installes: tuple[tuple[str, str], ...] = ()
    ecart: str | None = None  # en quoi l'entrée annonce autre chose que ce qui est installé
    adresse_opaque: bool = False  # l'adresse du paquet ne le nomme pas : elle peut en cacher un autre
    # Yarn 1 : (nom remplacé, alias possibles) ; `resolutions` de package.json doit déclarer l'un d'eux
    remplaces: tuple[tuple[str, tuple[str, ...]], ...] = ()


@dataclass
class Verrou:
    """Lockfile."""

    ecosysteme: str
    fichier: str
    paquets: list[Paquet]
    # chemin du manifeste couvert, ou "*" pour tout manifeste couvert → nom normalisé →
    # contraintes recopiées ; {} si le format n'en recopie pas
    recopie: dict[str, dict[str, set[str]]]
    d_une_branche: bool = False  # le gestionnaire ne le lit que sur une branche git : il ne couvre aucun manifeste
    # uv, `lock-without-metadata` : chemin du manifeste dont il ne recopie pas les contraintes → ses dépendances
    # → leurs versions, si le lockfile en note
    sans_contraintes: dict[str, dict[str, set[str]]] = field(default_factory=dict)


@dataclass(frozen=True)
class Registre:
    """Ligne de configuration qui désigne un registre, un index ou un miroir."""

    url: str  # identifiants masqués
    hote: str | None
    ligne: Ligne


@dataclass(frozen=True)
class Inclusion:
    """Fichier de dépendances inclus par un autre (`-r` ou `-c` d'un requirements)."""

    chemin: str  # tel qu'écrit : relatif au dossier du fichier qui l'inclut, ou `file:`
    ligne: Ligne  # ligne de l'inclusion, dans le fichier qui inclut


@dataclass
class Inventaire:
    manifestes: list[Manifeste] = field(default_factory=list)
    verrous: list[Verrou] = field(default_factory=list)
    registres: list[Registre] = field(default_factory=list)
    non_verifies: list[tuple[str, str]] = field(default_factory=list)  # (élément, motif)
    inclusions: list[Inclusion] = field(default_factory=list)  # lues ensuite par l'inventaire


def masquer_identifiants_url(texte: str) -> str:
    """`scheme://u:p@h` et `scheme://u@h` deviennent `scheme://***@h`."""
    return _IDENTIFIANTS.sub(lambda m: m.group(1) + MASQUE + "@", texte)


def normaliser_nom(ecosysteme: str, nom: str) -> str:
    """PyPI : PEP 503 (minuscules, suites de « - », « _ » et « . » réduites à « - ») ;
    npm : minuscules."""
    nom = nom.strip()
    if ecosysteme == "pypi":
        return re.sub(r"[-_.]+", "-", nom).lower()
    return nom.lower()


LOCALE = "workspace:"  # dans `recopie` : le lockfile prend la dépendance dans un dossier du projet


def normaliser_spec(spec: str) -> str:
    """Sans espaces ; clauses séparées par « , » triées."""
    clauses = [c for c in re.sub(r"\s+", "", spec).split(",") if c]
    return ",".join(sorted(clauses))


def hors_du_depot(dossier: str, chemin: str) -> bool:
    """Le chemin, écrit dans un fichier du dossier `dossier` (relatif au dépôt), sort-il du
    dépôt ? Vrai pour un chemin absolu, une URL `file://` absolue, ou un chemin relatif qui
    remonte au-dessus de la racine."""
    c = chemin.strip()
    if c.lower().startswith("file:"):
        c = c[5:]
        if c.startswith("//"):
            return True
    c = c.replace("\\", "/")
    if c.startswith(("/", "~")) or re.match(r"^[A-Za-z]:", c):
        return True
    n = posixpath.normpath(posixpath.join(dossier or ".", c))
    return n == ".." or n.startswith("../")


def ligne_de(texte: str, aiguille: str) -> int:
    """Numéro de la première ligne qui contient `aiguille` ; 1 sinon."""
    return ligne_dans(texte.splitlines(), aiguille)


def ligne_dans(lignes: list[str], aiguille: str, debut: int = 1) -> int:
    """Comme `ligne_de`, sur des lignes déjà découpées, à partir de la ligne `debut`."""
    if aiguille:
        for i in range(max(debut, 1) - 1, len(lignes)):
            if aiguille in lignes[i]:
                return i + 1
    return 1


def citer(fichier: str, lignes: list[str], numero: int) -> Ligne:
    """La ligne `numero` de `fichier`, prête à citer : bords sans espaces, identifiants
    masqués, longueur bornée (une ligne minifiée peut faire des mégaoctets)."""
    texte = lignes[numero - 1] if 1 <= numero <= len(lignes) else ""
    extrait = masquer_identifiants_url(texte.strip())
    if len(extrait) > EXTRAIT_MAX:
        extrait = extrait[:EXTRAIT_MAX].rstrip("*").rstrip()
    return Ligne(fichier, numero, extrait)


def premiere_ligne_citable(lignes: list[str]) -> int | None:
    """Première ligne d'au moins 5 caractères significatifs (assez pour être citée en
    preuve), sinon première ligne non vide ; None pour un texte vide."""
    for i, ligne in enumerate(lignes):
        if len("".join(ligne.split())) >= 5:
            return i + 1
    return next((i + 1 for i, ligne in enumerate(lignes) if ligne.strip()), None)


_BORDS_ADRESSE = "".join(map(chr, range(0x21)))


def adresse_lue(texte: str) -> str:
    """Une adresse telle que la lisent npm, pnpm et uv (WHATWG) : sans tabulation ni fin de ligne, et sans
    espace ni caractère de contrôle aux bords. Écrits exprès, ils la rendraient méconnaissable. Poetry
    ôte aussi les autres espaces d'Unicode."""
    return re.sub(r"[\t\r\n]", "", texte).strip(_BORDS_ADRESSE).strip()


# Après `https:`, le nombre de barres ne compte pas.
_HOTE = re.compile(r"(?i)^(?:(?:https?|ftp|wss?):/*|[a-z][a-z0-9+.-]*://)(?:[^/?#]*@)?(\[[^\]]*\]|[^/?#:@]*)")


def hote_url(url: str) -> str | None:
    """Nom d'hôte d'une URL (`scheme://…`), en minuscules ; None pour un chemin ou une URL
    sans hôte. Une barre oblique inverse clôt l'autorité, comme pour npm, Yarn et uv, qui
    lisent les URL selon WHATWG : dans `https://evil.example\\@pypi.org/`, l'hôte est
    evil.example."""
    m = _HOTE.match(adresse_lue(url).replace("\\", "/"))
    if not m or not m.group(1):
        return None
    return m.group(1).lower()


def dossier_de(fichier: str) -> str:
    """Dossier d'un chemin relatif au dépôt ; "" pour la racine."""
    return posixpath.dirname(fichier)
