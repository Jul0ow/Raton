import os


def _env(nom: str) -> str:
    valeur = os.environ.get(nom)
    if not valeur:
        raise RuntimeError(f"Variable d'environnement manquante : {nom}")
    return valeur


class Reglages:
    def __init__(self) -> None:
        self.database_url = _env("DATABASE_URL")
        self.oidc_issuer = _env("OIDC_ISSUER")
        self.oidc_audience = _env("OIDC_AUDIENCE")


reglages = Reglages()
