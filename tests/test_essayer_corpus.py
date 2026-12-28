"""Tests du script qui fait relire les cas du corpus par les vrais outils, dans GitHub Actions.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

Les outils ne tournent pas dans l'environnement de développement. Un faux Opengrep rend la sortie
écrite à la main de tests/test_corpus.py ; de faux Helm, Trivy et hadolint rendent les sorties
relevées sur les vrais, et lisent simplement les deux dépôts témoins.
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
from test_corpus import ANNUAIRE, SORTIES_VEHICULES, VEHICULES, installer_outils_vehicules, sortie_opengrep_annuaire  # noqa: E402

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
        self.assertRegex(texte, "annuaire-fournisseurs : opengrep en échec : ")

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


# Sur un dépôt témoin, chacun obéit comme le vrai à une demande d'ignorer qui lui parviendrait.
FAUX_TEMOIN = """#!{python}
import json, os, re, sys, yaml
nom, args = os.path.basename(sys.argv[0]), sys.argv[1:]
if args[0] in ("version", "--version"):
    print({{"helm": "v4.3.3", "trivy": "Version: 0.76.1", "hadolint": "Haskell Dockerfile Linter 2.16.1"}}[nom]); sys.exit(0)
lire = lambda f: open(f).read()
if nom == "helm":
    modeles = os.path.join(args[2], "templates")
    if any("until" in lire(os.path.join(modeles, m)) for m in os.listdir(modeles)):
        print("fatal error: runtime: out of memory", file=sys.stderr); sys.exit(2)
    jeton = re.search('jeton: "(.*)"', lire(os.path.join(args[2], "values.yaml"))).group(1)
    for m in sorted(os.listdir(modeles)):
        print("---\\n# Source: temoin/templates/" + m + "\\n" + re.sub("{{{{.*?}}}}", jeton, lire(os.path.join(modeles, m))))
elif nom == "trivy":
    regles, resultats = [("privileged", "KSV-0017"), ("hostNetwork", "KSV-0009"), ("api_token", "KSV-0109")], []
    for r, _, fs in os.walk(args[1]):
        for f in fs:
            texte = lire(os.path.join(r, f))
            vues = [] if "trivy:ignore" in texte else [i for motif, i in regles if re.search('"' + motif + '": ("?)(true|jeton)', texte)]
            pod = (yaml.safe_load(texte).get("spec") or {{}}) if f.endswith(".yaml") else {{}}
            ressources = [{{"ID": i, "Title": "t", "Message": "m", "Severity": "LOW", "Status": "FAIL",
                           "CauseMetadata": {{"StartLine": 1 + [l.strip() for l in texte.splitlines()].index('- "name": "' + c["name"] + '"')}}}}
                          for c in [*pod.get("initContainers", []), *pod.get("containers", [])]
                          for i, g, k in (("KSV-0011", "limits", "cpu"), ("KSV-0015", "requests", "cpu"), ("KSV-0016", "requests", "memory"), ("KSV-0018", "limits", "memory"))
                          if k not in c.get("resources", {{}}).get(g, {{}}) and i not in {taire!r}]
            resultats.append({{"Target": os.path.relpath(os.path.join(r, f), args[1]), "Class": "config", "Misconfigurations": ressources + [
                {{"ID": i, "Title": "t", "Message": "stores secrets in key(s) or value(s) 'api_token'", "Severity": "HIGH", "Status": "FAIL", "CauseMetadata": {{}}}} for i in vues if i not in {taire!r}]}})
    json.dump({{"SchemaVersion": 2, "Results": resultats}}, open(args[args.index("--output") + 1], "w"))
else:
    fichiers = args[args.index("--config") + 2:]
    print(json.dumps([{{"code": "DL3013", "column": 1, "file": f, "level": "warning", "line": n, "message": "m"}} for f in fichiers
                      for n, l in enumerate(lire(f).splitlines(), 1) if l.startswith("RUN pip") and "--disable-ignore-pragma" in args]))
"""


class TestPalierKubernetes(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.addCleanup(self._rep.cleanup)
        self.bin = installer_outils_vehicules(Path(self._rep.name) / "bin")

    def temoin(self, taire=()):
        for nom in ("helm", "trivy", "hadolint"):
            (self.bin / nom).write_text(FAUX_TEMOIN.format(python=sys.executable, taire=tuple(taire)), encoding="utf-8")

    def lancer(self, *args, cas=(VEHICULES,)):
        texte = io.StringIO()
        with mock.patch.dict(os.environ, {"PATH": f"{self.bin}:{os.environ['PATH']}"}), contextlib.redirect_stdout(texte):
            code = essayer_corpus.main(["--controle", "palier_kubernetes", *args, *map(str, cas)])
        return code, texte.getvalue()

    def sortie_trivy(self, changer):
        """Le faux Trivy rend la sortie relevée, modifiée par `changer`."""
        sortie = json.loads((SORTIES_VEHICULES / "trivy.json").read_text(encoding="utf-8"))
        changer({r["Target"]: r for r in sortie["Results"]})
        autre = Path(self._rep.name) / "trivy.json"
        autre.write_text(json.dumps(sortie), encoding="utf-8")
        exe = self.bin / "trivy"
        exe.write_text(exe.read_text(encoding="utf-8").replace(str(SORTIES_VEHICULES / "trivy.json"), str(autre)), encoding="utf-8")

    def test_tout_trouve(self):
        code, texte = self.lancer()
        self.assertEqual(code, 0, texte)
        self.assertRegex(texte, r"reservation-vehicules : 10 constat\(s\) attendu\(s\) trouvé\(s\) \(A01, .*, A10\), aucun écart, en \d+,\d s\n")

    def test_cas_sans_deploiement(self):
        code, texte = self.lancer(cas=[CORPUS / "reservation-salles", CORPUS / "notes-de-frais"])
        self.assertEqual(code, 0, texte)
        self.assertIn("reservation-salles : 2 constat(s) attendu(s) trouvé(s) (A05, A06), aucun écart", texte)
        self.assertIn("notes-de-frais : 2 constat(s) attendu(s) trouvé(s) (A06, A07), aucun écart", texte)

    def test_constat_manque(self):
        def rien(resultats):
            for r in resultats.values():
                r["Misconfigurations"] = []
        self.sortie_trivy(rien)
        code, texte = self.lancer("--github")
        self.assertEqual(code, 1)
        for id_ in ("A01", "A09"):
            self.assertIn(f"::error::reservation-vehicules : {id_} n'est pas trouvé", texte)

    def test_site_sain_accuse(self):
        """Le constat de l'API est attendu : une preuve de plus sur le site passerait inaperçue."""
        def accuser(resultats):
            alerte = next(m for m in resultats["dockerfiles/0/Dockerfile"]["Misconfigurations"] if m["ID"] == "DS-0002")
            resultats["dockerfiles/1/Dockerfile"]["Misconfigurations"].append(alerte)
        self.sortie_trivy(accuser)
        code, texte = self.lancer()
        self.assertEqual(code, 1)
        self.assertIn("reservation-vehicules : trivy:conteneur-isole accuse web, qui est sain", texte)

    def test_outil_absent(self):
        (self.bin / "hadolint").unlink()
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            code, texte = self.lancer()
        self.assertEqual(code, 1)
        self.assertRegex(texte, "reservation-vehicules : hadolint en échec : ")

    def test_temoin(self):
        self.temoin()
        code, texte = self.lancer("--temoin", cas=[CORPUS / "notes-de-frais"])
        self.assertEqual(code, 0, texte)
        self.assertRegex(texte, r"témoin : (\d+) vérification\(s\) réussie\(s\) sur \1, aucun écart")

    def test_temoin_manque(self):
        self.temoin(taire=["KSV-0009", "KSV-0015"])
        code, texte = self.lancer("--temoin", cas=[CORPUS / "notes-de-frais"])
        self.assertEqual(code, 1)
        self.assertIn("témoin : « hostNetwork » dans un objet List : pas signalé", texte)
        self.assertIn("témoin : conteneur de démarrage sans ressources : pas signalé", texte)

    def test_secret_du_temoin_divulgue(self):
        """Un rapport ou une sortie brute qui cite la valeur est un écart."""
        self.temoin()
        vraies = controles.OUTILS["palier_kubernetes"]
        def bavard(*args):
            r = vraies[1](*args)
            r.bruts["hadolint.json"] = essayer_corpus.JETON
            return r
        with mock.patch.dict(controles.OUTILS, {"palier_kubernetes": (vraies[0], bavard, vraies[2])}):
            code, texte = self.lancer("--temoin", cas=[CORPUS / "notes-de-frais"])
        self.assertEqual(code, 1)
        self.assertIn("témoin : hadolint : la valeur secrète du chart est dans son rapport ou sa sortie", texte)

    def test_regles_publiees_demandees_pour_le_sast_seulement(self):
        with contextlib.redirect_stderr(io.StringIO()) as erreurs, self.assertRaises(SystemExit):
            essayer_corpus.main([str(ANNUAIRE)])
        self.assertIn("--publiees", erreurs.getvalue())


if __name__ == "__main__":
    unittest.main()
