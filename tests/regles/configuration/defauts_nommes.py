"""Exemples de raton-configuration-secret-par-defaut : valeur donnée par son nom. Jamais exécutés."""

import os
from os import getenv

# ruleid: raton-configuration-secret-par-defaut
A = os.getenv("SECRET_KEY", default="change-me")
# ruleid: raton-configuration-secret-par-defaut
B = getenv("API_TOKEN", default="abc123")
# ruleid: raton-configuration-secret-par-defaut
C = os.environ.get("DB_PASSWORD", default="azerty")
# ruleid: raton-configuration-secret-par-defaut
D = os.getenv("DATABASE_URL", default="postgresql://app:azerty@db/app")
# ok: raton-configuration-secret-par-defaut
E = os.getenv("SECRET_KEY", default="")
# ok: raton-configuration-secret-par-defaut
F = os.getenv("NIVEAU", default="info")
# ok: raton-configuration-secret-par-defaut
G = os.environ.get("DB_PASSWORD", default=None)
