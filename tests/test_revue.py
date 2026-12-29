"""La commande `revue.py relire`, d'une fiche aux fichiers écrits, avec le faux opencode."""

import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import yaml

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE / "plugin" / "scripts"), str(RACINE / "tests")]

import constats  # noqa: E402
import controles  # noqa: E402
import note  # noqa: E402
import passe  # noqa: E402
import qualification  # noqa: E402
import revue  # noqa: E402
from outils_opencode import FauxOpencode, tout_lire  # noqa: E402
from raton_formats import ErreurFormat, charger, erreurs_schema  # noqa: E402
from test_passe import COMMIT, CONSTAT, DECRIRE, NOTES, TERMINER  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        rep = tempfile.TemporaryDirectory()
        self.addCleanup(rep.cleanup)
        self.rep = Path(rep.name)
        self.depot, self.sortie = self.rep / "depot", self.rep / "sortie"
        shutil.copytree(NOTES / "depot", self.depot)
        (self.depot / ".git").mkdir()
        (self.depot / ".git" / "HEAD").write_text(COMMIT + "\n", encoding="utf-8")
        self.aveugle = [[*tout_lire(self.depot, sans_dossier=True), *DECRIRE, TERMINER]]
        self.informe = [[*tout_lire(self.depot, sans_dossier=False), CONSTAT, TERMINER]]

    def fiche(self, palier=3, **plus):
        doc = charger(NOTES / "qualification.yaml")
        if palier == 1:
            doc["dicp"] = {b: {"niveau": 1, "motif": "aucun impact"} for b in doc["dicp"]}
            doc.update(interconnexions=[], donnees_personnelles={"niveau": "non"})
            doc["exigences"] = {"palier": 1, "controles": qualification.controles_obligatoires(1)}
        doc.update(plus)
        chemin = self.rep / "qualification.yaml"
        chemin.write_text(yaml.safe_dump({k: v for k, v in doc.items() if v is not None}, allow_unicode=True), encoding="utf-8")
        return chemin

    def relecteurs(self, commande):
        chemin = self.rep / "relecteurs.yaml"
        chemin.write_text(yaml.safe_dump({"format": "raton/relecteurs/v0", "aveugle": ["interne/a", "interne/b"], "informe": ["interne/a", "interne/b"],
                                          "juge": "interne/a", "commande": str(commande)}), encoding="utf-8")
        return chemin

    def passes(self, **plus):
        return {**{f"raton {r} {n}": t for r, t in (("aveugle", self.aveugle), ("informe", self.informe)) for n in (1, 2)}, **plus}

    def relire(self, passes=None, fiche=None, **plus):
        with FauxOpencode(self.rep, self.passes() if passes is None else passes) as faux:
            try:
                return revue.relire(self.depot, plus.pop("commit", COMMIT), fiche or self.fiche(), self.relecteurs(faux.commande), self.sortie, **{"delai": 1, **plus})
            finally:
                self.recus = faux.recus()


class TestRelire(Base):
    def test_palier_2(self):
        manifeste = self.relire()
        self.assertEqual(controles.valider_execution(manifeste), [])
        self.assertEqual(charger(self.sortie / "execution.yaml"), manifeste)
        passes = [(c["controle"], c["agent"]["passe"], c["agent"]["modele"], c["statut"]) for c in manifeste["controles"] if "agent" in c]
        self.assertEqual(sorted(passes), [
            ("revue_aveugle", 1, "interne/a", "fait"), ("revue_aveugle", 2, "interne/b", "fait"),
            ("revue_informee", 1, "interne/a", "fait"), ("revue_informee", 2, "interne/b", "fait")])
        self.assertEqual(manifeste["opencode"], "1.19.6")
        for controle in ("revue_aveugle", "revue_informee"):
            for numero in (1, 2):
                rapport = charger(self.sortie / "rapports" / f"{controle}-{numero}.yaml")
                self.assertEqual(constats.valider_document(rapport)[1], [])
                self.assertTrue((self.sortie / "journaux" / f"{controle}-{numero}.jsonl").read_text(encoding="utf-8"))
        for numero in (1, 2):
            doc = charger(self.sortie / "reconstructions" / f"aveugle-{numero}.yaml")
            self.assertEqual(erreurs_schema(doc, ("raton/reconstruction/v0",))[1], [])

    def test_palier_1_sans_aveugle(self):
        manifeste = self.relire(fiche=self.fiche(palier=1))
        self.assertEqual({c["controle"] for c in manifeste["controles"] if "agent" in c}, {"revue_informee"})
        self.assertFalse((self.sortie / "reconstructions").exists())

    def test_aveugle_ne_recoit_rien_du_dossier(self):
        self.relire()
        aveugles = [r for r in self.recus if "aveugle" in r["titre"]]
        self.assertEqual(len(aveugles), 2)
        for recu in aveugles:
            texte = json.dumps(recu, ensure_ascii=False)
            for interdit in ("Marie Durand", "X01", ".raton"):
                self.assertNotIn(interdit, texte)

    def test_opencode_part_hors_du_depot(self):
        self.relire()
        for recu in self.recus:
            self.assertEqual(recu["contenu_du_dossier"], [])
            self.assertNotIn(str(self.depot), recu["dossier"])

    def test_entrees_refusees(self):
        for quoi, attendu, arguments in (
            ("commit", "commit", lambda: {"commit": "0" * 40}),
            ("brouillon", "brouillon", lambda: {"fiche": self.fiche(validation=None)}),
        ):
            with self.subTest(quoi=quoi), self.assertRaisesRegex(ErreurFormat, attendu):
                self.relire(**arguments())
            self.assertFalse(self.sortie.exists())

    def test_sortie_deja_ecrite(self):
        self.sortie.mkdir()
        (self.sortie / "execution.yaml").write_text("ancien", encoding="utf-8")
        with self.assertRaisesRegex(ErreurFormat, "vide"):
            self.relire()
        self.assertEqual((self.sortie / "execution.yaml").read_text(encoding="utf-8"), "ancien")
        self.assertEqual(self.recus, [])

    def test_sortie_dans_le_depot(self):
        self.sortie = self.depot / "resultats"
        with self.assertRaisesRegex(ErreurFormat, "dépôt relu"):
            self.relire()

    def test_opencode_absent(self):
        with self.assertRaisesRegex(ErreurFormat, "opencode"):
            revue.relire(self.depot, COMMIT, self.fiche(), self.relecteurs(self.rep / "absent"), self.sortie)
        self.assertFalse(self.sortie.exists())

    def test_dossier_absent(self):
        shutil.rmtree(self.depot / ".raton")
        manifeste = self.relire()
        statuts = {(c["controle"], c["statut"]) for c in manifeste["controles"] if "agent" in c}
        self.assertEqual(statuts, {("revue_aveugle", "fait"), ("revue_informee", "echec")})
        self.assertIn("intention.yaml", next(c["motif"] for c in manifeste["controles"] if c["controle"] == "revue_informee"))
        self.assertFalse(any("informe" in r["titre"] for r in self.recus))

    def test_une_passe_en_echec(self):
        manifeste = self.relire(self.passes(**{"raton informe 2": [[CONSTAT]]}))
        self.assertEqual(controles.valider_execution(manifeste), [])
        (echec,) = [c for c in manifeste["controles"] if c.get("agent", {}).get("passe") == 2 and c["controle"] == "revue_informee"]
        self.assertEqual((echec["statut"], echec["constats"], echec["rapport"]), ("echec", 1, "rapports/revue_informee-2.yaml"))
        self.assertEqual(sum(c["statut"] == "fait" for c in manifeste["controles"] if "agent" in c), 3)
        rapports = [charger(p) for p in sorted((self.sortie / "rapports").glob("revue_*.yaml"))]
        self.assertIn("revue_informee", note.noter(charger(self.fiche()), rapports, [manifeste])["controles_manquants"])
        self.assertNotIn("revue_aveugle", note.noter(charger(self.fiche()), rapports, [manifeste])["controles_manquants"])

    def test_erreur_inattendue(self):
        vrai, message = passe.relire, "mot de passe = " + "ruojnob"[::-1]

        def relire(role, numero, *arguments, **plus):
            if (role, numero) == ("aveugle", 1):
                raise RuntimeError(message)
            return vrai(role, numero, *arguments, **plus)

        with mock.patch.object(passe, "relire", relire), contextlib.redirect_stderr(io.StringIO()) as erreurs:
            manifeste = self.relire()
        (echec,) = [c for c in manifeste["controles"] if c["statut"] == "echec" and c["controle"] == "revue_aveugle"]
        self.assertIn("RuntimeError", echec["motif"])
        self.assertNotIn("bonjour", json.dumps(manifeste) + erreurs.getvalue())


class TestLigneDeCommande(Base):
    def lancer(self, passes, *options):
        with FauxOpencode(self.rep, passes) as faux, contextlib.redirect_stdout(io.StringIO()) as sortie, contextlib.redirect_stderr(io.StringIO()) as erreurs:
            code = revue.main(["relire", str(self.depot), "--commit", COMMIT, "--fiche", str(self.fiche()), "--relecteurs", str(self.relecteurs(faux.commande)),
                               "--sortie", str(self.sortie), *options])
        return code, sortie.getvalue(), erreurs.getvalue()

    def test_code_et_resume(self):
        code, sortie, _ = self.lancer(self.passes(), "--delai", "1")
        self.assertEqual(code, 0, sortie)
        self.assertIn("revue_informee 1 (interne/a) : fait, 1 constat", sortie)

    def test_code_1_si_une_passe_echoue(self):
        code, sortie, _ = self.lancer(self.passes(**{"raton aveugle 2": []}), "--delai", "1")
        self.assertEqual(code, 1)
        self.assertIn("revue_aveugle 2 (interne/b) : échec", sortie)

    def test_delai_refuse(self):
        self.assertEqual(self.lancer(self.passes(), "--delai", "0")[0], 2)

    def test_interruption_arrete_opencode(self):
        """opencode appelle `relire` par son outil shell, qui l'arrête à l'expiration du délai :
        les passes ne doivent pas continuer seules pendant des heures."""
        dormeur = self.rep / "dormeur"
        dormeur.write_text(f'#!/bin/sh\n[ "$1" = --version ] && echo 1.19.6 && exit 0\necho $$ >> {self.rep}/pids\nexec sleep 300\n', encoding="utf-8")
        dormeur.chmod(0o755)
        processus = subprocess.Popen(
            [sys.executable, RACINE / "plugin" / "scripts" / "revue.py", "relire", self.depot, "--commit", COMMIT, "--fiche", self.fiche(),
             "--relecteurs", self.relecteurs(dormeur), "--sortie", self.sortie], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(processus.wait)
        self.addCleanup(processus.kill)
        limite = time.monotonic() + 30
        while not (self.rep / "pids").exists() or len((self.rep / "pids").read_text().split()) < 2:
            self.assertLess(time.monotonic(), limite)
            self.assertIsNone(processus.poll())
            time.sleep(0.05)
        processus.send_signal(signal.SIGTERM)
        self.assertEqual(processus.wait(20), 130)
        for pid in (self.rep / "pids").read_text().split():
            with self.subTest(pid=pid), self.assertRaises(ProcessLookupError):
                os.kill(int(pid), 0)
        self.assertEqual(len((self.rep / "pids").read_text().split()), 2)  # aucune autre passe lancée


if __name__ == "__main__":
    unittest.main()
