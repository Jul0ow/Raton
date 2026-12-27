#!/usr/bin/env python3
"""Trie les règles publiées d'Opengrep : garde celles de sécurité, de confiance haute ou moyenne.

    regles_publiees.py ARCHIVE.tar.gz SORTIE.yaml --nombre 456

L'archive est celle du dépôt opengrep-rules, au commit de ci/outils.toml, prise par JFrog à
la construction de l'image (décision 31 de docs/controles.md). Elle est lue membre par
membre, sans rien écrire sur le disque ni rien exécuter. Les règles gardées sont celles des
langages que l'analyse déclare (LANGAGES), y compris ceux que les applications n'utilisent pas
encore (décision 35).

Opengrep ne garde que l'« id » d'une règle, et plusieurs règles publiées portent le même : le
chemin du fichier y est ajouté, sous la forme qu'affiche Semgrep. Le nombre attendu est dans le
manifeste : une archive incomplète ou changée arrête la construction.

Dépend de PyYAML.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tarfile
from collections import Counter
from pathlib import Path, PurePosixPath

import yaml

TAILLE_FICHIER_MAX = 2_000_000
CONFIANCES = ("HIGH", "MEDIUM")
LANGAGES = {
    "python": "Python", "python2": "Python", "python3": "Python", "py": "Python",
    "js": "JavaScript", "jsx": "JavaScript", "javascript": "JavaScript",
    "ts": "TypeScript", "tsx": "TypeScript", "typescript": "TypeScript",
    "java": "Java", "go": "Go", "golang": "Go", "ruby": "Ruby", "rb": "Ruby",
    "csharp": "C#", "C#": "C#", "cs": "C#", "php": "PHP", "kotlin": "Kotlin", "kt": "Kotlin",
}
_Lecteur = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class ErreurRegles(ValueError):
    pass


class _Ecrivain(yaml.SafeDumper):
    """Sans alias, qu'Opengrep refuse dans une règle, et avec les motifs sur plusieurs lignes."""

    def ignore_aliases(self, data):
        return True


_Ecrivain.add_representer(str, lambda e, texte: e.represent_scalar(
    "tag:yaml.org,2002:str", texte, style="|" if "\n" in texte else None))


def _gardee(regle) -> bool:
    if not isinstance(regle, dict) or not isinstance(regle.get("id"), str):
        return False
    metadata, langages = regle.get("metadata"), regle.get("languages")
    return (isinstance(metadata, dict) and isinstance(langages, list) and metadata.get("category") == "security"
            and str(metadata.get("confidence")).upper() in CONFIANCES and any(str(l) in LANGAGES for l in langages))


def selectionner(archive: Path) -> list[dict]:
    """Règles gardées, triées par identifiant."""
    res = []
    with tarfile.open(archive, mode="r:gz") as t:
        for membre in t:
            chemin = PurePosixPath(membre.name)
            if not membre.isreg() or chemin.suffix not in (".yaml", ".yml") or chemin.stem.endswith((".test", ".fixed")):
                continue
            if membre.size > TAILLE_FICHIER_MAX:
                raise ErreurRegles(f"{membre.name} : fichier trop gros ({membre.size} octets)")
            try:
                document = yaml.load(t.extractfile(membre).read(), Loader=_Lecteur)
            except (yaml.YAMLError, ValueError, RecursionError):
                continue  # exemple de fichier YAML invalide : le nombre attendu protège d'un oubli
            regles = document.get("rules") if isinstance(document, dict) else None
            prefixe = ".".join([*chemin.parts[1:-1], chemin.stem])  # sans le dossier racine de l'archive
            res += [{**r, "id": f"{prefixe}.{r['id']}"} for r in (regles if isinstance(regles, list) else []) if _gardee(r)]
    doubles = [i for i, n in Counter(r["id"] for r in res).items() if n > 1]
    if doubles:
        raise ErreurRegles(f"identifiant présent deux fois : {', '.join(sorted(doubles)[:5])}")
    return sorted(res, key=lambda r: r["id"])


def empreinte(regles: list[dict]) -> str:
    """Somme du contenu, indépendante de la mise en page : dit si deux images ont les mêmes règles."""
    return hashlib.sha256(json.dumps(regles, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="regles_publiees.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("archive")
    parser.add_argument("sortie")
    parser.add_argument("--nombre", type=int, required=True, help="nombre de règles attendu")
    args = parser.parse_args(argv)
    try:
        regles = selectionner(Path(args.archive))
        if len(regles) != args.nombre:
            raise ErreurRegles(f"{args.nombre} règles attendues, {len(regles)} trouvée(s)")
        texte = yaml.dump({"rules": regles}, Dumper=_Ecrivain, allow_unicode=True, sort_keys=False, width=10**6)
        Path(args.sortie).write_text(texte, encoding="utf-8")
    except (ErreurRegles, OSError, EOFError, tarfile.TarError, yaml.YAMLError) as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 1
    langages = Counter(l for r in regles for l in {LANGAGES[str(x)] for x in r["languages"] if str(x) in LANGAGES})
    print(f"{args.sortie} : {len(regles)} règle(s), empreinte {empreinte(regles)}")
    print("  " + ", ".join(f"{l} {n}" for l, n in langages.most_common()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
