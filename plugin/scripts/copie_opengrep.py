#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Copie de l'application que lit Opengrep : ses fichiers de code, ceux qu'aucune règle ne
couvre, et les tsconfig.json, que Raton remplace.

Opengrep 2.1.0 lit les tsconfig.json du code analysé (src/project_index/Ts_modules.ml) pour
suivre une donnée d'un fichier à l'autre : les « exclude » de tous, qui permettraient à l'auteur
d'y soustraire des fichiers, et les alias (« @/lib/db ») du seul qui est à la racine. Raton les
retire de la copie et y met le sien : aucun « exclude », et les alias de tous.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
from collections import Counter
from pathlib import Path, PurePosixPath

from convertisseur_opengrep import LANGAGE_DE

LUS_PAR_OPENGREP = {"tsconfig.json", "tsconfig.build.json"}
_CONFIG_TS = re.compile(r"[tj]sconfig[\w.-]*\.json")
TAILLE_CONFIG_MAX = 1_000_000
ALIAS_MAX = 1000
ALIAS_NON_LU = "illisible : les alias de ce fichier ne sont pas suivis d'un fichier à l'autre"

SANS_REGLE = {
    ".vue", ".svelte", ".astro", ".html", ".htm", ".ejs", ".hbs", ".jinja", ".jinja2", ".j2", ".twig", ".erb", ".jsp",
    ".sh", ".bash", ".zsh", ".fish", ".ps1", ".psm1", ".bat", ".cmd", ".ipynb", ".pyx", ".sql", ".rs", ".c", ".h", ".cc",
    ".cpp", ".cxx", ".hpp", ".m", ".mm", ".swift", ".scala", ".groovy", ".gradle", ".clj", ".dart", ".lua", ".pl", ".pm",
    ".r", ".jl", ".ex", ".exs", ".erl", ".hs", ".ml", ".fs", ".vb", ".sol", ".tf",
}
COMPILE = {".pyc", ".pyo", ".pyd", ".so", ".dll", ".dylib", ".exe", ".node", ".wasm", ".class", ".jar", ".war", ".o", ".a"}
_JSONC = re.compile(r'("(?:[^"\\]|\\.)*(?:"|\Z))|//[^\n]*|/\*.*?(?:\*/|\Z)', re.S)
_VIRGULE = re.compile(r'("(?:[^"\\]|\\.)*(?:"|\Z))|,(?=\s*[}\]])', re.S)


def _nom(chemin, copie):
    """Chemin relatif, lisible même si le nom n'est pas de l'UTF-8."""
    return os.fsencode(os.path.relpath(chemin, copie)).decode("utf-8", errors="replace")


def code_a_lire(copie: Path) -> tuple[dict[str, int], list[tuple[str, str]]]:
    """({fichier: taille} des fichiers qu'Opengrep doit lire, (élément, motif) de ce qu'aucune
    règle ne couvre, compté par extension)."""
    attendus, autres = {}, Counter()
    for racine, _, fichiers in os.walk(copie):
        for nom in fichiers:
            chemin = os.path.join(racine, nom)
            extension = PurePosixPath(nom).suffix.lower()
            if extension in LANGAGE_DE:
                attendus[_nom(chemin, copie)] = os.path.getsize(chemin)
            elif extension in SANS_REGLE or extension in COMPILE:
                autres[extension] += 1
            elif not extension:
                with open(chemin, "rb") as f:
                    autres[""] += f.read(2) == b"#!"
    declares = [(f"{n} fichier(s) {e}" if e else f"{n} fichier(s) sans extension qui commencent par #!",
                 "code compilé : non analysé" if e in COMPILE else "langage sans règle : code non analysé")
                for e, n in sorted(autres.items()) if n]
    return dict(sorted(attendus.items())), declares


def _alias(chemin: Path, dossier: str) -> dict[str, list[str]]:
    """{alias: chemins relatifs à la racine} d'un tsconfig, qui admet commentaires et virgules
    finales. ValueError s'il est illisible."""
    if chemin.stat().st_size > TAILLE_CONFIG_MAX:
        raise ValueError("trop gros")
    texte = _JSONC.sub(lambda m: m.group(1) or " ", chemin.read_text(encoding="utf-8-sig"))
    document = json.loads(_VIRGULE.sub(lambda m: m.group(1) or "", texte))
    options = document.get("compilerOptions") if isinstance(document, dict) else None
    chemins = options.get("paths") if isinstance(options, dict) else None
    if not isinstance(chemins, dict):
        return {}
    base = options.get("baseUrl") if isinstance(options.get("baseUrl"), str) else "."
    res = {}
    for alias, cibles in chemins.items():
        for cible in cibles if isinstance(cibles, list) else ():
            if isinstance(cible, str):
                relatif = posixpath.normpath(posixpath.join(dossier, base, cible))
                if not relatif.startswith(("..", "/")):
                    res.setdefault(alias, []).append(f"./{relatif}")
    return res


def remplacer_tsconfig(copie: Path) -> list[str]:
    """Met à la racine de la copie un tsconfig.json qui n'a que les alias de l'application, et
    retire ceux de l'auteur. Renvoie les fichiers illisibles."""
    alias, illisibles, a_retirer = {}, [], []
    for racine, reps, fichiers in os.walk(copie):
        reps.sort()
        for nom in sorted(f for f in fichiers if _CONFIG_TS.fullmatch(f)):
            chemin = Path(racine) / nom
            dossier = posixpath.normpath(_nom(racine, copie))
            try:
                for a, cibles in _alias(chemin, dossier).items():
                    connus = alias.setdefault(a, [])
                    connus += [c for c in dict.fromkeys(cibles) if c not in connus]
            except (OSError, ValueError, RecursionError):
                illisibles.append(_nom(chemin, copie))
            if nom in LUS_PAR_OPENGREP:
                a_retirer.append(chemin)
    for chemin in a_retirer:
        chemin.unlink()
    if alias:
        contenu = {"compilerOptions": {"paths": dict(list(alias.items())[:ALIAS_MAX])}}
        (copie / "tsconfig.json").write_text(json.dumps(contenu), encoding="utf-8")
    return illisibles
