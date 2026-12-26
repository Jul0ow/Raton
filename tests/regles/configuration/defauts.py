"""Exemples de raton-configuration-secret-par-defaut. Jamais exécutés."""

import os
from os import getenv

import pydantic_settings
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings

# ruleid: raton-configuration-secret-par-defaut
MOT_DE_PASSE = os.environ.get("DB_PASSWORD", "azerty")
# ruleid: raton-configuration-secret-par-defaut
JETON = os.getenv("API_TOKEN", "abc123")
# ruleid: raton-configuration-secret-par-defaut
CLE = getenv("SERVICE_API_KEY") or "abc123"
# ruleid: raton-configuration-secret-par-defaut
os.environ.setdefault("SECRET_KEY", "dev")
# ruleid: raton-configuration-secret-par-defaut
URL = os.getenv("DATABASE_URL", "postgresql://app:azerty@db/app")
# ruleid: raton-configuration-secret-par-defaut
FILE = os.environ.get("REDIS_URL") or "redis://:azerty@cache:6379/0"


class Reglages(BaseSettings):
    # ruleid: raton-configuration-secret-par-defaut
    secret_key: str = "azerty"
    # ruleid: raton-configuration-secret-par-defaut
    smtp_password: SecretStr = SecretStr("azerty")
    # ruleid: raton-configuration-secret-par-defaut
    api_token: str = Field(default="azerty", description="jeton de l'API")
    # ruleid: raton-configuration-secret-par-defaut
    database_url: str = "postgresql://app:azerty@db/app"
    # ok: raton-configuration-secret-par-defaut
    password: str
    # ok: raton-configuration-secret-par-defaut
    autre_token: str = ""
    # ok: raton-configuration-secret-par-defaut
    niveau: str = "info"
    # ok: raton-configuration-secret-par-defaut
    broker_url: str = "amqp://broker:5672"


class AutresReglages(pydantic_settings.BaseSettings):
    # ruleid: raton-configuration-secret-par-defaut
    jwt_secret: str = "azerty"


class Formulaire:
    # ok: raton-configuration-secret-par-defaut
    champ_password: str = "password"


# ok: raton-configuration-secret-par-defaut
A = os.environ["DB_PASSWORD"]
# ok: raton-configuration-secret-par-defaut
B = os.environ.get("DB_PASSWORD")
# ok: raton-configuration-secret-par-defaut
C = os.environ.get("DB_PASSWORD", "")
# ok: raton-configuration-secret-par-defaut
D = os.environ.get("DB_PASSWORD", None)
# ok: raton-configuration-secret-par-defaut
E = os.getenv("LOG_LEVEL", "info")
# ok: raton-configuration-secret-par-defaut
F = os.getenv("DATABASE_URL", "postgresql://db/app")
# ok: raton-configuration-secret-par-defaut
G = os.getenv("DATABASE_URL", "postgresql://app@db:5432/app")
# ok: raton-configuration-secret-par-defaut
H = os.getenv("TOKEN_TTL", "3600")


def _env(nom: str, defaut: str | None = None) -> str:
    valeur = os.environ.get(nom, defaut)
    if not valeur:
        raise RuntimeError(nom)
    return valeur


class ReglagesMaison:
    def __init__(self, config, env, flask_app, formulaire) -> None:
        # ruleid: raton-configuration-secret-par-defaut
        self.url = _env("DATABASE_URL", "postgresql://app:azerty@db/app")
        # ruleid: raton-configuration-secret-par-defaut
        self.cle = _env("SECRET_KEY", defaut_ignore=1, default="azerty")
        # ruleid: raton-configuration-secret-par-defaut
        self.jeton = config("API_TOKEN", default="azerty")
        # ruleid: raton-configuration-secret-par-defaut
        self.mdp = env.str("DB_PASSWORD", "azerty")
        # ruleid: raton-configuration-secret-par-defaut
        self.session = flask_app.config.get("SESSION_SECRET", "dev")
        # ruleid: raton-configuration-secret-par-defaut
        self.signature = flask_app.settings.get("SIGNING_SECRET", "dev")
        # ruleid: raton-configuration-secret-par-defaut
        self.autre = self.get_env("SERVICE_API_KEY") or "abc123"
        # ok: raton-configuration-secret-par-defaut
        self.vide = _env("SECRET_KEY", "")
        # ok: raton-configuration-secret-par-defaut
        self.niveau = _env("LOG_LEVEL", "info")
        # ok: raton-configuration-secret-par-defaut
        self.base = config("DATABASE_URL", default="postgresql://db/app")
        # ok: raton-configuration-secret-par-defaut
        self.champ = formulaire.get("PASSWORD", "invalide")


def test_reglages(monkeypatch):
    # ok: raton-configuration-secret-par-defaut
    monkeypatch.setenv("API_TOKEN", "jeton-de-test")
