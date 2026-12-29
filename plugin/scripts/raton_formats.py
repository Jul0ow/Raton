"""Chargement et validation des formats Raton, communs aux scripts.

Les fichiers chargés peuvent venir de l'auteur ou d'un agent : ce sont des données
non fiables. Ce module ne fait que les analyser.
"""

from __future__ import annotations

import datetime as dt
import functools
import json
import os
import sys
from pathlib import Path

try:
    import yaml
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
except ImportError:  # pragma: no cover
    sys.exit(
        "Dépendances manquantes (pyyaml, jsonschema). "
        "Lancer avec « uv run <script> … » ou installer : pip install pyyaml jsonschema"
    )

SCHEMAS = Path(__file__).resolve().parent.parent / "schemas"
FORMATS = {
    "raton/technique/v1": "technique.schema.json",
    "raton/rapport/v0": "rapport.schema.json",
    "raton/attendu/v0": "attendu.schema.json",
    "raton/qualification/v1": "qualification.schema.json",
    "raton/flux/v1": "flux.schema.json",
    "raton/plateforme/v0": "plateforme.schema.json",
    "raton/execution/v0": "execution.schema.json",
    "raton/note/v0": "note.schema.json",
}
_REPRENDRE = "relancer le skill qualification (renseigner), qui en reprend le contenu"
ANCIENS_FORMATS = {  # ancien format → quoi faire du fichier
    "raton/qualification/v0": _REPRENDRE,
    "raton/intention/v0": _REPRENDRE,
    "raton/technique/v0": "relancer le skill dat, qui la met à jour",
    "raton/flux/v0": "relancer le skill matrice-flux, qui la met à jour",
}
TAILLE_MAX = 5_000_000  # octets


class ErreurFormat(Exception):
    pass


# --- Chargement --------------------------------------------------------------


class _Chargeur(yaml.SafeLoader):
    """SafeLoader qui refuse les clés en double : YAML garde silencieusement la
    dernière, ce qui permettrait de montrer une valeur à l'humain et d'en faire
    lire une autre à un outil."""


def _mapping_sans_doublon(chargeur, noeud, deep=False):
    vues = set()
    for cle, _ in noeud.value:
        valeur = chargeur.construct_object(cle, deep=deep)
        try:
            doublon = valeur in vues
        except TypeError:  # clé non hachable : construct_mapping la refusera
            continue
        if doublon:
            raise ErreurFormat(f"ligne {cle.start_mark.line + 1} : clé en double « {valeur} »")
        vues.add(valeur)
    return chargeur.construct_mapping(noeud, deep=deep)


_Chargeur.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping_sans_doublon)


def dates_en_texte(valeur):
    """YAML convertit 2026-11-08 en date ; les schémas attendent du texte."""
    if isinstance(valeur, (dt.date, dt.datetime)):
        return valeur.isoformat()
    if isinstance(valeur, dict):
        return {k: dates_en_texte(v) for k, v in valeur.items()}
    if isinstance(valeur, list):
        return [dates_en_texte(v) for v in valeur]
    return valeur


def charger(chemin: Path):
    """Charge un fichier YAML ou JSON (JSON est un sous-ensemble de YAML)."""
    chemin = Path(chemin)
    if chemin.stat().st_size > TAILLE_MAX:
        raise ErreurFormat(f"{chemin} : fichier trop gros")
    try:
        with chemin.open(encoding="utf-8") as f:
            contenu = yaml.load(f, Loader=_Chargeur)
    except yaml.YAMLError as e:
        raise ErreurFormat(f"{chemin} : YAML invalide : {e}") from None
    except UnicodeDecodeError:
        raise ErreurFormat(f"{chemin} : n'est pas du texte UTF-8") from None
    return dates_en_texte(contenu)


# --- Schémas -----------------------------------------------------------------


@functools.cache
def _registre():
    ressources = []
    for chemin in sorted(SCHEMAS.glob("*.schema.json")):
        contenu = json.loads(chemin.read_text(encoding="utf-8"))
        ressources.append((contenu["$id"], Resource.from_contents(contenu)))
    return Registry().with_resources(ressources)


@functools.cache
def schema(format_):
    return json.loads((SCHEMAS / FORMATS[format_]).read_text(encoding="utf-8"))


@functools.cache
def _validateur(format_):
    return Draft202012Validator(schema(format_), registry=_registre())


@functools.cache
def _validateur_definition(ref):
    return Draft202012Validator({"$ref": ref}, registry=_registre())


def conforme(ref: str, valeur) -> bool:
    """La valeur suit-elle la définition `ref` (`urn:raton:schema:…`, éventuellement suivie de
    `#/$defs/…`) ?"""
    return _validateur_definition(ref).is_valid(valeur)


def lisible(chemin: str) -> str:
    """Le chemin d'un fichier, prêt à être écrit : ses octets qui ne sont pas de l'UTF-8 sont remplacés."""
    return os.fsencode(chemin).decode("utf-8", errors="replace")


def citable(chemin: str) -> bool:
    """Un rapport peut-il citer ce fichier ?"""
    return lisible(chemin) == chemin and conforme("urn:raton:schema:constat:v0#/$defs/chemin", chemin)


NON_CITABLE = "chemin qu'un rapport ne peut pas citer (plus de 500 caractères, ou nom illisible) : le raccourcir ou le renommer"


def _chemin_json(erreur):
    return "/".join(str(p) for p in erreur.absolute_path) or "(racine)"


def ancien_format(doc):
    """Quoi faire d'un fichier écrit dans un format que Raton ne lit plus ; None sinon."""
    lu = doc.get("format") if isinstance(doc, dict) else None
    return f"le format {lu} n'est plus lu : {ANCIENS_FORMATS[lu]}" if isinstance(lu, str) and lu in ANCIENS_FORMATS else None


def non_conforme(chemin, doc, sinon):
    """Exception à lever pour un fichier refusé : l'ancien format d'abord, il dit quoi faire."""
    return ErreurFormat(f"{chemin} : {ancien_format(doc) or sinon}")


def erreurs_schema(doc, formats):
    """Valide doc contre le schéma de son champ format, parmi les formats acceptés.
    Renvoie (format, erreurs)."""
    if not isinstance(doc, dict) or doc.get("format") not in formats:
        if ancien := ancien_format(doc):
            return None, [ancien]
        return None, [f"champ « format » absent ou inconnu (attendu : {', '.join(formats)})"]
    format_ = doc["format"]
    erreurs = [
        f"{_chemin_json(e)} : {e.message}"
        for e in sorted(_validateur(format_).iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))
    ]
    return format_, erreurs


# --- Rendu -------------------------------------------------------------------


_MD_SPECIAUX = str.maketrans({c: "\\" + c for c in "\\`*_[]<>|#"})


def md_inerte(texte):
    """Texte de l'auteur rendu inerte en Markdown : pas de lien, d'image, de balise
    ni de mise en forme qui changerait ce que le valideur croit lire."""
    return " ".join(str(texte).split()).translate(_MD_SPECIAUX)


# --- Identifiants -------------------------------------------------------------


def ids(liste):
    return [e.get("id") for e in liste or [] if isinstance(e, dict)]


def doublons(section, liste):
    vus, res = set(), []
    for i in ids(liste):
        if i in vus:
            res.append(f"{section} : identifiant en double {i}")
        vus.add(i)
    return res


def refs_inconnues(contexte, refs, connus):
    return [f"{contexte} : référence inconnue {r}" for r in refs or [] if r not in connus]
