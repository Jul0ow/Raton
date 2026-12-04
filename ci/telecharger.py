#!/usr/bin/env python3
"""Télécharge un outil décrit dans le manifeste, vérifie sa somme et en extrait l'exécutable.

  telecharger.py verifier [--manifeste ci/outils.toml]
  telecharger.py OUTIL ARCH DESTINATION [--manifeste ci/outils.toml] [--miroir URL]

« verifier » contrôle le manifeste : chaque architecture a son dépôt, sa version et sa somme,
bien formés, et toutes les architectures d'un outil ont le même dépôt et la même version.
Le téléchargement fait d'abord ce contrôle pour l'outil demandé. Rien n'est extrait si la
somme ne correspond pas. Seul le membre nommé est extrait, et seulement s'il s'agit d'un
fichier ordinaire : ni chemin choisi par l'archive, ni lien.

Les versions et les sommes ne sont pas écrites par ce script : Renovate les met à jour
ensemble, après le délai de carence (renovate.json).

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
SOMME = re.compile(r"[0-9a-f]{64}")
DEPOT = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
VERSION = re.compile(r"v?[0-9][0-9A-Za-z.+-]*")


class ErreurManifeste(Exception):
    pass


def charger(chemin=MANIFESTE):
    with open(chemin, "rb") as f:
        return tomllib.load(f)


def erreurs(manifeste):
    """Ce qui ne va pas dans le manifeste : champs absents ou mal formés, architectures
    d'un même outil en désaccord."""
    outils = manifeste.get("outils")
    if not isinstance(outils, dict) or not outils:
        return ["aucun outil dans le manifeste"]
    res = []
    for nom, e in outils.items():
        url = e.get("url", "")
        if not ("{miroir}" in url and "{archive}" in url and ("{version}" in url or "{numero}" in url)):
            res.append(f"outils.{nom} : l'URL doit contenir {{miroir}}, {{archive}}, et {{version}} ou {{numero}}")
        if not e.get("membre"):
            res.append(f"outils.{nom} : membre de l'archive absent")
        lignes = {}
        for arch in ARCHITECTURES:
            ligne = e.get(arch)
            if not isinstance(ligne, dict):
                res.append(f"outils.{nom} : ligne {arch} absente")
                continue
            lignes[arch] = ligne
            if not DEPOT.fullmatch(str(ligne.get("depot", ""))):
                res.append(f"outils.{nom}.{arch} : dépôt GitHub (« propriétaire/nom ») absent ou mal formé")
            if not VERSION.fullmatch(str(ligne.get("version", ""))):
                res.append(f"outils.{nom}.{arch} : version absente ou mal formée")
            if not ligne.get("archive"):
                res.append(f"outils.{nom}.{arch} : nom d'architecture de l'archive absent")
            if not SOMME.fullmatch(str(ligne.get("sha256", ""))):
                res.append(f"outils.{nom}.{arch} : somme SHA-256 absente ou mal formée")
        if len({(l.get("depot"), l.get("version")) for l in lignes.values()}) > 1:
            res.append(f"outils.{nom} : les architectures n'ont pas le même dépôt ou la même version")
    return res


def trouver(manifeste, outil):
    e = manifeste.get("outils", {}).get(outil)
    if e is None:
        raise ErreurManifeste(f"{outil} : outil absent du manifeste")
    return e


def adresse(outil, arch, miroir):
    ligne = outil[arch]
    return outil["url"].format(
        miroir=miroir.rstrip("/"),
        depot=ligne["depot"],
        version=ligne["version"],
        numero=ligne["version"].removeprefix("v"),
        archive=ligne["archive"],
    )


def telecharger(url, attendu, membre, destination):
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
    parser.add_argument("commande", help="« verifier », ou le nom d'un outil à télécharger")
    parser.add_argument("arguments", nargs="*", help="téléchargement : ARCH DESTINATION")
    parser.add_argument("--manifeste", default=str(MANIFESTE))
    parser.add_argument("--miroir", default="https://github.com", help="dépôt générique de JFrog vers github.com")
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
        ligne = outil[arch]
        telecharger(adresse(outil, arch, args.miroir), ligne["sha256"], outil["membre"], destination)
        print(f"{destination} : {args.commande} {ligne['version']}, somme vérifiée ({ligne['sha256'][:12]}…)")
        return 0
    except (ErreurManifeste, OSError, tarfile.TarError, tomllib.TOMLDecodeError) as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
