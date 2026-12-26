"""Tests des règles maison d'Opengrep et du script qui les fait tester par le vrai Opengrep.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

Opengrep ne tourne pas dans l'environnement de développement : on n'y exécute pas de code
téléchargé. Ces tests vérifient la forme des règles et la lecture de sa sortie, au format de
`opengrep test --json` 2.1.0 (semgrep_output_v1.atd, tests_result). Ce que les règles
trouvent est vérifié par le vrai Opengrep, dans GitHub Actions et à la construction de
l'image.
"""

import contextlib
import io
import json
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parent.parent
REGLES = RACINE / "plugin" / "regles" / "opengrep"
EXEMPLES = RACINE / "tests" / "regles"
WORKFLOW = RACINE / ".github" / "workflows" / "regles-opengrep.yml"
sys.path.insert(0, str(RACINE / "ci"))

import telecharger  # noqa: E402
import tester_regles  # noqa: E402

ANNOTATION = re.compile(r"\b(ruleid|ok):\s*([a-z0-9.,\s_-]+)")


def resultat(regles, identifiant, fichiers, passe=False, erreurs=()):
    """Sortie d'`opengrep test --json` : {fichier: (lignes attendues, lignes trouvées)}."""
    return {
        "results": {regles: {"checks": {identifiant: {
            "passed": passe, "errors": list(erreurs),
            "matches": {f: {"expected_lines": a, "reported_lines": t} for f, (a, t) in fichiers.items()},
        }}}},
        "fixtest_results": {}, "config_missing_tests": [], "config_missing_fixtests": [], "config_with_errors": [],
    }


SORTIE_VIDE = {"results": {}, "fixtest_results": {}, "config_missing_tests": [], "config_missing_fixtests": [],
               "config_with_errors": []}

FAUX_OPENGREP = """#!/usr/bin/env python3
import json, os, pathlib, sys
exemples = pathlib.Path(sys.argv[-1])
json.dump({{"args": sys.argv[1:], "env": sorted(os.environ), "dossier": os.getcwd(),
           "lus": sorted(str(f.relative_to(exemples)) for f in exemples.rglob("*") if f.is_file())}}, open({journal!r}, "w"))
sys.stdout.write({sortie!r}.replace("COPIE", sys.argv[-1]))
sys.stderr.write({erreur!r})
sys.exit({code})
"""


class TestTesterRegles(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.rep = Path(self._rep.name)
        self.addCleanup(self._rep.cleanup)
        self.exemples = self.rep / "tests" / "regles"
        (self.exemples / "x").mkdir(parents=True)
        (self.exemples / "x" / "ex.py").write_text("1\n")

    def lancer(self, sortie, *options, code=0, erreur="", commande=None):
        exe, journal = self.rep / "opengrep", self.rep / "journal.json"
        texte = sortie if isinstance(sortie, str) else json.dumps(sortie)
        exe.write_text(FAUX_OPENGREP.format(journal=str(journal), sortie=texte, erreur=erreur, code=code))
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        lu = io.StringIO()
        with contextlib.redirect_stdout(lu):
            rendu = tester_regles.main(["--opengrep", str(exe), *(commande or ["--regles", "regles", "--exemples", str(self.exemples)]), *options])
        return rendu, lu.getvalue(), json.loads(journal.read_text())

    def test_commande(self):
        rendu, _, journal = self.lancer(resultat("configuration.yaml", "raton-x", {"ex.py": ([2], [2])}, passe=True))
        self.assertEqual(rendu, 0)
        self.assertEqual(journal["args"][:-1], ["test", "--strict", "--json", "--enable-interfile", "--taint-intrafile",
                                                "--config", str(Path.cwd() / "regles")])
        self.assertFalse([v for v in journal["env"] if v.startswith(("SEMGREP", "OPENGREP", "GITHUB"))])

    def test_exemples_hors_d_un_dossier_tests(self):
        """Entre fichiers, Opengrep ignore d'office tout ce qui est sous tests/ : il lit une copie."""
        _, ecrit, journal = self.lancer(resultat("r.yaml", "raton-x", {"COPIE/x/ex.py": ([1], [])}), code=1)
        copie = Path(journal["args"][-1])
        self.assertTrue(copie.is_absolute())
        self.assertNotIn("tests", copie.parts)
        self.assertEqual(journal["lus"], ["x/ex.py"])
        self.assertEqual(Path(journal["dossier"]).resolve(), copie.resolve())  # racine du projet : tsconfig.json y est lu
        self.assertIn(f"{self.exemples}/x/ex.py:1 : raton-x", ecrit)

    def test_lignes_manquees_et_en_trop(self):
        sortie = resultat("configuration.yaml", "raton-x", {"ex.py": ([2, 5], [2, 9])})
        self.assertEqual(tester_regles.ecarts(sortie), [
            ("ex.py", 5, "raton-x : rien trouvé, un constat était attendu"),
            ("ex.py", 9, "raton-x : constat en trop"),
        ])
        self.assertEqual(self.lancer(sortie, code=1)[0], 1)

    def test_ecarts_meme_si_opengrep_rend_0(self):
        self.assertEqual(self.lancer(resultat("r.yaml", "raton-x", {"ex.py": ([2], [])}), code=0)[0], 1)

    def test_erreur_de_lecture_d_un_exemple(self):
        """Lignes justes, mais un exemple mal lu : la règle n'est pas testée comme on le croit."""
        erreurs = [{"code": 3, "level": "warn", "type": "Syntax error", "path": "ex.py", "message": "mal lu"}]
        sortie = resultat("r.yaml", "raton-x", {"ex.py": ([2], [2])}, passe=False, erreurs=erreurs)
        self.assertEqual(tester_regles.ecarts(sortie), [("ex.py", 1, "raton-x : Syntax error, mal lu")])

    def test_regle_sans_exemple(self):
        sortie = {**SORTIE_VIDE, "config_missing_tests": ["regles/seule.yaml"]}
        self.assertEqual(tester_regles.ecarts(sortie), [("regles/seule.yaml", 1, "aucun exemple pour ces règles")])
        self.assertEqual(self.lancer(sortie)[0], 1)

    def test_regle_illisible(self):
        sortie = {**SORTIE_VIDE, "config_with_errors": [{"file": "regles/x.yaml", "reason": "unparsable_rule"}]}
        self.assertEqual(tester_regles.ecarts(sortie), [("regles/x.yaml", 1, "règles illisibles (unparsable_rule)")])
        rendu, ecrit, _ = self.lancer(sortie, code=1, erreur="could not load regles/x.yaml: bad pattern")
        self.assertEqual(rendu, 1)
        self.assertIn("bad pattern", ecrit)

    def test_echec_sans_ecart(self):
        """Opengrep rend 1 sous --strict pour une erreur rattachée à aucune règle."""
        rendu, ecrit, _ = self.lancer(SORTIE_VIDE, code=1, erreur="motif donné par opengrep")
        self.assertEqual(rendu, 1)
        self.assertIn("motif donné par opengrep", ecrit)

    def test_aucune_regle_testee(self):
        rendu, ecrit, _ = self.lancer(SORTIE_VIDE, code=0)
        self.assertEqual(rendu, 1)
        self.assertIn("aucune règle testée", ecrit)

    def test_sortie_illisible(self):
        rendu, ecrit, _ = self.lancer("Killed", code=137, erreur="mémoire épuisée")
        self.assertEqual(rendu, 1)
        self.assertIn("code 137", ecrit)

    def test_regles_publiees_chargees(self):
        """Le vrai Opengrep doit lire toutes les règles publiées et rendre leurs identifiants tels quels."""
        publiees = self.rep / "publiees.yaml"
        publiees.write_text("rules:\n- id: python.a.appel\n- id: python.b.autre\n")
        temoin = {"check_id": tester_regles.TEMOIN, "path": "temoin.py", "start": {"line": 3}}
        bonne = {"results": [temoin], "errors": [], "paths": {"scanned": ["temoin.py"]}}
        rendu, ecrit, journal = self.lancer(bonne, commande=["--publiees", str(publiees)])
        self.assertEqual(rendu, 0, ecrit)
        self.assertIn("2 règle(s) publiée(s) chargée(s)", ecrit)
        self.assertEqual(journal["args"][0], "scan")
        self.assertIn("--no-rewrite-rule-ids", journal["args"])
        self.assertEqual(journal["lus"], ["temoin.py"])
        motif = {"type": "Rule parse error", "level": "error", "rule_id": "python.b.autre", "message": "motif invalide"}
        for sortie, attendu in (({**bonne, "errors": [motif]}, "python.b.autre : Rule parse error, motif invalide"),
                                ({**bonne, "results": []}, "témoin"), ({**bonne, "results": [{**temoin, "check_id": "prefixe.x"}]}, "témoin")):
            with self.subTest(attendu=attendu):
                rendu, ecrit, _ = self.lancer(sortie, "--github", commande=["--publiees", str(publiees)])
                self.assertEqual(rendu, 1)
                self.assertIn(attendu, ecrit)
                self.assertIn("::error title=", ecrit)

    def test_annotations_github(self):
        """GitHub garde dix annotations par étape : la première résume tout."""
        sortie = resultat("r.yaml", "raton-x", {str(Path.cwd() / "tests" / "ex.py"): (list(range(1, 15)), [])})
        _, ecrit, _ = self.lancer(sortie, "--github", code=1)
        annotations = [l for l in ecrit.splitlines() if l.startswith("::error")]
        self.assertEqual(len(annotations), 10)
        self.assertTrue(annotations[0].startswith("::error title="))
        self.assertEqual(annotations[0].count("%0A"), 14)  # un titre, puis quatorze écarts
        self.assertEqual(annotations[1], "::error file=tests/ex.py,line=1::raton-x : rien trouvé, un constat était attendu")

    def test_annotation_d_un_succes(self):
        _, ecrit, _ = self.lancer(resultat("r.yaml", "raton-x", {"ex.py": ([2], [2])}, passe=True), "--github")
        self.assertNotIn("::error", ecrit)
        self.assertIn("1 règle(s) testée(s)", ecrit)


def regles_maison():
    for chemin in sorted(REGLES.glob("*.yaml")):
        for r in yaml.safe_load(chemin.read_text(encoding="utf-8"))["rules"]:
            yield chemin, r


def annotations(dossier):
    """(genre, identifiant) de chaque annotation des exemples d'un fichier de règles."""
    for f in sorted(dossier.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts:
            for ligne in f.read_text(encoding="utf-8").splitlines():
                for m in ANNOTATION.finditer(ligne):
                    for i in m.group(2).split(","):
                        yield m.group(1), i.split()[0] if i.split() else ""


class TestReglesMaison(unittest.TestCase):
    def test_regles_bien_formees(self):
        self.assertTrue(list(regles_maison()))
        for chemin, r in regles_maison():
            with self.subTest(regle=r["id"]):
                self.assertRegex(r["id"], rf"^raton-{chemin.stem}(-[a-z]+)+$")
                self.assertIn(r["severity"], ("ERROR", "WARNING"))
                m = r["metadata"]
                self.assertIn(m["confidence"], ("HIGH", "MEDIUM"))
                self.assertRegex(m["cwe"][0], r"^CWE-\d+: \S")
                self.assertTrue(m["titre"])
                self.assertLessEqual(len(m["titre"]), 120)
                self.assertLessEqual(len(r["message"]), 700)  # la description en laisse aux endroits trouvés
                self.assertNotIn("$", m["titre"] + r["message"])  # une variable de motif pourrait porter un secret

    def test_sans_ancre_yaml(self):
        """Opengrep 2.1.0 refuse un alias YAML dans les motifs (Parse_rule_helpers.read_string_wrap)."""
        for chemin in REGLES.glob("*.yaml"):
            evenements = yaml.parse(chemin.read_text(encoding="utf-8"))
            self.assertFalse([e for e in evenements if isinstance(e, yaml.AliasEvent)], chemin.name)

    def test_memes_noms_de_secret(self):
        """Une seule liste de noms de secret, recopiée dans chaque règle qui s'en sert."""
        texte = (REGLES / "configuration.yaml").read_text(encoding="utf-8")
        listes = re.findall(r"\((password\|[^)]*)\)", texte)
        self.assertGreaterEqual(len(listes), 5)
        self.assertEqual(len(set(listes)), 1)

    def test_parties_communes_identiques(self):
        """Sources, options et premiers nettoyages : recopiés, donc vérifiés d'une règle à l'autre."""
        for famille in ("fastapi", "nextjs"):
            chemin = REGLES / f"{famille}.yaml"
            if not chemin.exists():
                continue
            regles = yaml.safe_load(chemin.read_text(encoding="utf-8"))["rules"]
            with self.subTest(famille=famille):
                communs = [r["pattern-sanitizers"] for r in regles]
                n = min(len(c) for c in communs)
                self.assertGreaterEqual(n, 5)
                for r in regles:
                    self.assertEqual(r["pattern-sources"], regles[0]["pattern-sources"], r["id"])
                    self.assertEqual(r["options"], regles[0]["options"], r["id"])
                    self.assertEqual(r["pattern-sanitizers"][:n], communs[0][:n], r["id"])

    def test_noms_uniques(self):
        noms = [r["id"] for _, r in regles_maison()]
        self.assertEqual(len(noms), len(set(noms)))

    def test_chaque_regle_a_ses_exemples(self):
        for chemin in sorted(REGLES.glob("*.yaml")):
            vus = set(annotations(EXEMPLES / chemin.stem))
            noms = {r["id"] for c, r in regles_maison() if c == chemin}
            self.assertEqual(vus, {(genre, n) for n in noms for genre in ("ruleid", "ok")}, chemin.name)

    def test_flux_d_un_fichier_a_l_autre(self):
        for _, r in regles_maison():
            with self.subTest(regle=r["id"]):
                self.assertEqual((r.get("options") or {}).get("interfile", False), r.get("mode") == "taint")

    def test_dossiers_d_exemples_sans_regle(self):
        self.assertEqual({d.name for d in EXEMPLES.iterdir() if d.is_dir()}, {c.stem for c in REGLES.glob("*.yaml")})


class TestGitHubActions(unittest.TestCase):
    def setUp(self):
        self.texte = WORKFLOW.read_text(encoding="utf-8")
        self.workflow = yaml.safe_load(self.texte)
        self.etapes = self.workflow["jobs"]["regles"]["steps"]

    def test_droits_minimaux(self):
        self.assertEqual(self.workflow["permissions"], {"contents": "read"})
        self.assertNotIn("secrets.", self.texte)
        self.assertNotIn("permissions", self.workflow["jobs"]["regles"])
        self.assertEqual(set(self.workflow[True]), {"push", "workflow_dispatch"})  # « on » est un booléen en YAML 1.1

    def test_actions_epinglees(self):
        actions = [e["uses"] for e in self.etapes if "uses" in e]
        self.assertEqual(len(actions), 1)
        self.assertRegex(actions[0], r"^actions/checkout@[0-9a-f]{40}$")
        self.assertIs(self.etapes[0]["with"]["persist-credentials"], False)

    def test_somme_verifiee_avant_de_lancer(self):
        commandes = [e.get("run", "") for e in self.etapes]
        somme = next(i for i, c in enumerate(commandes) if "sha256sum -c" in c)
        lance = [i for i, c in enumerate(commandes) if "--opengrep" in c]
        self.assertTrue(lance)
        self.assertLess(somme, min(lance))
        self.assertRegex(self.workflow["jobs"]["regles"]["env"]["OPENGREP_SHA256"], r"^[0-9a-f]{64}$")
        self.assertEqual(self.etapes[somme]["id"], "somme")
        for etape in self.etapes[somme + 1:]:  # une étape qui tourne après un échec exige quand même la somme
            if "if" in etape:
                self.assertIn("steps.somme.outcome == 'success'", etape["if"], etape["name"])

    def test_chemins_surveilles_existent(self):
        for motif in self.workflow[True]["push"]["paths"]:
            with self.subTest(motif=motif):
                self.assertTrue((RACINE / motif.removesuffix("/**")).exists())

    def test_regles_publiees_chargees_par_opengrep(self):
        commandes = "\n".join(e.get("run", "") for e in self.etapes)
        self.assertIn("telecharger.py regles", commandes)
        self.assertIn("regles_publiees.py", commandes)
        self.assertIn("--publiees", commandes)
        self.assertIn("--require-hashes --only-binary=:all: --no-deps", commandes)

    def test_corpus_relu_par_opengrep(self):
        """Chaque cas du corpus, et tout fichier dont dépend l'analyse relance l'essai."""
        commandes = "\n".join(e.get("run", "") for e in self.etapes)
        self.assertIn("ci/essayer_corpus.py", commandes)
        for cas in sorted(p.parent for p in (RACINE / "corpus").glob("*/attendu.yaml")):
            self.assertTrue(f"corpus/{cas.name}" in commandes or "corpus/*/" in commandes, cas.name)
        chemins = self.workflow[True]["push"]["paths"]
        for motif in ("ci/essayer_corpus.py", "ci/requirements-image.txt", "corpus/**", "plugin/scripts/**", "plugin/schemas/**"):
            self.assertIn(motif, chemins)

    def test_telecharge_la_version_du_manifeste(self):
        commandes = "\n".join(e.get("run", "") for e in self.etapes)
        self.assertIn("ci/telecharger.py opengrep amd64", commandes)
        self.assertNotRegex(commandes, r"v\d+\.\d+\.\d+")
        self.assertIn("opengrep", telecharger.charger(RACINE / "ci" / "outils.toml")["outils"])


if __name__ == "__main__":
    unittest.main()
