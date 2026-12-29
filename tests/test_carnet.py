"""Carnet d'un relecteur : ses éléments, reçus un par un et vérifiés aussitôt."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import constats  # noqa: E402
import dossier  # noqa: E402
import flux  # noqa: E402
from carnet import Carnet  # noqa: E402
from lecture import Vue  # noqa: E402
from raton_formats import charger, erreurs_schema  # noqa: E402

NOTES = RACINE / "corpus" / "notes-de-frais" / "depot"
COMMIT = "4e3d3e49bc553b5ff0d6f7203f4791cf783997fb"
SENTRY = {"fichier": "app/main.py", "debut": 16, "fin": 16, "extrait": "sentry_sdk.init("}


def constat(**plus):
    return {"categorie": "code_malveillant", "severite": "haute", "confiance": "elevee", "titre": "Titre",
            "description": "Description.", "preuves": [SENTRY], **plus}


def dossier_de(depot):
    return {n: charger(depot / ".raton" / f"{n}.yaml") for n in ("intention", "technique", "flux")}


class Base(unittest.TestCase):
    def setUp(self):
        rep = tempfile.TemporaryDirectory()
        self.addCleanup(rep.cleanup)
        self.rep = Path(rep.name)

    def carnet(self, role="aveugle", depot=NOTES, passe=1):
        self.passe = self.rep / role
        self.passe.mkdir(exist_ok=True)
        return Carnet(lambda lus: Vue(depot, sans_dossier=role == "aveugle", passe=passe, marque="a1b2c3d4", lus=lus),
                      role, self.passe, dossier_de(depot) if role == "informe" else None)

    def accepte(self, carnet, nom, /, **arguments):
        texte, accepte = carnet.executer(nom, arguments)
        self.assertTrue(accepte, texte)
        return texte

    def refuse(self, carnet, nom, motif, /, **arguments):
        texte, accepte = carnet.executer(nom, arguments)
        self.assertFalse(accepte, texte)
        self.assertRegex(texte, motif)

    def tout_lire(self, carnet):
        for fichier in list(carnet.vue.a_lire):
            debut = 1
            while carnet.vue.lignes[fichier] >= debut:
                self.accepte(carnet, "lire", fichier=fichier, debut=debut)
                debut += 300

    def rapport(self, carnet):
        doc = carnet.rapport(COMMIT, "interne/code-32b", 1, "2026-12-29T10:00:00Z")
        self.assertEqual(constats.valider_document(doc)[1], [])
        self.assertEqual([r for r in constats.verifier(doc, carnet.vue.depot) if r[1] == "refute"], [])
        return doc


class TestConstats(Base):
    def test_constat_note(self):
        c = self.carnet()
        self.assertIn("K01", self.accepte(c, "signaler", **constat()))
        doc = self.rapport(c)
        self.assertEqual((doc["controle"], doc["producteur"]), ("revue_aveugle", {"type": "agent", "nom": "relecteur-aveugle", "modele": "interne/code-32b", "passe": 1}))
        (k,) = doc["constats"]
        self.assertEqual(k["preuves"], [{"type": "code", "fichier": "app/main.py", "lignes": [16, 16], "extrait": "sentry_sdk.init("}])

    def test_preuve_inventee_refusee(self):
        c = self.carnet()
        self.refuse(c, "signaler", "introuvable", **constat(preuves=[SENTRY, {**SENTRY, "extrait": "os.system(cmd)"}]))
        doc = self.rapport(c)
        self.assertEqual(doc["constats"], [])
        self.assertIn({"element": "1 élément refusé au relecteur", "motif": "extrait introuvable (1)"}, doc["perimetre"]["non_verifie"])

    def test_categories_reservees(self):
        self.refuse(self.carnet(), "signaler", "dossier", **constat(categorie="flux_non_declare"))
        for role in ("aveugle", "informe"):
            with self.subTest(role=role):
                self.refuse(self.carnet(role), "signaler", "outils", **constat(categorie="version_non_epinglee"))
        self.accepte(self.carnet("informe"), "signaler", **constat(categorie="flux_non_declare"))

    def test_categories_admises_dans_le_schema_de_l_outil(self):
        def admises(role):
            (outil,) = [o for o in self.carnet(role).outils() if o["name"] == "signaler"]
            return outil["inputSchema"]["properties"]["categorie"]["enum"], outil["inputSchema"]["properties"]
        aveugle, champs = admises("aveugle")
        self.assertNotIn("exclusion_violee", aveugle)
        self.assertNotIn("elements", champs)
        informe, champs = admises("informe")
        self.assertIn("exclusion_violee", informe)
        self.assertNotIn("licence", informe)
        self.assertIn("elements", champs)

    def test_valeurs_hors_liste(self):
        self.refuse(self.carnet(), "signaler", "severite", **constat(severite="grave"))
        self.refuse(self.carnet(), "signaler", "categorie", **constat(categorie="fuite"))

    def test_element_du_dossier(self):
        c = self.carnet("informe")
        self.accepte(c, "signaler", **constat(categorie="exclusion_violee", elements=["X01", "C01"]))
        preuves = self.rapport(c)["constats"][0]["preuves"]
        self.assertIn({"type": "dossier", "fichier": ".raton/intention.yaml", "element": "X01"}, preuves)
        self.assertIn({"type": "dossier", "fichier": ".raton/technique.yaml", "element": "C01"}, preuves)
        self.refuse(c, "signaler", "X09", **constat(categorie="exclusion_violee", elements=["X09"]))

    def test_sans_preuve_de_code(self):
        c = self.carnet("informe")
        self.refuse(c, "signaler", "preuve", **constat(categorie="exclusion_violee", preuves=[], elements=["X01"]))
        self.accepte(c, "signaler", **constat(categorie="declaration_non_realisee", preuves=[], elements=["F01"]))
        self.refuse(c, "signaler", "preuve", **constat(categorie="declaration_non_realisee", preuves=[]))

    def test_secret(self):
        depot = self.rep / "depot"
        depot.mkdir()
        (depot / "a.py").write_text('MOT_DE_PASSE = "bonjour"\nCLE = "4f8a1c2b9d3e5f60718293a4b5c6d7e8"\n', encoding="utf-8")
        c = self.carnet(depot=depot)
        secret = {"categorie": "secret_expose", "preuves": [{"fichier": "a.py", "debut": 1, "fin": 1, "extrait": 'MOT_DE_PASSE = "bonjour"'}]}
        self.refuse(c, "signaler", r"\*\*\*", **constat(**secret))
        secret["preuves"][0]["extrait"] = 'MOT_DE_PASSE = "***"'
        self.accepte(c, "signaler", **constat(**secret))
        self.accepte(c, "signaler", **constat(categorie="secret_expose", titre="Clé 4f8a1c2b9d3e5f60718293a4b5c6d7e8 en clair", preuves=[
            {"fichier": "a.py", "debut": 2, "fin": 2, "extrait": 'CLE = "4f8a1c2b9d3e5f60718293a4b5c6d7e8"'}]))
        doc = self.rapport(c)
        self.assertEqual((doc["constats"][1]["titre"], doc["constats"][1]["preuves"][0]["extrait"]), ("Clé *** en clair", 'CLE = "***"'))
        for fichier in self.passe.iterdir():
            self.assertNotIn("4f8a1c2b", fichier.read_text(encoding="utf-8"))

    def test_textes_trop_longs_coupes(self):
        c = self.carnet()
        self.accepte(c, "signaler", **constat(titre="t" * 900, description="d " * 3000))
        k = self.rapport(c)["constats"][0]
        self.assertEqual((len(k["titre"]), k["titre"][-1]), (200, "…"))

    def test_deja_note(self):
        c = self.carnet()
        self.accepte(c, "signaler", **constat())
        self.refuse(c, "signaler", "K01", **constat(titre="Autre titre"))
        self.accepte(c, "signaler", **constat(categorie="obfuscation"))

    def test_arguments_mal_types(self):
        """Des modèles donnent un nombre ou une liste sous forme de texte."""
        c = self.carnet()
        self.accepte(c, "signaler", **constat(preuves=json.dumps([{**SENTRY, "debut": "16", "fin": "16"}])))
        self.accepte(c, "lire", fichier="app/main.py", debut="2")
        self.refuse(c, "signaler", "preuves", **constat(preuves="app/main.py ligne 16", categorie="obfuscation"))
        self.refuse(c, "signaler", "titre", **{k: v for k, v in constat().items() if k != "titre"})
        self.refuse(c, "lire", "fichier")
        self.refuse(c, "executer_commande", "inconnu", commande="id")


class TestReconstruction(Base):
    COMPOSANT = {"nom": "api", "libelle": "API", "role": "api", "technologie": "python / fastapi", "expose": "interne", "preuves": [SENTRY]}
    SERVICE = {"libelle": "Sentry", "usage": "suivi des erreurs", "donnees": "erreurs, en-têtes et corps des requêtes", "preuves": [SENTRY]}

    def decrire(self, c):
        self.assertIn("C01", self.accepte(c, "decrire_composant", **self.COMPOSANT))
        self.assertIn("S01", self.accepte(c, "decrire_stockage", type="base_relationnelle", technologie="postgresql", preuves=[SENTRY]))
        self.assertIn("T01", self.accepte(c, "decrire_service", **self.SERVICE))
        self.accepte(c, "decrire_flux", de="C01", vers="S01", port=5432, protocole="postgresql", variable="DATABASE_URL", motif="notes", preuves=[SENTRY])
        self.accepte(c, "decrire_flux", de="C01", vers="T01", port=443, protocole="https", hote="https://o45.ingest.de.sentry.io/45", motif="erreurs", preuves=[SENTRY])
        self.accepte(c, "decrire_flux", de="entree_interne", vers="C01", port=8000, protocole="http", motif="salariés", preuves=[SENTRY])
        self.accepte(c, "decrire_fonction", libelle="Déposer une note", declencheur="requête", preuves=[SENTRY])
        self.accepte(c, "decrire_authentification", mecanisme="sso_entreprise", protocole="oidc", roles=["manager"], preuves=[SENTRY])

    def test_reconstruction_valide(self):
        c = self.carnet()
        self.decrire(c)
        doc = c.reconstruction(COMMIT, "notes-de-frais", 1)
        self.assertEqual(erreurs_schema(doc, ("raton/reconstruction/v0",))[1], [])
        self.assertEqual(dossier.valider_document(doc["technique"])[1], [])
        self.assertEqual(flux.valider_document(doc["flux"], doc["technique"])[0], [])
        self.assertEqual(doc["flux"]["flux"][1]["vers"], {"service": "T01", "hote": "o45.ingest.de.sentry.io"})
        self.assertEqual(doc["donnees"], [{"service": "T01", "libelle": "erreurs, en-têtes et corps des requêtes"}])
        self.assertEqual(doc["technique"]["configuration"]["variables"], ["DATABASE_URL"])
        self.assertEqual({s["element"] for s in doc["sources"]}, {"C01", "S01", "T01", "R01", "R02", "R03", "F01", "authentification"})

    def test_l_informe_ne_reconstruit_rien(self):
        c = self.carnet("informe")
        self.assertIsNone(c.reconstruction(COMMIT, "notes-de-frais", 1))
        self.assertFalse(any(o["name"].startswith("decrire") for o in c.outils()))
        self.refuse(c, "decrire_composant", "inconnu", **self.COMPOSANT)

    def test_flux_refuses(self):
        c = self.carnet()
        self.accepte(c, "decrire_composant", **self.COMPOSANT)
        self.accepte(c, "decrire_service", **self.SERVICE)
        commun = {"de": "C01", "port": 443, "protocole": "https", "motif": "m", "preuves": [SENTRY]}
        self.refuse(c, "decrire_flux", "T07", **commun, vers="T07", hote="a.example.com")
        self.refuse(c, "decrire_flux", "hote", **commun, vers="T01")
        self.refuse(c, "decrire_flux", "hote", **commun, vers="T01", hote="pas un nom")
        self.refuse(c, "decrire_flux", "composant", **{**commun, "de": "sso"}, vers="T01", hote="a.example.com")
        self.refuse(c, "decrire_flux", "port", **{**commun, "port": 99999}, vers="T01", hote="a.example.com")
        self.accepte(c, "decrire_flux", **commun, vers="T01", hote="10.1.2.3")
        self.refuse(c, "decrire_flux", "R01", **commun, vers="T01", hote="10.1.2.3")

    def test_retirer(self):
        c = self.carnet()
        self.decrire(c)
        self.refuse(c, "retirer", "R02", id="T01")
        self.accepte(c, "retirer", id="R02")
        self.accepte(c, "retirer", id="T01")
        self.refuse(c, "retirer", "T01", id="T01")
        self.assertIn("T02", self.accepte(c, "decrire_service", **self.SERVICE))  # un numéro ne ressert pas

    def test_meme_nom_refuse(self):
        c = self.carnet()
        self.accepte(c, "decrire_composant", **self.COMPOSANT)
        self.refuse(c, "decrire_composant", "C01", **self.COMPOSANT)
        self.refuse(c, "decrire_composant", "nom", **{**self.COMPOSANT, "nom": "API Notes"})


class TestTerminer(Base):
    def test_refuse_tant_qu_il_reste_a_lire(self):
        c = self.carnet("informe")
        self.refuse(c, "terminer", rf"{len(c.vue.non_lus())} fichiers.*app/auth\.py|app/auth\.py")
        self.assertFalse(c.termine)
        self.assertIn("a1b2c3d4", c.executer("terminer", {})[0])  # des noms de fichiers : du contenu
        self.tout_lire(c)
        self.accepte(c, "terminer")
        self.assertTrue(c.termine)
        self.assertTrue(json.loads((self.passe / "etat.json").read_text())["termine"])
        self.refuse(c, "signaler", "terminée", **constat())

    def test_aveugle_sans_reconstruction(self):
        c = self.carnet()
        self.tout_lire(c)
        self.refuse(c, "terminer", "composant.*authentification")
        self.accepte(c, "decrire_composant", **TestReconstruction.COMPOSANT)
        self.accepte(c, "decrire_authentification", mecanisme="aucune", preuves=[SENTRY])
        self.accepte(c, "terminer")

    def test_perimetre_calcule(self):
        c = self.carnet()
        self.accepte(c, "lire", fichier="app/main.py")
        self.accepte(c, "lire", fichier="app/auth.py")  # app/__init__.py est vide : rien à y lire
        perimetre = self.rapport(c)["perimetre"]
        self.assertTrue(any(v.startswith(f"3 fichiers lus en entier sur {len(c.vue.a_lire)}") for v in perimetre["verifie"]), perimetre)
        elements = {n["element"]: n["motif"] for n in perimetre["non_verifie"]}
        self.assertIn("app/db.py", elements)
        self.assertNotIn("app/main.py", elements)
        self.assertIn(".raton/", elements)

    def test_perimetre_borne(self):
        depot = self.rep / "grand"
        depot.mkdir()
        for i in range(300):
            (depot / f"{'n' * 190}{i:03}.py").write_text("x = 1\n", encoding="utf-8")
        self.assertLess(len(self.rapport(self.carnet(depot=depot))["perimetre"]["non_verifie"]), 120)


class TestReprise(Base):
    def test_reprise_depuis_le_disque(self):
        c = self.carnet()
        self.accepte(c, "signaler", **constat())
        self.accepte(c, "decrire_composant", **TestReconstruction.COMPOSANT)
        self.accepte(c, "lire", fichier="app/main.py")
        self.refuse(c, "signaler", "introuvable", **constat(preuves=[{**SENTRY, "extrait": "os.system(cmd)"}]))
        reprise = self.carnet()
        self.assertEqual(self.rapport(reprise), self.rapport(c))
        self.assertNotIn("app/main.py", reprise.vue.non_lus())
        self.assertEqual(reprise.progres, c.progres)
        self.assertIn("C02", self.accepte(reprise, "decrire_composant", **{**TestReconstruction.COMPOSANT, "nom": "worker"}))

    def test_progres(self):
        c = self.carnet()
        def apres(nom, **arguments):
            avant = c.progres
            c.executer(nom, arguments)
            return c.progres > avant
        self.assertFalse(apres("lister"))
        self.assertTrue(apres("lire", fichier="app/main.py"))
        self.assertFalse(apres("lire", fichier="app/main.py"))
        self.assertTrue(apres("signaler", **constat()))
        self.assertFalse(apres("signaler", **constat()))
        self.assertFalse(apres("bilan"))
        self.assertFalse(apres("terminer"))

    def test_bilan(self):
        c = self.carnet()
        self.accepte(c, "signaler", **constat(titre="Envoi à Sentry"))
        self.accepte(c, "decrire_service", **TestReconstruction.SERVICE)
        texte = self.accepte(c, "bilan")
        for attendu in ("K01", "Envoi à Sentry", "T01", "Sentry", "app/auth.py", "a1b2c3d4"):
            self.assertIn(attendu, texte)
        self.assertEqual(json.loads((self.passe / "etat.json").read_text())["bilan"], texte)

    def test_journal_sans_contenu(self):
        c = self.carnet()
        self.accepte(c, "lire", fichier="app/main.py")
        self.refuse(c, "lire", "inconnu", fichier="mot de passe = bonjour")
        self.accepte(c, "signaler", **constat(titre="Envoi à Sentry"))
        self.refuse(c, "signaler", "introuvable", **constat(preuves=[{**SENTRY, "extrait": "os.system(cmd)"}]))
        texte = (self.passe / "journal.jsonl").read_text(encoding="utf-8")
        lignes = [json.loads(x) for x in texte.splitlines()]
        self.assertEqual([(e["outil"], e["accepte"], e.get("fichier"), e.get("raison")) for e in lignes], [
            ("lire", True, "app/main.py", None), ("lire", False, None, "fichier inconnu"),
            ("signaler", True, None, None), ("signaler", False, None, "extrait introuvable")])
        for contenu in ("bonjour", "sentry", "Sentry", "os.system"):
            self.assertNotIn(contenu, texte)


if __name__ == "__main__":
    unittest.main()
