"""Les skills se lancent dans Claude Code comme dans opencode.

Claude Code remplit ${CLAUDE_SKILL_DIR} ; opencode laisse la variable telle quelle, et donne le
dossier du skill à la fin du texte. Les skills ne la citent donc qu'une fois, pour dire où est le
dossier PLUGIN, et tout le reste part de là.
"""

import json
import re
import shlex
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parent.parent
PLUGIN = RACINE / "plugin"
SKILLS = sorted((PLUGIN / "skills").glob("*/SKILL.md"))
CAS = RACINE / "corpus" / "reservation-vehicules"
sys.path.insert(0, str(PLUGIN / "scripts"))

import qualification  # noqa: E402

VARIABLE = "${CLAUDE_SKILL_DIR}"
DEVOPS = {"decisions", "exigences", "validation"}  # sections de la fiche que le métier n'écrit pas
VALEURS = {
    "FICHE": str(CAS / "qualification.yaml"),
    "PLATEFORME": str(RACINE / "corpus" / "plateforme.yaml"),
    "RATON": ".raton",
}


def lire(skill: Path) -> tuple[dict, str]:
    _, entete, corps = skill.read_text(encoding="utf-8").split("---\n", 2)
    return yaml.safe_load(entete), corps


def textes(skill: Path) -> dict[str, str]:
    """SKILL.md et ses fichiers de référence."""
    return {str(f.relative_to(skill.parent)): f.read_text(encoding="utf-8") for f in sorted(skill.parent.rglob("*.md"))}


def commandes(corps: str) -> list[str]:
    blocs = re.findall(r"```bash\n(.*?)```", corps, re.S)
    return [ligne for bloc in blocs for ligne in bloc.splitlines() if ligne.strip()]


class TestSkills(unittest.TestCase):
    def test_les_trois_skills(self):
        self.assertEqual([s.parent.name for s in SKILLS], ["dat", "matrice-flux", "qualification"])

    def test_entete_admis_par_opencode(self):
        """opencode écarte un nom qui n'est pas celui du dossier ou une description trop longue."""
        for skill in SKILLS:
            with self.subTest(skill.parent.name):
                entete, _ = lire(skill)
                self.assertEqual(entete["name"], skill.parent.name)
                self.assertRegex(entete["name"], r"\A[a-z0-9]+(-[a-z0-9]+)*\Z")
                self.assertTrue(1 <= len(entete["description"]) <= 1024, len(entete["description"]))

    def test_dossier_du_plugin(self):
        """Dit une fois, de la même façon partout, et juste dans les deux outils."""
        definitions = set()
        for skill in SKILLS:
            with self.subTest(skill.parent.name):
                _, corps = lire(skill)
                self.assertEqual(corps.count("${CLAUDE_"), 1)
                ligne = next(l for l in corps.splitlines() if VARIABLE in l)
                definitions.add(ligne)
                chemin = re.search(r"`(\$\{CLAUDE_SKILL_DIR\}[^`]*)`", ligne).group(1)
                self.assertEqual(Path(chemin.replace(VARIABLE, str(skill.parent))).resolve(), PLUGIN)
                self.assertIn("« Base directory for this skill »", ligne)
                self.assertLess(corps.index(ligne), corps.index("PLUGIN/"))
        self.assertEqual(len(definitions), 1)

    def test_fichiers_cites(self):
        for skill in SKILLS:
            _, corps = lire(skill)
            cites = re.findall(r"PLUGIN/([\w./-]+)", corps)
            self.assertTrue(cites)
            for cite in cites:
                with self.subTest(skill.parent.name, fichier=cite):
                    self.assertTrue((PLUGIN / cite).is_file())
            for cite in re.findall(r"`(references/[\w./-]+)`", corps):
                with self.subTest(skill.parent.name, fichier=cite):
                    self.assertTrue((skill.parent / cite).is_file())

    def test_un_seul_entretien(self):
        """Le besoin se recueille une fois, dans la fiche de qualification."""
        self.assertEqual({s.parent.name: sorted(textes(s)) for s in SKILLS}, {
            "dat": ["SKILL.md", "references/technique.md"],
            "matrice-flux": ["SKILL.md", "references/recherche.md"],
            "qualification": ["SKILL.md", "references/entretien.md"],
        })
        for skill in SKILLS:
            for nom, texte in textes(skill).items():
                with self.subTest(skill.parent.name, fichier=nom):
                    self.assertNotRegex(texte, r"(phase|partie) intention|--intention|de l'intention|\bE0\d\b|echanges:")

    def test_fiche_attestee(self):
        """dat et matrice-flux partent de ce que le métier a attesté ; la validation vient après eux."""
        for nom in ("dat", "matrice-flux"):
            with self.subTest(nom):
                corps = lire(PLUGIN / "skills" / nom / "SKILL.md")[1]
                self.assertIn("Une fiche sans section `attestation` est un brouillon", corps)
                self.assertNotIn("sans section `validation`", corps)
                self.assertIn("AIPD", corps)

    def test_squelette_de_la_fiche(self):
        """Celui du guide d'entretien : tout ce que dit le métier, rien de ce que décide l'équipe DevOps."""
        [bloc] = re.findall(r"```yaml\n(.*?)```", textes(PLUGIN / "skills" / "qualification" / "SKILL.md")["references/entretien.md"], re.S)
        sections = set(json.loads((PLUGIN / "schemas" / "qualification.schema.json").read_text(encoding="utf-8"))["properties"])
        self.assertLess(DEVOPS, sections)
        squelette = yaml.safe_load(re.sub(r"(niveau|volume|effectif): …", r"\1: 1", bloc).replace("…", "texte"))
        self.assertEqual(set(squelette), sections - DEVOPS - {"attestation"})
        self.assertIn("# attestation :", bloc)  # ajoutée après l'accord du métier, jamais d'office
        squelette["application"].update(code="exemple", depot="https://git.example.com/x/exemple")
        self.assertEqual(qualification.valider_document(squelette)[0], [])

    def test_commandes(self):
        """Chaque commande citée tourne, sans rien attendre de l'outil qui lance le skill."""
        for skill in SKILLS:
            _, corps = lire(skill)
            lues = commandes(corps)
            self.assertTrue(lues)
            for commande in lues:
                with self.subTest(skill.parent.name, commande=commande):
                    self.assertNotIn("$", commande)
                    mots = [VALEURS.get(m, m.replace("PLUGIN/", f"{PLUGIN}/")) for m in shlex.split(commande, comments=True)]
                    self.assertEqual(mots[0], "python3")
                    r = subprocess.run([sys.executable, *mots[1:]], cwd=CAS / "depot", capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_arguments(self):
        """opencode ne les remplit pas quand l'agent charge le skill de lui-même."""
        for skill in SKILLS:
            with self.subTest(skill.parent.name):
                _, corps = lire(skill)
                self.assertEqual(corps.count("$ARGUMENTS"), 1)
                ligne = next(l for l in corps.splitlines() if "$ARGUMENTS" in l)
                self.assertIn("cherche-les dans le message de l'utilisateur", ligne)


if __name__ == "__main__":
    unittest.main()
