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
