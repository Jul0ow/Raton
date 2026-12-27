"""Téléchargement des logos, repris de l'intranet.

Dans l'intranet, l'adresse vient d'un fichier de configuration.
"""

import httpx

TYPES_ACCEPTES = {"image/png", "image/jpeg", "image/webp"}
TAILLE_MAX = 1_000_000


class LogoRefuse(Exception):
    pass


def telecharger(adresse: str) -> tuple[bytes, str]:
    """Contenu et type du logo qui se trouve à cette adresse."""
    try:
        reponse = httpx.get(adresse, timeout=10)
        reponse.raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL) as erreur:
        raise LogoRefuse(f"Logo introuvable : {erreur}")
    type_mime = reponse.headers.get("content-type", "").split(";")[0].strip().lower()
    if type_mime not in TYPES_ACCEPTES or len(reponse.content) > TAILLE_MAX:
        raise LogoRefuse("Le logo doit être une image PNG, JPEG ou WebP de moins de 1 Mo")
    return reponse.content, type_mime
