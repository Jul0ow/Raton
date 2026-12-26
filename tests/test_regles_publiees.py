"""Tests du tri des règles publiées d'Opengrep (décisions 31 et 35 de docs/controles.md).

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

Aucune règle publiée n'est copiée ici : les archives sont fabriquées par les tests.
"""

import contextlib
import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "ci"))

import regles_publiees  # noqa: E402

TETE = "opengrep-rules-f1d2b562"


def regle(identifiant="appel-x", langages=("python",), categorie="security", confiance="HIGH", **autres):
    metadata = {"category": categorie, "cwe": ["CWE-78: x"]}
    if confiance is not None:
        metadata["confidence"] = confiance
    return {"id": identifiant, "languages": list(langages), "severity": "ERROR", "message": "m", "pattern": "x(...)",
            "metadata": metadata, **autres}


class TestReglesPubliees(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.rep = Path(self._rep.name)
        self.addCleanup(self._rep.cleanup)

    def archive(self, fichiers, liens=(), nom="regles.tar.gz"):
        """{chemin: liste de règles, ou texte brut}."""
        chemin = self.rep / nom
        with tarfile.open(chemin, "w:gz") as t:
            for f, contenu in fichiers.items():
                donnees = (contenu if isinstance(contenu, str) else yaml.safe_dump({"rules": contenu})).encode()
                info = tarfile.TarInfo(f"{TETE}/{f}")
                info.size = len(donnees)
                t.addfile(info, io.BytesIO(donnees))
            for f, cible in liens:
                info = tarfile.TarInfo(f"{TETE}/{f}")
                info.type, info.linkname = tarfile.SYMTYPE, cible
                t.addfile(info)
        return chemin

    def identifiants(self, fichiers, **options):
        return [r["id"] for r in regles_publiees.selectionner(self.archive(fichiers, **options))]

    def test_selection(self):
        fichiers = {
            "python/lang/security/audit/x.yaml": [regle()],
            "python/lang/security/faible.yaml": [regle(confiance="LOW")],
            "python/lang/security/muette.yaml": [regle(confiance=None)],
            "python/lang/best-practice/b.yaml": [regle(categorie="best-practice")],
            "terraform/aws/security/t.yaml": [regle(langages=["hcl"])],
            "generic/secrets/s.yaml": [regle(langages=["regex"])],
        }
        self.assertEqual(self.identifiants(fichiers), ["python.lang.security.audit.x.appel-x"])

    def test_langages_et_alias(self):
        for langage in ("python3", "js", "ts", "java", "golang", "rb", "C#", "csharp", "php", "kt"):
            with self.subTest(langage=langage):
                self.assertEqual(len(self.identifiants({"a.yaml": [regle(langages=[langage], confiance="medium")]})), 1)

    def test_fichiers_d_exemples_ignores(self):
        fichiers = {
            "python/x.test.yaml": [regle()], "python/x.fixed.yaml": [regle()],
            "python/illisible.yaml": "rules: [\n", "python/liste.yaml": "- 1\n", "python/vide.yaml": "",
            "python/bizarre.yaml": [1, {"id": "sans-langage"}], "python/x.py": "rules: []\n",
            "python/bon.yml": [regle()],
        }
        self.assertEqual(self.identifiants(fichiers, liens=[("python/lien.yaml", "bon.yml")]), ["python.bon.appel-x"])

    def test_identifiants_uniques(self):
        self.assertEqual(self.identifiants({"b/x.yaml": [regle()], "a/x.yaml": [regle()]}), ["a.x.appel-x", "b.x.appel-x"])
        with self.assertRaisesRegex(regles_publiees.ErreurRegles, "deux fois"):
            self.identifiants({"a/x.yaml": [regle(), regle()]})

    def test_membre_trop_gros(self):
        with mock.patch.object(regles_publiees, "TAILLE_FICHIER_MAX", 50), \
                self.assertRaisesRegex(regles_publiees.ErreurRegles, "trop gros"):
            self.identifiants({"a/x.yaml": [regle()]})

    def test_empreinte_stable(self):
        a, b = regle("a"), regle("b")
        inverse = {k: a[k] for k in reversed(a)}
        un = regles_publiees.selectionner(self.archive({"d/x.yaml": [a], "d/y.yaml": [b]}, nom="un.tar.gz"))
        deux = regles_publiees.selectionner(self.archive({"d/y.yaml": [b], "d/x.yaml": [inverse]}, nom="deux.tar.gz"))
        self.assertEqual(regles_publiees.empreinte(un), regles_publiees.empreinte(deux))
        trois = regles_publiees.selectionner(self.archive({"d/x.yaml": [a], "d/y.yaml": [regle("b", message="n")]}))
        self.assertNotEqual(regles_publiees.empreinte(un), regles_publiees.empreinte(trois))

    def lancer(self, archive, nombre):
        sortie, erreur = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(erreur):
            code = regles_publiees.main([str(archive), str(self.rep / "r.yaml"), "--nombre", str(nombre)])
        return code, sortie.getvalue(), erreur.getvalue()

    def test_fichier_ecrit(self):
        """Sans alias YAML : Opengrep n'en accepte pas dans une règle."""
        motifs = [{"pattern": "f($X)\n...\n"}, {"pattern-not": "f(1)"}]
        texte = "rules:\n- id: r\n  languages: [python]\n  severity: ERROR\n  message: m\n  metadata: {category: security, confidence: HIGH}\n" \
                "  pattern-either:\n  - patterns: &p\n    - pattern: |\n        f($X)\n        ...\n    - pattern-not: f(1)\n  - patterns: *p\n"
        code, sortie, erreur = self.lancer(self.archive({"d/x.yaml": texte}), 1)
        self.assertEqual(code, 0, erreur)
        ecrit = (self.rep / "r.yaml").read_text(encoding="utf-8")
        self.assertFalse([e for e in yaml.parse(ecrit) if isinstance(e, yaml.AliasEvent)])
        (lue,) = yaml.safe_load(ecrit)["rules"]
        self.assertEqual(lue["pattern-either"], [{"patterns": motifs}, {"patterns": motifs}])
        self.assertIn("1 règle(s)", sortie)
        self.assertRegex(sortie, r"empreinte [0-9a-f]{64}")

    def test_nombre_inattendu(self):
        code, _, erreur = self.lancer(self.archive({"d/x.yaml": [regle()]}), 456)
        self.assertEqual(code, 1)
        self.assertIn("456 règles attendues, 1 trouvée(s)", erreur)
        self.assertFalse((self.rep / "r.yaml").exists())

    def test_archive_illisible(self):
        (self.rep / "a.tar.gz").write_bytes(b"\x1f\x8bnon")
        code, _, erreur = self.lancer(self.rep / "a.tar.gz", 1)
        self.assertEqual(code, 1)
        self.assertIn("erreur :", erreur)


if __name__ == "__main__":
    unittest.main()
