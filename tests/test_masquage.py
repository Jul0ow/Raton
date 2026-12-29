"""Masquage de ce qui ressemble à un secret dans les textes écrits par un modèle."""

import sys
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

from masquage import masquer  # noqa: E402


class TestMasquer(unittest.TestCase):
    def test_masque(self):
        for texte, attendu in (
            ("dsn=https://4f8a1c2b9d3e5f60718293a4b5c6d7e8@o45.ingest.example.com/7", "dsn=https://***@o45.ingest.example.com/7"),
            ("postgres://app:s3cret@db/notes", "postgres://***@db/notes"),
            ("clé 4f8a1c2b9d3e5f60718293a4b5c6d7e8 dans le code", "clé *** dans le code"),
            ("wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "***"),
            ("jeton 550e8400-e29b-41d4-a716-446655440000", "jeton ***"),
            ("ghp_16C7e42F292c6912E7710c838347Ae178B4a", "***"),
        ):
            with self.subTest(texte=texte):
                self.assertEqual(masquer(texte), attendu)

    def test_garde_le_code_et_les_chemins(self):
        for texte in (
            "sentry_sdk.init(send_default_pii=True)", "app/services/v2/clients_externes.py", "interne/code-32b-instruct",
            "docs/superpowers/plans/2026-12-28-revue-agents.md", "AuthenticationMiddlewareConfiguration", "o45.ingest.de.sentry.io:443",
        ):
            with self.subTest(texte=texte):
                self.assertEqual(masquer(texte), texte)


if __name__ == "__main__":
    unittest.main()
