#!/usr/bin/env python3
"""Fait tester les règles maison d'Opengrep par Opengrep lui-même, sur leurs exemples.

    tester_regles.py --opengrep opengrep --regles plugin/regles/opengrep --exemples tests/regles
    tester_regles.py --opengrep opengrep --publiees /opt/raton/regles/opengrep-publiees.yaml

Lancé dans GitHub Actions à chaque envoi (--github écrit les écarts sous forme
d'annotations) et à la construction de l'image, qui s'arrête au premier écart. Les exemples
de plugin/regles/opengrep/x.yaml sont dans <exemples>/x/, à toute profondeur ; ils sont
analysés ensemble, ce qui teste aussi le passage d'une donnée d'un fichier à l'autre.

Opengrep lit une copie des exemples : pour suivre une donnée entre deux fichiers, `opengrep
test` ignore d'office ce qui se trouve sous un dossier nommé tests/. Il est lancé dans cette
copie, où il lit le tsconfig.json des exemples.

--publiees vérifie seulement qu'Opengrep lit toutes les règles publiées et rend leurs
identifiants tels quels, sur un témoin de trois lignes.

Seule la bibliothèque standard est utilisée. Format lu : `opengrep test --json` 2.1.0.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DELAI = 600  # secondes
ANNOTATIONS_MAX = 10  # GitHub n'en garde pas plus par étape
TEMOIN = "python.lang.security.audit.subprocess-shell-true.subprocess-shell-true"
CODE_TEMOIN = "import subprocess\n\nsubprocess.run(commande, shell=True)\n"


def commande(exe: str, regles: Path, exemples: Path) -> list[str]:
    return [str(exe), "test", "--strict", "--json", "--enable-interfile", "--taint-intrafile",
            "--config", str(regles), str(exemples)]


def _type(erreur: dict) -> str:
    """« type » est une chaîne, ou une liste dont le premier élément est le nom."""
    t = erreur.get("type")
    return str(t[0] if isinstance(t, list) and t else t)


def ecarts(sortie: dict) -> list[tuple[str, int, str]]:
    """(fichier, ligne, message) de chaque écart entre les exemples et ce qu'Opengrep trouve."""
    res = []
    for contenu in sortie["results"].values():
        for identifiant, r in contenu["checks"].items():
            avant = len(res)
            for fichier, lignes in r["matches"].items():
                attendues, trouvees = set(lignes["expected_lines"]), set(lignes["reported_lines"])
                for n in sorted(attendues ^ trouvees):
                    res.append((fichier, n, f"{identifiant} : " + ("rien trouvé, un constat était attendu" if n in attendues
                                                                  else "constat en trop")))
            for e in r.get("errors") or []:
                res.append((str(e.get("path") or "exemples"), 1,
                            f"{identifiant} : {_type(e)}, {' '.join(str(e.get('message') or '').split())}"[:500]))
            if not r["passed"] and len(res) == avant:
                res.append(("exemples", 1, f"{identifiant} : refusée par opengrep sans autre détail"))
    res += [(str(f), 1, "aucun exemple pour ces règles") for f in sortie.get("config_missing_tests") or []]
    res += [(str(e.get("file")), 1, f"règles illisibles ({e.get('reason')})") for e in sortie.get("config_with_errors") or []]
    return res


def _relatif(fichier: str) -> str:
    """Chemin relatif au répertoire courant, que GitHub sait rattacher au dépôt."""
    try:
        return str(Path(fichier).relative_to(Path.cwd()))
    except ValueError:
        return fichier


def _donnees(texte: str) -> str:
    return texte.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _signaler(titre: str, trouves, github: bool) -> None:
    lignes = [f"{_relatif(f)}:{n} : {m}" for f, n, m in trouves]
    print("\n".join([titre, *lignes]))
    if github:
        # La première annotation dit tout : les suivantes ne font que montrer l'endroit.
        print(f"::error title=Règles d'Opengrep::{_donnees(chr(10).join([titre, *lignes]))}")
        for f, n, m in trouves[: ANNOTATIONS_MAX - 1]:
            print(f"::error file={_relatif(f)},line={n}::{_donnees(m)}")


def _lancer(argv: list[str], maison: str, dossier: Path):
    env = {"PATH": os.environ.get("PATH", ""), "HOME": maison, "TMPDIR": maison, "LANG": "C.UTF-8"}
    return subprocess.run(argv, env=env, cwd=dossier, stdin=subprocess.DEVNULL, capture_output=True, timeout=DELAI, check=False)


def _publiees(exe: str, regles: Path, github: bool) -> int:
    with tempfile.TemporaryDirectory(prefix="raton-regles-") as maison:
        dossier = Path(maison).resolve() / "temoin"
        dossier.mkdir()
        (dossier / "temoin.py").write_text(CODE_TEMOIN, encoding="utf-8")
        res = _lancer([exe, "scan", "--config", str(regles), "--no-rewrite-rule-ids", "--no-git-ignore", "--json", str(dossier)],
                      maison, dossier)
    journal = "\n".join(res.stderr.decode("utf-8", errors="replace").strip().splitlines()[-40:])
    try:
        sortie = json.loads(res.stdout)
        trouves = [(regles.name, 1, f"{e.get('rule_id')} : {_type(e)}, {' '.join(str(e.get('message') or '').split())}"[:500])
                   for e in sortie["errors"]]
        identifiants = {r["check_id"] for r in sortie["results"]}
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        _signaler(f"opengrep : sortie illisible, code {res.returncode} ({type(e).__name__})\n{journal}", [], github)
        return 1
    if not trouves and TEMOIN not in identifiants:
        trouves = [(regles.name, 1, f"le témoin n'est pas signalé par {TEMOIN}, mais par : {sorted(identifiants)}")]
    if trouves or res.returncode != 0:
        _signaler(f"règles publiées : {len(trouves)} écart(s), code {res.returncode}\n{journal}", trouves, github)
        return 1
    print(f"{sum(l.startswith('- id: ') for l in regles.read_text(encoding='utf-8').splitlines())} règle(s) publiée(s) chargée(s)")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tester_regles.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--opengrep", required=True, help="exécutable d'Opengrep")
    parser.add_argument("--regles", help="dossier des règles maison")
    parser.add_argument("--exemples", help="dossier des exemples annotés")
    parser.add_argument("--publiees", help="fichier des règles publiées, à charger seulement")
    parser.add_argument("--github", action="store_true", help="écrire aussi les écarts en annotations de GitHub Actions")
    args = parser.parse_args(argv)
    if args.publiees:
        return _publiees(args.opengrep, Path(args.publiees).resolve(), args.github)
    if not args.regles or not args.exemples:
        parser.error("--regles et --exemples, ou --publiees, sont obligatoires")
    with tempfile.TemporaryDirectory(prefix="raton-regles-") as maison:
        copie = Path(maison).resolve() / "exemples"
        shutil.copytree(args.exemples, copie, ignore=shutil.ignore_patterns("__pycache__"))
        res = _lancer(commande(args.opengrep, Path(args.regles).resolve(), copie), maison, copie)
    rendu, erreurs = (f.decode("utf-8", errors="replace").replace(str(copie), str(args.exemples)) for f in (res.stdout, res.stderr))
    journal = "\n".join(erreurs.strip().splitlines()[-40:])
    try:
        sortie = json.loads(rendu)
        trouves = ecarts(sortie)
        testees = sum(len(c["checks"]) for c in sortie["results"].values())
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        _signaler(f"opengrep : sortie illisible, code {res.returncode} ({type(e).__name__})\n{journal}", [], args.github)
        return 1
    if trouves:
        _signaler(f"{len(trouves)} écart(s) :" + (f"\n{journal}" if sortie.get("config_with_errors") else ""), trouves,
                  args.github)
        return 1
    if not testees:
        _signaler("aucune règle testée" + (f"\n{journal}" if journal else ""), [], args.github)
        return 1
    if res.returncode != 0:
        _signaler(f"opengrep : code {res.returncode} sans écart\n{journal}", [], args.github)
        return 1
    print(f"{testees} règle(s) testée(s), aucun écart")
    return 0


if __name__ == "__main__":
    sys.exit(main())
