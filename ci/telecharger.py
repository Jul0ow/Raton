#!/usr/bin/env python3
"""Télécharge un outil décrit dans le manifeste et en extrait l'exécutable.

  telecharger.py verifier [--manifeste ci/outils.toml]
  telecharger.py OUTIL ARCH DESTINATION [--manifeste ci/outils.toml] [--miroir URL]

« verifier » contrôle le manifeste : dépôt, version, adresse et architectures bien formés.
Le téléchargement fait d'abord ce contrôle pour l'outil demandé. Seul le membre nommé est
extrait, et seulement s'il s'agit d'un fichier ordinaire : ni chemin choisi par l'archive,
ni lien.

Les archives ne sont pas vérifiées par une somme épinglée : l'équipe DevOps fait confiance à
JFrog, d'où elles viennent (décision 18 de docs/controles.md). La somme de l'archive reçue
est écrite dans le journal de construction. Les versions sont tenues à jour par Renovate,
après le délai de carence (renovate.json).

Sert à la construction de l'image d'outillage. Bibliothèque standard seulement : il tourne
avant l'installation de toute dépendance.
"""

import argparse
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
ARCHITECTURES = ("amd64", "arm64")
DEPOT = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
VERSION = re.compile(r"v?[0-9][0-9A-Za-z.+-]*")


class ErreurManifeste(Exception):
    pass


def charger(chemin=MANIFESTE):
    with open(chemin, "rb") as f:
        return tomllib.load(f)


def erreurs(manifeste):
    """Ce qui ne va pas dans le manifeste : dépôt, version, adresse ou architectures absents
    ou mal formés."""
    outils = manifeste.get("outils")
    if not isinstance(outils, dict) or not outils:
        return ["aucun outil dans le manifeste"]
    res = []
    for nom, e in outils.items():
        if not DEPOT.fullmatch(str(e.get("depot", ""))):
            res.append(f"outils.{nom} : dépôt GitHub (« propriétaire/nom ») absent ou mal formé")
        if not VERSION.fullmatch(str(e.get("version", ""))):
            res.append(f"outils.{nom} : version absente ou mal formée")
        for arch in ARCHITECTURES:
            if arch not in e.get("arch", {}):
                res.append(f"outils.{nom} : nom d'architecture {arch} absent")
        url = e.get("url", "")
        if not ("{miroir}" in url and "{arch}" in url and ("{version}" in url or "{numero}" in url)):
            res.append(f"outils.{nom} : l'URL doit contenir {{miroir}}, {{arch}}, et {{version}} ou {{numero}}")
        if not e.get("membre"):
            res.append(f"outils.{nom} : membre de l'archive absent")
    return res


def trouver(manifeste, outil):
    e = manifeste.get("outils", {}).get(outil)
    if e is None:
        raise ErreurManifeste(f"{outil} : outil absent du manifeste")
    return e


def adresse(outil, arch, miroir):
    return outil["url"].format(
        miroir=miroir.rstrip("/"),
        depot=outil["depot"],
        version=outil["version"],
        numero=outil["version"].removeprefix("v"),
        arch=outil["arch"][arch],
    )


def telecharger(url, membre, destination):
    """Extrait le membre de l'archive ; renvoie la somme SHA-256 de l'archive reçue."""
    with tempfile.TemporaryFile() as f:
        somme = hashlib.sha256()
        with urllib.request.urlopen(url, timeout=300) as reponse:
            lus = 0
            while bloc := reponse.read(1 << 20):
                lus += len(bloc)
                if lus > TAILLE_MAX:
                    raise ErreurManifeste(f"{url} : archive de plus de {TAILLE_MAX // 1_000_000} Mo")
                somme.update(bloc)
                f.write(bloc)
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
    return somme.hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="telecharger.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("commande", help="« verifier », ou le nom d'un outil à télécharger")
    parser.add_argument("arguments", nargs="*", help="téléchargement : ARCH DESTINATION")
    parser.add_argument("--manifeste", default=str(MANIFESTE))
    parser.add_argument("--miroir", default="https://github.com", help="dépôt générique de JFrog où arrivent les versions des outils")
    args = parser.parse_args(argv)
    try:
        manifeste = charger(args.manifeste)
        problemes = erreurs(manifeste)
        if args.commande == "verifier":
            if args.arguments:
                parser.error("verifier ne prend pas d'argument")
            for p in problemes:
                print(f"erreur : {p}", file=sys.stderr)
            if not problemes:
                print(f"manifeste valide : {', '.join(manifeste['outils'])}")
            return 1 if problemes else 0
        if len(args.arguments) != 2 or args.arguments[0] not in ARCHITECTURES:
            parser.error(f"téléchargement : ARCH ({' ou '.join(ARCHITECTURES)}) et DESTINATION sont obligatoires")
        arch, destination = args.arguments
        outil = trouver(manifeste, args.commande)
        propres = [p for p in problemes if p.startswith((f"outils.{args.commande} ", f"outils.{args.commande}."))]
        if propres:
            raise ErreurManifeste(" ; ".join(propres))
        url = adresse(outil, arch, args.miroir)
        somme = telecharger(url, outil["membre"], destination)
        print(f"{destination} : {args.commande} {outil['version']} ({arch}), archive {url}, sha256 {somme}")
        return 0
    except (ErreurManifeste, OSError, tarfile.TarError, tomllib.TOMLDecodeError) as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
