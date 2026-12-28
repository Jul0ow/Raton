#!/usr/bin/env python3
"""Télécharge un outil décrit dans le manifeste et en tire l'exécutable.

  telecharger.py verifier [--manifeste ci/outils.toml]
  telecharger.py OUTIL ARCH DESTINATION --miroir URL [--manifeste ci/outils.toml]
  telecharger.py regles DESTINATION --miroir URL [--manifeste ci/outils.toml]

« verifier » contrôle le manifeste : dépôt, version, adresse et architectures bien formés.
L'adresse commence par {miroir}/{depot}/ : l'archive vient du dépôt générique de JFrog,
et du dossier de l'outil que Renovate suit. Un outil sans « depot » n'est pas publié sur
GitHub : son adresse commence par {miroir}/, et le miroir est son propre dépôt dans JFrog.
Le miroir n'a pas de valeur par défaut.
Le téléchargement fait d'abord ce contrôle pour l'outil demandé. D'une archive tar.gz (le
format par défaut), seul le membre nommé est extrait ({arch} y est permis), et seulement s'il
s'agit d'un fichier ordinaire : ni chemin choisi par l'archive, ni lien. Un outil publié en exécutable seul
(« format = "binaire" », sans membre) est écrit tel quel, à la même borne de taille.
« regles » télécharge l'archive des règles publiées d'Opengrep, au commit du manifeste, sans
l'ouvrir : ci/regles_publiees.py la trie.

Les fichiers ne sont pas vérifiés par une somme épinglée : l'équipe DevOps fait confiance à
JFrog, d'où ils viennent (décision 18 de docs/controles.md). La somme du fichier reçu est
écrite dans le journal de construction. Les versions sont tenues à jour par Renovate,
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
ELF = b"\x7fELF"  # premiers octets d'un exécutable Linux
GZIP = b"\x1f\x8b"
ENTETES = {ELF: "un exécutable Linux (ELF)", GZIP: "une archive gzip"}
TAILLE_MAX = 500_000_000
ARCHITECTURES = ("amd64", "arm64")
DEPOT = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
COMMIT = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"v?[0-9][0-9A-Za-z.+-]*")
NOM_ARCH = re.compile(r"[A-Za-z0-9_.-]+")
MEMBRE = re.compile(r"(?!.*\.\.)[A-Za-z0-9_](?:[A-Za-z0-9_./-]|\{arch\})*")
CHAMPS_URL = {"miroir", "depot", "version", "numero", "arch"}
CHAMP = re.compile(r"\{([^{}]*)\}")
FORMATS = ("tar.gz", "binaire")
URL_REGLES = "{miroir}/{depot}/archive/{commit}.tar.gz"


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
        if not isinstance(e, dict):
            res.append(f"outils.{nom} : doit être une table")
            continue
        if "depot" in e and not DEPOT.fullmatch(str(e["depot"])):
            res.append(f"outils.{nom} : dépôt GitHub (« propriétaire/nom ») mal formé")
        if not VERSION.fullmatch(str(e.get("version", ""))):
            res.append(f"outils.{nom} : version absente ou mal formée")
        archs = e.get("arch")
        for arch in ARCHITECTURES:
            if not isinstance(archs, dict) or not NOM_ARCH.fullmatch(str(archs.get(arch, ""))):
                res.append(f"outils.{nom} : nom d'architecture {arch} absent ou mal formé")
        url = e.get("url")
        if not isinstance(url, str):
            res.append(f"outils.{nom} : URL absente")
        else:
            if "depot" in e and not url.startswith("{miroir}/{depot}/"):
                res.append(f"outils.{nom} : l'URL doit commencer par {{miroir}}/{{depot}}/, le dossier de l'outil dans JFrog")
            if "depot" not in e and not url.startswith("{miroir}/"):
                res.append(f"outils.{nom} : l'URL doit commencer par {{miroir}}/, le dépôt de l'outil dans JFrog")
            if "depot" not in e and "{depot}" in url:
                res.append(f"outils.{nom} : l'URL cite {{depot}}, mais l'outil est sans dépôt GitHub")
            if not ("{arch}" in url and ("{version}" in url or "{numero}" in url)):
                res.append(f"outils.{nom} : l'URL doit contenir {{arch}}, et {{version}} ou {{numero}}")
            inconnus = sorted(set(CHAMP.findall(url)) - CHAMPS_URL)
            if inconnus or url.count("{") != url.count("}") or url.count("{") != len(CHAMP.findall(url)):
                res.append(f"outils.{nom} : l'URL ne peut contenir que {{{'}, {'.join(sorted(CHAMPS_URL))}}}")
            elif ".." in url.split("/"):
                res.append(f"outils.{nom} : l'URL ne peut pas remonter d'un dossier")
        format_ = e.get("format", "tar.gz")
        if format_ not in FORMATS:
            res.append(f"outils.{nom} : format inconnu ({' ou '.join(FORMATS)})")
        elif format_ == "binaire":
            if "membre" in e:
                res.append(f"outils.{nom} : un binaire n'a pas de membre")
        elif not isinstance(e.get("membre"), str) or not e.get("membre"):
            res.append(f"outils.{nom} : membre de l'archive absent")
        elif not MEMBRE.fullmatch(e["membre"]):
            res.append(f"outils.{nom} : membre de l'archive mal formé")
    return res + _erreurs_regles(manifeste)


def _erreurs_regles(manifeste):
    if "regles" not in manifeste:
        return []
    e = manifeste["regles"].get("opengrep") if isinstance(manifeste["regles"], dict) else None
    if not isinstance(e, dict):
        return ["regles.opengrep : doit être une table"]
    res = []
    if not DEPOT.fullmatch(str(e.get("depot", ""))):
        res.append("regles.opengrep : dépôt GitHub (« propriétaire/nom ») absent ou mal formé")
    if not COMMIT.fullmatch(str(e.get("commit", ""))):
        res.append("regles.opengrep : commit absent ou incomplet (40 caractères attendus)")
    if e.get("url") != URL_REGLES:
        res.append(f"regles.opengrep : l'URL doit être {URL_REGLES}")
    if type(e.get("nombre")) is not int or e["nombre"] < 1:
        res.append("regles.opengrep : nombre de règles attendu absent ou mal formé")
    return res


def trouver(manifeste, outil):
    outils = manifeste.get("outils")
    e = outils.get(outil) if isinstance(outils, dict) else None
    if e is None:
        raise ErreurManifeste(f"{outil} : outil absent du manifeste")
    return e


def adresse(outil, arch, miroir):
    return outil["url"].format(
        miroir=miroir.rstrip("/"),
        depot=outil.get("depot"),
        version=outil["version"],
        numero=outil["version"].removeprefix("v"),
        arch=outil["arch"][arch],
    )


def membre(outil, arch):
    """Chemin de l'exécutable dans l'archive ; None pour un exécutable publié seul."""
    return outil["membre"].replace("{arch}", outil["arch"][arch]) if "membre" in outil else None


def adresse_regles(regles, miroir):
    return regles["url"].format(miroir=miroir.rstrip("/"), depot=regles["depot"], commit=regles["commit"])


def telecharger(url, membre, destination, entete=ELF):
    """Extrait le membre de l'archive, ou écrit tel quel le fichier publié seul si membre est
    None et s'il commence par l'en-tête attendu ; renvoie la somme SHA-256 du fichier reçu."""
    quoi = "archive" if membre is not None else "fichier"
    with tempfile.TemporaryFile() as f:
        somme = hashlib.sha256()
        with urllib.request.urlopen(url, timeout=300) as reponse:
            lus = 0
            while bloc := reponse.read(1 << 20):
                lus += len(bloc)
                if lus > TAILLE_MAX:
                    raise ErreurManifeste(f"{url} : {quoi} de plus de {TAILLE_MAX // 1_000_000} Mo")
                somme.update(bloc)
                f.write(bloc)
            # http.client ne signale pas une connexion fermée trop tôt quand on lit par blocs.
            annonces = reponse.headers.get("Content-Length")
        if annonces is not None and annonces.isdecimal() and int(annonces) != lus:
            raise ErreurManifeste(f"{url} : téléchargement coupé, {lus} octets reçus sur {annonces}")
        f.seek(0)
        if membre is None:
            # Une archive tronquée ou une page de connexion fait échouer l'extraction ; ici, rien
            # d'autre ne la distinguerait d'un exécutable.
            if f.read(len(entete)) != entete:
                raise ErreurManifeste(f"{url} : le fichier reçu n'est pas {ENTETES[entete]}")
            f.seek(0)
            with open(destination, "wb") as cible:
                shutil.copyfileobj(f, cible)
            os.chmod(destination, 0o755 if entete == ELF else 0o644)
            return somme.hexdigest()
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
    parser.add_argument("commande", help="« verifier », « regles », ou le nom d'un outil à télécharger")
    parser.add_argument("arguments", nargs="*", help="téléchargement : ARCH DESTINATION ; pour « regles », DESTINATION seule")
    parser.add_argument("--manifeste", default=str(MANIFESTE))
    parser.add_argument("--miroir", help="dépôt générique de JFrog où arrivent les versions des outils ; obligatoire pour télécharger")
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
        if args.commande == "regles":
            if len(args.arguments) != 1:
                parser.error("regles : DESTINATION est obligatoire")
        elif len(args.arguments) != 2 or args.arguments[0] not in ARCHITECTURES:
            parser.error(f"téléchargement : ARCH ({' ou '.join(ARCHITECTURES)}) et DESTINATION sont obligatoires")
        if not args.miroir or not args.miroir.startswith(("https://", "file:")):
            parser.error("téléchargement : --miroir, l'adresse https du dépôt générique de JFrog, est obligatoire")
        if args.commande == "regles":
            propres = [p for p in problemes if p.startswith("regles.")]
            if propres or "regles" not in manifeste:
                raise ErreurManifeste(" ; ".join(propres) or "regles : règles publiées absentes du manifeste")
            (destination,), regles = args.arguments, manifeste["regles"]["opengrep"]
            url = adresse_regles(regles, args.miroir)
            somme = telecharger(url, None, destination, entete=GZIP)
            print(f"{destination} : règles {regles['depot']} au commit {regles['commit']}, archive {url}, sha256 {somme}")
            return 0
        arch, destination = args.arguments
        outil = trouver(manifeste, args.commande)
        propres = [p for p in problemes if p.startswith((f"outils.{args.commande} ", f"outils.{args.commande}."))]
        if propres:
            raise ErreurManifeste(" ; ".join(propres))
        url = adresse(outil, arch, args.miroir)
        dans_l_archive = membre(outil, arch)
        somme = telecharger(url, dans_l_archive, destination)
        quoi = "archive" if dans_l_archive is not None else "fichier"
        print(f"{destination} : {args.commande} {outil['version']} ({arch}), {quoi} {url}, sha256 {somme}")
        return 0
    except (ErreurManifeste, OSError, tarfile.TarError, tomllib.TOMLDecodeError) as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
