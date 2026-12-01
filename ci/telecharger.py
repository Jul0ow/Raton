#!/usr/bin/env python3
"""Télécharge un outil décrit dans le manifeste, vérifie sa somme et en extrait l'exécutable.

  telecharger.py verifier [--manifeste ci/outils.toml]
  telecharger.py OUTIL ARCH DESTINATION [--manifeste ci/outils.toml] [--miroir URL]

« verifier » contrôle le manifeste : sommes bien formées, délai de carence respecté par
chaque version adoptée. Le téléchargement fait d'abord ce contrôle pour l'outil demandé.
Rien n'est extrait si la somme ne correspond pas. Seul le membre nommé est extrait, et
seulement s'il s'agit d'un fichier ordinaire : ni chemin choisi par l'archive, ni lien.

Sert à la construction de l'image d'outillage. Bibliothèque standard seulement : il tourne
avant l'installation de toute dépendance.
"""

import argparse
import datetime as dt
import hashlib
import os
import re
import shutil
import sys
import tarfile
import tempfile
import tomllib
import urllib.request
from pathlib import Path

MANIFESTE = Path(__file__).resolve().parent / "outils.toml"
TAILLE_MAX = 500_000_000
SOMME = re.compile(r"[0-9a-f]{64}")


class ErreurManifeste(Exception):
    pass


def charger(chemin=MANIFESTE):
    with open(chemin, "rb") as f:
        return tomllib.load(f)


def _date(valeur, ou):
    if isinstance(valeur, dt.date) and not isinstance(valeur, dt.datetime):
        return valeur
    raise ErreurManifeste(f"{ou} : date attendue (AAAA-MM-JJ)")


def erreurs(manifeste):
    """Ce qui ne va pas dans le manifeste : délai de carence non respecté, sommes ou
    architectures manquantes."""
    res = []
    carence = manifeste.get("carence_jours")
    if not isinstance(carence, int) or carence < 0:
        return ["carence_jours : entier positif attendu"]
    entrees = [(f"outils.{n}", e) for n, e in manifeste.get("outils", {}).items()]
    entrees += [(f"python.{n}", e) for n, e in manifeste.get("python", {}).items()]
    for ou, e in entrees:
        try:
            publie, adopte = _date(e.get("publie"), f"{ou}.publie"), _date(e.get("adopte"), f"{ou}.adopte")
        except ErreurManifeste as err:
            res.append(str(err))
            continue
        if (adopte - publie).days < carence:
            res.append(
                f"{ou} {e.get('version')} : adoptée {(adopte - publie).days} jour(s) après sa publication, "
                f"le délai de carence est de {carence} jours"
            )
    for nom, e in manifeste.get("outils", {}).items():
        for arch in ("amd64", "arm64"):
            if not SOMME.fullmatch(str(e.get("sha256", {}).get(arch, ""))):
                res.append(f"outils.{nom} : somme SHA-256 {arch} absente ou mal formée")
            if arch not in e.get("arch", {}):
                res.append(f"outils.{nom} : nom d'architecture {arch} absent")
        if "{version}" not in e.get("url", "") or "{miroir}" not in e.get("url", ""):
            res.append(f"outils.{nom} : l'URL doit contenir {{miroir}} et {{version}}")
    return res


def adresse(outil, arch, miroir):
    return outil["url"].format(miroir=miroir.rstrip("/"), version=outil["version"], arch=outil["arch"][arch])


def telecharger(url, attendu, membre, destination):
    with tempfile.TemporaryFile() as f:
        with urllib.request.urlopen(url, timeout=300) as reponse:
            lus = 0
            while bloc := reponse.read(1 << 20):
                lus += len(bloc)
                if lus > TAILLE_MAX:
                    raise ErreurManifeste(f"{url} : archive de plus de {TAILLE_MAX // 1_000_000} Mo")
                f.write(bloc)
        f.seek(0)
        somme = hashlib.sha256()
        while bloc := f.read(1 << 20):
            somme.update(bloc)
        if somme.hexdigest() != attendu:
            raise ErreurManifeste(f"{url} : somme SHA-256 inattendue {somme.hexdigest()}, attendue {attendu}")
        f.seek(0)
        with tarfile.open(fileobj=f, mode="r:gz") as archive:
            try:
                info = archive.getmember(membre)
            except KeyError:
                raise ErreurManifeste(f"{url} : {membre} absent de l'archive") from None
            if not info.isreg():
                raise ErreurManifeste(f"{url} : {membre} n'est pas un fichier ordinaire")
            with archive.extractfile(info) as source, open(destination, "wb") as cible:
                shutil.copyfileobj(source, cible)
    os.chmod(destination, 0o755)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="telecharger.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("outil", help="nom de l'outil dans le manifeste, ou « verifier »")
    parser.add_argument("arch", nargs="?", choices=["amd64", "arm64"])
    parser.add_argument("destination", nargs="?")
    parser.add_argument("--manifeste", default=str(MANIFESTE))
    parser.add_argument("--miroir", default="https://github.com", help="dépôt générique de JFrog vers github.com")
    args = parser.parse_args(argv)
    try:
        manifeste = charger(args.manifeste)
        problemes = erreurs(manifeste)
        if args.outil == "verifier":
            for p in problemes:
                print(f"erreur : {p}", file=sys.stderr)
            if not problemes:
                print(f"manifeste valide ; délai de carence : {manifeste['carence_jours']} jours")
            return 1 if problemes else 0
        if not args.arch or not args.destination:
            parser.error("ARCH et DESTINATION sont obligatoires pour télécharger")
        outil = manifeste.get("outils", {}).get(args.outil)
        if outil is None:
            raise ErreurManifeste(f"{args.outil} : outil absent du manifeste")
        propres = [p for p in problemes if p.startswith((f"outils.{args.outil} ", f"outils.{args.outil}."))]
        if propres:
            raise ErreurManifeste(" ; ".join(propres))
        telecharger(adresse(outil, args.arch, args.miroir), outil["sha256"][args.arch], outil["membre"], args.destination)
        print(f"{args.destination} : {args.outil} {outil['version']}, somme vérifiée ({outil['sha256'][args.arch][:12]}…)")
        return 0
    except (ErreurManifeste, OSError, tomllib.TOMLDecodeError) as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
