#!/usr/bin/env python3
"""Télécharge un outil décrit dans le manifeste, vérifie sa somme et en extrait l'exécutable.

  telecharger.py verifier [--manifeste ci/outils.toml]
  telecharger.py sommes OUTIL [--manifeste ci/outils.toml] [--miroir URL]
  telecharger.py OUTIL ARCH DESTINATION [--manifeste ci/outils.toml] [--miroir URL]

« verifier » contrôle le manifeste : dépôt, version, adresse, architectures et sommes bien
formés. Le téléchargement fait d'abord ce contrôle pour l'outil demandé. Rien n'est extrait
si la somme ne correspond pas. Seul le membre nommé est extrait, et seulement s'il s'agit
d'un fichier ordinaire : ni chemin choisi par l'archive, ni lien.

« sommes » recalcule les sommes d'un outil (nom dans le manifeste, ou son dépôt GitHub) pour
la version inscrite, à partir des archives servies par le miroir JFrog, et les réécrit dans
le manifeste. Renovate l'appelle après avoir changé la version (renovate.json). Il vérifie
au passage que chaque archive contient bien l'exécutable attendu. Rien n'est exécuté.

Le délai de carence n'est pas contrôlé ici : Renovate ne propose une version qu'une fois ce
délai passé (minimumReleaseAge).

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
    """Ce qui ne va pas dans le manifeste : dépôt, version, adresse, architectures ou
    sommes absents ou mal formés."""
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
            if not SOMME.fullmatch(str(e.get("sha256", {}).get(arch, ""))):
                res.append(f"outils.{nom} : somme SHA-256 {arch} absente ou mal formée")
            if arch not in e.get("arch", {}):
                res.append(f"outils.{nom} : nom d'architecture {arch} absent")
        url = e.get("url", "")
        if not ("{miroir}" in url and "{arch}" in url and ("{version}" in url or "{numero}" in url)):
            res.append(f"outils.{nom} : l'URL doit contenir {{miroir}}, {{arch}}, et {{version}} ou {{numero}}")
        if not e.get("membre"):
            res.append(f"outils.{nom} : membre de l'archive absent")
    return res


def trouver(manifeste, outil):
    """Nom et entrée d'un outil, désigné par son nom dans le manifeste ou par son dépôt."""
    for nom, e in manifeste.get("outils", {}).items():
        if outil in (nom, e.get("depot")):
            return nom, e
    raise ErreurManifeste(f"{outil} : outil absent du manifeste")


def adresse(outil, arch, miroir):
    return outil["url"].format(
        miroir=miroir.rstrip("/"),
        depot=outil["depot"],
        version=outil["version"],
        numero=outil["version"].removeprefix("v"),
        arch=outil["arch"][arch],
    )


def _archive(url):
    """Télécharge l'archive dans un fichier temporaire ; renvoie le fichier et sa somme."""
    f = tempfile.TemporaryFile()
    try:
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
        return f, somme.hexdigest()
    except BaseException:
        f.close()
        raise


def _membre(archive, membre, url):
    try:
        info = archive.getmember(membre)
    except KeyError:
        raise ErreurManifeste(f"{url} : {membre} absent de l'archive") from None
    if not info.isreg():
        raise ErreurManifeste(f"{url} : {membre} n'est pas un fichier ordinaire")
    return info


def telecharger(url, attendu, membre, destination):
    f, somme = _archive(url)
    with f:
        if somme != attendu:
            raise ErreurManifeste(f"{url} : somme SHA-256 inattendue {somme}, attendue {attendu}")
        with tarfile.open(fileobj=f, mode="r:gz") as archive:
            info = _membre(archive, membre, url)
            with archive.extractfile(info) as source, open(destination, "wb") as cible:
                shutil.copyfileobj(source, cible)
    os.chmod(destination, 0o755)


def calculer_sommes(outil, miroir):
    """Somme de l'archive de chaque architecture, après avoir vérifié qu'elle contient
    l'exécutable attendu."""
    sommes = {}
    for arch in ARCHITECTURES:
        url = adresse(outil, arch, miroir)
        f, somme = _archive(url)
        with f, tarfile.open(fileobj=f, mode="r:gz") as archive:
            _membre(archive, outil["membre"], url)
        sommes[arch] = somme
    return sommes


def ecrire_sommes(chemin, nom, sommes):
    """Remplace la ligne sha256 de la section de l'outil, sans toucher au reste du fichier."""
    texte = Path(chemin).read_text(encoding="utf-8")
    entete = re.search(rf"^\[outils\.{re.escape(nom)}\]$", texte, re.M)
    if entete is None:
        raise ErreurManifeste(f"section [outils.{nom}] introuvable")
    suivante = re.compile(r"^\[", re.M).search(texte, entete.end())
    fin = suivante.start() if suivante else len(texte)
    section = texte[entete.end():fin]
    lignes = re.findall(r"^sha256 = .*$", section, re.M)
    if len(lignes) != 1:
        raise ErreurManifeste(f"[outils.{nom}] : une ligne « sha256 = … » attendue, {len(lignes)} trouvée(s)")
    nouvelle = "sha256 = { " + ", ".join(f'{a} = "{sommes[a]}"' for a in ARCHITECTURES) + " }"
    section = section.replace(lignes[0], nouvelle)
    resultat = texte[:entete.end()] + section + texte[fin:]
    if tomllib.loads(resultat)["outils"][nom]["sha256"] != sommes:
        raise ErreurManifeste(f"[outils.{nom}] : sommes mal réécrites")
    Path(chemin).write_text(resultat, encoding="utf-8")


def _propres(problemes, nom):
    return [p for p in problemes if p.startswith((f"outils.{nom} ", f"outils.{nom}."))]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="telecharger.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("commande", help="« verifier », « sommes », ou le nom d'un outil à télécharger")
    parser.add_argument("arguments", nargs="*", help="sommes : OUTIL ; téléchargement : ARCH DESTINATION")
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
        if args.commande == "sommes":
            if len(args.arguments) != 1:
                parser.error("sommes attend un seul argument : l'outil")
            nom, outil = trouver(manifeste, args.arguments[0])
            propres = [p for p in _propres(problemes, nom) if "somme SHA-256" not in p]
            if propres:
                raise ErreurManifeste(" ; ".join(propres))
            sommes = calculer_sommes(outil, args.miroir)
            ecrire_sommes(args.manifeste, nom, sommes)
            for arch in ARCHITECTURES:
                print(f"{nom} {outil['version']} {arch} : {sommes[arch]}")
            return 0
        if len(args.arguments) != 2 or args.arguments[0] not in ARCHITECTURES:
            parser.error(f"téléchargement : ARCH ({' ou '.join(ARCHITECTURES)}) et DESTINATION sont obligatoires")
        arch, destination = args.arguments
        nom, outil = trouver(manifeste, args.commande)
        propres = _propres(problemes, nom)
        if propres:
            raise ErreurManifeste(" ; ".join(propres))
        telecharger(adresse(outil, arch, args.miroir), outil["sha256"][arch], outil["membre"], destination)
        print(f"{destination} : {nom} {outil['version']}, somme vérifiée ({outil['sha256'][arch][:12]}…)")
        return 0
    except (ErreurManifeste, OSError, tarfile.TarError, tomllib.TOMLDecodeError) as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
