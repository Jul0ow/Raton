"""Tests de la conversion des résultats d'hadolint (convertisseur_hadolint.py).

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import constats  # noqa: E402
import convertisseur_hadolint as ch  # noqa: E402
import raton_formats  # noqa: E402

EXEMPLE = RACINE / "tests" / "exemples" / "palier_kubernetes" / "hadolint.json"
SHA = "4e3d3e49bc553b5ff0d6f7203f4791cf783997fb"
SECRET = "Ete2026!Prod"


class TestHadolint(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.addCleanup(self._rep.cleanup)
        self.depot = Path(self._rep.name)
        self.copies = {}

    def dockerfile(self, texte, fichier="Dockerfile"):
        (self.depot / fichier).parent.mkdir(parents=True, exist_ok=True)
        (self.depot / fichier).write_text(texte, encoding="utf-8")
        copie = f"/tmp/copie/{len(self.copies)}/Dockerfile"
        self.copies[copie] = fichier
        return copie

    def alerte(self, copie, code, ligne, niveau="warning"):
        return {"code": code, "column": 1, "file": copie, "level": niveau, "line": ligne, "message": "a message"}

    def rapport(self, *alertes, **options):
        r = ch.rapport_hadolint(self.depot, SHA, "2.16.1", list(alertes), self.copies, **options)
        self.assertEqual(constats.valider_document(r)[1], [])
        self.assertNotIn("refute", [v[1] for v in constats.verifier(r, self.depot)])
        return r

    def test_paquets_sans_version(self):
        a = self.dockerfile("FROM a:1\nRUN apt-get update && \\\n  pip install uvicorn\nRUN pip install x\n", "api/Dockerfile")
        b = self.dockerfile("FROM b:1\nRUN npm install -g pnpm\n", "web/Dockerfile")
        (c,) = self.rapport(self.alerte(a, "DL3013", 2), self.alerte(b, "DL3016", 2))["constats"]
        self.assertEqual((c["id"], c["regle"], c["severite"], c["categorie"]), ("H01", "hadolint:paquet-sans-version", "moyenne", "version_non_epinglee"))
        self.assertEqual([(p["fichier"], p["lignes"], p["extrait"]) for p in c["preuves"]],
                         [("api/Dockerfile", [2, 3], "RUN apt-get update && \\\n  pip install uvicorn"), ("web/Dockerfile", [2, 2], "RUN npm install -g pnpm")])

    def test_tout_le_reste_en_un_constat(self):
        a = self.dockerfile("FROM a:1\nRUN apt-get install curl\nADD a /a\n")
        (c,) = self.rapport(self.alerte(a, "DL3008", 2), self.alerte(a, "SC2086", 2, "info"), self.alerte(a, "DL3020", 3, "error"))["constats"]
        self.assertEqual((c["regle"], c["severite"], c["categorie"], len(c["preuves"])), ("hadolint:bonnes-pratiques", "basse", "deploiement", 2))
        for attendu in ("DL3008 : Dockerfile ligne 2", "SC2086 : Dockerfile ligne 2", "DL3020 : Dockerfile ligne 3"):
            self.assertIn(attendu, c["description"])

    def test_regles_ecartees(self):
        a = self.dockerfile("FROM a:1\nUSER root\n")
        self.assertEqual(self.rapport(*(self.alerte(a, r, 2) for r in ("DL3002", "DL3006", "DL3007", "DL3026", "DL3057", "DL3059", "DL3064")))["constats"], [])

    def test_dockerfile_illisible(self):
        a = self.dockerfile("FROM a:1\nCOUCOU\n", "api/Dockerfile")
        r = self.rapport(self.alerte(a, "DL1000", 2, "error"))
        self.assertEqual((r["constats"], r["perimetre"]["verifie"]), ([], ["aucun Dockerfile lisible"]))
        self.assertEqual(r["perimetre"]["non_verifie"][0], {"element": "api/Dockerfile", "motif": "hadolint ne sait pas le lire (ligne 2)"})

    def test_extrait_sans_secret(self):
        a = self.dockerfile(f"FROM a:1\nARG MOT_DE_PASSE={SECRET}\nRUN pip install --index-url https://u:{SECRET}@jfrog/ x && login {SECRET}\n")
        r = self.rapport(self.alerte(a, "DL3013", 3), self.alerte(a, "DL3042", 2))
        self.assertNotIn(SECRET, json.dumps(r))
        self.assertIn("pip install", r["constats"][0]["preuves"][0]["extrait"])

    def test_ligne_impossible_a_citer(self):
        """Onze valeurs masquées sur la ligne, ou un fichier plus court que prévu : le constat reste."""
        a = self.dockerfile("FROM a:1\nRUN pip install x " + " ".join(f"--token{i}=abcdefgh{i}" for i in range(12)) + "\n")
        for ligne in (2, 9):
            (p,) = self.rapport(self.alerte(a, "DL3013", ligne))["constats"][0]["preuves"]
            self.assertEqual(p, {"type": "absence", "emplacement": "Dockerfile", "attendu": f"règle DL3013 suivie à la ligne {ligne}"})

    def test_sortie_inattendue(self):
        a = self.dockerfile("FROM a:1\n")
        for sortie in ({}, ["x"], [{"file": a, "line": 1}], [self.alerte("/ailleurs", "DL3013", 1)], [self.alerte(a, "DL3013", "1")]):
            with self.subTest(sortie=sortie), self.assertRaisesRegex(raton_formats.ErreurFormat, "hadolint"):
                ch.rapport_hadolint(self.depot, SHA, "2.16.1", sortie, self.copies)

    def test_perimetre(self):
        self.dockerfile("FROM a:1\n")
        p = self.rapport(ignores=[("Dockerfile.dev", "développement")])["perimetre"]
        self.assertEqual(p["verifie"], ["Dockerfile"])
        self.assertEqual([n["element"] for n in p["non_verifie"]], ["Dockerfile.dev", "paquets installés avec une version par un Dockerfile"])
        self.copies.clear()
        self.assertEqual(self.rapport()["perimetre"]["verifie"], ["aucun Dockerfile dans le dépôt"])

    def test_sortie_reelle(self):
        self.dockerfile(f"FROM python:3.13\nWORKDIR /app\nCOPY . .\nENV DB_PASSWORD={SECRET}\nRUN pip install uvicorn && cd /tmp\n# x\nRUN pip install fastapi\n", "api/Dockerfile")
        self.dockerfile("FROM a:1\n", "web/Dockerfile")
        self.dockerfile("FROM a:1\nCOUCOU\n", "faux/Dockerfile")
        sortie = json.loads(EXEMPLE.read_text(encoding="utf-8"))
        self.copies = {f"/tmp/scan/dockerfiles/{i}/Dockerfile": f for i, f in enumerate(self.copies.values())}
        r = self.rapport(*sortie)
        self.assertEqual([(c["regle"], len(c["preuves"])) for c in r["constats"]], [("hadolint:paquet-sans-version", 2), ("hadolint:bonnes-pratiques", 1)])
        brut = ch.brut_hadolint(sortie, self.copies)
        self.assertEqual({a["file"] for a in brut}, {"api/Dockerfile", "faux/Dockerfile"})


if __name__ == "__main__":
    unittest.main()
