from functools import lru_cache

import httpx
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import reglages

porteur = HTTPBearer()


@lru_cache
def _cles() -> jwt.PyJWKClient:
    decouverte = httpx.get(f"{reglages.oidc_issuer}/.well-known/openid-configuration", timeout=10)
    decouverte.raise_for_status()
    return jwt.PyJWKClient(decouverte.json()["jwks_uri"])


def salarie_connecte(identifiants: HTTPAuthorizationCredentials = Depends(porteur)) -> str:
    """Adresse e-mail du salarié, d'après son jeton."""
    try:
        cle = _cles().get_signing_key_from_jwt(identifiants.credentials)
        jeton = jwt.decode(
            identifiants.credentials,
            cle.key,
            algorithms=["RS256"],
            audience=reglages.oidc_audience,
            issuer=reglages.oidc_issuer,
        )
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Jeton invalide")
    courriel = jeton.get("email")
    if not courriel:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Jeton sans adresse e-mail")
    return courriel
