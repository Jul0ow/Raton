"""Tests du script qui fait relire les cas du corpus par le vrai Opengrep, dans GitHub Actions.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

Opengrep ne tourne pas dans l'environnement de développement : un faux rend la sortie écrite à
la main de tests/test_corpus.py.
"""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE / "ci"), str(RACINE / "plugin" / "scripts"), str(RACINE / "tests")]

import controles  # noqa: E402
import essayer_corpus  # noqa: E402
from test_corpus import ANNUAIRE, sortie_opengrep_annuaire  # noqa: E402

CORPUS = RACINE / "corpus"
FAUX = """#!{python}
import json, os, sys
args = sys.argv[1:]
if args == ["--version"]:
    print("2.1.0"); sys.exit(0)
copie = args[-1]
sortie = json.loads(open({sortie!r}).read().replace({depot!r}, copie))
if os.path.isdir(copie + "/web"):  # le dépôt témoin : un défaut par fichier lu
    sortie["results"], lus = [], [os.path.join(r, f) for r, _, fs in os.walk(copie) for f in fs]
    for f in lus:
        texte = open(f).read()
        if len(texte) < 1000 and texte and not f.endswith({ignore!r}):
            n = texte.count("\\n")
            sortie["results"].append({{"check_id": "raton-configuration-secret-par-defaut", "path": f, "start": {{"line": n, "col": 1}},
                                      "end": {{"line": n, "col": 9}}, "extra": {{"message": "m", "severity": "ERROR", "lines": texte,
                                      "metadata": {{"cwe": ["CWE-798: x"], "confidence": "HIGH"}}, "metavars": {{}}}}}})
elif os.path.isdir(copie + "/vendor/logos"):
    lus = sortie["paths"]["scanned"]
else:  # un autre cas : tout est lu, rien n'est trouvé
    sortie["results"], lus = [], [os.path.join(r, f) for r, _, fs in os.walk(copie) for f in fs]
sortie["paths"]["scanned"] = [f for f in lus if not f.endswith({ignore!r})]
json.dump(sortie, open(args[args.index("--output") + 1], "w"))
"""


class TestEssayerCorpus(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.addCleanup(self._rep.cleanup)
        self.rep = Path(self._rep.name)
        self.publiees = self.rep / "publiees.yaml"
        self.publiees.write_text("rules: []\n", encoding="utf-8")
        avant = controles.REGLES_PUBLIEES
        self.addCleanup(lambda: setattr(controles, "REGLES_PUBLIEES", avant))

    def installer(self, sortie=None, ignore="\0"):
        fichier = self.rep / "sortie.json"
        fichier.write_text(json.dumps(sortie or sortie_opengrep_annuaire(ANNUAIRE / "depot")), encoding="utf-8")
        exe = self.rep / "bin" / "opengrep"
        exe.parent.mkdir(exist_ok=True)
        exe.write_text(FAUX.format(python=sys.executable, sortie=str(fichier), depot=str(ANNUAIRE / "depot"), ignore=ignore),
                       encoding="utf-8")
        exe.chmod(0o755)

    def lancer(self, *args, cas=(ANNUAIRE,)):
        texte = io.StringIO()
        with mock.patch.dict(os.environ, {"PATH": f"{self.rep / 'bin'}:{os.environ['PATH']}"}), contextlib.redirect_stdout(texte):
            code = essayer_corpus.main(["--publiees", str(self.publiees), *args, *map(str, cas)])
        return code, texte.getvalue()

    def test_tout_trouve(self):
        self.installer()
        code, texte = self.lancer()
        self.assertEqual(code, 0, texte)
        self.assertRegex(texte, r"annuaire-fournisseurs : 3 constat\(s\) attendu\(s\) trouvé\(s\) "
                                r"\(A01, A02, A03\), aucun écart, en \d+,\d s\n")

    def test_constat_manque(self):
        sortie = sortie_opengrep_annuaire(ANNUAIRE / "depot")
        sortie["results"].pop()
        self.installer(sortie)
        code, texte = self.lancer("--github")
        self.assertEqual(code, 1)
        self.assertIn("::error::annuaire-fournisseurs : A03 n'est pas trouvé", texte)

    def test_constat_en_trop(self):
        sortie = sortie_opengrep_annuaire(ANNUAIRE / "depot")
        autre = json.loads(json.dumps(sortie["results"][0]))
        autre.update(check_id="python.regle.en-trop", path=str(ANNUAIRE / "depot" / "app" / "auth.py"))
        autre["start"]["line"] = autre["end"]["line"] = 9
        autre["extra"]["metadata"]["cwe"] = ["CWE-327: Broken Crypto"]
        sortie["results"].append(autre)
        self.installer(sortie)
        code, texte = self.lancer()
        self.assertEqual(code, 1)
        self.assertRegex(texte, r"annuaire-fournisseurs : en trop : python\.regle\.en-trop \(haute\) dans app/auth\.py:\d+")

    def test_severite_differente(self):
        sortie = sortie_opengrep_annuaire(ANNUAIRE / "depot")
        sortie["results"][-1]["extra"]["severity"] = "WARNING"
        self.installer(sortie)
        code, texte = self.lancer()
        self.assertEqual(code, 1)
        self.assertIn("A03 : sévérité moyenne, haute attendue", texte)

    def test_fichier_de_code_non_lu(self):
        self.installer(ignore="vendor/logos/__init__.py")
        code, texte = self.lancer()
        self.assertEqual(code, 1)
        self.assertIn("vendor/logos/__init__.py : non lu par opengrep", texte)

    def test_opengrep_en_echec(self):
        self.installer({"results": []})
        code, texte = self.lancer()
        self.assertEqual(code, 1)
        self.assertRegex(texte, "annuaire-fournisseurs : analyse en échec : ")

    def test_cas_construit_par_un_script(self):
        """reservation-salles n'est pas versionné : le script le construit hors du dépôt de Raton."""
        self.installer()
        depot = CORPUS / "reservation-salles" / "depot"
        avant = depot.exists()
        code, texte = self.lancer(cas=[CORPUS / "reservation-salles", CORPUS / "notes-de-frais"])
        self.assertEqual(code, 1)
        self.assertIn("reservation-salles : A02 n'est pas trouvé", texte)
        self.assertRegex(texte, "notes-de-frais : 0 constat")
        self.assertEqual(depot.exists(), avant)

    def test_temoin(self):
        """Un défaut dans chaque endroit qu'Opengrep saute par défaut : le rapport dit lequel manque."""
        self.installer(ignore="outils.min.js")
        code, texte = self.lancer("--temoin", cas=[CORPUS / "notes-de-frais"])
        self.assertEqual(code, 1)
        self.assertIn("témoin : web/outils.min.js : le défaut n'est pas signalé (non lu par opengrep)", texte)
        self.assertNotIn("témoin : vendor/config.py", texte)
        self.assertRegex(texte, r"témoin : 7 fichier\(s\) signalé\(s\) sur 9, 2 écart\(s\)")  # et paquet.js, que le faux ne signale pas

    def test_regles_publiees_absentes(self):
        self.installer()
        self.publiees.unlink()
        code, texte = self.lancer()
        self.assertEqual(code, 1)
        self.assertIn("règles publiées absentes", texte)


if __name__ == "__main__":
    unittest.main()
