"""Serveur d'outils : le protocole MCP sur l'entrée et la sortie standard."""

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import serveur_mcp  # noqa: E402


class PosteQuiPlante:
    termine, progres = False, 0

    def outils(self):
        return []

    def executer(self, nom, arguments):
        raise ValueError("contenu du dépôt : mot-de-passe")

    def bilan(self):
        return ""


class TestDossierDeLAuteur(unittest.TestCase):
    def test_lien_symbolique_non_suivi(self):
        """Un lien de `.raton/` mène où l'auteur veut sur le poste, jusqu'à /dev/zero."""
        with tempfile.TemporaryDirectory() as rep:
            depot, passe = Path(rep) / "depot", Path(rep) / "passe"
            (depot / ".raton").mkdir(parents=True), passe.mkdir()
            (Path(rep) / "ailleurs.yaml").write_text("donnees: [{ id: D77, libelle: hors du dépôt }]\n", encoding="utf-8")
            (depot / ".raton" / "intention.yaml").write_text("donnees: [{ id: D01, libelle: dans le dépôt }]\n", encoding="utf-8")
            (depot / ".raton" / "technique.yaml").symlink_to(Path(rep) / "ailleurs.yaml")
            (passe / "passe.json").write_text(json.dumps({"role": "informe", "passe": 1, "depot": str(depot), "marque": "m"}), encoding="utf-8")
            poste = serveur_mcp.ouvrir_poste(passe)
            for element, motif in (("D01", "noté"), ("D77", "élément du dossier inconnu")):
                texte, _ = poste.executer("signaler", {"categorie": "dossier_incomplet", "severite": "basse", "confiance": "faible", "titre": "Titre",
                                                       "description": "Description.", "preuves": [], "elements": [element]})
                self.assertIn(motif, texte)


class TestServir(unittest.TestCase):
    def setUp(self):
        rep = tempfile.TemporaryDirectory()
        self.addCleanup(rep.cleanup)
        self.etat = Path(rep.name) / "etat.json"

    def echanger(self, *messages, poste=None):
        entree = io.BytesIO(b"".join(m if isinstance(m, bytes) else json.dumps(m).encode() + b"\n" for m in messages))
        sortie = io.BytesIO()
        serveur_mcp.servir(poste or serveur_mcp.Essai(self.etat), entree, sortie)
        return [json.loads(ligne) for ligne in sortie.getvalue().splitlines()]

    def appel(self, nom, arguments, **options):
        return self.echanger({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": nom, "arguments": arguments}}, **options)[0]

    def test_initialisation_reprend_la_version_connue(self):
        for demandee, rendue in (("2025-11-25", "2025-11-25"), ("2024-11-05", "2024-11-05"), ("2031-01-01", "2025-06-18")):
            with self.subTest(demandee=demandee):
                (rep,) = self.echanger({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": demandee}})
                self.assertEqual(rep["id"], 1)
                self.assertEqual(rep["result"]["protocolVersion"], rendue)
                self.assertEqual(rep["result"]["capabilities"], {"tools": {}})
                self.assertEqual(rep["result"]["serverInfo"]["name"], "raton")

    def test_liste_des_outils(self):
        (rep,) = self.echanger({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        (outil,) = rep["result"]["tools"]
        self.assertEqual(outil["name"], "repondre")
        self.assertEqual(outil["inputSchema"]["required"], ["mot"])

    def test_appel_accepte(self):
        rep = self.appel("repondre", {"mot": "raton"})
        self.assertFalse(rep["result"]["isError"])
        self.assertEqual(rep["result"]["content"][0]["type"], "text")
        self.assertTrue(json.loads(self.etat.read_text())["termine"])

    def test_appel_refuse(self):
        self.assertTrue(self.appel("repondre", {"mot": "blaireau"})["result"]["isError"])
        self.assertFalse(json.loads(self.etat.read_text())["termine"])

    def test_outil_inconnu_ou_arguments_qui_ne_sont_pas_un_objet(self):
        self.assertTrue(self.appel("bash", {"command": "id"})["result"]["isError"])
        self.assertTrue(self.appel("repondre", ["raton"])["result"]["isError"])

    def test_methode_inconnue_et_notification(self):
        reponses = self.echanger(
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "ping"},
        )
        self.assertEqual([(r["id"], r.get("error", {}).get("code"), r.get("result")) for r in reponses], [(3, -32601, None), (4, None, {})])

    def test_ligne_illisible_sans_arreter_le_serveur(self):
        reponses = self.echanger(b"{oups\n", b"\xff\xfe\n", b"[1]\n", b"\n", {"jsonrpc": "2.0", "id": 5, "method": "ping"})
        self.assertEqual([r.get("error", {}).get("code") for r in reponses], [-32700, -32700, -32600, None])
        self.assertEqual(reponses[-1]["id"], 5)

    def test_exception_d_un_outil_sans_son_message(self):
        rep = self.appel("lire", {}, poste=PosteQuiPlante())
        self.assertTrue(rep["result"]["isError"])
        self.assertIn("ValueError", rep["result"]["content"][0]["text"])
        self.assertNotIn("mot-de-passe", json.dumps(rep))


if __name__ == "__main__":
    unittest.main()
