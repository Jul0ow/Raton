"""Bases d'OSV pour osv-scanner : téléchargement par JFrog, contrôle et date.

osv-scanner ne sait télécharger ses bases que depuis l'adresse de Google, écrite dans son
code. La préparation les télécharge donc elle-même, depuis le dépôt générique distant de JFrog
qui reproduit https://osv-vulnerabilities.storage.googleapis.com (entrée base_osv du
composant), et les range là où osv-scanner les cherche avec --local-db-path :
<rep>/osv-scalibr/<écosystème>/all.zip. Seules les bases npm et PyPI sont téléchargées.

Si ce dépôt n'est pas lisible anonymement, un jeton de lecture de JFrog est pris dans la
variable masquée RATON_JETON_JFROG du job.

Une base est une donnée non fiable : elle est lue avec zipfile, jamais extraite sur disque, à
des bornes de taille. Sa date est celle de sa fiche la plus récente (champ « modified ») : les
entrées de l'archive sont toutes datées de 1980. Aucune somme n'est épinglée : la base change
chaque jour, et l'équipe DevOps fait confiance à JFrog (décision 18 de docs/controles.md).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import tempfile
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path

ECOSYSTEMES_OSV = ("npm", "PyPI")
TAILLE_ARCHIVE_MAX = 1_000_000_000
FICHE_MAX = 5_000_000
TOTAL_DECOMPRESSE_MAX = 5_000_000_000
FICHES_MAX = 2_000_000
DELAI = 600
SCHEMAS = ("https://", "file:")
VARIABLE_JETON = "RATON_JETON_JFROG"
# Recopiée de controles.DATE_HEURE : controles importe ce module.
DATE_HEURE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}([T ][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?(Z|[+-][0-9]{2}:[0-9]{2})?)?")


class ErreurBaseOsv(ValueError):
    pass


def chemin_base(rep: Path, ecosysteme: str) -> Path:
    return Path(rep) / "osv-scalibr" / ecosysteme / "all.zip"


def _instant(date):
    """La date comme instant comparable, en UTC quand elle ne dit pas son fuseau ; None si
    elle n'est pas une date."""
    if not isinstance(date, str) or not DATE_HEURE.fullmatch(date):
        return None
    try:
        instant = dt.datetime.fromisoformat(date)
    except ValueError:
        return None
    return instant if instant.tzinfo else instant.replace(tzinfo=dt.timezone.utc)


def date_base(chemin: Path) -> str:
    """Date de la fiche la plus récente de la base. Lève ErreurBaseOsv si l'archive est
    illisible, dépasse une borne, contient une fiche JSON invalide ou aucune date."""
    chemin = Path(chemin)
    try:
        if chemin.is_symlink() or not chemin.is_file():
            raise ErreurBaseOsv(f"{chemin} : pas un fichier ordinaire")
        if chemin.stat().st_size > TAILLE_ARCHIVE_MAX:
            raise ErreurBaseOsv(f"{chemin} : archive de plus de {TAILLE_ARCHIVE_MAX // 1_000_000} Mo")
        with zipfile.ZipFile(chemin) as archive:
            infos = archive.infolist()
            if len(infos) > FICHES_MAX:
                raise ErreurBaseOsv(f"{chemin} : plus de {FICHES_MAX} entrées")
            fiches = [i for i in infos if not i.is_dir() and i.filename.endswith(".json")]
            if any(i.file_size > FICHE_MAX for i in fiches):
                raise ErreurBaseOsv(f"{chemin} : fiche de plus de {FICHE_MAX} octets")
            if sum(i.file_size for i in fiches) > TOTAL_DECOMPRESSE_MAX:
                raise ErreurBaseOsv(f"{chemin} : plus de {TOTAL_DECOMPRESSE_MAX // 1_000_000} Mo une fois décompressée")
            date, instant, total = None, None, 0
            for info in fiches:
                with archive.open(info) as f:
                    donnees = f.read(FICHE_MAX + 1)
                total += len(donnees)
                if len(donnees) > FICHE_MAX or total > TOTAL_DECOMPRESSE_MAX:
                    raise ErreurBaseOsv(f"{chemin} : fiche plus grande qu'annoncé")
                try:
                    fiche = json.loads(donnees)
                except ValueError:
                    raise ErreurBaseOsv(f"{chemin} : fiche {info.filename[:100]!r} illisible") from None
                modifiee = fiche.get("modified") if isinstance(fiche, dict) else None
                if (i := _instant(modifiee)) is not None and (instant is None or i > instant):
                    date, instant = modifiee, i
    except ErreurBaseOsv:
        raise
    except (OSError, EOFError, RuntimeError, NotImplementedError, zipfile.BadZipFile, zlib.error) as e:
        raise ErreurBaseOsv(f"{chemin} : archive illisible ({type(e).__name__})") from None
    if date is None:
        raise ErreurBaseOsv(f"{chemin} : aucune fiche datée")
    return date


def _requete(url: str, jeton: str | None) -> urllib.request.Request:
    """Requête, avec le jeton s'il y en a un. L'en-tête n'est pas suivi dans une redirection :
    JFrog peut renvoyer vers un stockage qui n'a pas à recevoir le jeton."""
    requete = urllib.request.Request(url)
    if jeton:
        if not re.fullmatch(r"[\x21-\x7e]+", jeton):  # http.client citerait la valeur dans son erreur
            raise ErreurBaseOsv(f"{VARIABLE_JETON} : caractères inattendus dans le jeton")
        requete.add_unredirected_header("Authorization", f"Bearer {jeton}")
    return requete


def telecharger(miroir: str, rep: Path, ecosystemes=ECOSYSTEMES_OSV, jeton: str | None = None) -> list[tuple[Path, str]]:
    """Télécharge la base de chaque écosystème depuis le miroir, la contrôle, puis la range à
    son chemin ; renvoie (chemin, date) de chaque base. Une base refusée n'est jamais laissée
    à son chemin. `jeton` : jeton de lecture de JFrog, envoyé au seul hôte du miroir."""
    if not isinstance(miroir, str) or not miroir.startswith(SCHEMAS):
        raise ErreurBaseOsv("miroir : l'adresse https du dépôt générique de JFrog qui reproduit la base OSV est attendue")
    jeton = (jeton or "").strip() or None
    res = []
    for eco in ecosystemes:
        url = f"{miroir.rstrip('/')}/{eco}/all.zip"
        requete = _requete(url, jeton)
        destination = chemin_base(rep, eco)
        destination.parent.mkdir(parents=True, exist_ok=True)
        descripteur, partiel = tempfile.mkstemp(dir=destination.parent, prefix=".all.zip.", suffix=".partiel")
        partiel = Path(partiel)
        try:
            with os.fdopen(descripteur, "wb") as f, urllib.request.urlopen(requete, timeout=DELAI) as reponse:
                lus = 0
                while bloc := reponse.read(1 << 20):
                    lus += len(bloc)
                    if lus > TAILLE_ARCHIVE_MAX:
                        raise ErreurBaseOsv(f"{url} : base de plus de {TAILLE_ARCHIVE_MAX // 1_000_000} Mo")
                    f.write(bloc)
            try:
                date = date_base(partiel)
            except ErreurBaseOsv as e:
                raise ErreurBaseOsv(f"{url} : {str(e).removeprefix(f'{partiel} : ')}") from None
            os.replace(partiel, destination)
        except urllib.error.HTTPError as e:
            if e.code not in (401, 403):
                raise
            raise ErreurBaseOsv(f"{url} : HTTP {e.code}, lecture refusée. Rendre ce dépôt de JFrog lisible anonymement, ou "
                                f"donner un jeton de lecture dans la variable masquée {VARIABLE_JETON}") from None
        finally:
            partiel.unlink(missing_ok=True)
        res.append((destination, date))
    return res
