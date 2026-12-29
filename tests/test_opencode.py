"""Lancement d'un opencode fermé, avec un faux opencode qui joue le modèle."""

import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))
sys.path.insert(0, str(RACINE / "tests"))

import opencode  # noqa: E402
import revue  # noqa: E402
from outils_opencode import FauxOpencode  # noqa: E402
from raton_formats import ErreurFormat  # noqa: E402

REPONDRE = {"outil": "repondre", "arguments": {"mot": "raton"}}
RATE = {"outil": "repondre", "arguments": {"mot": "blaireau"}}


class Base(unittest.TestCase):
    def setUp(self):
        rep = tempfile.TemporaryDirectory()
        self.addCleanup(rep.cleanup)
        self.rep = Path(rep.name)


class TestRelecteurs(Base):
    def charger(self, texte):
        chemin = self.rep / "relecteurs.yaml"
        chemin.write_text(texte, encoding="utf-8")
        return opencode.charger_relecteurs(chemin)

    def test_complet(self):
        r = self.charger("format: raton/relecteurs/v0\naveugle: [i/a, i/b]\ninforme: [i/a]\njuge: i/c\ncommande: opencode-interne\n")
        self.assertEqual((r.aveugle, r.informe, r.juge, r.commande), (("i/a", "i/b"), ("i/a",), "i/c", "opencode-interne"))

    def test_commande_par_defaut(self):
        self.assertEqual(self.charger("format: raton/relecteurs/v0\naveugle: [i/a]\ninforme: [i/a]\njuge: i/a\n").commande, "opencode")

    def test_refuses(self):
        for texte in (
            "format: raton/relecteurs/v0\naveugle: []\ninforme: [i/a]\njuge: i/a\n",
            "format: raton/relecteurs/v0\naveugle: [sans-fournisseur]\ninforme: [i/a]\njuge: i/a\n",
            "format: raton/relecteurs/v0\naveugle: [--auto/x]\ninforme: [i/a]\njuge: i/a\n",
            "format: raton/relecteurs/v0\naveugle: [i/a]\ninforme: [i/a]\n",
        ):
            with self.subTest(texte=texte), self.assertRaises(ErreurFormat):
                self.charger(texte)


class TestConfiguration(Base):
    def config(self, **options):
        return json.loads(opencode.configuration("interne/code-32b", "Consigne.", self.rep, **options))

    def test_fermee(self):
        c = self.config()
        agent = c["agent"][opencode.AGENT]
        self.assertEqual(c["default_agent"], opencode.AGENT)
        self.assertEqual(agent["mode"], "primary")  # sinon opencode reprend son propre agent
        self.assertEqual(agent["prompt"], "Consigne.")
        self.assertEqual(list(agent["permission"].items()), [("*", "deny"), ("raton_*", "allow")])  # la dernière règle l'emporte
        self.assertEqual(c["permission"], agent["permission"])
        self.assertEqual((c["share"], c["autoupdate"], c["small_model"]), ("disabled", False, "interne/code-32b"))
        self.assertEqual(c["mcp"]["raton"]["command"][-1], str(self.rep))

    def test_existante_gardee(self):
        existante = json.dumps({"provider": {"interne": {"name": "Interne"}}, "permission": {"bash": "allow"}, "mcp": {"jira": {"type": "remote"}}})
        c = self.config(existante=existante)
        self.assertEqual(c["provider"], {"interne": {"name": "Interne"}})
        self.assertIn("jira", c["mcp"])
        self.assertNotIn("bash", c["permission"])

    def test_existante_illisible(self):
        for existante in ("{oups", "[1]"):
            with self.subTest(existante=existante), self.assertRaisesRegex(ErreurFormat, "OPENCODE_CONFIG_CONTENT"):
                self.config(existante=existante)


class TestMener(Base):
    def mener(self, passes, delai=30, commande=None, **env):
        self.passe = self.rep / "passe"
        self.passe.mkdir()
        (self.passe / "passe.json").write_text(json.dumps({"role": "essai"}), encoding="utf-8")
        with FauxOpencode(self.rep, passes, **env) as faux:
            bilan = opencode.mener(commande or faux.commande, "interne/code-32b", "Consigne.", "Ouverture.", self.passe, "essai", delai)
            self.recus = faux.recus()
        return bilan

    def test_passe_faite(self):
        self.assertEqual(self.mener({"*": [[REPONDRE]]}).statut, "fait")
        self.assertEqual(len(self.recus), 1)

    def test_lance_hors_du_depot(self):
        self.mener({"*": [[REPONDRE]]})
        (recu,) = self.recus
        self.assertEqual(recu["contenu_du_dossier"], [])
        self.assertEqual(recu["message"], "Ouverture.")
        self.assertEqual(recu["args"], ["run", "--agent", opencode.AGENT, "--model", "interne/code-32b", "--title", "essai", "--format", "json"])
        self.assertEqual(recu["env"]["OPENCODE_DISABLE_PROJECT_CONFIG"], "1")
        self.assertEqual(recu["env"]["OPENCODE_DISABLE_CLAUDE_CODE"], "1")
        self.assertEqual(recu["env"]["OPENCODE_EXPERIMENTAL_CODE_MODE"], "false")

    def test_relance_quand_le_modele_s_arrete(self):
        bilan = self.mener({"*": [[], [REPONDRE]]})
        self.assertEqual((bilan.statut, bilan.relances), ("fait", 1))
        self.assertEqual(self.recus[1]["args"][-2:], ["--session", "ses_essai"])
        self.assertIn("mot", self.recus[1]["message"])

    def test_trois_relances_sans_progres(self):
        bilan = self.mener({"*": [[RATE]] * 9})
        self.assertEqual((bilan.statut, bilan.relances, len(self.recus)), ("echec", 3, 4))
        self.assertIn("trois relances", bilan.motif)

    def test_erreur_du_modele_dans_le_motif(self):
        bilan = self.mener({"*": [[{"erreur": "model interne/code-32b not found, key 4f8a1c2b9d3e5f60718293a4b5c6d7e8\n" + "x" * 900}]] * 9})
        self.assertEqual(bilan.statut, "echec")
        self.assertIn("model interne/code-32b not found", bilan.motif)
        self.assertNotIn("4f8a1c2b", bilan.motif)
        self.assertLess(len(bilan.motif), 500)

    def test_outil_interdit(self):
        debut = time.monotonic()
        bilan = self.mener({"*": [[{"etranger": "bash", "statut": "completed"}, {"dormir": 60}, REPONDRE]]})
        self.assertEqual(bilan.statut, "echec")
        self.assertIn("« bash »", bilan.motif)
        self.assertLess(time.monotonic() - debut, 20)

    def test_outil_interdit_meme_si_la_passe_se_termine(self):
        self.assertEqual(self.mener({"*": [[REPONDRE, {"etranger": "webfetch", "statut": "completed"}]]}).statut, "echec")

    def test_outil_interdit_refuse_par_opencode(self):
        self.assertEqual(self.mener({"*": [[{"etranger": "bash", "statut": "error"}, {"etranger": "invalid", "statut": "completed"}, REPONDRE]]}).statut, "fait")

    def test_delai(self):
        debut = time.monotonic()
        bilan = self.mener({"*": [[{"dormir": 60}]]}, delai=2)
        self.assertEqual(bilan.statut, "echec")
        self.assertIn("dépassé", bilan.motif)
        self.assertLess(time.monotonic() - debut, 20)

    def test_opencode_absent(self):
        bilan = self.mener({}, commande=str(self.rep / "absent"))
        self.assertEqual(bilan.statut, "echec")
        self.assertIn("introuvable", bilan.motif)


class TestEssayer(Base):
    def essayer(self, passes, version="1.19.6"):
        chemin = self.rep / "relecteurs.yaml"
        with FauxOpencode(self.rep, passes, version=version) as faux:
            chemin.write_text(
                f"format: raton/relecteurs/v0\naveugle: [interne/code-32b, interne/autre]\ninforme: [interne/code-32b]\njuge: interne/code-32b\ncommande: {faux.commande}\n",
                encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as sortie:
                code = revue.main(["essayer", str(chemin)])
            return code, sortie.getvalue(), faux.recus()

    def test_chaque_modele_une_fois(self):
        code, sortie, recus = self.essayer({"*": [[REPONDRE]]})
        self.assertEqual(code, 0)
        self.assertIn("interne/code-32b : appelle les outils", sortie)
        self.assertIn("interne/autre : appelle les outils", sortie)
        self.assertEqual(len(recus), 2)
        self.assertIn("1.19.6", sortie)

    def test_modele_qui_n_appelle_pas_d_outil(self):
        code, sortie, _ = self.essayer({"*": []})
        self.assertEqual(code, 1)
        self.assertIn("interne/code-32b : échec", sortie)

    def test_previent_pour_une_autre_version(self):
        self.assertIn("1.x", self.essayer({"*": [[REPONDRE]]}, version="2.0.3")[1])
        self.assertNotIn("1.x", self.essayer({"*": [[REPONDRE]]})[1])


if __name__ == "__main__":
    unittest.main()
