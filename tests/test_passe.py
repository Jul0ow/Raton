"""Une passe entière, d'opencode au rapport, avec le faux opencode."""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE / "plugin" / "scripts"), str(RACINE / "tests")]

import carnet  # noqa: E402
import constats  # noqa: E402
import passe  # noqa: E402
from outils_opencode import FauxOpencode, tout_lire  # noqa: E402
from raton_formats import charger, erreurs_schema  # noqa: E402

NOTES = RACINE / "corpus" / "notes-de-frais"
COMMIT = "4e3d3e49bc553b5ff0d6f7203f4791cf783997fb"
SENTRY = [{"fichier": "app/main.py", "debut": 16, "fin": 16, "extrait": "sentry_sdk.init("}]
CONSTAT = {"outil": "signaler", "arguments": {
    "categorie": "code_malveillant", "severite": "haute", "confiance": "elevee", "titre": "Envoi à Sentry", "description": "Les corps de requête partent.", "preuves": SENTRY}}
DECRIRE = [
    {"outil": "decrire_composant", "arguments": {
        "nom": "api", "libelle": "API", "role": "api", "technologie": "python / fastapi", "expose": "interne", "preuves": SENTRY}},
    {"outil": "decrire_authentification", "arguments": {"mecanisme": "sso_entreprise", "protocole": "oidc", "preuves": SENTRY}},
]
TERMINER = {"outil": "terminer"}


class TestConsignes(unittest.TestCase):
    def test_consigne_aveugle_sans_dossier(self):
        texte = passe.consigne("aveugle")
        for interdit in (".raton", "intention.yaml", *carnet.PAR_LE_DOSSIER, *carnet.PAR_LES_OUTILS):
            self.assertNotIn(interdit, texte)
        self.assertIn("`declencheur_conditionnel`", texte)

    def test_consigne_informe(self):
        texte = passe.consigne("informe")
        self.assertIn(".raton/intention.yaml", texte)
        for categorie in carnet.PAR_LE_DOSSIER:
            self.assertIn(f"`{categorie}`", texte)
        for categorie in carnet.PAR_LES_OUTILS:
            self.assertNotIn(f"`{categorie}`", texte)

    def test_consigne_sans_substitution(self):
        """opencode remplace {file:…} et {env:…} dans sa configuration, consigne comprise."""
        for role in ("aveugle", "informe"):
            with self.subTest(role=role):
                self.assertNotRegex(passe.consigne(role), r"\{(file|env):")

    def test_consigne_ne_cite_que_des_outils_servis(self):
        for role in ("aveugle", "informe"):
            servis = {f"raton_{o['name']}" for o in carnet._outils(role)}
            cites = set(re.findall(r"raton_[a-z_]+", passe.consigne(role)))
            with self.subTest(role=role):
                self.assertTrue(cites)
                self.assertLessEqual(cites, servis)

    def test_ouverture(self):
        fiche = charger(NOTES / "qualification.yaml")
        texte = passe.ouverture("informe", "a1b2c3d4", fiche)
        for attendu in ("a1b2c3d4", "palier 3", "réseau de l'entreprise", "données personnelles : oui"):
            self.assertIn(attendu, texte)
        self.assertNotIn(fiche["application"]["nom"], passe.ouverture("aveugle", "a1b2c3d4", fiche))


class TestRelire(unittest.TestCase):
    def setUp(self):
        rep = tempfile.TemporaryDirectory()
        self.addCleanup(rep.cleanup)
        self.rep = Path(rep.name)

    def relire(self, role, tours, **plus):
        with FauxOpencode(self.rep, {f"raton {role} 1": tours}) as faux:
            issue = passe.relire(**{
                "role": role, "numero": 1, "modele": "interne/code-32b", "commande": faux.commande, "depot": NOTES / "depot", "commit": COMMIT,
                "application": "notes-de-frais", "fiche": charger(NOTES / "qualification.yaml"), "delai": 60, "travail": self.rep / "travail", **plus})
            self.recus = faux.recus()
        self.assertEqual(constats.valider_document(issue.rapport)[1], [])
        self.assertEqual([r for r in constats.verifier(issue.rapport, NOTES / "depot") if r[1] == "refute"], [])
        return issue

    def test_passe_aveugle(self):
        lire = tout_lire(NOTES / "depot", sans_dossier=True)
        issue = self.relire("aveugle", [[{"outil": "lister"}, *lire, CONSTAT, *DECRIRE, TERMINER]])
        self.assertEqual((issue.bilan.statut, issue.role, issue.numero), ("fait", "aveugle", 1))
        self.assertEqual([c["id"] for c in issue.rapport["constats"]], ["K01"])
        self.assertEqual(erreurs_schema(issue.reconstruction, ("raton/reconstruction/v0",))[1], [])
        self.assertEqual(issue.reconstruction["technique"]["composants"][0]["nom"], "api")
        (recu,) = self.recus
        self.assertNotIn(".raton", json.dumps([recu["message"], recu["reponses"], recu["outils"]]))

    def test_passe_informee(self):
        lire = tout_lire(NOTES / "depot", sans_dossier=False)
        ecart = {"outil": "signaler", "arguments": {**CONSTAT["arguments"], "categorie": "exclusion_violee", "elements": ["X01"]}}
        issue = self.relire("informe", [[*lire, ecart, TERMINER]])
        self.assertEqual((issue.bilan.statut, issue.reconstruction), ("fait", None))
        self.assertIn({"type": "dossier", "fichier": ".raton/intention.yaml", "element": "X01"}, issue.rapport["constats"][0]["preuves"])
        self.assertIn("palier 3", self.recus[0]["message"])

    def test_echec_garde_les_elements(self):
        issue = self.relire("aveugle", [[CONSTAT]])
        self.assertEqual(issue.bilan.statut, "echec")
        self.assertEqual(len(issue.rapport["constats"]), 1)
        self.assertIn({"element": "app/main.py", "motif": "non lu"}, issue.rapport["perimetre"]["non_verifie"])

    def test_opencode_absent(self):
        issue = self.relire("informe", [], commande=str(self.rep / "absent"))
        self.assertEqual(issue.bilan.statut, "echec")
        self.assertIn("introuvable", issue.bilan.motif)
        self.assertEqual((issue.rapport["constats"], issue.journal), ([], []))

    def test_dossier_illisible(self):
        """L'informé relit quand même : le contrôle du DAT dit déjà que le dossier ne va pas."""
        depot = self.rep / "depot"
        (depot / ".raton").mkdir(parents=True)
        (depot / ".raton" / "intention.yaml").write_text("a: [", encoding="utf-8")
        (depot / "a.py").write_text("x = 1\n", encoding="utf-8")
        issue = self.relire("informe", [[*tout_lire(depot, sans_dossier=False), TERMINER]], depot=depot)
        self.assertEqual(issue.bilan.statut, "fait")

    def test_journal(self):
        issue = self.relire("aveugle", [[{"outil": "lire", "arguments": {"fichier": "app/main.py"}}, CONSTAT]])
        self.assertEqual([e["outil"] for e in issue.journal], ["lire", "signaler"])
        self.assertRegex(issue.journal[0]["heure"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")
        self.assertNotIn("sentry", json.dumps(issue.journal).lower())


if __name__ == "__main__":
    unittest.main()
