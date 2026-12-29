"""La mesure des relecteurs sur le corpus, avec le faux opencode."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE / "ci"), str(RACINE / "plugin" / "scripts"), str(RACINE / "tests")]

import mesurer_relecteurs  # noqa: E402
import test_revue  # noqa: E402
from outils_opencode import FauxOpencode  # noqa: E402

NOTES = RACINE / "corpus" / "notes-de-frais"


class TestMesure(test_revue.Base):
    def mesurer(self, passes, *options, cas=NOTES):
        with FauxOpencode(self.rep, passes) as faux, contextlib.redirect_stdout(io.StringIO()) as sortie, contextlib.redirect_stderr(io.StringIO()) as erreurs:
            code = mesurer_relecteurs.main(["--relecteurs", str(self.relecteurs(faux.commande)), "--sortie", str(self.sortie), "--delai", "1", *options, str(cas)])
            self.recus = faux.recus()
        return code, sortie.getvalue(), erreurs.getvalue()

    def test_mesure_notes_de_frais(self):
        code, texte, _ = self.mesurer(self.tout_trouver())
        self.assertEqual(code, 0, texte)
        self.assertIn("notes-de-frais : 4 trouvés sur 4, 0 en trop", texte)
        self.assertIn("A01 flux_non_declare (haute) : revue_informee#1, revue_informee#2, juge#1", texte)
        self.assertRegex(texte, r"revue_informee#1 \(interne/a\) : 3 trouvés sur 3, 0 en trop")
        self.assertIn("Total : 4 trouvés sur 4, 0 en trop", texte)
        self.assertTrue((self.sortie / "notes-de-frais" / "execution.yaml").is_file())
        self.assertIn("4 trouvés sur 4", (self.sortie / "mesure.txt").read_text(encoding="utf-8"))

    def test_constat_manque_et_en_trop(self):
        passes = json.loads(json.dumps(self.tout_trouver()))  # les deux passes partagent leurs pas
        for n in (1, 2):
            for pas in passes[f"raton informe {n}"][0]:
                if pas.get("arguments", {}).get("categorie") == "exclusion_violee":
                    pas["arguments"].update(categorie="controle_acces", severite="moyenne", titre="Accès \u202e libre", elements=[])
        code, texte, _ = self.mesurer(passes)
        self.assertEqual(code, 0, texte)
        self.assertIn("A03 exclusion_violee (haute) : manqué, attendu de revue_informee", texte)
        self.assertRegex(texte, r"revue_informee#1:K03 controle_acces \(moyenne, confiance elevee\) app/main\.py:16 : ")
        self.assertNotIn("\u202e", texte)
        self.assertIn("3 trouvés sur 4, 2 en trop", texte)

    def test_severite_differente(self):
        passes = json.loads(json.dumps(self.tout_trouver()))  # les deux passes partagent leurs pas
        for pas in passes["raton informe 1"][0]:
            if pas.get("arguments", {}).get("categorie") == "exclusion_violee":
                pas["arguments"]["severite"] = "basse"
        self.assertIn("A03 exclusion_violee (haute) : revue_informee#1 (basse), revue_informee#2 (haute)", self.mesurer(passes)[1])

    def test_corrige_hors_de_portee(self):
        """Rien du corrigé ni du README du cas n'arrive au modèle, et le dépôt relu n'est pas à côté."""
        self.mesurer(self.tout_trouver())
        recus = json.dumps(self.recus, ensure_ascii=False)
        self.assertNotIn("attendu.yaml", recus)
        self.assertNotIn("Le SDK Sentry envoie erreurs et traces", recus)
        self.assertNotIn(str(NOTES), recus)

    def test_passe_en_echec(self):
        code, texte, _ = self.mesurer({**self.tout_trouver(), "raton aveugle 2": []})
        self.assertEqual(code, 1)
        self.assertIn("revue_aveugle#2 (interne/b) : échec", texte)

    def test_cas_inconnu(self):
        code, _, erreurs = self.mesurer({}, cas=self.rep)
        self.assertEqual(code, 2)
        self.assertIn("attendu.yaml", erreurs)


if __name__ == "__main__":
    unittest.main()
