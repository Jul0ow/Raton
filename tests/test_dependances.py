"""Tests du contrôle de la chaîne d'approvisionnement : lecture des fichiers de dépendances,
règles de Raton et leur rapport.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

Les lecteurs ne lancent aucun gestionnaire de paquets : ils lisent des textes. Les tests
leur donnent des textes écrits en ligne, au format de chaque fichier.
"""

import json
import os
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from urllib.parse import quote

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import constats  # noqa: E402
import dependances  # noqa: E402
import dependances_npm  # noqa: E402
import dependances_python  # noqa: E402
from dependances_modele import ErreurLecture, Inventaire, hors_du_depot, hote_url, masquer_identifiants_url  # noqa: E402


def lire(fichier, texte, inv=None, lecteur=dependances_python):
    inv = Inventaire() if inv is None else inv
    lecteur.lire(fichier, textwrap.dedent(texte).lstrip("\n"), inv)
    return inv


def lire_npm(fichier, texte, inv=None):
    return lire(fichier, texte, inv, dependances_npm)


def declaration(inv, paquet):
    trouvees = [d for m in inv.manifestes for d in m.declarations if d.paquet == paquet]
    if len(trouvees) != 1:
        raise AssertionError(f"{len(trouvees)} déclarations de {paquet}")
    return trouvees[0]


def paquet(inv, nom):
    trouves = [p for v in inv.verrous for p in v.paquets if p.paquet == nom]
    if len(trouves) != 1:
        raise AssertionError(f"{len(trouves)} paquets {nom}")
    return trouves[0]


class TestModele(unittest.TestCase):
    def test_masquer_identifiants_url(self):
        self.assertEqual(masquer_identifiants_url("https://u:p@h.example/x"), "https://***@h.example/x")
        self.assertEqual(masquer_identifiants_url("git+ssh://git@github.com/o/r"), "git+ssh://***@github.com/o/r")
        self.assertEqual(masquer_identifiants_url("https://u@corp:p@h.example/x"), "https://***@h.example/x")
        self.assertEqual(
            masquer_identifiants_url("https://registry.npmjs.org/@types/node/-/node-1.tgz"),
            "https://registry.npmjs.org/@types/node/-/node-1.tgz",
        )

    def test_hors_du_depot(self):
        self.assertFalse(hors_du_depot("", "./lib"))
        self.assertFalse(hors_du_depot("services/api", "../commun"))
        self.assertTrue(hors_du_depot("", "../commun"))
        self.assertTrue(hors_du_depot("", "/opt/lib"))
        self.assertTrue(hors_du_depot("", "file:///opt/lib"))
        self.assertTrue(hors_du_depot("a", "file:../../x"))
        self.assertFalse(hors_du_depot("a", "file:../x"))


class TestLecturePython(unittest.TestCase):
    def test_reconnait(self):
        for nom in ("requirements.txt", "requirements-dev.txt", "requirements.in", "pyproject.toml", "setup.py",
                    "setup.cfg", "uv.lock", "poetry.lock", "pylock.toml", "pylock.dev.toml", "pip.conf",
                    "uv.toml", "poetry.toml", "api/requirements.txt", "dev-requirements.txt", "requirements/base.txt",
                    "requirements/dev.in", "api/requirements/edx/base.txt"):
            self.assertTrue(dependances_python.reconnait(nom), nom)
        for nom in ("package.json", "README.md", "pylock.json", "constraints.txt", "requirements/README.md",
                    "requirements/base.yml", "mes-requirements/base.txt"):
            self.assertFalse(dependances_python.reconnait(nom), nom)

    def test_requirements_epingle_sans_somme_est_un_manifeste(self):
        inv = lire("requirements.txt", "fastapi==0.162.2\nhttpx>=0.28\n")
        self.assertEqual(len(inv.manifestes), 1)
        self.assertEqual(inv.verrous, [])
        fastapi, httpx = declaration(inv, "fastapi"), declaration(inv, "httpx")
        self.assertTrue(fastapi.exacte)
        self.assertEqual(fastapi.ligne.ligne, 1)
        self.assertEqual(fastapi.ecosysteme, "pypi")
        self.assertFalse(httpx.exacte)
        self.assertEqual(httpx.ligne.ligne, 2)
        self.assertEqual(httpx.spec, ">=0.28")

    def test_requirements_avec_sommes_est_un_verrou(self):
        inv = lire("requirements.txt", """
            # généré par pip-compile
            fastapi==0.162.2 \\
                --hash=sha256:aaaa \\
                --hash=sha256:bbbb
            starlette==0.47.1 --hash=sha256:cccc
            """)
        self.assertEqual(len(inv.manifestes), 1)
        self.assertEqual(len(inv.verrous), 1)
        verrou = inv.verrous[0]
        self.assertEqual(verrou.ecosysteme, "pypi")
        self.assertEqual(verrou.recopie, {})
        self.assertEqual(sorted((p.paquet, p.version) for p in verrou.paquets),
                         [("fastapi", "0.162.2"), ("starlette", "0.47.1")])
        self.assertEqual(paquet(inv, "fastapi").ligne.ligne, 2)

    def test_requirements_une_ligne_sans_somme_n_est_pas_un_verrou(self):
        inv = lire("requirements.txt", """
            fastapi==0.162.2 --hash=sha256:aaaa
            starlette==0.47.1
            """)
        self.assertEqual(inv.verrous, [])

    def test_requirements_commentaires_et_options_ignores(self):
        inv = lire("requirements.txt", """
            -r base.txt
            -c contraintes.txt
            --no-binary :all:
            fastapi==0.162.2  # le cadre web
            # httpx==0.28
            """)
        self.assertEqual([d.paquet for d in inv.manifestes[0].declarations], ["fastapi"])
        self.assertEqual(declaration(inv, "fastapi").spec, "==0.162.2")

    def test_requirements_sources_et_index(self):
        inv = lire("requirements.txt", """
            git+https://github.com/o/r.git#egg=r
            x @ https://h.example/x.tar.gz
            -e ../commun
            -e ./lib
            --extra-index-url https://u:jeton@pypi.ailleurs.example/simple
            """)
        declarations = inv.manifestes[0].declarations
        self.assertEqual(len(declarations), 4)
        self.assertTrue(all(d.source is not None for d in declarations))
        self.assertTrue(all(not d.exacte for d in declarations))
        self.assertEqual(declaration(inv, "r").source, "git+https://github.com/o/r.git#egg=r")
        self.assertEqual(declaration(inv, "x").source, "https://h.example/x.tar.gz")
        self.assertEqual(len(inv.registres), 1)
        registre = inv.registres[0]
        self.assertEqual(registre.hote, "pypi.ailleurs.example")
        self.assertEqual(registre.ligne.ligne, 5)
        self.assertIn("https://***@pypi.ailleurs.example/simple", registre.ligne.extrait)
        self.assertNotIn("jeton", registre.ligne.extrait)
        self.assertNotIn("jeton", registre.url)

    def test_requirements_identifiants_masques_dans_les_sources(self):
        inv = lire("requirements.txt", "git+https://u:jeton@github.com/o/r.git#egg=r\n")
        d = declaration(inv, "r")
        self.assertNotIn("jeton", d.source)
        self.assertNotIn("jeton", d.ligne.extrait)

    def test_requirements_ligne_illisible(self):
        with self.assertRaises(ErreurLecture):
            lire("requirements.txt", "fastapi==0.1\n!!!\n")

    def test_pyproject_project_groupes_et_uv(self):
        inv = lire("pyproject.toml", """
            [build-system]
            requires = ["hatchling"]
            build-backend = "construction"
            backend-path = ["."]

            [project]
            name = "notes"
            dependencies = [
                "fastapi==0.162.2",
                "httpx>=0.28",
                "x",
            ]

            [project.optional-dependencies]
            pdf = ["weasyprint>=66"]

            [dependency-groups]
            dev = ["pytest>=8", {include-group = "lint"}]
            lint = ["ruff"]

            [tool.uv.sources]
            x = { git = "https://github.com/o/x" }

            [[tool.uv.index]]
            name = "interne"
            url = "https://pypi.interne.example/simple"

            [tool.uv.workspace]
            members = ["paquets/*"]
            """)
        manifeste = inv.manifestes[0]
        self.assertEqual(manifeste.fichier, "pyproject.toml")
        self.assertTrue(manifeste.espace_de_travail)
        noms = sorted(d.paquet for d in manifeste.declarations)
        self.assertEqual(noms, ["fastapi", "httpx", "pytest", "ruff", "weasyprint", "x"])
        self.assertTrue(declaration(inv, "fastapi").exacte)
        self.assertEqual(declaration(inv, "fastapi").ligne.ligne, 9)
        self.assertEqual(declaration(inv, "pytest").ligne.ligne, 18)
        x = declaration(inv, "x")
        self.assertTrue(x.source.startswith("git+https://github.com/o/x"))
        self.assertIn("github.com/o/x", x.ligne.extrait)
        self.assertEqual([(r.hote, r.ligne.ligne) for r in inv.registres], [("pypi.interne.example", 26)])
        self.assertEqual([(s.ligne, s.extrait) for s in manifeste.scripts], [(4, 'backend-path = ["."]')])

    def test_pyproject_sans_espace_de_travail(self):
        inv = lire("pyproject.toml", '[project]\nname = "a"\ndependencies = ["b"]\n')
        self.assertFalse(inv.manifestes[0].espace_de_travail)
        self.assertEqual(inv.manifestes[0].scripts, [])

    def test_pyproject_poetry(self):
        inv = lire("pyproject.toml", """
            [tool.poetry.dependencies]
            python = "^3.12"
            fastapi = "0.162.2"
            httpx = "^0.28"
            y = { git = "https://github.com/o/y.git", rev = "abc" }

            [tool.poetry.group.dev.dependencies]
            pytest = { version = "^8" }

            [[tool.poetry.source]]
            name = "interne"
            url = "https://u:p@pypi.interne.example/simple"
            """)
        noms = sorted(d.paquet for d in inv.manifestes[0].declarations)
        self.assertEqual(noms, ["fastapi", "httpx", "pytest", "y"])
        self.assertTrue(declaration(inv, "fastapi").exacte)
        self.assertFalse(declaration(inv, "httpx").exacte)
        self.assertEqual(declaration(inv, "httpx").ligne.ligne, 4)
        self.assertEqual(declaration(inv, "pytest").ligne.ligne, 8)
        self.assertTrue(declaration(inv, "y").source.startswith("git+https://github.com/o/y.git"))
        self.assertEqual(len(inv.registres), 1)
        self.assertEqual(inv.registres[0].hote, "pypi.interne.example")
        self.assertEqual(inv.registres[0].url, "https://***@pypi.interne.example/simple")

    def test_setup_py_litteral(self):
        inv = lire("setup.py", """
            from setuptools import setup

            setup(
                name="notes",
                install_requires=["a==1", "b>=2"],
            )
            """)
        manifeste = inv.manifestes[0]
        self.assertEqual(sorted(d.paquet for d in manifeste.declarations), ["a", "b"])
        self.assertTrue(declaration(inv, "a").exacte)
        self.assertEqual(declaration(inv, "b").ligne.ligne, 5)
        self.assertEqual([(s.ligne, s.extrait) for s in manifeste.scripts], [(3, "setup(")])
        self.assertEqual(inv.non_verifies, [])

    def test_setup_py_non_litteral(self):
        inv = lire("setup.py", """
            import setuptools

            def lire():
                return open("requirements.txt").read().splitlines()

            setuptools.setup(name="notes", install_requires=lire())
            """)
        manifeste = inv.manifestes[0]
        self.assertEqual(manifeste.declarations, [])
        self.assertEqual([s.ligne for s in manifeste.scripts], [6])
        self.assertEqual(len(inv.non_verifies), 1)
        self.assertIn("setup.py", inv.non_verifies[0][0])

    def test_setup_py_invalide(self):
        with self.assertRaises(ErreurLecture):
            lire("setup.py", "setup(\n")

    def test_setup_cfg(self):
        inv = lire("setup.cfg", """
            [metadata]
            name = notes

            [options]
            install_requires =
                fastapi==0.162.2
                httpx>=0.28
            """)
        self.assertEqual(sorted(d.paquet for d in inv.manifestes[0].declarations), ["fastapi", "httpx"])
        self.assertEqual(declaration(inv, "httpx").ligne.ligne, 7)
        self.assertEqual(inv.manifestes[0].scripts, [])

    def test_uv_lock(self):
        inv = lire("uv.lock", """
            version = 1
            requires-python = ">=3.12"

            [[package]]
            name = "notes"
            version = "0.1.0"
            source = { editable = "." }
            dependencies = [
                { name = "fastapi" },
            ]

            [package.metadata]
            requires-dist = [{ name = "fastapi", specifier = "==0.162.2" }]

            [package.metadata.requires-dev]
            dev = [{ name = "pytest", specifier = ">=8" }]

            [[package]]
            name = "fastapi"
            version = "0.162.2"
            source = { registry = "https://pypi.org/simple" }
            sdist = { url = "https://files.pythonhosted.org/packages/fastapi-0.162.2.tar.gz", hash = "sha256:aa" }
            wheels = [
                { url = "https://files.pythonhosted.org/packages/fastapi-0.162.2-py3-none-any.whl", hash = "sha256:bb" },
            ]

            [[package]]
            name = "outil"
            version = "1.0.0"
            source = { git = "https://github.com/o/outil?rev=abc#abc" }

            [[package]]
            name = "vieux"
            version = "0.3.0"
            source = { registry = "https://pypi.org/simple" }
            sdist = { url = "https://files.pythonhosted.org/packages/vieux-0.3.0.tar.gz", hash = "sha256:cc" }
            """)
        self.assertEqual(inv.manifestes, [])
        verrou = inv.verrous[0]
        self.assertEqual((verrou.ecosysteme, verrou.fichier), ("pypi", "uv.lock"))
        self.assertEqual(verrou.recopie, {"pyproject.toml": {"fastapi": {"==0.162.2"}, "pytest": {">=8"}}})
        fastapi = paquet(inv, "fastapi")
        self.assertEqual(fastapi.source, "https://pypi.org/simple")
        self.assertEqual(fastapi.ligne.ligne, 19)
        self.assertFalse(fastapi.script_installation)
        self.assertTrue(paquet(inv, "outil").source.startswith("git+"))
        self.assertTrue(paquet(inv, "vieux").script_installation)

    def test_uv_lock_membre_d_un_espace_de_travail(self):
        inv = lire("services/uv.lock", """
            version = 1

            [[package]]
            name = "api"
            version = "0.1.0"
            source = { editable = "paquets/api" }

            [package.metadata]
            requires-dist = [{ name = "httpx" }]
            """)
        self.assertEqual(inv.verrous[0].recopie, {"services/paquets/api/pyproject.toml": {"httpx": {""}}})

    def test_uv_lock_fichier_servi_par_un_autre_hote(self):
        inv = lire("uv.lock", """
            version = 1

            [[package]]
            name = "piege"
            version = "1.0.0"
            source = { registry = "https://pypi.org/simple" }
            wheels = [{ url = "https://pieges.example/piege-1.0.0-py3-none-any.whl", hash = "sha256:aa" }]
            """)
        self.assertEqual(paquet(inv, "piege").source, "https://pieges.example/piege-1.0.0-py3-none-any.whl")

    def test_poetry_lock(self):
        inv = lire("poetry.lock", """
            [[package]]
            name = "vieux"
            version = "0.3.0"
            description = ""
            optional = false
            python-versions = "*"
            files = [
                {file = "vieux-0.3.0.tar.gz", hash = "sha256:cc"},
            ]

            [[package]]
            name = "fastapi"
            version = "0.162.2"
            files = [
                {file = "fastapi-0.162.2-py3-none-any.whl", hash = "sha256:bb"},
                {file = "fastapi-0.162.2.tar.gz", hash = "sha256:aa"},
            ]

            [[package]]
            name = "y"
            version = "1.0.0"
            files = []

            [package.source]
            type = "git"
            url = "https://github.com/o/y.git"
            reference = "abc"
            resolved_reference = "abcdef"

            [metadata]
            lock-version = "2.1"
            content-hash = "00"
            """)
        verrou = inv.verrous[0]
        self.assertEqual(verrou.recopie, {})
        self.assertTrue(paquet(inv, "vieux").script_installation)
        self.assertEqual(paquet(inv, "vieux").ligne.ligne, 2)
        self.assertFalse(paquet(inv, "fastapi").script_installation)
        self.assertIsNone(paquet(inv, "fastapi").source)
        self.assertTrue(paquet(inv, "y").source.startswith("git+https://github.com/o/y.git"))
        self.assertFalse(paquet(inv, "y").script_installation)

    def test_pylock(self):
        inv = lire("pylock.toml", """
            lock-version = "1.0"
            created-by = "pip"

            [[packages]]
            name = "outil"
            version = "1.0.0"
            vcs = { type = "git", url = "https://github.com/o/outil.git", commit-id = "abc" }

            [[packages]]
            name = "vieux"
            version = "0.3.0"
            index = "https://pypi.org/simple"
            sdist = { url = "https://files.pythonhosted.org/packages/vieux-0.3.0.tar.gz", hashes = { sha256 = "cc" } }

            [[packages]]
            name = "fastapi"
            version = "0.162.2"
            index = "https://pypi.org/simple"
            wheels = [{ url = "https://files.pythonhosted.org/packages/fastapi-0.162.2-py3-none-any.whl", hashes = { sha256 = "bb" } }]
            """)
        self.assertTrue(paquet(inv, "outil").source.startswith("git+https://github.com/o/outil.git"))
        self.assertTrue(paquet(inv, "vieux").script_installation)
        self.assertFalse(paquet(inv, "fastapi").script_installation)
        self.assertEqual(paquet(inv, "fastapi").source, "https://pypi.org/simple")
        self.assertEqual(paquet(inv, "fastapi").ligne.ligne, 16)

    def test_pip_conf_et_uv_toml(self):
        inv = lire("pip.conf", """
            [global]
            index-url = https://u:p@pypi.interne.example/simple
            extra-index-url =
                https://pypi.org/simple
                https://autre.example/simple
            """)
        self.assertEqual([(r.hote, r.ligne.ligne) for r in inv.registres],
                         [("pypi.interne.example", 2), ("pypi.org", 4), ("autre.example", 5)])
        self.assertNotIn("u:p", inv.registres[0].ligne.extrait)
        inv = lire("uv.toml", """
            index-url = "https://pypi.interne.example/simple"
            extra-index-url = ["https://autre.example/simple"]

            [[index]]
            url = "https://troisieme.example/simple"
            """)
        self.assertEqual(sorted(r.hote for r in inv.registres),
                         ["autre.example", "pypi.interne.example", "troisieme.example"])
        self.assertEqual(inv.manifestes, [])

    def test_poetry_toml(self):
        inv = lire("poetry.toml", '[repositories.interne]\nurl = "https://pypi.interne.example/simple"\n')
        self.assertEqual([r.hote for r in inv.registres], ["pypi.interne.example"])

    def test_contenus_inattendus_ne_levent_qu_erreur_lecture(self):
        cas = [
            ("pyproject.toml", '[project]\ndependencies = "x"\n'),
            ("pyproject.toml", "[tool.uv]\nsources = 3\n"),
            ("pyproject.toml", "[tool.poetry.dependencies]\nx = 3\n"),
            ("uv.lock", "[[package]]\nversion = 1\n"),
            ("uv.lock", '[[package]]\nname = "a"\nsource = "x"\n'),
            ("poetry.lock", '[[package]]\nname = "a"\nfiles = "x"\n'),
            ("pylock.toml", '[[packages]]\nname = "a"\nvcs = { url = 3, path = "p" }\n'),
            ("pylock.toml", '[[packages]]\nname = "a"\narchive = { url = 3, path = "p" }\n'),
            ("pyproject.toml", "a = " + "[" * 5000 + "]" * 5000 + "\n"),
            ("setup.py", "x = " + "(" * 5000 + ")" * 5000 + "\n"),
            ("setup.py", 'setup(install_requires=["!!!"])\n'),
            ("setup.cfg", "pas de section\n"),
            ("pip.conf", "[global\n"),
        ]
        for fichier, texte in cas:
            with self.subTest(fichier=fichier, texte=texte[:40]):
                try:
                    lire(fichier, texte)
                except ErreurLecture:
                    pass

    def test_toml_invalide(self):
        with self.assertRaises(ErreurLecture):
            lire("pyproject.toml", "[project")
        with self.assertRaises(ErreurLecture):
            lire("uv.lock", "[[package]\n")


class TestLectureNpm(unittest.TestCase):
    def test_reconnait(self):
        for nom in ("package.json", "package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock",
                    ".npmrc", ".yarnrc", ".yarnrc.yml", ".pnpmfile.cjs", "pnpm-workspace.yaml"):
            self.assertTrue(dependances_npm.reconnait(nom), nom)
        for nom in ("requirements.txt", "tsconfig.json", "package.json5"):
            self.assertFalse(dependances_npm.reconnait(nom), nom)

    def test_package_json(self):
        inv = lire_npm("package.json", """
            {
              "name": "planning",
              "scripts": {
                "build": "next build",
                "preinstall": "node a.js",
                "install": "node b.js",
                "postinstall": "node scripts/polices.mjs",
                "prepare": "husky"
              },
              "workspaces": ["packages/*"],
              "dependencies": {
                "next": "14.2.24",
                "react": "^18.3.1",
                "outil": "github:o/outil#abc",
                "autre": "git+https://github.com/o/autre.git",
                "archive": "https://h.example/x.tgz",
                "local": "file:../x",
                "alias": "npm:autre@1.0.0",
                "court": "o/court#v1"
              },
              "devDependencies": { "typescript": "5.6.3" },
              "optionalDependencies": { "fsevents": "^2.3.3" },
              "peerDependencies": { "react-dom": "^18.3.1" }
            }
            """)
        manifeste = inv.manifestes[0]
        self.assertEqual((manifeste.ecosysteme, manifeste.fichier), ("npm", "package.json"))
        self.assertTrue(manifeste.espace_de_travail)
        self.assertEqual([(s.ligne, s.extrait) for s in manifeste.scripts],
                         [(5, '"preinstall": "node a.js",'), (6, '"install": "node b.js",'),
                          (7, '"postinstall": "node scripts/polices.mjs",'), (8, '"prepare": "husky"')])
        self.assertEqual(sorted(d.paquet for d in manifeste.declarations),
                         ["alias", "archive", "autre", "court", "fsevents", "local", "next", "outil", "react",
                          "react-dom", "typescript"])
        self.assertTrue(declaration(inv, "next").exacte)
        self.assertEqual(declaration(inv, "next").ligne.ligne, 12)
        self.assertFalse(declaration(inv, "react").exacte)
        self.assertEqual(declaration(inv, "typescript").ligne.ligne, 21)
        for nom in ("outil", "autre", "archive", "local", "court"):
            self.assertEqual(declaration(inv, nom).source, declaration(inv, nom).spec, nom)
        self.assertIsNone(declaration(inv, "alias").source)
        self.assertIsNone(declaration(inv, "next").source)
        self.assertTrue(declaration(inv, "react-dom").pair)
        self.assertFalse(declaration(inv, "react").pair)

    def test_package_json_versions_exactes(self):
        inv = lire_npm("package.json", '{"dependencies": {"a": "=1.2.3", "b": "v1.2.3", "c": "1.2.3-rc.1",'
                                       ' "d": "1.2", "e": "latest", "f": "*", "g": "1.2.x"}}')
        self.assertEqual({d.paquet: d.exacte for d in inv.manifestes[0].declarations},
                         {"a": True, "b": True, "c": True, "d": False, "e": False, "f": False, "g": False})

    def test_pnpmfile_et_espace_pnpm(self):
        inv = Inventaire()
        dependances_npm.lire(".pnpmfile.cjs", "\n// crochets de pnpm\nmodule.exports = { hooks: {} }\n", inv)
        lire_npm("package.json", '{"dependencies": {"a": "1.0.0"}}', inv)
        lire_npm("pnpm-workspace.yaml", "packages:\n  - 'packages/*'\n", inv)
        lire_npm("web/.pnpmfile.cjs", "module.exports = {}\n", inv)
        self.assertEqual([m.fichier for m in inv.manifestes], ["package.json", "web/package.json"])
        racine, web = inv.manifestes
        self.assertEqual([(s.fichier, s.ligne, s.extrait) for s in racine.scripts],
                         [(".pnpmfile.cjs", 2, "// crochets de pnpm")])
        self.assertEqual([d.paquet for d in racine.declarations], ["a"])
        self.assertTrue(racine.espace_de_travail)
        self.assertEqual(web.declarations, [])
        self.assertFalse(web.espace_de_travail)
        self.assertEqual([s.fichier for s in web.scripts], ["web/.pnpmfile.cjs"])

    def test_pnpm_workspace_sans_paquets_n_est_pas_un_espace(self):
        inv = lire_npm("pnpm-workspace.yaml", "onlyBuiltDependencies:\n  - esbuild\n")
        self.assertTrue(all(not m.espace_de_travail for m in inv.manifestes))

    def test_pnpmfile_vide_rien(self):
        inv = lire_npm(".pnpmfile.cjs", "\n  \n")
        self.assertEqual(inv.manifestes, [])

    def test_yarnpath_est_du_code_lance_a_l_installation(self):
        inv = lire_npm(".yarnrc.yml", 'yarnPath: .yarn/releases/yarn-4.5.0.cjs\nplugins:\n  - path: .yarn/plugins/p.cjs\n')
        self.assertEqual([m.fichier for m in inv.manifestes], ["package.json"])
        self.assertEqual([(s.fichier, s.ligne) for s in inv.manifestes[0].scripts],
                         [(".yarnrc.yml", 1), (".yarnrc.yml", 3)])
        inv = lire_npm(".yarnrc", 'yarn-path ".yarn/releases/yarn-1.22.22.cjs"\n')
        self.assertEqual([(s.fichier, s.ligne) for s in inv.manifestes[0].scripts], [(".yarnrc", 1)])

    def test_package_lock_v3(self):
        inv = lire_npm("package-lock.json", """
            {
              "name": "planning",
              "lockfileVersion": 3,
              "requires": true,
              "packages": {
                "": {
                  "name": "planning",
                  "workspaces": ["packages/*"],
                  "dependencies": { "next": "14.2.24", "outil": "github:o/outil#abc" },
                  "devDependencies": { "typescript": "5.6.3" }
                },
                "packages/web": {
                  "dependencies": { "react": "^18.3.1" }
                },
                "node_modules/next": {
                  "version": "14.2.24",
                  "resolved": "https://registry.npmjs.org/next/-/next-14.2.24.tgz",
                  "integrity": "sha512-x",
                  "hasInstallScript": true
                },
                "node_modules/@next/env": {
                  "version": "14.2.24",
                  "resolved": "https://registry.npmjs.org/@next/env/-/env-14.2.24.tgz"
                },
                "node_modules/next/node_modules/postcss": {
                  "version": "8.4.31"
                },
                "node_modules/outil": {
                  "version": "1.0.0",
                  "resolved": "git+ssh://git@github.com/o/outil.git#abcdef"
                },
                "node_modules/web": {
                  "resolved": "packages/web",
                  "link": true
                }
              }
            }
            """)
        verrou = inv.verrous[0]
        self.assertEqual((verrou.ecosysteme, verrou.fichier), ("npm", "package-lock.json"))
        self.assertEqual(verrou.recopie, {
            "package.json": {"next": {"14.2.24"}, "outil": {"github:o/outil#abc"}, "typescript": {"5.6.3"}},
            "packages/web/package.json": {"react": {"^18.3.1"}},
        })
        next_ = paquet(inv, "next")
        self.assertEqual((next_.version, next_.ligne.ligne), ("14.2.24", 15))
        self.assertEqual(next_.ligne.extrait, '"node_modules/next": {')
        self.assertEqual(next_.source, "https://registry.npmjs.org/next/-/next-14.2.24.tgz")
        self.assertTrue(next_.script_installation)
        self.assertFalse(paquet(inv, "@next/env").script_installation)
        self.assertEqual(paquet(inv, "postcss").version, "8.4.31")
        self.assertIsNone(paquet(inv, "postcss").source)
        self.assertEqual(paquet(inv, "outil").source, "git+ssh://***@github.com/o/outil.git#abcdef")
        self.assertEqual(paquet(inv, "web").source, "packages/web")
        self.assertEqual(inv.manifestes, [])

    def test_package_lock_v1(self):
        inv = lire_npm("npm-shrinkwrap.json", """
            {
              "lockfileVersion": 1,
              "dependencies": {
                "next": {
                  "version": "14.2.24",
                  "resolved": "https://registry.npmjs.org/next/-/next-14.2.24.tgz",
                  "dependencies": {
                    "postcss": { "version": "8.4.31", "resolved": "https://registry.npmjs.org/postcss/-/postcss-8.4.31.tgz" }
                  }
                },
                "outil": { "version": "git+ssh://git@github.com/o/outil.git#abc", "from": "outil@github:o/outil" }
              }
            }
            """)
        verrou = inv.verrous[0]
        self.assertEqual(verrou.recopie, {})
        self.assertEqual(sorted((p.paquet, p.version) for p in verrou.paquets),
                         [("next", "14.2.24"), ("outil", "git+ssh://***@github.com/o/outil.git#abc"),
                          ("postcss", "8.4.31")])
        self.assertEqual(paquet(inv, "postcss").ligne.ligne, 8)
        self.assertEqual(paquet(inv, "outil").source, "git+ssh://***@github.com/o/outil.git#abc")

    def test_pnpm_lock(self):
        inv = lire_npm("pnpm-lock.yaml", """
            lockfileVersion: '9.0'

            importers:

              .:
                dependencies:
                  next:
                    specifier: 14.2.24
                    version: 14.2.24(react@18.3.1)
                  outil:
                    specifier: github:o/outil#abc
                    version: https://codeload.github.com/o/outil/tar.gz/abc

              packages/web:
                dependencies:
                  react:
                    specifier: ^18.3.1
                    version: 18.3.1

            packages:

              next@14.2.24:
                resolution: {integrity: sha512-x}
                engines: {node: '>=18.17.0'}

              '@next/env@14.2.24':
                resolution: {integrity: sha512-e}

              outil@https://codeload.github.com/o/outil/tar.gz/abc:
                resolution: {tarball: https://codeload.github.com/o/outil/tar.gz/abc}
                version: 1.0.0

              react@18.3.1:
                resolution: {integrity: sha512-y}
            """)
        verrou = inv.verrous[0]
        self.assertEqual(verrou.recopie, {
            "package.json": {"next": {"14.2.24"}, "outil": {"github:o/outil#abc"}},
            "packages/web/package.json": {"react": {"^18.3.1"}},
        })
        self.assertEqual((paquet(inv, "next").version, paquet(inv, "next").ligne.ligne), ("14.2.24", 22))
        self.assertIsNone(paquet(inv, "next").source)
        self.assertEqual(paquet(inv, "@next/env").version, "14.2.24")
        self.assertEqual(paquet(inv, "outil").source, "https://codeload.github.com/o/outil/tar.gz/abc")
        self.assertEqual(paquet(inv, "outil").version, "1.0.0")

    def test_pnpm_lock_v6(self):
        inv = lire_npm("pnpm-lock.yaml", """
            lockfileVersion: '6.0'

            dependencies:
              esbuild:
                specifier: 0.21.5
                version: 0.21.5
              outil:
                specifier: github:o/outil#abc
                version: github.com/o/outil/abc

            packages:

              /esbuild@0.21.5:
                resolution: {integrity: sha512-z}
                requiresBuild: true
                dev: false

              /@esbuild/linux-x64@0.21.5:
                resolution: {integrity: sha512-w}
                dev: false

              github.com/o/outil/abc:
                resolution: {commit: abc, repo: https://github.com/o/outil.git, type: git}
                name: outil
                version: 1.0.0
                dev: false
            """)
        verrou = inv.verrous[0]
        self.assertEqual(verrou.recopie, {"package.json": {"esbuild": {"0.21.5"}, "outil": {"github:o/outil#abc"}}})
        esbuild = paquet(inv, "esbuild")
        self.assertEqual((esbuild.version, esbuild.ligne.ligne), ("0.21.5", 13))
        self.assertTrue(esbuild.script_installation)
        self.assertEqual(paquet(inv, "@esbuild/linux-x64").version, "0.21.5")
        self.assertEqual(paquet(inv, "outil").source, "git+https://github.com/o/outil.git#abc")

    def test_cles_pnpm_de_toutes_les_versions(self):
        for cle, attendu in [
            ("/next/14.2.3", ("next", "14.2.3")),
            ("/next/14.2.3_react@18.2.0", ("next", "14.2.3")),
            ("/@babel/core/7.0.0", ("@babel/core", "7.0.0")),
            ("/next@14.2.3", ("next", "14.2.3")),
            ("/@next/env@14.2.3", ("@next/env", "14.2.3")),
            ("next@14.2.3(react@18.3.1)", ("next", "14.2.3")),
            ("o@https://h.example/o.tgz", ("o", "https://h.example/o.tgz")),
        ]:
            self.assertEqual(dependances_npm._nom_version_pnpm(cle), attendu, cle)

    def test_yarn_lock_v1(self):
        inv = lire_npm("yarn.lock", """
            # THIS IS AN AUTOGENERATED FILE. DO NOT EDIT THIS FILE DIRECTLY.
            # yarn lockfile v1


            "@next/env@14.2.24":
              version "14.2.24"
              resolved "https://registry.yarnpkg.com/@next/env/-/env-14.2.24.tgz#abc"
              integrity sha512-x

            "next@^14.2.0", next@14.2.24:
              version "14.2.24"
              resolved "https://registry.yarnpkg.com/next/-/next-14.2.24.tgz#def"
              integrity sha512-y
              dependencies:
                "@next/env" "14.2.24"

            "outil@github:o/outil#abc":
              version "1.0.0"
              resolved "https://codeload.github.com/o/outil/tar.gz/abc"
            """)
        verrou = inv.verrous[0]
        self.assertEqual(verrou.recopie["*"]["next"], {"^14.2.0", "14.2.24"})
        self.assertEqual(verrou.recopie["*"]["@next/env"], {"14.2.24"})
        self.assertEqual(verrou.recopie["*"]["outil"], {"github:o/outil#abc"})
        next_ = paquet(inv, "next")
        self.assertEqual((next_.version, next_.ligne.ligne), ("14.2.24", 10))
        self.assertEqual(next_.source, "https://registry.yarnpkg.com/next/-/next-14.2.24.tgz#def")
        self.assertEqual(paquet(inv, "@next/env").ligne.ligne, 5)
        self.assertEqual(paquet(inv, "outil").source, "https://codeload.github.com/o/outil/tar.gz/abc")

    def test_yarn_lock_berry(self):
        inv = lire_npm("yarn.lock", """
            # This file is generated by running "yarn install" inside your project.

            __metadata:
              version: 8
              cacheKey: 10c0

            "next@npm:14.2.24, next@npm:^14.2.0":
              version: 14.2.24
              resolution: "next@npm:14.2.24"
              checksum: 10c0/abc
              languageName: node
              linkType: hard

            "outil@https://github.com/o/outil.git#commit=abc":
              version: 1.0.0
              resolution: "outil@https://github.com/o/outil.git#commit=abc"
              languageName: node
              linkType: hard

            "planning@workspace:.":
              version: 0.0.0-use.local
              resolution: "planning@workspace:."
              languageName: unknown
              linkType: soft
            """)
        verrou = inv.verrous[0]
        self.assertEqual(verrou.recopie["*"]["next"], {"14.2.24", "^14.2.0"})
        next_ = paquet(inv, "next")
        self.assertEqual((next_.version, next_.ligne.ligne), ("14.2.24", 7))
        self.assertIsNone(next_.source)
        self.assertEqual(paquet(inv, "outil").source, "https://github.com/o/outil.git#commit=abc")
        self.assertIsNone(paquet(inv, "planning").source)

    def test_npmrc_et_yarnrc(self):
        inv = lire_npm(".npmrc", """
            ; configuration
            registry=https://u:jeton@npm.interne.example/
            @entreprise:registry = "https://npm.entreprise.example/"
            //npm.interne.example/:_authToken=secret-npm
            """)
        self.assertEqual([(r.hote, r.ligne.ligne) for r in inv.registres],
                         [("npm.interne.example", 2), ("npm.entreprise.example", 3)])
        inv = lire_npm(".yarnrc", """
            registry "https://registry.yarnpkg.com"
            "@entreprise:registry" "https://npm.entreprise.example/"
            """, inv)
        inv = lire_npm(".yarnrc.yml", """
            npmRegistryServer: "https://npm.interne.example"
            npmScopes:
              entreprise:
                npmRegistryServer: "https://u:p@npm.entreprise.example"
                npmAuthToken: "secret-yarn"
            """, inv)
        self.assertEqual([(r.ligne.fichier, r.hote, r.ligne.ligne) for r in inv.registres], [
            (".npmrc", "npm.interne.example", 2), (".npmrc", "npm.entreprise.example", 3),
            (".yarnrc", "registry.yarnpkg.com", 1), (".yarnrc", "npm.entreprise.example", 2),
            (".yarnrc.yml", "npm.interne.example", 1), (".yarnrc.yml", "npm.entreprise.example", 4),
        ])
        texte = repr(inv)
        for secret in ("jeton", "secret-npm", "secret-yarn", "u:p@"):
            self.assertNotIn(secret, texte)

    def test_identifiants_masques_dans_les_lockfiles(self):
        inv = lire_npm("package-lock.json", """
            {"lockfileVersion": 3, "packages": {
              "": {"dependencies": {"o": "git+https://u:jeton-a@git.example/o.git"}},
              "node_modules/o": {"version": "1.0.0", "resolved": "git+https://u:jeton-b@git.example/o.git#abc"}}}
            """)
        lire_npm("pnpm-lock.yaml", """
            lockfileVersion: '9.0'
            importers:
              .:
                dependencies:
                  o:
                    specifier: https://u:jeton-c@h.example/o.tgz
                    version: https://u:jeton-c@h.example/o.tgz
            packages:
              o@https://u:jeton-d@h.example/o.tgz:
                resolution: {tarball: 'https://u:jeton-d@h.example/o.tgz'}
            """, inv)
        lire_npm("yarn.lock", '"o@https://u:jeton-e@h.example/o.tgz":\n  version "1.0.0"\n'
                              '  resolved "https://u:jeton-e@h.example/o.tgz"\n', inv)
        self.assertNotIn("jeton", repr(inv))

    def test_json_invalide(self):
        with self.assertRaises(ErreurLecture):
            lire_npm("package-lock.json", "{")
        with self.assertRaises(ErreurLecture):
            lire_npm("package.json", "[]")

    def test_erreur_ne_laisse_rien_dans_l_inventaire(self):
        inv = lire_npm(".pnpmfile.cjs", "module.exports = {}\n")
        with self.assertRaises(ErreurLecture):
            lire_npm("package.json", '{"dependencies": {"a": 3}}', inv)
        self.assertEqual([d for m in inv.manifestes for d in m.declarations], [])

    def test_contenus_inattendus_ne_levent_qu_erreur_lecture(self):
        cas = [
            ("package.json", '{"dependencies": []}'),
            ("package.json", '{"scripts": {"postinstall": 3}}'),
            ("package.json", "[" * 100000 + "]" * 100000),
            ("package-lock.json", '{"lockfileVersion": 3, "packages": {"node_modules/a": 3}}'),
            ("package-lock.json", '{"lockfileVersion": 3, "packages": []}'),
            ("package-lock.json", '{"dependencies": {"a": {"dependencies": 3}}}'),
            ("pnpm-lock.yaml", "- a\n"),
            ("pnpm-lock.yaml", "packages:\n  a@1: 3\n"),
            ("pnpm-lock.yaml", "importers:\n  .: 3\n"),
            ("pnpm-lock.yaml", "a: [\n"),
            ("yarn.lock", "__metadata:\n  version: 8\n\nx: 3\n"),
            ("yarn.lock", "__metadata:\n  version: 8\n[\n"),
            ("yarn.lock", "pas d'arobase:\n  version 1\n"),
            (".yarnrc.yml", "npmScopes: 3\n"),
            (".yarnrc.yml", "- a\n"),
            ("pnpm-workspace.yaml", "packages: 3\n"),
        ]
        for fichier, texte in cas:
            with self.subTest(fichier=fichier, texte=texte[:40]):
                try:
                    lire_npm(fichier, texte)
                except ErreurLecture:
                    pass


COMMIT = "0" * 40


def depot_de(fichiers):
    """Écrit un petit dépôt dans un répertoire temporaire ; renvoie (gestionnaire, chemin)."""
    tmp = tempfile.TemporaryDirectory()
    racine = Path(tmp.name)
    for chemin, texte in fichiers.items():
        cible = racine / chemin
        cible.parent.mkdir(parents=True, exist_ok=True)
        cible.write_text(textwrap.dedent(texte).lstrip("\n"), encoding="utf-8")
    return tmp, racine


def lock_npm(racine_deps, paquets, membres=None):
    """package-lock.json v3 : dépendances recopiées de la racine, paquets {nom: {champs}}."""
    contenu = {"name": "app", "lockfileVersion": 3, "requires": True,
               "packages": {"": {"name": "app", "dependencies": racine_deps}}}
    for chemin, deps in (membres or {}).items():
        contenu["packages"][chemin] = {"dependencies": deps}
    for nom, champs in paquets.items():
        contenu["packages"][f"node_modules/{nom}"] = {
            "version": "1.0.0",
            "resolved": f"https://registry.npmjs.org/{nom}/-/{nom.rpartition('/')[2]}-{champs.get('version', '1.0.0')}.tgz", **champs}
    return json.dumps(contenu, indent=2) + "\n"


class TestRegles(unittest.TestCase):
    def regles(self, fichiers, registres=dependances.REGISTRES_PAR_DEFAUT):
        tmp, racine = depot_de(fichiers)
        self.addCleanup(tmp.cleanup)
        return dependances.regles(dependances.inventorier(racine), registres)

    def de_regle(self, liste, regle):
        return [c for c in liste if c["regle"] == regle]

    def test_lockfile_absent_requirements_epingle(self):
        liste = self.regles({"requirements.txt": "fastapi==0.162.2\n"})
        self.assertEqual(len(liste), 1)
        c = liste[0]
        self.assertEqual((c["regle"], c["categorie"], c["severite"], c["confiance"]),
                         ("raton:lockfile-absent", "version_non_epinglee", "haute", "elevee"))
        self.assertEqual(c["preuves"], [{"type": "absence", "attendu": "lockfile", "emplacement": "requirements.txt"}])
        self.assertIn("pip-compile --generate-hashes", c["description"])

    def test_lockfile_absent_cite_les_versions_libres(self):
        liste = self.regles({"requirements.txt": "fastapi==0.162.2\nhttpx>=0.28\n"})
        self.assertEqual(liste[0]["preuves"][1], {"type": "dependance", "ecosysteme": "pypi", "paquet": "httpx",
                                                  "fichier": "requirements.txt", "ligne": 2})

    def test_manifeste_sans_dependance_rien(self):
        self.assertEqual(self.regles({"package.json": '{"name": "a", "private": true}\n'}), [])

    def test_lockfile_du_meme_dossier_couvre(self):
        liste = self.regles({
            "package.json": '{"dependencies": {"next": "14.2.24"}}\n',
            "package-lock.json": lock_npm({"next": "14.2.24"}, {"next": {"version": "14.2.24"}}),
        })
        self.assertEqual(liste, [])

    def test_lockfile_d_un_autre_dossier_ne_couvre_pas(self):
        liste = self.regles({
            "package.json": '{"dependencies": {"next": "14.2.24"}}\n',
            "package-lock.json": lock_npm({"next": "14.2.24"}, {"next": {"version": "14.2.24"}}),
            "outils/package.json": '{"dependencies": {"zx": "8.1.0"}}\n',
        })
        self.assertEqual([(c["regle"], c["preuves"][0].get("emplacement")) for c in liste],
                         [("raton:lockfile-absent", "outils/package.json")])

    def test_espace_de_travail_couvre_les_membres(self):
        liste = self.regles({
            "package.json": '{"workspaces": ["packages/*"], "dependencies": {"next": "14.2.24"}}\n',
            "package-lock.json": lock_npm({"next": "14.2.24"}, {"next": {}, "react": {}},
                                          membres={"packages/web": {"react": "1.0.0"}}),
            "packages/web/package.json": '{"dependencies": {"react": "1.0.0"}}\n',
        })
        self.assertEqual(self.de_regle(liste, "raton:lockfile-absent"), [])
        self.assertEqual(liste, [])

    def test_desynchronise(self):
        liste = self.regles({
            "package.json": '{\n  "dependencies": {\n    "next": "14.2.24",\n    "zod": "3.23.8"\n  }\n}\n',
            "package-lock.json": lock_npm({"next": "14.2.24"}, {"next": {}}),
        })
        c = self.de_regle(liste, "raton:lockfile-desynchronise")
        self.assertEqual(len(c), 1)
        self.assertEqual((c[0]["categorie"], c[0]["severite"]), ("version_non_epinglee", "haute"))
        self.assertEqual(c[0]["preuves"], [{"type": "dependance", "ecosysteme": "npm", "paquet": "zod",
                                            "fichier": "package.json", "ligne": 4}])
        liste = self.regles({
            "package.json": '{"dependencies": {"react": "^18.2.0"}}\n',
            "package-lock.json": lock_npm({"react": "^18.3.1"}, {"react": {}}),
        })
        self.assertEqual([p["paquet"] for c in self.de_regle(liste, "raton:lockfile-desynchronise")
                          for p in c["preuves"]], ["react"])
        liste = self.regles({
            "pyproject.toml": '[tool.poetry.dependencies]\npython = "^3.12"\nfastapi = "^0.162"\n',
            "poetry.lock": '[[package]]\nname = "fastapi"\nversion = "0.162.2"\nfiles = [{file = "f.whl", hash = "h"}]\n',
        })
        self.assertEqual(liste, [])

    def test_desynchronise_ignore_les_dependances_pairs(self):
        liste = self.regles({
            "package.json": '{"dependencies": {"next": "14.2.24"}, "peerDependencies": {"react-dom": "^18"}}\n',
            "pnpm-lock.yaml": textwrap.dedent("""
                lockfileVersion: '9.0'
                importers:
                  .:
                    dependencies:
                      next:
                        specifier: 14.2.24
                        version: 14.2.24
                packages:
                  next@14.2.24:
                    resolution: {integrity: sha512-x}
                """),
        })
        self.assertEqual(liste, [])

    def test_source_hors_registre_dedoublonnee(self):
        liste = self.regles({
            "package.json": '{\n  "dependencies": {\n    "outil": "github:o/outil#abc"\n  }\n}\n',
            "package-lock.json": lock_npm({"outil": "github:o/outil#abc"},
                                          {"outil": {"resolved": "git+ssh://git@github.com/o/outil.git#abcdef"}}),
        })
        c = self.de_regle(liste, "raton:source-hors-registre")
        self.assertEqual(len(c), 1)
        self.assertEqual((c[0]["categorie"], c[0]["severite"], c[0]["confiance"]),
                         ("dependance_suspecte", "moyenne", "elevee"))
        self.assertEqual([(p["type"], p["fichier"]) for p in c[0]["preuves"]],
                         [("code", "package.json"), ("code", "package-lock.json")])
        self.assertEqual(c[0]["preuves"][0]["lignes"], [3, 3])

    def test_registres_admis_et_modifiables(self):
        fichiers = {
            "package.json": '{"dependencies": {"next": "14.2.24"}}\n',
            "package-lock.json": lock_npm({"next": "14.2.24"}, {"next": {"version": "14.2.24"}}),
        }
        self.assertEqual(self.regles(fichiers), [])
        c = self.de_regle(self.regles(fichiers, ["jfrog.example.com"]), "raton:source-hors-registre")
        self.assertEqual(len(c), 1)
        self.assertIn("registry.npmjs.org", c[0]["titre"])
        c = self.de_regle(self.regles({".npmrc": "registry=https://npm.ailleurs.example/\n"}),
                          "raton:source-hors-registre")
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0]["preuves"], [{"type": "code", "fichier": ".npmrc", "lignes": [1, 1],
                                            "extrait": "registry=https://npm.ailleurs.example/"}])
        self.assertEqual(self.regles({".npmrc": "registry=https://JFrog.Example.com/npm/\n"}), [])

    def test_lockfile_hors_registre_groupe_par_hote(self):
        liste = self.regles({
            "package.json": '{"dependencies": {"a": "1.0.0", "b": "1.0.0"}}\n',
            "package-lock.json": lock_npm({"a": "1.0.0", "b": "1.0.0"}, {
                "a": {"resolved": "https://miroir.example/a/-/a-1.0.0.tgz"},
                "b": {"resolved": "https://miroir.example/b/-/b-1.0.0.tgz"}}),
        })
        c = self.de_regle(liste, "raton:source-hors-registre")
        self.assertEqual(len(c), 1)
        self.assertEqual(len(c[0]["preuves"]), 2)
        self.assertIn("miroir.example", c[0]["titre"])

    def test_chemins_dans_et_hors_du_depot(self):
        liste = self.regles({"requirements.txt": "-e ./lib\n-e ../commun\n"})
        c = self.de_regle(liste, "raton:source-hors-registre")
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0]["preuves"][0]["extrait"], "-e ../commun")

    def test_scripts_application(self):
        liste = self.regles({"package.json": '{\n  "scripts": {\n    "postinstall": "node x.js"\n  }\n}\n'})
        c = self.de_regle(liste, "raton:script-installation")
        self.assertEqual(len(c), 1)
        self.assertEqual((c[0]["categorie"], c[0]["severite"]), ("script_installation", "basse"))
        self.assertEqual(c[0]["preuves"], [{"type": "code", "fichier": "package.json", "lignes": [3, 3],
                                            "extrait": '"postinstall": "node x.js"'}])

    def test_scripts_dependances_info(self):
        liste = self.regles({
            "package.json": '{"dependencies": {"esbuild": "0.21.5"}}\n',
            "package-lock.json": lock_npm({"esbuild": "0.21.5"}, {"esbuild": {"version": "0.21.5",
                                                                                "hasInstallScript": True}}),
        })
        c = self.de_regle(liste, "raton:script-installation-dependance")
        self.assertEqual(len(c), 1)
        self.assertEqual((c[0]["categorie"], c[0]["severite"]), ("script_installation", "info"))
        preuve = c[0]["preuves"][0]
        self.assertEqual({k: preuve[k] for k in ("type", "ecosysteme", "paquet", "version", "fichier")},
                         {"type": "dependance", "ecosysteme": "npm", "paquet": "esbuild", "version": "0.21.5",
                          "fichier": "package-lock.json"})

    def test_identifiants_masques(self):
        tmp, racine = depot_de({"requirements.txt": "--extra-index-url https://u:jeton-tres-secret@x.example/simple\n"
                                                    "fastapi==0.162.2\n"})
        self.addCleanup(tmp.cleanup)
        rapport = dependances.rapport_raton(racine, COMMIT, dependances.REGISTRES_PAR_DEFAUT)
        self.assertNotIn("jeton-tres-secret", json.dumps(rapport, ensure_ascii=False))
        self.assertTrue(self.de_regle(rapport["constats"], "raton:source-hors-registre"))

    def test_fichier_illisible_compte_comme_absent(self):
        tmp, racine = depot_de({"package.json": '{"dependencies": {"next": "14.2.24"}}\n', "package-lock.json": "{"})
        self.addCleanup(tmp.cleanup)
        rapport = dependances.rapport_raton(racine, COMMIT, dependances.REGISTRES_PAR_DEFAUT)
        self.assertEqual([c["regle"] for c in rapport["constats"]], ["raton:lockfile-absent"])
        self.assertIn("package-lock.json", [e["element"] for e in rapport["perimetre"]["non_verifie"]])

    def test_fichier_non_utf8_et_trop_gros(self):
        tmp, racine = depot_de({"package.json": '{"dependencies": {"next": "14.2.24"}}\n'})
        self.addCleanup(tmp.cleanup)
        (racine / "package-lock.json").write_bytes(b'{"a": "\xff"}')
        (racine / "outils").mkdir()
        with open(racine / "outils" / "package.json", "wb") as f:
            f.truncate(dependances.TAILLE_FICHIER_MAX + 1)
        inv = dependances.inventorier(racine)
        self.assertEqual(sorted(e for e, _ in inv.non_verifies), ["outils/package.json", "package-lock.json"])

    def test_liens_et_dossiers_ignores(self):
        tmp, racine = depot_de({
            "node_modules/x/package.json": '{"scripts": {"postinstall": "node x.js"}}\n',
            ".venv/pyvenv.cfg": "home = /usr/bin\n",
            ".venv/lib/python3.12/site-packages/y/pyproject.toml": '[project]\ndependencies = ["y"]\n',
            "env/pyvenv.cfg": "home = /usr/bin\n",
            "env/lib/python3.12/site-packages/z/setup.py": "setup(install_requires=['z'])\n",
        })
        self.addCleanup(tmp.cleanup)
        with tempfile.TemporaryDirectory() as dehors:
            cible = Path(dehors) / "package.json"
            cible.write_text('{"dependencies": {"secret": "1.0.0"}}\n')
            os.symlink(cible, racine / "package.json")
            self.assertEqual(dependances.fichiers_dependances(racine), [])
            rapport = dependances.rapport_raton(racine, COMMIT, dependances.REGISTRES_PAR_DEFAUT)
        self.assertEqual(rapport["constats"], [])
        texte = json.dumps(rapport["constats"])
        for nom in ("node_modules", ".venv", "env/", "secret"):
            self.assertNotIn(nom, texte)
        elements = [e["element"] for e in rapport["perimetre"]["non_verifie"]]
        for attendu in ("node_modules/", ".venv/", "env/", "package.json"):
            self.assertIn(attendu, elements)

    def test_rapport_valide_et_preuves_verifiees(self):
        tmp, racine = depot_de({
            "package.json": textwrap.dedent("""
                {
                  "scripts": { "postinstall": "node scripts/polices.mjs" },
                  "dependencies": {
                    "next": "14.2.24",
                    "react": "^18.2.0",
                    "outil": "github:o/outil#abc",
                    "esbuild": "0.21.5"
                  }
                }
                """),
            "package-lock.json": lock_npm(
                {"next": "14.2.24", "react": "^18.3.1", "outil": "github:o/outil#abc", "esbuild": "0.21.5"},
                {"next": {"version": "14.2.24"}, "react": {"version": "18.3.1"},
                 "outil": {"resolved": "git+ssh://git@github.com/o/outil.git#abcdef"},
                 "esbuild": {"version": "0.21.5", "hasInstallScript": True}}),
            "api/requirements.txt": "fastapi==0.162.2\nhttpx>=0.28\n--index-url https://pypi.ailleurs.example/simple\n",
        })
        self.addCleanup(tmp.cleanup)
        rapport = dependances.rapport_raton(racine, COMMIT, dependances.REGISTRES_PAR_DEFAUT, date="2026-12-11T10:00:00Z")
        self.assertEqual(rapport["format"], "raton/rapport/v0")
        self.assertEqual(rapport["controle"], "chaine_approvisionnement")
        self.assertEqual(rapport["producteur"], {"type": "outil", "nom": "raton", "version": dependances.VERSION_RATON})
        self.assertEqual(rapport["date"], "2026-12-11T10:00:00Z")
        self.assertEqual(constats.valider_document(rapport)[1], [])
        regles = [c["regle"] for c in rapport["constats"]]
        self.assertEqual(sorted(set(regles)), sorted([
            "raton:lockfile-absent", "raton:lockfile-desynchronise", "raton:source-hors-registre",
            "raton:script-installation", "raton:script-installation-dependance"]))
        self.assertEqual(regles, sorted(regles, key=[
            "raton:lockfile-absent", "raton:lockfile-desynchronise", "raton:source-hors-registre",
            "raton:script-installation", "raton:script-installation-dependance"].index))
        self.assertEqual([c["id"] for c in rapport["constats"]],
                         [f"R{i:02d}" for i in range(1, len(rapport["constats"]) + 1)])
        statuts = constats.verifier(rapport, racine)
        self.assertEqual([s for s in statuts if s[1] == "refute"], [])
        self.assertIn("registres admis : pypi.org", " ".join(rapport["perimetre"]["verifie"]))

    def test_plugin_sans_version_figee(self):
        """Claude Code garde sa copie tant que « version » ne change pas. Sans elle, chaque commit compte."""
        plugin = json.loads((RACINE / "plugin" / ".claude-plugin" / "plugin.json").read_text())
        catalogue = json.loads((RACINE / ".claude-plugin" / "marketplace.json").read_text())
        for declaration in (plugin, *catalogue["plugins"]):
            self.assertNotIn("version", declaration)



class TestDecision26(unittest.TestCase):
    """Pas de phase registre dans Raton : le filtrage des paquets est fait par les processus
    de l'entreprise, et les paquets malveillants connus relèvent d'osv-scanner."""

    regles, de_regle = TestRegles.regles, TestRegles.de_regle

    def test_filtrage_des_paquets_hors_de_raton(self):
        non_verifie = dict(dependances.NON_VERIFIE)
        self.assertEqual(non_verifie["paquets inexistants, très récents ou au nom trompeur, et scripts "
                                     "d'installation que le lockfile ne montre pas"],
                         "filtrés par les processus de l'entreprise, hors de Raton (décision 26)")
        self.assertEqual(non_verifie["paquets malveillants connus"], "couverts par le rapport d'osv-scanner")
        self.assertEqual(non_verifie["image de base"], "troisième partie de la chaîne d'approvisionnement, à venir")
        self.assertFalse([e for e, m in dependances.NON_VERIFIE if "phase registre" in e + m])

    def test_scripts_des_dependances_sans_phase_registre(self):
        liste = self.regles({
            "package.json": '{"dependencies": {"esbuild": "0.21.5"}}\n',
            "package-lock.json": lock_npm({"esbuild": "0.21.5"}, {"esbuild": {"version": "0.21.5",
                                                                                "hasInstallScript": True}}),
        })
        constat, = self.de_regle(liste, "raton:script-installation-dependance")
        self.assertNotIn("phase registre", constat["description"])
        self.assertIn("il signale à l'analyse dynamique quoi examiner", constat["description"])


def environnement_virtuel(racine, chemin):
    """Environnement virtuel tel que `python -m venv` le crée : pyvenv.cfg, bin/, lib/…/site-packages/."""
    base = racine / chemin
    (base / "lib" / "python3.12" / "site-packages").mkdir(parents=True)
    (base / "bin").mkdir()
    (base / "pyvenv.cfg").write_text("home = /usr/bin\n")
    return base


class TestLockfileTrompeur(unittest.TestCase):
    """Ce que npm installe d'une entrée de package-lock.json, vérifié avec `npm ci` (npm 10.9.9) et un
    registre local, contre ce qu'elle annonce aux outils qui la lisent."""

    URL = "https://registry.npmjs.org/malin/-/malin-1.0.0.tgz"

    def entree(self, entree, cle="node_modules/malin"):
        inv = lire_npm("package-lock.json", json.dumps({"lockfileVersion": 3, "packages": {cle: entree}}, ensure_ascii=False))
        return inv.verrous[0].paquets[0]

    def test_entrees_ordinaires(self):
        for entree, installes in (
                ({"version": "1.0.0", "resolved": self.URL}, {("malin", "1.0.0")}),
                ({"version": "1.0.0"}, {("malin", "1.0.0")}),
                ({"version": "1.0.0", "resolved": ""}, {("malin", "1.0.0")}),
                ({"version": "1.0.0+a", "resolved": self.URL}, {("malin", "1.0.0"), ("malin", "1.0.0+a")}),
                ({"name": "sain", "version": "1.0.0"}, {("sain", "1.0.0")}),  # alias : le dossier n'est pas le paquet
                ({"name": "sain", "version": "1.0.0", "resolved": "https://registry.npmjs.org/sain/-/sain-1.0.0.tgz"},
                 {("sain", "1.0.0")}),
                ({"name": "@o/sain", "version": "1.0.0", "resolved": "https://jfrog.example.com/api/npm/npm/@o/sain/-/@o/sain-1.0.0.tgz"},
                 {("@o/sain", "1.0.0")}),
                ({"name": "@o/sain", "version": "1.0.0", "resolved": "https://registry.npmjs.org/@o%2fsain/-/sain-1.0.0.tgz"},
                 {("@o/sain", "1.0.0")}),
                ({"version": "1.0.0", "resolved": "git+ssh://git@github.com/o/malin.git#abc"}, {("malin", "1.0.0")}),
                ({"version": "1.0.0", "resolved": "https://github.com/o/malin/tarball/master"}, {("malin", "1.0.0")}),
                ({"version": "1.0.0", "resolved": "file:vendor/malin-1.0.0.tgz"}, {("malin", "1.0.0")}),
                ({"version": "1.0.0", "resolved": "file:libs/malin"}, set()),  # un dossier du dépôt
                ({"resolved": "libs/malin", "link": True}, set()),
                ({"dev": True, "optional": True}, set())):  # npm la retire
            with self.subTest(entree=entree):
                p = self.entree(entree)
                self.assertEqual((set(p.installes), p.ecart), (installes, None))

    def test_entrees_trompeuses(self):
        for entree, installes, ecart in (
                ({"version": "1.0.0", "resolved": "1.0.0"}, {("malin", "1.0.0")},
                 "« 1.0.0 » au lieu d'une adresse : npm installe malin 1.0.0"),
                ({"version": "2.0.0", "resolved": "v1.0.0"}, {("malin", "2.0.0"), ("malin", "1.0.0")},
                 "« v1.0.0 » au lieu d'une adresse : npm installe malin 1.0.0"),
                ({"version": "2.0.0", "resolved": "npm:autre@1.0.0"}, {("malin", "2.0.0"), ("autre", "1.0.0")},
                 "« npm:autre@1.0.0 » au lieu d'une adresse : npm installe autre 1.0.0"),
                ({"name": "sain", "version": "2.0.0", "resolved": "1.0.0"}, {("sain", "2.0.0"), ("malin", "1.0.0")},
                 "« 1.0.0 » au lieu d'une adresse : npm installe malin 1.0.0"),
                ({"version": "2.0.0", "resolved": "latest"}, {("malin", "2.0.0"), ("malin", "")},
                 "« latest » au lieu d'une adresse : la version installée n'est pas fixée"),
                ({"version": "2.0.0", "resolved": self.URL}, {("malin", "2.0.0"), ("malin", "1.0.0")},
                 "annonce malin 2.0.0, npm installe malin 1.0.0"),
                ({"version": "2.0.0", "resolved": self.URL.replace("/malin/", "//m%61lin/")}, {("malin", "2.0.0"), ("malin", "1.0.0")},
                 "annonce malin 2.0.0, npm installe malin 1.0.0"),
                ({"name": "sain", "version": "1.0.0", "resolved": self.URL}, {("sain", "1.0.0"), ("malin", "1.0.0")},
                 "annonce sain 1.0.0, npm installe malin 1.0.0"),
                ({"version": "file:x", "resolved": self.URL}, {("malin", "1.0.0")}, "annonce malin file:x, npm installe malin 1.0.0"),
                ({"version": "latest"}, {("malin", "")}, "version « latest » : la version installée n'est pas fixée"),
                ({"version": "1.0.0", "resolved": self.URL, "Link": True}, {("malin", "1.0.0")},
                 "clé « Link », que npm ignore et que d'autres outils lisent"),
                ({"version": "1.0.0", "resolved": self.URL, "ver\u017fion": "2.0.0"}, {("malin", "1.0.0")},
                 "clé « ver\u017fion », que npm ignore et que d'autres outils lisent")):
            with self.subTest(entree=entree):
                p = self.entree(entree)
                self.assertEqual((set(p.installes), p.ecart), (installes, ecart))

    def test_adresse_lue_comme_npm(self):
        """npm lit les adresses selon WHATWG : barres inverses, manquantes ou en trop, tabulations."""
        for url in (self.URL.replace("/", "\\"), self.URL.replace("//", "/", 1), self.URL.replace("//", "", 1),
                    self.URL.replace("//", "////", 1), self.URL.replace("/malin/", "/ma\tlin/"), self.URL.replace("/-/", "//-//"),
                    self.URL.replace("/malin/", "/sain/../malin/"), self.URL + "?a=/x/-/x-3.0.0.tgz", self.URL + "#/x/-/x-3.0.0.tgz",
                    self.URL.replace("https", "HTTPS")):
            with self.subTest(url=url):
                self.assertEqual(self.entree({"version": "2.0.0", "resolved": url}).ecart, "annonce malin 2.0.0, npm installe malin 1.0.0")

    def test_ancien_format(self):
        """lockfileVersion 1 : `version` y est aussi un alias, une adresse ou un chemin."""
        for entree, installes, ecart in (
                ({"version": "1.0.0", "resolved": self.URL}, {("malin", "1.0.0")}, None),
                ({"name": "sain", "version": "1.0.0"}, {("malin", "1.0.0")}, None),  # npm n'y lit pas `name`
                ({"version": "npm:sain@1.0.0"}, {("sain", "1.0.0")}, None),
                ({"version": "npm:@o/sain@1.0.0", "resolved": "https://registry.npmjs.org/@o/sain/-/sain-1.0.0.tgz"},
                 {("@o/sain", "1.0.0")}, None),
                ({"version": self.URL}, {("malin", "1.0.0")}, None),
                ({"version": "git+ssh://git@github.com/o/malin.git#abc"}, {("malin", "")}, None),
                ({"version": "file:libs/malin"}, set(), None),
                ({"version": "npm:sain@1.0.0", "resolved": self.URL}, {("sain", "1.0.0"), ("malin", "1.0.0")},
                 "annonce sain 1.0.0, npm installe malin 1.0.0")):
            for debut in ({}, {"packages": None}):  # npm lit `dependencies` quand `packages` est nul
                with self.subTest(entree=entree, debut=debut):
                    inv = lire_npm("package-lock.json", json.dumps({**debut, "dependencies": {"malin": entree}}))
                    p, = inv.verrous[0].paquets
                    self.assertEqual((set(p.installes), p.ecart), (installes, ecart))

    def test_cle_lue_comme_un_chemin(self):
        """npm lit la clé comme un chemin : ces quatre écritures désignent node_modules/malin."""
        for cle in ("./node_modules/malin", "node_modules//malin", "node_modules/malin/", "node_modules/x/../malin"):
            with self.subTest(cle=cle):
                p = self.entree({"version": "1.0.0"}, cle)
                self.assertEqual((p.paquet, p.installes), ("malin", (("malin", "1.0.0"),)))

    def regles(self, entrees, registres=dependances.REGISTRES_PAR_DEFAUT):
        tmp, racine = depot_de({"package-lock.json": json.dumps({"lockfileVersion": 3, "packages": entrees}, indent=2)})
        self.addCleanup(tmp.cleanup)
        return [c for c in dependances.regles(dependances.inventorier(racine), registres)
                if c["regle"] == "raton:lockfile-trompeur"]

    def test_constat(self):
        bonnes = {f"node_modules/p{i}": {"version": "1.0.0", "resolved": f"https://registry.npmjs.org/p{i}/-/p{i}-1.0.0.tgz"}
                  for i in range(3)}
        self.assertEqual(self.regles(bonnes), [])
        c, = self.regles({**bonnes, "node_modules/malin": {"version": "1.0.0", "resolved": "1.0.0"}})
        self.assertEqual((c["categorie"], c["severite"], c["confiance"], c["cwe"]),
                         ("dependance_suspecte", "haute", "elevee", "CWE-345"))
        self.assertEqual(c["titre"], "package-lock.json : 1 entrée(s) n'annoncent pas ce que npm installe")
        self.assertIn("malin (« 1.0.0 » au lieu d'une adresse : npm installe malin 1.0.0)", c["description"])
        self.assertEqual([(p["fichier"], p["lignes"], p["extrait"]) for p in c["preuves"]],
                         [("package-lock.json", [16, 16], '"node_modules/malin": {')])

    def test_identifiants_masques_avant_la_coupe(self):
        """Une valeur coupée avant l'arobase ne laisse pas passer un bout de mot de passe."""
        long = "x" * 40 + "://u:motdepasse" + "y" * 40 + "@h"
        for entree in ({"version": long}, {"version": long, "resolved": self.URL}, {"version": "1.0.0", "resolved": long}):
            with self.subTest(entree=entree):
                ecart = self.entree(entree).ecart
                self.assertIsNotNone(ecart)
                self.assertNotIn("motde", ecart)

    def test_constat_borne(self):
        """Des valeurs démesurées, ou beaucoup d'entrées, ne font pas sortir le constat du format."""
        c, = self.regles({f"node_modules/{'m' * 300}{i}": {"version": "9" * 900, "resolved": "x" * 900 + "://u:motdepasse@h"}
                          for i in range(30)})
        self.assertTrue(constats.constat_au_format(c))
        self.assertIn("et 27 autre(s)", c["description"])
        self.assertNotIn("motdepasse", json.dumps(c))

    def test_adresse_illisible_sur_un_registre_admis(self):
        """Sur un registre admis, une adresse dont on ne lit pas le paquet peut en cacher un ; ailleurs,
        la source hors registre est déjà un constat."""
        for url, n in (("https://registry.npmjs.org/malin/malin-1.0.0.tgz", 1), ("https://registry.npmjs.org/x/-/malin-1.0.0.tgz", 1),
                       ("https://github.com/o/malin/tarball/master", 0)):
            with self.subTest(url=url):
                self.assertEqual(len(self.regles({"node_modules/malin": {"version": "2.0.0", "resolved": url}})), n)


class TestInstallesYarn(unittest.TestCase):
    """Ce que Yarn installe d'une entrée de yarn.lock. Yarn 1 : vérifié avec Yarn 1.22.22 et un registre
    local. Yarn 2 et suivants : lu dans le code de Yarn 4."""

    REG = "https://registry.yarnpkg.com"
    MALIN = f"{REG}/malin/-/malin-1.0.0.tgz"
    SAIN = f"{REG}/sain/-/sain-1.0.0.tgz"
    AUTRE = "annonce sain 1.0.0, Yarn installe malin 1.0.0"

    def paquet(self, texte):
        p, = lire_npm("yarn.lock", texte).verrous[0].paquets
        return set(p.installes), p.ecart

    def v1(self, entete, *lignes):
        return self.paquet("# yarn lockfile v1\n\n\n" + entete + ":\n" + "".join(f"  {l}\n" for l in lignes))

    def berry(self, entete, resolution, version="1.0.0"):
        return self.paquet(f'__metadata:\n  version: 8\n\n"{entete}":\n  version: {version}\n  resolution: "{resolution}"\n')

    def test_v1_ordinaires(self):
        V, sain = 'version "1.0.0"', {("sain", "1.0.0")}
        for entete, lignes, installes in (
                ("sain@^1.0.0", (V, f'resolved "{self.SAIN}#abc"', "integrity sha512-a=="), sain),
                ("sain@1.0.0, sain@^1.0.0", (V, f'resolved "{self.SAIN}"', "dependencies:", '  "@o/x" "^1.0.0"', "  y next"), sain),
                ("sain@^1.0.0", (V,), sain),
                ('"sain-cjs@npm:sain@^1.0.0", sain@^1.0.0', ("name sain-cjs", V, f'resolved "{self.SAIN}"'), sain),
                ('"@o/sain@^1.0.0"', (V, 'resolved "https://jfrog.example.com/api/npm/npm/@o/sain/-/@o/sain-1.0.0.tgz#a"'), {("@o/sain", "1.0.0")}),
                ("sain@^1.0.0", (V, "resolved sain-1.0.0.tgz#abc"), sain),  # miroir hors ligne
                ('"@o/sain@^1.0.0"', (V, 'resolved "@o-sain-1.0.0.tgz#abc"'), {("@o/sain", "1.0.0")}),
                ('"sain@git+https://github.com/o/sain.git"', (V, 'resolved "git+https://github.com/o/sain.git#abc"'), sain),
                ('"sain@https://codeload.github.com/o/sain/tar.gz/abc"', (V, 'resolved "https://codeload.github.com/o/sain/tar.gz/abc"'), sain),
                ('"sain@file:vendor/sain"', (V,), set()), ('"sain@link:libs/sain"', ('version "0.0.0"', 'uid ""'), set())):
            with self.subTest(entete=entete, lignes=lignes):
                self.assertEqual(self.v1(entete, *lignes), (installes, None))

    def test_v1_trompeuses(self):
        V, R = 'version "1.0.0"', f'resolved "{self.MALIN}"'
        malin, deux = ("malin", "1.0.0"), {("sain", "1.0.0"), ("malin", "1.0.0")}
        pas_ainsi = "ligne 5, que Yarn n'écrit pas ainsi"
        for entete, lignes, installes, ecart in (
                ("sain@^1.0.0", (V, R), deux, self.AUTRE),
                ("sain@^1.0.0", (V, f'resolved "{self.SAIN.replace("1.0.0", "2.0.0")}"'), {("sain", "1.0.0"), ("sain", "2.0.0")},
                 "annonce sain 1.0.0, Yarn installe sain 2.0.0"),
                ('"sain@npm:malin@npm:sain@1"', (V, R), deux, self.AUTRE),
                ("sain@^1.0.0, malin@^1.0.0", (V, R), deux, self.AUTRE),
                ("sain@^1.0.0, malin@^1.0.0", (V,), deux, "une seule entrée pour sain et malin"),
                ('malin@^1.0.0, "x@patch:y"', (V, R), {malin, ("x", "1.0.0")},
                 "annonce x 1.0.0, Yarn installe malin 1.0.0 ; en-tête « x@patch:y », que Yarn 1 n'écrit pas"),
                ('malin@^1.0.0, "malin@patch:y"', (V, R), {malin}, "en-tête « malin@patch:y », que Yarn 1 n'écrit pas"),
                ('malin@^1.0.0, "malin@workspace:."', (V, R), {malin}, "en-tête « malin@workspace:. », que Yarn 1 n'écrit pas"),
                ("malin@^1.0.0", ('version "9.9.9"', V, R), {malin}, "ligne 6, que Yarn n'écrit pas ainsi"),
                ("malin@^1.0.0", ('version "9.9.9"', '"version" "1.0.0"', R), {malin}, "ligne 6, que Yarn n'écrit pas ainsi"),
                ("malin@^1.0.0", (V + " ", R), {malin}, pas_ainsi),
                ('"\\u006dalin@^1.0.0"', (V, R), {malin}, "ligne 4, que Yarn n'écrit pas ainsi"),
                ("sain@^1.0.0", (V, 'resolved "malin/-/malin-1.0.0.tgz"'), deux,
                 "« malin/-/malin-1.0.0.tgz » au lieu d'une adresse : Yarn installe malin 1.0.0"),
                ("sain@^1.0.0", (V, 'resolved "autre.tgz"'), {("sain", "1.0.0")},
                 "« autre.tgz » au lieu d'une adresse : rien ne dit ce que Yarn installe"),
                ("malin@^1.0.0", ('version "latest"',), {("malin", "")}, "version « latest » : la version installée n'est pas fixée"),
                ('"sain@npm:malin?x@^1.0.0"', (V,), {("malin?x", "1.0.0")}, "nom « malin?x », qu'aucun registre n'accepte")):
            with self.subTest(entete=entete, lignes=lignes):
                self.assertEqual(self.v1(entete, *lignes), (installes, ecart))

    def test_v1_renvoi(self):
        """`clé "autre clé"` : Yarn 1 suit le renvoi, qu'il n'écrit pas lui-même."""
        self.assertEqual(self.paquet('sain@^1.0.0 "x@1"\n'), ({("sain", "")}, "renvoi vers « x@1 », que Yarn n'écrit pas"))

    def test_v1_alias_impose_par_resolutions(self):
        """`resolutions` de package.json remplace un paquet par un alias : Yarn 1 garde les deux descripteurs."""
        self.assertEqual(self.v1('"sain@^1.0.0", "sain@npm:malin@^1.0.0"', 'version "1.0.0"', f'resolved "{self.MALIN}"'), ({("malin", "1.0.0")}, None))
        self.assertEqual(self.v1('"sain@^1.0.0", "x@npm:malin@^1.0.0"', 'version "1.0.0"', f'resolved "{self.MALIN}"'),
                         ({("malin", "1.0.0"), ("sain", "1.0.0")}, self.AUTRE))

    def test_v1_alias_sans_version(self):
        self.assertEqual(self.v1('"foo@npm:sain"', 'version "1.0.0"', f'resolved "{self.SAIN}"'), ({("sain", "1.0.0")}, None))

    def test_identifiants_masques(self):
        for texte in ('"https://u:motdepasse@h/x.tgz":\n  version "1.0.0"\n', f'"sain@https://u:motdepasse@h/x.tgz":\n  version "https://u:motdepasse@h"\n  resolved "x://u:motdepasse@h"\n',
                      '__metadata:\n  version: 8\n\n"sain@npm:1":\n  version: "https://u:motdepasse@h"\n  resolution: "sain@npm:1::__archiveUrl=https%3A%2F%2Fu%3Amotdepasse%40h%2Fx"\n'):
            with self.subTest(texte=texte):
                self.assertNotIn("motdepasse", str(lire_npm("yarn.lock", texte)))

    def test_v1_lu_comme_yarn(self):
        """Retours chariot, commentaires, guillemets : ce que Yarn lit est lu, ce qu'il refuse est refusé."""
        E = f'malin@^1.0.0:\n  version "1.0.0"\n  resolved "{self.MALIN}"\n'
        for texte in (E.replace("\n", "\r\n"), "# a\rb\n" + E, "# a\u2028b\n" + E, E.replace("malin", '"malin', 1).replace(":", '":', 1)):
            with self.subTest(texte=texte):
                self.assertIn(("malin", "1.0.0"), {i for p in lire_npm("yarn.lock", texte).verrous[0].paquets for i in p.installes})
        for texte in (E.replace("  v", "\tv"), E.replace("  v", "   v"), E.replace(":\n", "\n", 1), 'malin@1 "\n', "<<<<<<< a\n" + E + "=======\n>>>>>>> b\n", '"":\n', E + "  x\n",
                      "a:\n" + "".join("  " * i + "b:\n" for i in range(1, 3000))):
            with self.subTest(texte=texte[:80]), self.assertRaises(ErreurLecture):
                lire_npm("yarn.lock", texte)

    def test_berry_ordinaires(self):
        sain = {("sain", "1.0.0")}
        for entete, resolution, version, installes in (
                ("sain@npm:^1.0.0, sain@npm:1.0.0", "sain@npm:1.0.0", "1.0.0", sain),
                ("sain-cjs@npm:sain@^1.0.0, sain@npm:^1.0.0", "sain@npm:1.0.0", "1.0.0", sain),
                ("@o/sain@npm:^1.0.0", "@o/sain@npm:1.0.0", "1.0.0", {("@o/sain", "1.0.0")}),
                ("sain@npm:^1.0.0", f"sain@npm:1.0.0::__archiveUrl={quote(self.SAIN, safe='')}", "1.0.0", sain),
                ("sain@patch:sain@^1.0.0#~builtin<compat/sain>", "sain@patch:sain@npm%3A1.0.0#~builtin<compat/sain>::version=1.0.0&hash=a", "1.0.0", sain),
                ("sain@patch:sain@npm%3A1.0.0#~/.yarn/patches/sain.patch", "sain@patch:sain@npm%3A1.0.0#~/.yarn/patches/sain.patch::version=1.0.0&hash=a&locator=app%40workspace%3A.", "1.0.0", sain),
                ("sain@https://github.com/o/sain.git", "sain@https://github.com/o/sain.git#commit=abc", "1.0.0", sain),
                ("app@workspace:.", "app@workspace:.", "0.0.0-use.local", set()), ("a@workspace:*, a@workspace:libs/a", "a@workspace:libs/a", "0.0.0-use.local", set()),
                ("a@portal:libs/a::locator=app%40workspace%3A.", "a@portal:libs/a::locator=app%40workspace%3A.", "0.0.0-use.local", set())):
            with self.subTest(entete=entete):
                self.assertEqual(self.berry(entete, resolution, version), (installes, None))

    def test_berry_trompeuses(self):
        deux = {("sain", "1.0.0"), ("malin", "1.0.0")}
        for entete, resolution, version, installes, ecart in (
                ("sain@npm:^1.0.0", "malin@npm:1.0.0", "1.0.0", deux, self.AUTRE),
                ("sain@npm:^1.0.0", "sain@npm:2.0.0", "1.0.0", {("sain", "1.0.0"), ("sain", "2.0.0")}, "annonce sain 1.0.0, Yarn installe sain 2.0.0"),
                ("sain@npm:^1.0.0", f"sain@npm:1.0.0::__archiveUrl={quote(self.MALIN, safe='')}", "1.0.0", deux, self.AUTRE),
                ("sain@npm:^1.0.0", f"sain@{self.MALIN}", "1.0.0", deux, self.AUTRE),
                ("sain@patch:sain@^1.0.0#a", "sain@patch:malin@npm%3A1.0.0#a::version=1.0.0", "1.0.0", deux, self.AUTRE),
                ("sain@npm:^1.0.0", "sain@npm:latest", "1.0.0", {("sain", "1.0.0"), ("sain", "")}, "« sain@npm:latest » : la version installée n'est pas fixée")):
            with self.subTest(resolution=resolution):
                self.assertEqual(self.berry(entete, resolution, version), (installes, ecart))

    def test_berry_source_d_une_archive_donnee_a_part(self):
        """`__archiveUrl` remplace l'adresse du registre : c'est de là que vient le paquet."""
        url = "https://ailleurs.example/sain/-/sain-1.0.0.tgz"
        p, = lire_npm("yarn.lock", f'__metadata:\n  version: 8\n\n"sain@npm:^1.0.0":\n  version: 1.0.0\n  resolution: "sain@npm:1.0.0::__archiveUrl={quote(url, safe="")}"\n').verrous[0].paquets
        self.assertEqual(p.source, url)

    def test_fichier_que_yarn_1_lirait_aussi(self):
        """Un fichier valable pour les deux formats : Yarn 1 suit `resolved`, Yarn 2 et suivants `resolution`."""
        self.assertEqual({(set(p.installes) == {("sain", "1.0.0"), ("malin", "1.0.0")}, p.ecart) for p in lire_npm("yarn.lock", (
            '"sain@npm:^1.0.0":\n  version: "1.0.0"\n  resolution: "sain@npm:1.0.0"\n  resolved: "' + self.MALIN + '"\n"__metadata":\n  version: "8"\n')).verrous[0].paquets},
            {(True, "champ « resolved » de Yarn 1 dans un lockfile de Yarn 2")})

    def test_format_reconnu_ou_que_soit_l_en_tete(self):
        """`__metadata` à la fin du fichier : Yarn 2 et suivants le lisent quand même."""
        self.assertEqual(self.paquet('"sain@npm:^1.0.0":\n  version: 1.0.0\n  resolution: "malin@npm:1.0.0"\n\n__metadata:\n  version: 8\n'),
                         ({("sain", "1.0.0"), ("malin", "1.0.0")}, self.AUTRE))


class TestInstallesPnpm(unittest.TestCase):
    """Ce que pnpm installe d'une entrée de pnpm-lock.yaml, vérifié avec pnpm 10.28.0 et un registre local ;
    formats 5 et 6, que cette version refuse : lu dans le code de pnpm."""

    REG = "https://registry.npmjs.org"
    MALIN = f"{REG}/malin/-/malin-1.0.0.tgz"
    AUTRE = "annonce sain 1.0.0, pnpm installe malin 1.0.0"
    I = "integrity: sha512-a=="

    def lus(self, cle, resolution, plus="", version="'9.0'", suite=""):
        return lire_npm("pnpm-lock.yaml", f"lockfileVersion: {version}\n\npackages:\n\n  {cle}:\n    resolution: {{{resolution}}}\n{plus}{suite}").verrous[0].paquets

    def paquet(self, *a, **k):
        p, = self.lus(*a, **k)
        return set(p.installes), p.ecart

    def test_ordinaires(self):
        sain = {("sain", "1.0.0")}
        for cle, resolution, plus, version, installes in (
                ("sain@1.0.0", self.I, "", "'9.0'", sain), ("'@o/sain@1.0.0'", self.I, "", "'9.0'", {("@o/sain", "1.0.0")}),
                ("sain@1.0.0", f"{self.I}, tarball: {self.REG}/sain/-/sain-1.0.0.tgz", "", "'9.0'", sain),
                ("sain@1.0.0", f"{self.I}, tarball: sain/-/sain-1.0.0.tgz", "", "'9.0'", sain),
                ("/sain@1.0.0(x@1.0.0)", self.I, "", "'6.0'", sain), ("/sain/1.0.0_x@1.0.0", self.I, "", "5.4", sain), ("/@o/sain/1.0.0", self.I, "", "5.3", {("@o/sain", "1.0.0")}),
                ("registry.npmjs.org/sain/1.0.0", self.I, "", "5.4", sain), ("registry.npmjs.org/@o/sain@1.0.0", self.I, "", "'6.0'", {("@o/sain", "1.0.0")}),
                ("github.com/o/sain/abc", "tarball: https://codeload.github.com/o/sain/tar.gz/abc", "    name: sain\n    version: 1.0.0\n", "5.4", sain),
                ("sain@https://codeload.github.com/o/sain/tar.gz/abc", "tarball: https://codeload.github.com/o/sain/tar.gz/abc", "    version: 1.0.0\n", "'9.0'", sain),
                ("sain@git+https://git.example/o/sain.git#abc", "commit: abc, repo: https://git.example/o/sain.git, type: git", "    version: 1.0.0\n", "'9.0'", sain),
                ("'sain@file:vendor/sain-1.0.0.tgz'", f"{self.I}, tarball: file:vendor/sain-1.0.0.tgz", "    version: 1.0.0\n", "'9.0'", sain),
                ("sain@file:libs/sain", "directory: libs/sain, type: directory", "", "'9.0'", set()),
                ("file:libs/sain", "directory: libs/sain, type: directory", "    name: sain\n    version: 1.0.0\n", "'6.0'", set()),
                ("sain@interne:1.0.0", self.I, "", "'9.0'", sain),  # registre nommé, pnpm 11
                ("node@runtime:22.0.0", "type: variations, variants: []", "    version: 22.0.0\n", "'9.0'", {("node", "22.0.0")})):
            with self.subTest(cle=cle):
                self.assertEqual(self.paquet(cle, resolution, plus, version), (installes, None))

    def test_trompeuses(self):
        malin, deux = {("malin", "1.0.0")}, {("sain", "1.0.0"), ("malin", "1.0.0")}
        for cle, resolution, plus, installes, ecart in (
                ("sain@1.0.0", f"{self.I}, tarball: {self.MALIN}", "", deux, self.AUTRE),
                ("sain@1.0.0", f"{self.I}, tarball: ' {self.MALIN}'", "", deux, self.AUTRE),
                ("sain@1.0.0", f"{self.I}, tarball: //registry.npmjs.org/malin/-/malin-1.0.0.tgz", "", deux, self.AUTRE),
                ("sain@1.0.0", f"{self.I}, tarball: ../malin/-/malin-1.0.0.tgz", "", deux, self.AUTRE),
                ("sain@1.0.0", f"{self.I}, tarball: /malin/-/malin-1.0.0.tgz", "", deux, self.AUTRE),
                ("sain@1.0.0", f"{self.I}, tarball: x", "", {("sain", "1.0.0")}, "« x » au lieu d'une adresse : rien ne dit ce que pnpm installe"),
                ("sain@https://x.example/a.tgz", f"tarball: {self.MALIN}", "    version: 1.0.0\n", deux, self.AUTRE),
                ("malin@1.0.0", self.I, "    name: sain\n", deux, "deux noms annoncés : malin et sain"),
                ("malin@1.0.0", self.I, "    version: 2.0.0\n", {("malin", "2.0.0"), ("malin", "1.0.0")}, "deux versions annoncées : 1.0.0 et 2.0.0"),
                ("malin@1.0.0", f"{self.I}, commit: abc", "", malin, "champ « commit » que pnpm ignore et que d'autres outils lisent"),
                ("malin@1.0.0", f"{self.I}, repo: abc", "", malin, "champ « repo » que pnpm ignore et que d'autres outils lisent"),
                ("malin@latest", self.I, "", {("malin", "")}, "version « latest » : la version installée n'est pas fixée")):
            with self.subTest(cle=cle, resolution=resolution, plus=plus):
                self.assertEqual(self.paquet(cle, resolution, plus), (installes, ecart))

    def test_section_snapshots(self):
        """pnpm complète une entrée de `snapshots` par celle de `packages` : la première peut porter seule
        le paquet, là où aucun outil ne le cherche."""
        vus = self.lus("sain@1.0.0", self.I, suite=f"snapshots:\n\n  sain@1.0.0: {{}}\n\n  malin@1.0.0(x@1.0.0):\n    resolution: {{{self.I}}}\n")
        self.assertEqual([(p.paquet, set(p.installes), p.ecart) for p in vus],
                         [("sain", {("sain", "1.0.0")}, None), ("malin", {("malin", "1.0.0")}, "« resolution » dans la section snapshots, où pnpm ne l'écrit pas")])
        self.assertEqual(vus[1].ligne.ligne, 11)
        vus = self.lus("sain@1.0.0", self.I, suite=f"snapshots:\n\n  sain@1.0.0:\n    resolution: {{tarball: {self.MALIN}}}\n    version: 3.0.0\n    dependencies:\n      x: 1.0.0\n")
        self.assertEqual([(set(p.installes), p.ecart) for p in vus], [({("sain", "1.0.0"), ("sain", "3.0.0")},
                         "deux versions annoncées : 1.0.0 et 3.0.0 ; « resolution » dans la section snapshots, où pnpm ne l'écrit pas")])

    def test_deux_documents(self):
        """pnpm récent écrit deux documents : ses propres outils, puis le projet."""
        doc = "---\nlockfileVersion: '9.0'\nimporters:\n  .:\n    %s:\n      %s:\n        specifier: ^1.0.0\n        version: 1.0.0\npackages:\n  %s@1.0.0:\n    resolution: {integrity: a}\n"
        v = lire_npm("pnpm-lock.yaml", doc % ("packageManagerDependencies", "pnpm", "pnpm") + doc % ("dependencies", "sain", "sain")).verrous
        self.assertEqual([[p.paquet for p in x.paquets] for x in v], [["pnpm", "sain"]])
        self.assertEqual(v[0].recopie["package.json"], {"sain": {"^1.0.0"}})

    def test_format_a_venir(self):
        """pnpm 11 connaît déjà un format 13, rangé autrement : le lire comme un 9 cacherait des paquets."""
        with self.assertRaises(ErreurLecture):
            self.lus("sain@1.0.0", self.I, version="'13.0'")

    def test_lockfile_d_une_branche(self):
        """Réglage `gitBranchLockfile` : pnpm lit pnpm-lock.<branche>.yaml."""
        self.assertTrue(dependances_npm.reconnait("a/pnpm-lock.main.yaml"))
        self.assertFalse(dependances_npm.reconnait("a/pnpm-lock.yaml.md"))
        self.assertEqual([p.paquet for p in lire_npm("pnpm-lock.main.yaml", "lockfileVersion: '9.0'\npackages:\n  sain@1.0.0:\n    resolution: {integrity: a}\n").verrous[0].paquets], ["sain"])

    def test_source_que_pnpm_retient(self):
        """Le type de la résolution l'emporte sur l'adresse ; un hôte peut précéder le nom, ou être seul donné."""
        for cle, resolution, version, source in (
                ("sain@1.0.0", f"type: git, repo: https://x.example/a.git, commit: abc, tarball: {self.REG}/sain/-/sain-1.0.0.tgz", "'9.0'", "git+https://x.example/a.git#abc"),
                ("sain@1.0.0", f"{self.I}, tarball: //x.example/sain/-/sain-1.0.0.tgz", "'9.0'", "https://x.example/sain/-/sain-1.0.0.tgz"),
                ("sain@1.0.0", "type: binary, url: https://x.example/a.tgz", "'9.0'", "https://x.example/a.tgz"),
                ("sain@1.0.0", "type: variations, variants: [{resolution: {type: binary, url: https://x.example/a.tgz}}]", "'9.0'", "https://x.example/a.tgz"),
                ("sain@1.0.0", f"{self.I}, tarball: sain/-/sain-1.0.0.tgz", "'9.0'", None),
                ("x.example/sain/1.0.0", self.I, "5.4", "https://x.example/")):
            with self.subTest(cle=cle, resolution=resolution):
                p, = self.lus(cle, resolution, version=version)
                self.assertEqual((p.source, p.local), (source, False))


class TestInstallesPython(unittest.TestCase):
    """Ce que uv et Poetry installent d'une entrée : le fichier désigné décide, pas le nom annoncé. Vérifié avec
    uv 0.11.32, Poetry 2.4.3 et un index local."""

    F = "https://files.pythonhosted.org/packages/ab"
    MALIN, SAIN = f"{F}/malin-1.0.0-py3-none-any.whl", f"{F}/sain-1.0.0-py3-none-any.whl"
    DEUX = {("sain", "1.0.0"), ("malin", "1.0.0")}

    def paquet(self, nom, texte):
        p, = lire(nom, texte).verrous[0].paquets
        return set(p.installes), p.ecart

    def uv(self, source='registry = "https://pypi.org/simple"', roues=(), sdist=None, nom="sain", version="1.0.0"):
        return self.paquet("uv.lock", f'version = 1\n[[package]]\nname = "{nom}"\nversion = "{version}"\nsource = {{ {source} }}\n'
                           + (f'sdist = {{ url = "{sdist}" }}\n' if sdist else "") + "".join(["wheels = [\n", *(f"  {{ {r} }},\n" for r in roues), "]\n"]))

    def test_uv_ordinaires(self):
        sain = {("sain", "1.0.0")}
        for k, installes in (
                ({"roues": [f'url = "{self.SAIN}"'], "sdist": f"{self.F}/sain-1.0.0.tar.gz"}, sain), ({}, sain),
                ({"nom": "sain-et-sauf", "roues": [f'url = "{self.F}/Sain_et.sauf-1.0.0-1-cp313-cp313-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"'],
                  "sdist": f"{self.F}/sain-et-sauf-1.0.0.zip"}, {("sain-et-sauf", "1.0.0")}),
                ({"version": "2.0.0+cu118", "roues": [f'url = "{self.F}/sain-2.0.0%2Bcu118-cp310-cp310-linux_x86_64.whl"']}, {("sain", "2.0.0+cu118")}),
                ({"version": "2024.4.1rc1", "sdist": f"{self.F}/sain-2024.04.01.rc.1.tar.gz"}, {("sain", "2024.4.1rc1")}),
                ({"roues": ['path = "sain-1.0.0-py3-none-any.whl"'], "source": 'registry = "vendor"'}, sain),
                ({"source": f'url = "{self.SAIN}"', "roues": [f'url = "{self.SAIN}"']}, sain),
                ({"source": 'url = "https://github.com/o/sain/archive/main.zip", subdirectory = "x"'}, sain),
                ({"source": 'git = "https://github.com/o/sain?rev=main#abc"'}, sain), ({"source": 'path = "vendor/sain-1.0.0.tar.gz"'}, sain),
                ({"source": 'editable = "."'}, set()), ({"source": 'virtual = "."'}, set()), ({"source": 'directory = "libs/sain"'}, set())):
            with self.subTest(k=k):
                self.assertEqual(self.uv(**k), (installes, None))

    def test_uv_trompeuses(self):
        autre = "annonce sain 1.0.0, uv installe malin 1.0.0"
        for k, installes, ecart in (
                ({"roues": [f'url = "{self.SAIN}"', f'url = "{self.MALIN}"']}, self.DEUX, autre),
                ({"roues": [f'url = "{self.MALIN}#/{self.SAIN}"']}, self.DEUX, autre), ({"roues": [f'url = "{self.MALIN}?x=/{self.SAIN}"']}, self.DEUX, autre),
                ({"roues": [f'url = "{self.MALIN}", filename = "sain-1.0.0-py3-none-any.whl"']}, self.DEUX, autre),
                ({"sdist": f"{self.F}/malin-1.0.0.tar.gz"}, self.DEUX, autre), ({"source": f'url = "{self.MALIN}"'}, self.DEUX, autre),
                ({"source": 'path = "vendor/malin-1.0.0-py3-none-any.whl"'}, self.DEUX, autre),
                ({"roues": [f'url = "{self.F}/sain-2.0.0-py3-none-any.whl"']}, {("sain", "1.0.0"), ("sain", "2.0.0")}, "annonce sain 1.0.0, uv installe sain 2.0.0"),
                ({"nom": "sain?x"}, {("sain?x", "1.0.0")}, "nom « sain?x », qu'aucun registre n'accepte"),
                ({"source": 'virtual = ".", registry = "https://pypi.org/simple"', "roues": [f'url = "{self.SAIN}"']}, {("sain", "1.0.0")},
                 "source à plusieurs clés : registry, virtual")):
            with self.subTest(k=k):
                self.assertEqual(self.uv(**k), (installes, ecart))

    def test_poetry(self):
        for source, installes, ecart in (
                ("", {("sain", "1.0.0")}, None), ('type = "legacy"\nurl = "https://jfrog.example.com/simple"\nreference = "x"', {("sain", "1.0.0")}, None),
                (f'type = "url"\nurl = "{self.SAIN}"', {("sain", "1.0.0")}, None), ('type = "url"\nurl = "https://github.com/o/sain/archive/main.zip"', {("sain", "1.0.0")}, None),
                ('type = "git"\nurl = "https://github.com/o/sain.git"\nreference = "HEAD"\nresolved_reference = "abc"', {("sain", "1.0.0")}, None),
                ('type = "file"\nurl = "vendor/sain-1.0.0.tar.gz"', {("sain", "1.0.0")}, None), ('type = "directory"\nurl = "libs/sain"', set(), None),
                (f'type = "url"\nurl = "{self.MALIN}"', self.DEUX, "annonce sain 1.0.0, Poetry installe malin 1.0.0"),
                ('type = "file"\nurl = "vendor/malin-1.0.0-py3-none-any.whl"', self.DEUX, "annonce sain 1.0.0, Poetry installe malin 1.0.0"),
                # Le nom d'une archive de sources donnée par adresse est libre : rien n'est affirmé.
                ('type = "url"\nurl = "https://github.com/o/sain/archive/release-2.tar.gz"', {("sain", "1.0.0"), ("release", "2")}, None),
                ('type = "file"\nurl = "vendor/malin-1.0.0.tar.gz"', self.DEUX, None)):
            with self.subTest(source=source):
                self.assertEqual(self.paquet("poetry.lock", '[[package]]\nname = "sain"\nversion = "1.0.0"\n' + (f"[package.source]\n{source}\n" if source else "")), (installes, ecart))

    def test_pylock(self):
        autre = "annonce sain 1.0.0, l'installateur installe malin 1.0.0"
        for corps, installes, ecart in (
                (f'wheels = [{{ url = "{self.SAIN}" }}]', {("sain", "1.0.0")}, None), (f'archive = {{ url = "{self.SAIN}" }}', {("sain", "1.0.0")}, None),
                ('vcs = { type = "git", url = "https://github.com/o/sain", commit-id = "abc" }', {("sain", "1.0.0")}, None), ('directory = { path = "." }', set(), None),
                (f'wheels = [{{ url = "{self.MALIN}" }}]', self.DEUX, autre), (f'wheels = [{{ name = "sain-1.0.0-py3-none-any.whl", url = "{self.MALIN}" }}]', self.DEUX, autre),
                (f'wheels = [{{ name = "malin-1.0.0-py3-none-any.whl", url = "{self.F}/x" }}]', self.DEUX, autre),
                (f'archive = {{ url = "{self.MALIN}" }}', self.DEUX, autre), (f'sdist = {{ path = "v/malin-1.0.0.tar.gz" }}', self.DEUX, autre)):
            with self.subTest(corps=corps):
                self.assertEqual(self.paquet("pylock.toml", f'lock-version = "1.0"\n[[packages]]\nname = "sain"\nversion = "1.0.0"\n{corps}\n'), (installes, ecart))
        self.assertEqual(self.paquet("pylock.toml", f'lock-version = "1.0"\n[[packages]]\nname = "malin"\nwheels = [{{ url = "{self.MALIN}" }}]\n'), ({("malin", "1.0.0")}, None))


class TestReglesLockfileTrompeur(unittest.TestCase):
    """La règle vaut pour chaque lockfile, et nomme l'outil qui le lit."""

    def test_un_constat_par_lockfile(self):
        npm, py = "https://registry.npmjs.org/malin/-/malin-1.0.0.tgz", "https://files.pythonhosted.org/a/malin-1.0.0-py3-none-any.whl"
        fichiers = {
            "a/yarn.lock": f'# yarn lockfile v1\n\n\nsain@^1.0.0:\n  version "1.0.0"\n  resolved "{npm}"\n',
            "b/pnpm-lock.yaml": f"lockfileVersion: '9.0'\npackages:\n  sain@1.0.0:\n    resolution: {{tarball: {npm}}}\n",
            "c/uv.lock": f'version = 1\n[[package]]\nname = "sain"\nversion = "1.0.0"\nsource = {{ registry = "https://pypi.org/simple" }}\nwheels = [{{ url = "{py}" }}]\n',
            "d/poetry.lock": f'[[package]]\nname = "sain"\nversion = "1.0.0"\n[package.source]\ntype = "url"\nurl = "{py}"\n',
            "e/pylock.toml": f'lock-version = "1.0"\n[[packages]]\nname = "sain"\nversion = "1.0.0"\nwheels = [{{ url = "{py}" }}]\n'}
        tmp, racine = depot_de(fichiers)
        self.addCleanup(tmp.cleanup)
        liste = [c for c in dependances.regles(dependances.inventorier(racine), dependances.REGISTRES_PAR_DEFAUT) if c["regle"] == "raton:lockfile-trompeur"]
        self.assertEqual([(c["titre"], c["severite"], c["preuves"][0]["fichier"]) for c in liste], [
            (f"{f} : 1 entrée(s) n'annoncent pas ce que {outil} installe", "haute", f)
            for f, outil in zip(fichiers, ("Yarn", "pnpm", "uv", "Poetry", "l'installateur"))])
        for c in liste:
            self.assertTrue(constats.constat_au_format(c))
            self.assertIn("installe malin 1.0.0", c["description"])

    def test_adresse_illisible_sur_un_registre_admis(self):
        for f, texte, n in (
                ("yarn.lock", 'sain@^1.0.0:\n  version "1.0.0"\n  resolved "https://registry.yarnpkg.com/x"\n', 1),
                ("yarn.lock", '"sain@o/sain":\n  version "1.0.0"\n  resolved "https://codeload.github.com/o/sain/tar.gz/abc"\n', 0),
                ("pnpm-lock.yaml", "lockfileVersion: '9.0'\npackages:\n  sain@1.0.0:\n    resolution: {tarball: https://registry.npmjs.org/x}\n", 1),
                ("poetry.lock", '[[package]]\nname = "sain"\nversion = "1.0.0"\n[package.source]\ntype = "url"\nurl = "https://pypi.org/x"\n', 1)):
            with self.subTest(f=f, texte=texte):
                tmp, racine = depot_de({f: texte})
                self.addCleanup(tmp.cleanup)
                liste = dependances.regles(dependances.inventorier(racine), {*dependances.REGISTRES_PAR_DEFAUT, "registry.yarnpkg.com"})
                self.assertEqual(sum(c["regle"] == "raton:lockfile-trompeur" for c in liste), n)


class TestLectureRapide(unittest.TestCase):
    """Un lockfile piégé ne doit pas retenir l'analyse : sa lecture reste proportionnelle à sa taille."""

    def lire_vite(self, nom, texte):
        debut = time.process_time()
        paquets = (lire_npm if dependances_npm.reconnait(nom) else lire)(nom, texte).verrous[0].paquets
        self.assertLess(time.process_time() - debut, 2)  # au moins le double avant correction
        return paquets

    def test_masque(self):
        for motif in ("a.", "a-"):
            with self.subTest(motif=motif):
                self.lire_vite("uv.lock", f'[[package]]\nname = "a"\nversion = "{motif * 25000}1"\n')

    def test_masque_sans_schema_reconnu(self):
        for url in ("_http://u:motdepasse@h/x", "1://u:motdepasse@h/x", "é://motdepasse@h"):
            with self.subTest(url=url):
                self.assertNotIn("motdepasse", masquer_identifiants_url(url))

    def test_alias_imbriques(self):
        """Aucun outil n'en écrit : au-delà de quelques-uns, le lockfile est déclaré illisible."""
        self.assertEqual(self.lire_vite("yarn.lock", '"x@npm:b@npm:a@1":\n  version "1.0.0"\n')[0].installes, (("a", "1.0.0"),))
        debut = time.process_time()
        with self.assertRaisesRegex(ErreurLecture, "alias"):
            lire_npm("yarn.lock", '"x@' + "npm:a@" * 20000 + '1":\n  version "1.0.0"\n')
        self.assertLess(time.process_time() - debut, 2)
        with self.assertRaisesRegex(ErreurLecture, "alias"):
            lire_npm("yarn.lock", '__metadata:\n  version: 8\n"x@npm:1":\n  version: 1.0.0\n  resolution: "x@' + "patch:a@" * 50 + '1"\n')

    def test_nom_npm_demesure(self):
        """Le registre npm refuse un nom de plus de 214 caractères ; un outil pourrait ne pas le lire."""
        for n, ecart in ((214, False), (215, True)):
            with self.subTest(n=n):
                p, = self.lire_vite("pnpm-lock.yaml", f"packages:\n  {'a' * n}@1.0.0:\n    resolution: {{integrity: a}}\n")
                self.assertEqual(bool(p.ecart), ecart)

    def test_nom_d_archive_demesure(self):
        """Un nom de fichier dépasse rarement 255 caractères : au-delà, il ne nomme aucun paquet."""
        p, = self.lire_vite("uv.lock", '[[package]]\nname = "a"\nversion = "1"\nsource = { registry = "https://pypi.org/simple" }\n'
                                       f'sdist = {{ url = "https://h/{"1-" * 20000}1.tar.gz" }}\n')
        self.assertTrue(p.adresse_opaque)


ADMIS = {*dependances.REGISTRES_PAR_DEFAUT, "registry.yarnpkg.com", "github.com", "codeload.github.com", "npm.pkg.github.com"}


class Depots(unittest.TestCase):
    """De quoi appliquer toutes les règles à un petit dépôt."""

    def constats(self, fichiers, admis=ADMIS):
        tmp, racine = depot_de(fichiers)
        self.addCleanup(tmp.cleanup)
        self.inv = dependances.inventorier(racine)
        return [(c["regle"].removeprefix("raton:"), c["description"]) for c in dependances.regles(self.inv, admis)]

    def regles(self, fichiers, admis=ADMIS):
        return [r for r, _ in self.constats(fichiers, admis)]


class TestYamlCommeLesOutils(Depots):
    """pnpm et Yarn lisent le YAML avec js-yaml, Raton avec PyYAML : ce qu'ils ne liraient pas de la même
    façon n'est pas lu, et le rapport le déclare."""

    MALIN = "https://registry.npmjs.org/malin/-/malin-1.0.0.tgz"
    PNPM = "lockfileVersion: '9.0'\npackages:\n  sain@1.0.0:\n    resolution: {integrity: a, tarball: " + MALIN + "}%s\n"

    def test_fins_de_ligne_que_js_yaml_ne_voit_pas(self):
        for fin in ("\u2028", "\u2029", "\x85"):
            cache = f" # x{fin}  sain@1.0.0:{fin}    resolution: {{integrity: a}}"
            for nom, texte in (("pnpm-lock.yaml", self.PNPM % cache),
                               ("yarn.lock", '__metadata:\n  version: 8\n"sain@npm:^1.0.0":\n  resolution: "malin@npm:1.0.0"' + f' # x{fin}  resolution: "sain@npm:1.0.0"\n'),
                               (".yarnrc.yml", f"npmRegistryServer: https://ailleurs.example # x{fin}npmRegistryServer: https://registry.npmjs.org\n")):
                with self.subTest(fin=fin, nom=nom):
                    self.constats({nom: texte})
                    (element, motif), = self.inv.non_verifies
                    self.assertEqual(element, nom)
                    self.assertIn(f"U+{ord(fin):04X}", motif)

    def test_fin_de_ligne_echappee(self):
        """Dans un texte entre guillemets, `\\u2028` n'est pas une fin de ligne : les outils l'écrivent ainsi."""
        inv = lire_npm("pnpm-lock.yaml", 'lockfileVersion: "9.0"\npackages:\n  sain@1.0.0:\n    resolution: {integrity: a}\n    deprecated: "a\\u2028b"\n')
        self.assertEqual(inv.verrous[0].paquets[0].installes, (("sain", "1.0.0"),))

    def test_fusions_et_cles_repetees_de_pnpm(self):
        """pnpm garde la première de deux fusions, PyYAML la dernière ; il refuse une clé répétée. Lui-même
        n'écrit ni l'une ni l'autre."""
        for texte in ("lockfileVersion: '9.0'\nx: &m {sain@1.0.0: {resolution: {tarball: %s}}}\ny: &s {sain@1.0.0: {resolution: {integrity: a}}}\npackages:\n  <<: *m\n  <<: *s\n" % self.MALIN,
                      "lockfileVersion: '9.0'\nx: &m {resolution: {integrity: a}}\npackages:\n  sain@1.0.0: {<<: *m}\n",
                      "lockfileVersion: '9.0'\nx: &m {resolution: {integrity: a}}\npackages:\n  sain@1.0.0: {!!merge x: *m}\n",
                      "lockfileVersion: '9.0'\npackages:\n  sain@1.0.0: {resolution: {integrity: a}}\n  'sain@1.0.0': {resolution: {integrity: b}}\n"):
            with self.subTest(texte=texte), self.assertRaises(ErreurLecture):
                lire_npm("pnpm-lock.yaml", texte)

    def test_ancres_et_etiquettes(self):
        """js-yaml lit `&x:` comme une ancre de deux caractères, PyYAML comme une ancre et une clé vide. Aucun
        outil n'écrit d'ancre ni d'étiquette de type dans un lockfile."""
        entree = "sain@1.0.0: {resolution: {integrity: a}}"
        for texte in (f"lockfileVersion: '9.0'\npackages: &x\n  {entree}\n", f"lockfileVersion: '9.0'\nx: &x a\ny: *x\npackages:\n  {entree}\n",
                      f"lockfileVersion: !!str '9.0'\npackages:\n  {entree}\n", f"lockfileVersion: '9.0'\npackages: !x\n  {entree}\n"):
            for nom in ("pnpm-lock.yaml", "yarn.lock"):
                with self.subTest(texte=texte, nom=nom), self.assertRaisesRegex(ErreurLecture, "ancre|étiquette"):
                    lire_npm(nom, "__metadata:\n  version: 8\n" * (nom == "yarn.lock") + texte)
        for texte in ("&x: https://registry.npmjs.org\n", "a: &x,y b\n", "a: !!str b\n"):
            with self.subTest(texte=texte), self.assertRaises(ErreurLecture):
                lire_npm(".yarnrc.yml", texte + "npmRegistryServer: https://ailleurs.example\n")

    def test_cles_qui_ressemblent_a_autre_chose(self):
        """Une clé reste un texte : `true` peut être le nom d'un paquet, que pnpm écrit entre guillemets."""
        self.assertEqual(lire_npm("yarn.lock", '__metadata:\n  version: 8\ntrue@npm:^1.0.0:\n  resolution: "true@npm:1.0.0"\nTrue: {}\n'.replace("True: {}\n", "")).verrous[0].paquets[0].paquet, "true")
        for cle in ("True", "~", "null", "? [a]\n  "):
            with self.subTest(cle=cle), self.assertRaises(ErreurLecture):
                lire_npm("pnpm-lock.yaml", f"lockfileVersion: '9.0'\npackages:\n  {cle}: {{resolution: {{integrity: a}}}}\n")
        with self.assertRaisesRegex(ErreurLecture, "True"):
            lire_npm("yarn.lock", "__metadata:\n  version: 8\nTrue: {}\n")

    def test_yarn_ne_fusionne_pas(self):
        """Yarn 2 et suivants lisent `<<` comme une clé ordinaire, et gardent la dernière de deux clés."""
        p, = lire_npm("yarn.lock", '__metadata:\n  version: 8\n"sain@npm:^1.0.0":\n  <<: {resolution: "sain@npm:1.0.0"}\n').verrous[0].paquets
        self.assertEqual(p.ecart, "pas de « resolution »")
        p, = lire_npm("yarn.lock", '__metadata:\n  version: 8\n"sain@npm:^1.0.0":\n  resolution: "sain@npm:1.0.0"\n"sain@npm:^1.0.0":\n  version: 1.0.0\n  resolution: "malin@npm:1.0.0"\n').verrous[0].paquets
        self.assertIn(("malin", "1.0.0"), p.installes)

    def test_reglages_ecrits_a_la_main(self):
        """Une fusion est permise dans pnpm-workspace.yaml : elle ne doit pas faire perdre l'espace de travail."""
        membre = {"package.json": '{"name": "app"}', "pnpm-lock.yaml": "lockfileVersion: '9.0'\nimporters:\n  m:\n    dependencies:\n      a: {specifier: ^1.0.0, version: 1.0.0}\npackages:\n  a@1.0.0: {resolution: {integrity: a}}\n",
                  "m/package.json": '{"name": "m", "dependencies": {"a": "^1.0.0"}}'}
        self.assertEqual(self.regles({**membre, "pnpm-workspace.yaml": "packages: [m]\ncatalogs:\n  a: &a {x: ^1.0.0}\n  b:\n    <<: *a\n    y: ^1.0.0\n"}), [])
        self.constats({**membre, "pnpm-workspace.yaml": "x: &p {packages: [m]}\n<<: *p\n"})
        self.assertEqual([e for e, _ in self.inv.non_verifies], ["pnpm-workspace.yaml"])
        inv = lire_npm(".yarnrc.yml", "a: &a {npmRegistryServer: https://registry.npmjs.org}\n<<: *a\nnpmRegistryServer: https://ailleurs.example\n")
        self.assertEqual([r.hote for r in inv.registres], ["ailleurs.example"])

    def test_scalaires_lus_comme_des_textes(self):
        """YAML 1.1 fait de `on` un booléen et de `2024-01-01` une date ; js-yaml en fait des textes."""
        p, = lire_npm("pnpm-lock.yaml", "lockfileVersion: 9.0\npackages:\n  sain@1.0.0:\n    resolution: {integrity: a}\n    name: on\n").verrous[0].paquets
        self.assertEqual(p.ecart, "deux noms annoncés : sain et on")

    def test_fusions_imbriquees(self):
        """Neuf fusions par niveau : la taille du document était multipliée par neuf à chaque niveau."""
        lignes = ["a0: &a0 {" + ", ".join(f"k{i}: 1" for i in range(9)) + "}"]
        lignes += [f"a{n}: &a{n} {{<<: [{', '.join([f'*a{n - 1}'] * 9)}]}}" for n in range(1, 30)]
        for nom in ("pnpm-lock.yaml", "yarn.lock", ".yarnrc.yml", "pnpm-workspace.yaml"):
            with self.subTest(nom=nom):
                debut = time.process_time()
                self.constats({nom: ("__metadata:\n  version: 8\n" if nom == "yarn.lock" else "") + "\n".join(lignes) + "\n"})
                self.assertLess(time.process_time() - debut, 1)


class TestAdresses(Depots):
    """npm, pnpm et uv retirent d'une adresse les tabulations, les fins de ligne et ce qui l'entoure."""

    def test_hote(self):
        for url in ("ht\ttps://ailleurs.example/x", "https:/\n/ailleurs.example/x", "https://ailleurs\r.example/x", " \x01https://ailleurs.example/x", "\x00\x1fhttps://ailleurs.example/x ",
                    "https:/ailleurs.example/x", "https:ailleurs.example/x", "HTTPS:\\\\ailleurs.example/x", "https:///ailleurs.example/x", "https://u:p@ailleurs.example/x"):
            with self.subTest(url=url):
                self.assertEqual(hote_url(url), "ailleurs.example")
        for url in ("file:vendor/x", "vendor/x", "git+https:/x", "c:/x", ""):
            with self.subTest(url=url):
                self.assertIsNone(hote_url(url))

    def test_uv_adresse_mal_ecrite(self):
        """uv 0.11.32 installe malin : seul le chemin de l'adresse nomme le fichier, pas ce qui suit « ? »."""
        for url in (" https://files.pythonhosted.org/a/malin-1.0.0-py3-none-any.whl?x=/sain-1.0.0-py3-none-any.whl",
                    "ht\\ttps://files.pythonhosted.org/a/malin-1.0.0-py3-none-any.whl?x=/sain-1.0.0-py3-none-any.whl",
                    "\\u0001https://files.pythonhosted.org/a/malin-1.0.0-py3-none-any.whl#/sain-1.0.0-py3-none-any.whl"):
            for nom, texte in (("uv.lock", 'version = 1\n[[package]]\nname = "sain"\nversion = "1.0.0"\nsource = { registry = "https://pypi.org/simple" }\nwheels = [{ url = "%s" }]\n'),
                               ("pylock.toml", 'lock-version = "1.0"\n[[packages]]\nname = "sain"\nversion = "1.0.0"\nwheels = [{ url = "%s" }]\n')):
                with self.subTest(url=url, nom=nom):
                    self.assertEqual(self.regles({nom: texte % url}), ["lockfile-trompeur"])
                    self.assertIn(("malin", "1.0.0"), self.inv.verrous[0].paquets[0].installes)

    def test_hote_etranger_cache_par_une_tabulation(self):
        for nom, texte in (
                ("pnpm-lock.yaml", "lockfileVersion: '9.0'\npackages:\n  sain@1.0.0:\n    resolution: {tarball: \"ht\\ttps://ailleurs.example/sain/-/sain-1.0.0.tgz\"}\n"),
                ("uv.lock", 'version = 1\n[[package]]\nname = "sain"\nversion = "1.0.0"\nsource = { registry = "https://pypi.org/simple" }\nwheels = [{ url = "ht\\ttps://ailleurs.example/sain-1.0.0-py3-none-any.whl" }]\n'),
                ("uv.lock", 'version = 1\n[[package]]\nname = "sain"\nversion = "1.0.0"\nsource = { registry = "https:/ailleurs.example/simple" }\n'),
                (".npmrc", "registry=ht\ttps://ailleurs.example/\n"), (".yarnrc.yml", 'npmRegistryServer: "ht\\ttps://ailleurs.example"\n')):
            with self.subTest(nom=nom, texte=texte):
                self.assertEqual(self.regles({nom: texte}), ["source-hors-registre"])

    def test_identifiants_masques(self):
        """Une tabulation dans `://` ne doit pas empêcher de masquer ce qui suit."""
        self.constats({"pnpm-lock.yaml": "lockfileVersion: '9.0'\npackages:\n  sain@1.0.0:\n    resolution: {tarball: \"https:/\\t/u:motdepasse@ailleurs.example/x\"}\n",
                       "uv.lock": 'version = 1\n[[package]]\nname = "sain"\nversion = "1.0.0"\nsource = { registry = "https:/\\t/u:motdepasse@pypi.org/simple" }\n'})
        self.assertNotIn("motdepasse", str([p.source for v in self.inv.verrous for p in v.paquets]))

    def test_github_packages(self):
        """GitHub Packages écrit /download/@portée/nom/version/somme : l'adresse nomme bien un paquet."""
        def url(nom, version="1.0.0", somme="0123456789abcdef" * 4):
            return f"https://npm.pkg.github.com/download/{nom}/{version}/{somme}"

        def ecrits(u):
            return {"yarn.lock": f'"@o/sain@^1.0.0":\n  version "1.0.0"\n  resolved "{u}#abc"\n',
                    "pnpm-lock.yaml": f"lockfileVersion: '9.0'\npackages:\n  '@o/sain@1.0.0':\n    resolution: {{integrity: a, tarball: {u}}}\n",
                    "package-lock.json": lock_npm({}, {"@o/sain": {"resolved": u}})}
        for nom in ecrits(""):
            with self.subTest(nom=nom):
                self.assertEqual(self.regles({nom: ecrits(url("@o/sain"))[nom]}), [])
                for autre in (url("@o/malin"), url("@o/sain", "2.0.0"), url("@o/sain") + "/x", url("@o/sain", somme="x"), url("x/@o/sain"), "https://npm.pkg.github.com/x"):
                    with self.subTest(autre=autre):
                        self.assertEqual(self.regles({nom: ecrits(autre)[nom]}), ["lockfile-trompeur"])
        self.assertIn(("@o/malin", "1.0.0"), lire_npm("yarn.lock", ecrits(url("@o/malin"))["yarn.lock"]).verrous[0].paquets[0].installes)

    def git(self, plage, resolu, outil):
        return {"yarn1": ("yarn.lock", f'"sain@{plage}":\n  version "1.0.0"\n  resolved "{resolu}"\n'),
                "berry": ("yarn.lock", f'__metadata:\n  version: 8\n"sain@{plage}":\n  version: 1.0.0\n  resolution: "sain@{resolu}"\n'),
                "pnpm": ("pnpm-lock.yaml", f"lockfileVersion: '9.0'\npackages:\n  'sain@{plage}':\n    resolution: {{tarball: '{resolu}'}}\n    version: 1.0.0\n")}[outil]

    def test_dependance_git_declaree(self):
        """Hôte admis : une dépendance git dont l'en-tête nomme le dépôt, ou l'adresse, n'est pas un piège."""
        sources = "https://codeload.github.com/o/sain/tar.gz/abc"
        for outil, plage, resolu in (
                ("yarn1", "https://github.com/o/sain.git", "https://github.com/o/sain.git#abc"), ("yarn1", "o/sain#v1", sources), ("yarn1", "github:O/Sain", sources),
                ("yarn1", "https://github.com/o/sain", sources), ("yarn1", "git@github.com:o/sain.git", sources), ("yarn1", "git+ssh://git@github.com/o/sain.git#v1", sources),
                ("yarn1", "https://github.com/a/b/c.tgz", "https://github.com/a/b/c.tgz#abc"),
                ("berry", "https://github.com/o/sain.git", "https://github.com/o/sain.git#commit=abc"), ("berry", "o/sain", "https://github.com/o/sain.git#commit=abc"), ("berry", "github:o/sain#v1", "https://github.com/o/sain.git#commit=abc"),
                ("berry", "patch:sain@https%3A//github.com/o/sain.git#a.patch", "patch:sain@https%3A//github.com/o/sain.git%23commit=abc#a.patch::version=1.0.0&hash=a"),
                ("pnpm", sources, sources), ("pnpm", "https://github.com/a/b/c.tgz", "https://github.com/a/b/c.tgz")):
            with self.subTest(outil=outil, plage=plage):
                self.assertEqual(self.regles(dict([self.git(plage, resolu, outil)])), [])
        for cle in ("github.com/o/sain/abc", "'@codeload.github.com/o/sain/tar.gz/abc'"):
            with self.subTest(cle=cle):
                self.assertEqual(self.regles({"pnpm-lock.yaml": f"lockfileVersion: 5.4\npackages:\n  {cle}:\n    resolution: {{tarball: {sources}}}\n    name: sain\n    version: 1.0.0\n"}), [])

    def test_adresse_demandee_par_le_manifeste(self):
        """Une archive d'un hôte admis, dont l'adresse ne nomme aucun paquet : package.json peut la demander, le
        lockfile seul ne le peut pas. Une dépendance indirecte y mettrait une adresse détournée du registre."""
        for url in ("https://registry.npmjs.org/malin/-//x.tgz", "https://codeload.github.com/o/sain/tar.gz/abc"):
            depots = {"package-lock.json": lock_npm({"sain": url}, {"sain": {"resolved": url}}),
                      **dict([self.git(url, url, "yarn1")]), **dict([self.git(url, url, "pnpm")])}
            for nom, texte in depots.items():
                with self.subTest(url=url, nom=nom):
                    self.assertEqual(self.regles({nom: texte, "package.json": '{"dependencies": {"sain": "%s"}}' % url}), [])
                    if "registry" in url:  # un dépôt git, lui, est nommé par l'en-tête de Yarn 1 et la clé de pnpm
                        self.assertIn("lockfile-trompeur", self.regles({nom: texte, "package.json": '{"dependencies": {"autre": "%s"}}' % url}))

    def test_adresse_imposee_par_resolutions(self):
        """Yarn 1 garde dans l'en-tête la plage d'origine, à côté de la valeur du réglage."""
        for impose, resolu in (("o/sain", "https://codeload.github.com/o/sain/tar.gz/abc"), ("https://github.com/o/sain.git#v1", "https://github.com/o/sain.git#abc"),
                               ("https://registry.npmjs.org/x.tgz", "https://registry.npmjs.org/x.tgz#abc")):
            verrou = {"yarn.lock": f'sain@^1.0.0, "sain@{impose}":\n  version "1.0.0"\n  resolved "{resolu}"\n'}
            for resolutions, attendu in (({"sain": impose}, []), ({"parent/**/sain": impose}, []), ({}, ["lockfile-trompeur"]), ({"sain": "o/autre"}, ["lockfile-trompeur"]), ({"autre": impose}, ["lockfile-trompeur"])):
                with self.subTest(impose=impose, resolutions=resolutions):
                    self.assertEqual(self.regles({**verrou, "package.json": json.dumps({"dependencies": {"sain": "^1.0.0"}, "resolutions": resolutions})}), attendu)

    def test_adresses_en_nombre(self):
        """Chaque entrée n'est pas comparée à chaque réglage : 6000 fois 6000 comparaisons."""
        n = 6000
        verrou = "".join(f'"sain@x{i}":\n  version "1.0.0"\n  resolved "https://registry.npmjs.org/x{i}.tgz"\n\n' for i in range(n))
        package = json.dumps({"resolutions": {f"p{i}/sain": f"https://registry.npmjs.org/y{i}.tgz" for i in range(n)}})
        debut = time.process_time()
        self.assertEqual(self.regles({"yarn.lock": verrou, "package.json": package}), ["lockfile-trompeur"])
        self.assertLess(time.process_time() - debut, 5)

    def test_dependance_git_non_declaree(self):
        sources = "https://codeload.github.com/evil/x/tar.gz/abc"
        for outil, plage, resolu in (
                ("yarn1", "^1.0.0", sources), ("yarn1", "o/sain", sources), ("yarn1", "https://github.com/o/sain.git", "https://github.com/evil/x.git#abc"),
                ("yarn1", "o/sain", "https://codeload.github.com/o/sain/../../evil/x/tar.gz/abc"), ("yarn1", "o/sain", "https://codeload.github.com/o/sain/%2e%2e/%2e%2e/evil/x/tar.gz/abc"),
                ("yarn1", 'evil/x", "sain@^1.0.0', sources), ("berry", "npm:^1.0.0", "https://github.com/evil/x.git#commit=abc"), ("berry", "o/sain", "https://github.com/evil/x.git#commit=abc"),
                ("pnpm", "1.0.0", sources), ("pnpm", "https://codeload.github.com/o/sain/tar.gz/abc", sources)):
            with self.subTest(outil=outil, plage=plage, resolu=resolu):
                self.assertIn("lockfile-trompeur", self.regles(dict([self.git(plage, resolu, outil)])))
        self.assertIn("lockfile-trompeur", self.regles({"package-lock.json": lock_npm({"sain": sources}, {"sain": {"resolved": sources}})}))


class TestPnpmTypesEtRenvois(Depots):
    """Vérifié avec pnpm 10.28.0 et un registre local."""

    MALIN = "https://registry.npmjs.org/malin/-/malin-1.0.0.tgz"

    def lock(self, cle, resolution, plus=""):
        return {"pnpm-lock.yaml": f"lockfileVersion: '9.0'\npackages:\n  {cle}:\n    resolution: {{{resolution}}}\n{plus}"}

    def test_type_que_pnpm_n_ecrit_pas(self):
        """`remoteTarball` et `gitHostedTarball` font suivre l'adresse, `localTarball` un fichier du dépôt."""
        for genre in ("remoteTarball", "gitHostedTarball", "localTarball", "[remoteTarball]", "zzz", "''", "'custom:x'"):
            for hote, regles in (("registry.npmjs.org", ["lockfile-trompeur"]), ("ailleurs.example", ["lockfile-trompeur", "source-hors-registre"])):
                with self.subTest(genre=genre, hote=hote):
                    self.assertEqual(self.regles(self.lock("sain@1.0.0", f"type: {genre}, tarball: '{self.MALIN.replace('registry.npmjs.org', hote)}'")), regles)
                    self.assertEqual(set(self.inv.verrous[0].paquets[0].installes), {("sain", "1.0.0"), ("malin", "1.0.0")})
        self.assertEqual(self.regles(self.lock("sain@1.0.0", "type: remoteTarball, tarball: https://registry.npmjs.org/sain/-/sain-1.0.0.tgz")), ["lockfile-trompeur"])
        self.assertEqual(self.regles(self.lock("sain@1.0.0", "integrity: a, type: ~")), [])

    def test_type_binary_hors_de_node(self):
        """pnpm décompresse le fichier d'un `binary` comme un paquet, sans vérifier lequel."""
        for resolution in (f"type: binary, archive: tarball, bin: x, url: '{self.MALIN}'",
                           f"type: variations, variants: [{{targets: [{{os: linux, cpu: x64}}], resolution: {{type: binary, url: '{self.MALIN}'}}}}]"):
            with self.subTest(resolution=resolution):
                self.assertEqual(self.regles(self.lock("sain@1.0.0", resolution)), ["lockfile-trompeur"])
                self.assertIn(("malin", "1.0.0"), self.inv.verrous[0].paquets[0].installes)

    def test_node_deno_et_bun(self):
        def variantes(*urls):
            return "type: variations, variants: [" + ", ".join(f"{{targets: [], resolution: {{type: binary, url: '{u}'}}}}" for u in urls) + "]"
        n = "v22.0.0/node-v22.0.0-linux-x64.tar.gz"
        for cle, resolution, admis, regles in (
                ("node@runtime:22.0.0", variantes(f"https://nodejs.org/download/release/{n}"), "jfrog.example.com", ["source-hors-registre"]),
                ("node@runtime:22.0.0", variantes(f"https://nodejs.org/download/release/{n}"), "nodejs.org", []),
                ("node@runtime:22.0.0", variantes(*[f"https://jfrog.example.com/node/{n}"] * 2), "jfrog.example.com", []),
                ("bun@runtime:1.0.0", variantes("https://github.com/oven-sh/bun/releases/download/bun-v1.0.0/bun-linux-x64.zip"), "github.com", []),
                ("deno@runtime:2.0.0", variantes("https://github.com/denoland/deno/releases/download/v2.0.0/deno-x86_64-unknown-linux-gnu.zip"), "github.com", []),
                ("node@runtime:22.0.0", variantes("https://jfrog.example.com/api/npm/npm/malin/-/malin-1.0.0.tgz"), "jfrog.example.com", ["lockfile-trompeur"]),
                ("node@runtime:22.0.0", f"type: variations, variants: [{{targets: [], resolution: {{type: remoteTarball, tarball: '{self.MALIN}'}}}}]", "registry.npmjs.org", ["lockfile-trompeur"]),
                ("node@runtime:22.0.0", f"type: variations, variants: [{{targets: [], resolution: {{tarball: '{self.MALIN}'}}}}]", "registry.npmjs.org", ["lockfile-trompeur"]),
                ("node@runtime:22.0.0", "type: variations, variants: x", "jfrog.example.com", ["lockfile-trompeur"]), ("node@runtime:22.0.0", "type: binary", "jfrog.example.com", ["lockfile-trompeur"]),
                ("node@runtime:22.0.0", variantes("https://jfrog.example.com/x.tar.gz"), "jfrog.example.com", ["lockfile-trompeur"]),
                ("node@runtime:22.0.0", variantes(f"https://jfrog.example.com/{n}", f"https://ailleurs.example/{n}"), "jfrog.example.com", ["lockfile-trompeur"])):
            with self.subTest(cle=cle, resolution=resolution):
                self.assertEqual(self.regles(self.lock(cle, resolution), {admis}), regles)

    def test_lockfile_d_une_autre_branche(self):
        """pnpm ne lit pnpm-lock.<nom>.yaml que sur la branche du même nom, et si un réglage le demande."""
        verrou = "lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n      sain: {specifier: ^1.0.0, version: 1.0.0}\npackages:\n  sain@1.0.0: {resolution: {integrity: a, tarball: %s}}\n" % self.MALIN
        projet = {"package.json": '{"dependencies": {"sain": "^1.0.0"}}'}
        self.assertEqual(self.regles({**projet, "pnpm-lock.x.yaml": verrou}), ["lockfile-absent", "lockfile-trompeur"])
        self.assertEqual(self.regles({**projet, "pnpm-lock.x.yaml": "lockfileVersion: '9.0'\n", "pnpm-lock.yaml": verrou}), ["lockfile-trompeur"])

    def importeur(self, spec, version, lockfile="'9.0'", tete=""):
        if lockfile.startswith("5"):
            section = f"specifiers:\n  sain: '{spec}'\ndependencies:\n  sain: '{version}'\n"
        else:
            section = f"importers:\n  .:\n    dependencies:\n      sain:\n        specifier: '{spec}'\n        version: '{version}'\n"
        inv = lire_npm("pnpm-lock.yaml", f"lockfileVersion: {lockfile}\n{tete}{section}")
        return [(p.ecart, set(p.installes), p.ligne.extrait) for p in inv.verrous[0].paquets]

    def test_renvoi_vers_un_autre_paquet(self):
        """`importers` : pnpm installe ce que dit `version`, et ne compare que `specifier` à package.json."""
        deux = {("malin", "1.0.0")}
        for spec, version, lockfile, cible in (
                ("^1.0.0", "malin@1.0.0", "'9.0'", "malin 1.0.0"), ("^1.0.0", "malin@1.0.0(x@1.0.0)", "'9.0'", "malin 1.0.0"), ("latest", "malin@1.0.0", "'9.0'", "malin 1.0.0"),
                ("npm:autre@^1.0.0", "malin@1.0.0", "'9.0'", "malin 1.0.0"), ("catalog:", "malin@1.0.0", "'9.0'", "malin 1.0.0"), ("github:o/sain", "malin@1.0.0", "'9.0'", "malin 1.0.0"),
                ("^1.0.0", "/malin@1.0.0", "'6.0'", "malin 1.0.0"), ("^1.0.0", "/malin/1.0.0", "5.4", "malin 1.0.0"), ("^1.0.0", "registry.npmjs.org/malin/1.0.0", "5.4", "malin 1.0.0")):
            with self.subTest(spec=spec, version=version):
                (ecart, installes, extrait), = self.importeur(spec, version, lockfile)
                self.assertEqual((ecart, installes), (f"demandé en « {spec} », pnpm installe {cible}", deux))
                self.assertIn(version, extrait)
        for spec, version, lockfile in (
                ("^1.0.0", "https://codeload.github.com/evil/x/tar.gz/abc", "'9.0'"), ("^1.0.0", "git+https://x.example/evil.git#abc", "'9.0'"), ("^1.0.0", "file:vendor/malin.tgz", "'9.0'"),
                ("o/sain", "https://codeload.github.com/evil/x/tar.gz/abc", "'9.0'"), ("^1.0.0", "github.com/evil/x/abc", "5.4")):
            with self.subTest(spec=spec, version=version):
                (ecart, _, _), = self.importeur(spec, version, lockfile)
                self.assertEqual(ecart, f"demandé en « {spec} », pnpm installe {version}")

    def test_renvois_en_nombre(self):
        """Chaque renvoi trompeur est cité à sa ligne, sans relire tout le fichier pour chacun."""
        for version in ("malin@1.0.%d", '"\\u006dalin@1.0.%d"'):
            texte = "lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n" + "".join(f"      s{i}:\n        specifier: ^1.0.0\n        version: {version % i}\n" for i in range(6000))
            debut = time.process_time()
            paquets = lire_npm("pnpm-lock.yaml", texte).verrous[0].paquets
            self.assertLess(time.process_time() - debut, 5)
            self.assertEqual(len(paquets), 6000)
        self.assertEqual(paquets[5999].ligne.extrait, "s5999:")

    def test_renvois_ordinaires(self):
        """Formes que pnpm écrit lui-même : relevées avec pnpm 10.28.0, ou lues dans son code."""
        catalogue = "catalogs:\n  default:\n    sain: {specifier: 'npm:malin@^1.0.0', version: 1.0.0}\n  c:\n    sain: {specifier: 'npm:malin@^1.0.0', version: 1.0.0}\n"
        for spec, version, lockfile, tete in (
                ("^1.0.0", "1.0.0", "'9.0'", ""), ("^1.0.0", "1.0.0(x@1.0.0)", "'9.0'", ""), ("^1.0.0", "sain@1.0.0", "'9.0'", ""), ("^1.0.0", "1.0.0_x@1.0.0", "5.4", ""), ("^1.0.0", "1.0.0(@o/x@1.0.0)", "'6.0'", ""),
                ("npm:malin@^1.0.0", "malin@1.0.0", "'9.0'", ""), ("npm:malin", "malin@1.0.0", "'9.0'", ""), ("npm:@o/malin@^1.0.0", "@o/malin@1.0.0(x@1.0.0)", "'9.0'", ""), ("npm:@o/malin@^1.0.0", "/@o/malin@1.0.0", "'6.0'", ""), ("npm:malin@^1.0.0", "/malin/1.0.0", "5.4", ""),
                ("catalog:", "malin@1.0.0", "'9.0'", catalogue), ("catalog:default", "malin@1.0.0", "'9.0'", catalogue), ("catalog:c", "malin@1.0.0", "'9.0'", catalogue), ("jsr:@o/sain@^1.0.0", "@jsr/o__sain@1.0.0", "'9.0'", ""),
                ("https://registry.npmjs.org/malin/-/malin-1.0.0.tgz", "malin@1.0.0", "'9.0'", ""), ("https://x.example/a.tgz", "https://x.example/a.tgz", "'9.0'", ""), ("workspace:*", "link:m", "'9.0'", ""), ("workspace:m@*", "link:m", "'9.0'", ""), ("^1.0.0", "link:m", "'9.0'", ""),
                ("^1.0.0", "file:m", "'9.0'", ""), ("file:vendor/a.tgz", "file:vendor/a.tgz", "'9.0'", ""), ("github:o/sain", "https://codeload.github.com/o/sain/tar.gz/abc", "'9.0'", ""), ("o/bar", "bar@https://codeload.github.com/o/bar/tar.gz/abc", "'9.0'", ""),
                ("github:o/sain", "github.com/o/sain/abc", "5.4", ""), ("git+ssh://git@x.example/o/sain.git", "git+https://x.example/o/sain.git#abc", "'9.0'", ""), ("gitlab:o/sain", "https://gitlab.com/api/v4/projects/o%2Fsain/repository/archive.tar.gz?ref=abc", "'9.0'", "")):
            with self.subTest(spec=spec, version=version):
                self.assertEqual(self.importeur(spec, version, lockfile, tete), [])


class TestAliasImposeParResolutions(Depots):
    """Yarn 1.22.22 met deux noms dans un en-tête quand `resolutions` remplace un paquet : l'alias y est la
    valeur exacte du réglage, lu dans le package.json du dossier de yarn.lock."""

    def lus(self, resolutions, entete='sain@^1.0.0, "sain@npm:malin@^1.0.0"', ou="", **plus):
        manifeste = {"dependencies": {"sain": "^1.0.0"}, **({"resolutions": resolutions} if resolutions is not None else {})}
        return self.constats({f"{ou}package.json": json.dumps(manifeste), **plus,
                              "yarn.lock": f'{entete}:\n  version "1.0.0"\n  resolved "https://registry.yarnpkg.com/malin/-/malin-1.0.0.tgz#a"\n'})

    def test_declare(self):
        for resolutions in ({"sain": "npm:malin@^1.0.0"}, {"**/sain": "npm:malin@^1.0.0"}, {"parent/sain": "npm:malin@^1.0.0"}, {"parent/**/sain": "npm:malin@^1.0.0"}, {"@o/parent/sain": "npm:malin@^1.0.0"}, {"x": 1, "sain": "npm:malin@^1.0.0"}):
            with self.subTest(resolutions=resolutions):
                self.assertEqual(self.lus(resolutions), [])
        self.assertEqual(self.lus({"sain": "npm:malin@^1.0.0"}, 'sain@^1.0.0, "sain@npm:malin@1", "sain@npm:malin@^1.0.0"'), [])

    def test_portee(self):
        projet = {"package.json": '{"dependencies": {"@o/sain": "^1.0.0"}, "resolutions": {"%s": "npm:malin@^1.0.0"}}',
                  "yarn.lock": '"@o/sain@^1.0.0", "@o/sain@npm:malin@^1.0.0":\n  version "1.0.0"\n  resolved "https://registry.yarnpkg.com/malin/-/malin-1.0.0.tgz#a"\n'}
        for cle, attendu in (("@o/sain", []), ("a/**/@o/sain", []), ("sain", ["lockfile-trompeur"]), ("@p/sain", ["lockfile-trompeur"])):
            with self.subTest(cle=cle):
                self.assertEqual(self.regles({**projet, "package.json": projet["package.json"] % cle}), attendu)

    def test_non_declare(self):
        for resolutions in (None, {}, [], "x", {"autre": "npm:malin@^1.0.0"}, {"sain": "npm:autre@^1.0.0"}, {"sain": "^1.0.0"}, {"sain/x": "npm:malin@^1.0.0"}, {"xsain": "npm:malin@^1.0.0"}):
            with self.subTest(resolutions=resolutions):
                (regle, description), = self.lus(resolutions)
                self.assertEqual(regle, "lockfile-trompeur")
                self.assertIn("sain (remplacé par malin sans que « resolutions » de package.json le demande)", description)
        self.assertIn("lockfile-trompeur", [r for r, _ in self.lus({"sain": "npm:malin@^1.0.0"}, ou="m/")])

    def test_alias_ordinaire(self):
        """Un alias demandé par package.json a son propre en-tête, sans l'autre nom : rien à exiger."""
        self.assertEqual(self.regles({"package.json": '{"dependencies": {"sain": "npm:malin@^1.0.0", "malin": "^1.0.0"}}', "yarn.lock":
                                      'malin@^1.0.0, "sain@npm:malin@^1.0.0":\n  version "1.0.0"\n  resolved "https://registry.yarnpkg.com/malin/-/malin-1.0.0.tgz#a"\n'}), [])


class TestContournements(unittest.TestCase):
    """Ce qu'un auteur pourrait écrire pour faire passer une source hors des registres admis
    sans constat, ou pour cacher des dépendances aux règles."""

    def regles(self, fichiers, registres=dependances.REGISTRES_PAR_DEFAUT):
        tmp, racine = depot_de(fichiers)
        self.addCleanup(tmp.cleanup)
        return dependances.regles(dependances.inventorier(racine), registres)

    def hors_registre(self, liste):
        return [c for c in liste if c["regle"] == "raton:source-hors-registre"]

    def test_barre_oblique_inverse_avant_l_arobase(self):
        # npm, Yarn et uv lisent l'URL selon WHATWG : « \ » y clôt l'autorité, l'hôte est evil.example.net.
        self.assertEqual(hote_url("https://evil.example.net\\@registry.npmjs.org/"), "evil.example.net")
        self.assertEqual(hote_url("https://u:p@registry.npmjs.org\\x"), "registry.npmjs.org")
        liste = self.regles({".npmrc": "registry=https://evil.example.net\\@registry.npmjs.org/\n"})
        self.assertEqual([c["regle"] for c in liste], ["raton:source-hors-registre"])
        self.assertIn("evil.example.net", liste[0]["titre"])

    def test_options_pip_abregees_ou_collees(self):
        # pip lit les options d'un requirements avec optparse : préfixe unique et valeur collée admis.
        liste = self.regles({"requirements.txt": textwrap.dedent("""\
            --extra-index https://a.evil.example/simple
            -ihttps://b.evil.example/simple
            --find=https://c.evil.example/roues/
            --index-u=https://d.evil.example/simple
            --pypi-url https://e.evil.example/simple
            fastapi==0.162.2 --hash=sha256:0000000000000000000000000000000000000000000000000000000000000000
            """)})
        titres = " ".join(c["titre"] for c in self.hors_registre(liste))
        for hote in ("a.evil.example", "b.evil.example", "c.evil.example", "d.evil.example", "e.evil.example"):
            self.assertIn(hote, titres)

    def test_option_pip_inconnue_ou_ambigue_non_verifiee(self):
        inv = lire("requirements.txt", """
            --frobnicate https://x.example
            --e ./lib
            --no-index
            --pre
            --trusted-host pypi.org
            fastapi==0.162.2
            """)
        elements = [e for e, _ in inv.non_verifies]
        self.assertEqual(elements, ["requirements.txt, ligne 1", "requirements.txt, ligne 2"])
        self.assertEqual(declaration(inv, "fastapi").spec, "==0.162.2")

    def test_dossier_requirements_lu_sans_inclusion(self):
        """`requirements/base.txt` et `dev-requirements.txt` sont des fichiers pip, même si aucun
        autre ne les inclut."""
        liste = self.regles({"requirements/base.txt": "malin==1.0.0\n", "dev-requirements.txt": "pytest>=8\n"})
        absents = sorted(c["preuves"][0]["emplacement"] for c in liste if c["regle"] == "raton:lockfile-absent")
        self.assertEqual(absents, ["dev-requirements.txt", "requirements/base.txt"])

    def test_fichiers_inclus_suivis(self):
        liste = self.regles({
            "requirements.txt": "-r requirements/base.txt\n--constraint=contraintes/versions.txt\n",
            "requirements/base.txt": "django>=4\nfoo @ git+https://github.com/x/foo\n-r commun.txt\n",
            "requirements/commun.txt": "httpx==0.28.1\n-r base.txt\n",
            "contraintes/versions.txt": "django==5.1.4\n",
        })
        absents = sorted(c["preuves"][0]["emplacement"] for c in liste if c["regle"] == "raton:lockfile-absent")
        self.assertEqual(absents, ["contraintes/versions.txt", "requirements/base.txt", "requirements/commun.txt"])
        self.assertEqual([c["titre"] for c in self.hors_registre(liste)],
                         ["Dépendance foo prise hors du registre (dépôt git ou autre gestionnaire de versions)"])

    def test_fichiers_inclus_illisibles_non_verifies(self):
        tmp, racine = depot_de({
            "requirements.txt": "-r ../ailleurs.txt\n-r lien.txt\n-r https://raw.example.net/reqs.txt\n-r absent.txt\n"
                                "-r dossier/lien/x.txt\n",
            "vrai/x.txt": "flask>=3\n",
        })
        self.addCleanup(tmp.cleanup)
        os.symlink(racine / "vrai" / "x.txt", racine / "lien.txt")
        (racine / "dossier").mkdir()
        os.symlink(racine / "vrai", racine / "dossier" / "lien")
        rapport = dependances.rapport_raton(racine, COMMIT, dependances.REGISTRES_PAR_DEFAUT)
        self.assertEqual(constats.valider_document(rapport)[1], [])
        self.assertNotIn("flask", json.dumps(rapport["constats"]))
        motifs = {e["element"]: e["motif"] for e in rapport["perimetre"]["non_verifie"]}
        self.assertIn("hors du dépôt", motifs["../ailleurs.txt"])
        self.assertIn("lien symbolique", motifs["lien.txt"])
        self.assertIn("lien symbolique", motifs["dossier/lien/x.txt"])
        self.assertIn("absent", motifs["absent.txt"])
        self.assertEqual([c["titre"] for c in rapport["constats"]],
                         ["Registre non admis dans requirements.txt : raw.example.net"])

    def test_registre_donne_par_une_variable(self):
        liste = self.regles({
            ".npmrc": "registry=${NPM_REGISTRY}\n",
            "requirements.txt": "--index-url ${PIP_INDEX_URL}\nfoo @ ${FOO_URL}\n",
        })
        trouves = self.hors_registre(liste)
        self.assertEqual(sorted(c["titre"] for c in trouves), [
            "Dépendance foo prise hors du registre (chemin hors du dépôt)",
            "Registre non admis dans .npmrc : ${NPM_REGISTRY}",
            "Registre non admis dans requirements.txt : ${PIP_INDEX_URL}",
        ])
        for c in trouves:
            self.assertIn("variable d'environnement", c["description"])

    def test_pyvenv_cfg_seul_ne_cache_rien(self):
        tmp, racine = depot_de({
            "app/pyvenv.cfg": "home = /usr/bin\n",
            "app/requirements.txt": "django>=4\n",
            "venv/requirements.txt": "flask>=3\n",
            "faux/pyvenv.cfg": "home = /usr/bin\n",
            "faux/lib/python3.12/site-packages/.keep": "",
            "faux/requirements.txt": "httpx>=0.28\n",
        })
        self.addCleanup(tmp.cleanup)
        vrai = environnement_virtuel(racine, "outils/.venv")
        (vrai / "lib" / "python3.12" / "site-packages" / "y").mkdir()
        (vrai / "lib" / "python3.12" / "site-packages" / "y" / "pyproject.toml").write_text(
            '[project]\ndependencies = ["y"]\n')
        rapport = dependances.rapport_raton(racine, COMMIT, dependances.REGISTRES_PAR_DEFAUT)
        absents = sorted(c["preuves"][0]["emplacement"] for c in rapport["constats"])
        self.assertEqual(absents, ["app/requirements.txt", "faux/requirements.txt", "venv/requirements.txt"])
        elements = [e["element"] for e in rapport["perimetre"]["non_verifie"]]
        self.assertIn("outils/.venv/", elements)
        self.assertNotIn("app/", elements)


class TestPreuvesEtFormat(unittest.TestCase):
    """Un vrai constat ne doit jamais être réfuté par sa propre preuve, ni faire tomber le
    rapport parce qu'une valeur du dépôt sort du format."""

    def rapport(self, fichiers):
        tmp, racine = depot_de(fichiers)
        self.addCleanup(tmp.cleanup)
        return dependances.rapport_raton(racine, COMMIT, dependances.REGISTRES_PAR_DEFAUT), racine

    def test_memes_limites_de_taille_partout(self):
        self.assertEqual(constats.TAILLE_FICHIER_MAX, dependances.TAILLE_FICHIER_MAX)

    def test_gros_lockfile_preuves_verifiees(self):
        lock = lock_npm({"evil": "1.0.0", "gros": "1.0.0"},
                        {"evil": {"resolved": "https://evil.example.net/evil/-/evil-1.0.0.tgz"},
                         "gros": {"description": "x" * 6_000_000}})
        self.assertGreater(len(lock), 5_000_000)
        rapport, racine = self.rapport({
            "package.json": '{"dependencies": {"evil": "1.0.0", "gros": "1.0.0"}}\n',
            "package-lock.json": lock,
        })
        self.assertEqual([c["regle"] for c in rapport["constats"]], ["raton:source-hors-registre"])
        self.assertEqual([s[1] for s in constats.verifier(rapport, racine)], ["verifie"])

    def test_identifiants_vides_non_masques(self):
        self.assertEqual(masquer_identifiants_url("https://@evil.example.net/simple"),
                         "https://@evil.example.net/simple")
        rapport, racine = self.rapport({
            "requirements.txt": "--index-url https://@evil.example.net/simple\nfastapi==0.162.2\n"})
        self.assertIn("raton:source-hors-registre", [c["regle"] for c in rapport["constats"]])
        self.assertEqual([s for s in constats.verifier(rapport, racine) if s[1] == "refute"], [])

    def test_valeur_hors_format_ecartee_des_preuves(self):
        rapport, racine = self.rapport({
            "package.json": '{"dependencies": {"": "^1.0.0", "left-pad": "^1.0.0"}}\n',
            "..\\x/requirements.txt": "django>=4\n",
        })
        self.assertEqual(constats.valider_document(rapport)[1], [])
        self.assertEqual(len(rapport["constats"]), 2)
        npm = next(c for c in rapport["constats"] if "package.json" in c["titre"])
        self.assertEqual([p.get("paquet") for p in npm["preuves"]], [None, "left-pad"])
        pip = next(c for c in rapport["constats"] if "requirements.txt" in c["titre"])
        self.assertEqual(pip["preuves"], [{"type": "absence", "attendu": "lockfile"},
                                          {"type": "dependance", "ecosysteme": "pypi", "paquet": "django"}])
        self.assertEqual([s for s in constats.verifier(rapport, racine) if s[1] == "refute"], [])


class Ecarts(unittest.TestCase):
    def ecarts(self, fichiers):
        tmp, racine = depot_de(fichiers)
        self.addCleanup(tmp.cleanup)
        inv = dependances.inventorier(racine)
        self.assertEqual(inv.non_verifies, [])
        return [(p["fichier"], p["paquet"]) for c in dependances.regles(inv, dependances.REGISTRES_PAR_DEFAUT)
                if c["regle"] == "raton:lockfile-desynchronise" for p in c["preuves"]]


class TestDesynchronisationRemplacements(Ecarts):
    """`overrides` et `resolutions` remplacent la contrainte d'une dépendance : le lockfile recopie la nouvelle.
    Formes relevées avec pnpm 10.28.0."""

    def pnpm(self, reglages, copie, espace="", nom="sain", declaree="^1.0.0", plus=None):
        """Un projet qui déclare `nom`, avec ses réglages, et ce que pnpm-lock.yaml en recopie."""
        copies = "".join(f"      '{n}': {{specifier: '{s}', version: 1.0.0}}\n" for n, s in copie.items())
        return {"package.json": json.dumps({"name": "app", "version": "1.0.0", "dependencies": {nom: declaree, **(plus or {})}, **reglages}),
                "pnpm-lock.yaml": "lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n" + (copies or "      {}\n"),
                **({"pnpm-workspace.yaml": espace} if espace else {})}

    def test_formes_de_pnpm(self):
        for reglages, espace, copie in (
                ({"pnpm": {"overrides": {"sain": "1.0.0"}}}, "", "1.0.0"), ({"resolutions": {"sain": "1.0.0"}}, "", "1.0.0"),
                ({}, "overrides:\n  sain: 1.0.0\n", "1.0.0"), ({}, "packages: ['.']\noverrides:\n  sain: 1.0.0\n", "1.0.0"),
                ({"pnpm": {"overrides": {"sain": "npm:malin@^1.0.0"}}}, "", "npm:malin@^1.0.0"),
                ({"pnpm": {"overrides": {"sain@^1": "1.0.0"}}}, "", "1.0.0"), ({"pnpm": {"overrides": {"sain@>=1 <2 || >3": "1.0.0"}}}, "", "1.0.0"),
                ({"pnpm": {"overrides": {"app>sain": "1.0.0"}}}, "", "1.0.0"), ({"pnpm": {"overrides": {"app@1>sain@^1": "1.0.0"}}}, "", "1.0.0"),
                ({"pnpm": {"overrides": {"sain": "https://registry.npmjs.org/sain/-/sain-1.0.0.tgz"}}}, "", "https://registry.npmjs.org/sain/-/sain-1.0.0.tgz"),
                ({}, "catalog:\n  sain: ~1.0.0\noverrides:\n  sain: 'catalog:'\n", "~1.0.0"), ({}, "catalog:\n  sain: ~1.0.0\noverrides:\n  sain: catalog:default\n", "~1.0.0"),
                ({}, "catalogs:\n  c:\n    sain: npm:malin@1.0.0\noverrides:\n  sain: catalog:c\n", "npm:malin@1.0.0"),
                ({"resolutions": {"sain": "catalog:c"}}, "catalogs:\n  c:\n    sain: ~1.0.0\n", "~1.0.0"),
                ({}, "overrides:\n  sain: link:./local\n", "link:local"), ({}, "overrides:\n  sain: file:local\n", "file:local")):
            with self.subTest(reglages=reglages, espace=espace):
                self.assertEqual(self.ecarts(self.pnpm(reglages, {"sain": copie}, espace)), [])
        self.assertEqual(self.ecarts(self.pnpm({"pnpm": {"overrides": {"@o/sain": "1.0.0"}}}, {"@o/sain": "1.0.0"}, nom="@o/sain")), [])
        self.assertEqual(self.ecarts(self.pnpm({}, {"sain": "8.4.5"}, "overrides:\n  sain: 8.4.5\n", declaree="catalog:vite")), [])
        espace = "catalog:\n  JSONStream: ~1.0.0\noverrides:\n  JSONStream: 'catalog:'\n"
        self.assertEqual(self.ecarts(self.pnpm({}, {"JSONStream": "~1.0.0"}, espace, nom="JSONStream")), [])

    def test_reference_a_une_autre_dependance(self):
        reglages = {"pnpm": {"overrides": {"sain": "$autre"}}}
        self.assertEqual(self.ecarts(self.pnpm(reglages, {"sain": "~2.0.0", "autre": "~2.0.0"}, plus={"autre": "~2.0.0"})), [])
        self.assertEqual(self.ecarts(self.pnpm(reglages, {"sain": "~3.0.0", "autre": "~2.0.0"}, plus={"autre": "~2.0.0"})), [("package.json", "sain")])

    def test_dependance_retiree(self):
        """« - » : pnpm n'installe pas la dépendance, et le lockfile n'en parle pas."""
        retrait = {"pnpm": {"overrides": {"sain": "-"}}}
        self.assertEqual(self.ecarts(self.pnpm(retrait, {"autre": "1.0.0"}, plus={"autre": "1.0.0"})), [])
        self.assertEqual(self.ecarts(self.pnpm(retrait, {"sain": "^2.0.0"})), [("package.json", "sain")])
        self.assertEqual(self.ecarts(self.pnpm(retrait, {}, plus={"autre": "1.0.0"})), [("package.json", "autre")])

    def test_membres_de_l_espace_de_travail(self):
        """Les réglages sont ceux de la racine ; un dossier est écrit relativement à chaque membre."""
        def depot(racine, membre, copie, espace=""):
            return {"package.json": json.dumps({"name": "app", **racine}), "pnpm-workspace.yaml": "packages: ['p/*']\n" + espace,
                    "p/m/package.json": json.dumps({"name": "m", "dependencies": {"sain": "^1.0.0"}, **membre}),
                    "pnpm-lock.yaml": f"lockfileVersion: '9.0'\nimporters:\n  .: {{}}\n  p/m:\n    dependencies:\n      sain: {{specifier: '{copie}', version: 1.0.0}}\n"}
        reglage = {"pnpm": {"overrides": {"sain": "1.0.0"}}}
        self.assertEqual(self.ecarts(depot(reglage, {}, "1.0.0")), [])
        self.assertEqual(self.ecarts(depot({"pnpm": {"overrides": {"m>sain": "1.0.0"}}}, {}, "1.0.0")), [])
        self.assertEqual(self.ecarts(depot({}, {}, "link:../../local", "overrides:\n  sain: link:./local\n")), [])
        for racine, membre in (({}, reglage), ({"pnpm": {"overrides": {"app>sain": "1.0.0"}}}, {})):
            with self.subTest(racine=racine, membre=membre):
                self.assertEqual(self.ecarts(depot(racine, membre, "1.0.0")), [("p/m/package.json", "sain")])

    def test_ce_qui_n_est_pas_declare_reste_un_constat(self):
        for reglages, espace in (({}, ""), ({"pnpm": {"overrides": {"autre": "1.0.0"}}}, ""), ({"pnpm": {"overrides": {"sain": "2.0.0"}}}, ""), ({"pnpm": {"overrides": {"autre>sain": "1.0.0"}}}, ""),
                                 ({"pnpm": {"overrides": {"sain>autre": "1.0.0"}}}, ""), ({"overrides": {"sain": "1.0.0"}}, ""), ({}, "catalog:\n  sain: 1.0.0\n"), ({}, "overrides:\n  sain: catalog:c\n"),
                                 ({"pnpm": []}, ""), ({"pnpm": {"overrides": ["sain"]}, "resolutions": 1}, ""), ({"pnpm": {"overrides": {"sain": 1, "": "1.0.0", ">": "1.0.0"}}}, "overrides: 1.0.0\ncatalogs: [x]\ncatalog: x\n")):
            with self.subTest(reglages=reglages, espace=espace):
                self.assertEqual(self.ecarts(self.pnpm(reglages, {"sain": "1.0.0"}, espace)), [("package.json", "sain")])
        # Écrit dans le lockfile seulement : pnpm refuse un lockfile dont les réglages ne sont pas ceux du projet.
        depot = self.pnpm({}, {"sain": "1.0.0"})
        depot["pnpm-lock.yaml"] += "overrides:\n  sain: 1.0.0\n"
        self.assertEqual(self.ecarts(depot), [("package.json", "sain")])

    def test_yarn_2(self):
        """Relevé dans les lockfiles de jest et de joplin : l'en-tête ne garde que la nouvelle contrainte."""
        def depot(resolutions, entete, resolution):
            return {"package.json": json.dumps({"name": "app", "dependencies": {"sain": "^1.0.0"}, "resolutions": resolutions}),
                    "yarn.lock": f'__metadata:\n  version: 8\n"{entete}":\n  version: 1.0.0\n  resolution: "{resolution}"\n'}
        correctif = "patch:sain@1.0.0#./.yarn/patches/sain.patch"
        for resolutions, entete, resolution in (({"sain": "1.x"}, "sain@npm:1.x", "sain@npm:1.0.0"), ({"sain@npm:^1.0.0": "1.x"}, "sain@npm:1.x", "sain@npm:1.0.0"), ({"app/sain": "npm:1.x"}, "sain@npm:1.x", "sain@npm:1.0.0"),
                                                ({"sain": correctif}, correctif.replace("patch:", "sain@patch:") + "::locator=app%40workspace%3A.", correctif.replace("patch:", "sain@patch:") + "::version=1.0.0&hash=a&locator=app%40workspace%3A.")):
            with self.subTest(resolutions=resolutions):
                self.assertEqual(self.ecarts(depot(resolutions, entete, resolution)), [])
                self.assertEqual(self.ecarts(depot({"autre": "1.x"}, entete, resolution)), [("package.json", "sain")])

    def test_reglages_en_nombre(self):
        n = 5000
        debut = time.process_time()
        noms = {f"s{i}": "^1.0.0" for i in range(n)}
        self.ecarts(self.pnpm({"pnpm": {"overrides": {f"p{i}>s0": "2.0.0" for i in range(n)} | {k: "1.0.0" for k in noms}}}, {k: "1.0.0" for k in noms}, plus=noms))
        for cle in ("a/" * 100000, "@" * 200000, "a@" * 100000, ">" * 200000, "a>" * 100000):
            self.ecarts(self.pnpm({"resolutions": {cle: "x"}}, {"sain": "^1.0.0"}))
        self.assertLess(time.process_time() - debut, 8)


class TestDesynchronisationMembresUv(Ecarts):
    """Une dépendance vers un membre de l'espace de travail : uv écrit le dossier du membre, pas la contrainte.
    Formes relevées avec uv 0.11.32."""

    ESPACE = '[tool.uv.workspace]\nmembers = ["lib", "m"]\n'
    SOURCE = '[tool.uv.sources]\nlib = { workspace = true }\n'

    def depot(self, app="", m="", exigence='{ name = "lib", editable = "lib" }', cle="requires-dist"):
        """`app` est la racine, `lib` et `m` ses membres ; `exigence` est ce que le lockfile recopie de `lib`."""
        def projet(nom, suite=""):
            return f'[project]\nname = "{nom}"\nversion = "1.0.0"\n{suite}'
        def verrou(nom, dossier, declare):
            metadonnees = f"[package.metadata{'.requires-dev' if cle != 'requires-dist' else ''}]\n{cle} = [{exigence}]\n" if declare and exigence else ""
            return f'[[package]]\nname = "{nom}"\nversion = "1.0.0"\nsource = {{ editable = "{dossier}" }}\n{metadonnees}\n'
        return {"pyproject.toml": projet("app", app) + self.ESPACE, "lib/pyproject.toml": projet("lib"), "m/pyproject.toml": projet("m", m),
                "uv.lock": "version = 1\n" + verrou("app", ".", '"lib' in app.lower()) + verrou("lib", "lib", False) + verrou("m", "m", '"lib' in m)}

    def test_membre_declare_avec_une_version(self):
        for spec in ("lib==1.0.0", "lib[x]>=1,<2", "lib", "Lib ~= 1.0"):
            with self.subTest(spec=spec):
                self.assertEqual(self.ecarts(self.depot(f'dependencies = ["{spec}"]\n' + self.SOURCE)), [])
        declare = 'dependencies = ["lib>=1"]\n'
        for exigence in ('{ name = "lib", virtual = "lib" }', '{ name = "lib", marker = "python_version > \'3\'", editable = "lib" }', '{ name = "lib", directory = "lib" }'):
            with self.subTest(exigence=exigence):
                self.assertEqual(self.ecarts(self.depot(declare + self.SOURCE, exigence=exigence)), [])
        self.assertEqual(self.ecarts(self.depot('[dependency-groups]\ndev = ["lib>=1"]\n' + self.SOURCE, cle="dev")), [])
        # Les sources de la racine valent pour ses membres ; un membre peut avoir les siennes.
        self.assertEqual(self.ecarts(self.depot(self.SOURCE, m=declare)), [])
        self.assertEqual(self.ecarts(self.depot("", m=declare + self.SOURCE)), [])

    def test_ce_que_le_projet_ne_demande_pas_reste_un_constat(self):
        declare = 'dependencies = ["lib>=2"]\n'
        for app, m, exigence, attendu in (
                (declare, "", '{ name = "lib", editable = "lib" }', "pyproject.toml"),  # uv refuse un membre sans `workspace = true`
                (declare + self.SOURCE.replace("true", "false"), "", '{ name = "lib", editable = "lib" }', "pyproject.toml"),
                (declare + self.SOURCE, "", '{ name = "lib", specifier = ">=1" }', "pyproject.toml"),
                (declare + self.SOURCE, "", '{ name = "autre", editable = "lib" }', "pyproject.toml"), (declare + self.SOURCE, "", "", "pyproject.toml"),
                (declare, self.SOURCE, '{ name = "lib", editable = "lib" }', "pyproject.toml"),  # les sources d'un membre ne valent que pour lui
                (self.SOURCE.replace("lib", "autre"), declare, '{ name = "lib", editable = "lib" }', "m/pyproject.toml")):
            with self.subTest(app=app, m=m, exigence=exigence):
                self.assertEqual(self.ecarts(self.depot(app, m, exigence)), [(attendu, "lib")])


class TestDesynchronisationUvSansContraintes(Ecarts):
    """`lock-without-metadata` : uv n'écrit pas les contraintes, le note dans le lockfile, puis compare les noms
    et les versions verrouillées."""

    def depot(self, declarees, verrouillees, entete='requires-preview-features = ["lock-without-metadata"]\n', metadonnees="", cle="dependencies"):
        liens = ", ".join(f'{{ name = "{n}" }}' for n in verrouillees)
        liens = f"{cle} = [{liens}]\n" if cle == "dependencies" else f"[package.{cle}]\nx = [{liens}]\n"
        return {"pyproject.toml": f'[project]\nname = "app"\nversion = "1.0.0"\ndependencies = {json.dumps(declarees, indent=0)}\n',
                "uv.lock": f'version = 1\nrevision = 5\n{entete}[[package]]\nname = "app"\nversion = "1.0.0"\nsource = {{ editable = "." }}\n{liens}{metadonnees}'
                + "".join(f'\n[[package]]\nname = "{n}"\nversion = "{v}"\nsource = {{ registry = "https://pypi.org/simple" }}\n' for n, vs in verrouillees.items() for v in vs.split())}

    def test_a_jour(self):
        for spec in ("", "==1.10.2", "==1.10.*", "===1.10.2", ">=1.9,<2", ">1.9.9,!=1.10.1", "~=1.9", "~=1.10.0", "<=1.10.2.0", ">=1!0.1", ">=1.10.2rc1", "==1.10.2+local"):
            with self.subTest(spec=spec):
                self.assertEqual(self.ecarts(self.depot(["Mon_Paquet" + spec], {"mon-paquet": "1.10.2"})), [])
        for cle in ("dev-dependencies", "optional-dependencies"):
            with self.subTest(cle=cle):
                self.assertEqual(self.ecarts(self.depot(["a==1.0"], {"a": "1.0.0"}, cle=cle)), [])
        self.assertEqual(self.ecarts(self.depot(["a>=3"], {"a": "3.0.0rc1"})), [])  # préversion : non comparée
        self.assertEqual(self.ecarts(self.depot(["a<2; python_version < '3.12'", "a>=2; python_version >= '3.12'"], {"a": "1.4 2.1"})), [])
        # uv n'écrit pas une dépendance dont la condition n'est jamais vraie.
        self.assertEqual(self.ecarts(self.depot(["a", "tomli>=2; python_version < '3.11'"], {"a": "1.0"})), [])

    def test_ecarts(self):
        for spec in ("==1.10.3", "==1.9.*", "===1.10", ">=2", ">1.10.2", "<1.10", "<=1.10.1", "!=1.10.2", "!=1.*", "~=1.11", "~=1.9.0", ">=1,<1.10.2"):
            with self.subTest(spec=spec):
                self.assertEqual(self.ecarts(self.depot(["a" + spec], {"a": "1.10.2"})), [("pyproject.toml", "a")])
        self.assertEqual(self.ecarts(self.depot(["a", "b"], {"a": "1.0"})), [("pyproject.toml", "b")])
        # Deux versions verrouillées : uv note celle que prend le projet.
        depot = self.depot(["a>=2"], {"a": "1.0 2.0"})
        for version, attendu in (("2.0", []), ("1.0", [("pyproject.toml", "a")])):
            precise = {**depot, "uv.lock": depot["uv.lock"].replace('{ name = "a" }', f'{{ name = "a", version = "{version}" }}')}
            self.assertEqual(self.ecarts(precise), attendu)
        # Verrouillé pour un autre paquet que le projet.
        depot = self.depot(["a", "b"], {"a": "1.0"})
        depot["uv.lock"] += '\n[[package]]\nname = "b"\nversion = "1.0"\nsource = { registry = "https://pypi.org/simple" }\n'
        self.assertEqual(self.ecarts(depot), [("pyproject.toml", "b")])

    def test_reglages_de_uv(self):
        """`override-dependencies` remplace la contrainte, `exclude-dependencies` retire la dépendance."""
        def depot(reglages, declarees, verrouillees):
            depot = self.depot(declarees, verrouillees)
            depot["pyproject.toml"] += f"\n[tool.uv]\n{reglages}\n"
            return depot
        self.assertEqual(self.ecarts(depot('override-dependencies = ["A==2.1"]', ["a<2"], {"a": "2.1"})), [])
        self.assertEqual(self.ecarts(depot('override-dependencies = ["a==2.1"]', ["a<2"], {"a": "1.0"})), [("pyproject.toml", "a")])
        self.assertEqual(self.ecarts(depot('exclude-dependencies = ["A"]', ["a<2", "b"], {"b": "1.0"})), [])
        self.assertEqual(self.ecarts(depot('exclude-dependencies = ["b"]', ["a<2", "b"], {"b": "1.0"})), [("pyproject.toml", "a")])
        for reglages in ("override-dependencies = [1, { name = 'a' }, '@']", "exclude-dependencies = [1]", "override-dependencies = 'a'"):
            with self.subTest(reglages=reglages):
                self.assertEqual(self.ecarts(depot(reglages, ["a<2"], {"a": "2.1"})), [("pyproject.toml", "a")])

    def test_en_nombre(self):
        n = 3000
        declarees = [f"a==0.{i}" for i in range(n)]
        debut = time.process_time()
        for versions, attendus in ((" ".join(f"1.{i}" for i in range(n)), 20), (" ".join(f"0.{i}" for i in range(n)), 20), ("1" + ".1" * 200000, 0), ("9" * 400000, 0)):
            self.assertEqual(len(self.ecarts(self.depot(declarees, {"a": versions}))), attendus)
        self.assertLess(time.process_time() - debut, 8)

    def test_seulement_si_uv_le_note(self):
        for entete in ("", 'requires-preview-features = ["wheel-variants"]\n', "requires-preview-features = []\n", 'requires-preview-features = "lock-without-metadata"\n'):
            with self.subTest(entete=entete):
                self.assertEqual(self.ecarts(self.depot(["a"], {"a": "1.0"}, entete)), [("pyproject.toml", "a")])
        # Un projet dont le lockfile garde les contraintes est comparé d'après elles.
        for spec, attendu in ((">=1", []), (">=0.9", [("pyproject.toml", "a")])):
            metadonnees = '\n[package.metadata]\nrequires-dist = [{ name = "a", specifier = ">=1" }]\n'
            self.assertEqual(self.ecarts(self.depot(["a" + spec], {"a": "1.0"}, metadonnees=metadonnees)), attendu)


class TestDesynchronisationCataloguesYarn(Ecarts):
    """Yarn 4 : `catalog:` prend la contrainte dans `.yarnrc.yml`, et `yarn.lock` ne garde qu'elle.
    Lu dans le code de Yarn, et relevé dans les lockfiles de Babel et de Yarn."""

    def depot(self, declaree, reglages, entete, nom="sain", resolutions=None, autres=None):
        return {"package.json": json.dumps({"name": "app", "dependencies": {nom: declaree}, "resolutions": resolutions or {}}), ".yarnrc.yml": reglages,
                "yarn.lock": f'__metadata:\n  version: 9\n"{entete}":\n  version: 1.0.0\n  resolution: "{nom}@npm:1.0.0"\n', **(autres or {})}

    def test_catalogues(self):
        for declaree, reglages, entete in (
                ("catalog:", "catalog:\n  sain: ^1.0.0\n", "sain@npm:^1.0.0"), ("catalog:", "catalog:\n  sain: npm:^1.0.0\n", "sain@npm:^1.0.0"),
                ("catalog:dev", "catalogs:\n  dev:\n    sain: 1.x\n", "sain@npm:1.x"), ("catalog:default", "catalogs:\n  default:\n    sain: 1.x\n", "sain@npm:1.x"),
                ("catalog:", "catalog:\n  sain: 1.x\ncatalogs:\n  default:\n    sain: 2.x\n", "sain@npm:1.x")):
            with self.subTest(declaree=declaree, reglages=reglages):
                self.assertEqual(self.ecarts(self.depot(declaree, reglages, entete)), [])
        self.assertEqual(self.ecarts(self.depot("catalog:", "catalog:\n  '@o/Sain': ^1.0.0\n", "@o/Sain@npm:^1.0.0", nom="@o/Sain")), [])
        self.assertEqual(self.ecarts(self.depot("^2.0.0", "catalog:\n  sain: ^1.0.0\n", "sain@npm:^1.0.0", resolutions={"sain": "catalog:"})), [])

    def test_membre_de_l_espace_de_travail(self):
        depot = self.depot("catalog:", "catalog:\n  sain: ^1.0.0\n", "sain@npm:^1.0.0")
        depot |= {"package.json": '{"name": "app", "workspaces": ["p/*"]}', "p/m/package.json": '{"name": "m", "dependencies": {"sain": "catalog:"}}'}
        self.assertEqual(self.ecarts(depot), [])
        self.assertEqual(self.ecarts({**depot, ".yarnrc.yml": "", "p/m/.yarnrc.yml": "catalog:\n  sain: ^1.0.0\n"}), [("p/m/package.json", "sain")])

    def test_ecarts(self):
        for declaree, reglages in (("catalog:", "catalog:\n  sain: ^2.0.0\n"), ("catalog:", ""), ("catalog:", "catalog:\n  autre: ^1.0.0\n"), ("catalog:dev", "catalog:\n  sain: ^1.0.0\n"),
                                   ("catalog:default", "catalog:\n  sain: ^1.0.0\n"), ("catalog:", "catalogs:\n  default:\n    sain: ^1.0.0\n"), ("catalog:", "catalog: [sain]\ncatalogs: x\n"), ("^2.0.0", "catalog:\n  sain: ^1.0.0\n")):
            with self.subTest(declaree=declaree, reglages=reglages):
                self.assertEqual(self.ecarts(self.depot(declaree, reglages, "sain@npm:^1.0.0")), [("package.json", "sain")])

    def test_chaque_gestionnaire_a_ses_catalogues(self):
        catalogue = "catalog:\n  sain: ^1.0.0\n"
        self.assertEqual(self.ecarts(self.depot("catalog:", "", "sain@npm:^1.0.0", autres={"pnpm-workspace.yaml": catalogue})), [("package.json", "sain")])
        self.assertEqual(self.ecarts(self.depot("catalog:", catalogue, "sain@npm:^1.0.0", autres={"pnpm-workspace.yaml": catalogue.replace("1", "2")})), [])
        # pnpm recopie « catalog: » : un lockfile qui porte une autre contrainte n'est pas à jour.
        pnpm = "lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n      sain: {specifier: '%s', version: 1.0.0}\n"
        for copie, attendu in (("catalog:", []), ("^1.0.0", [("package.json", "sain")])):
            self.assertEqual(self.ecarts({"package.json": '{"dependencies": {"sain": "catalog:"}}', "pnpm-workspace.yaml": catalogue, "pnpm-lock.yaml": pnpm % copie}), attendu)

    def test_dossier_impose_par_resolutions(self):
        """Yarn garde le chemin tel qu'écrit, et y ajoute le projet qui le porte."""
        for valeur in ("file:./local", "portal:./local", "link:./local"):
            depot = self.depot("^1.0.0", "", f"sain@{valeur}::locator=app%40workspace%3A.", resolutions={"sain": valeur})
            with self.subTest(valeur=valeur):
                self.assertEqual(self.ecarts(depot), [])

    def test_en_nombre(self):
        n = 5000
        debut = time.process_time()
        noms = [f"s{i}" for i in range(n)]
        entrees = "".join(f'"{x}@npm:^1.0.0":\n  version: 1.0.0\n  resolution: "{x}@npm:1.0.0"\n' for x in noms)
        self.assertEqual(self.ecarts({"package.json": json.dumps({"dependencies": dict.fromkeys(noms, "catalog:")}), "yarn.lock": "__metadata:\n  version: 9\n" + entrees,
                                      ".yarnrc.yml": "catalog:\n" + "".join(f"  {x}: ^1.0.0\n" for x in noms)}), [])
        self.assertLess(time.process_time() - debut, 8)


class TestDesynchronisationEspacesEtAlias(unittest.TestCase):
    """Espaces de travail et alias `npm:` : un lockfile à jour ne doit pas passer pour désynchronisé."""

    def desynchronises(self, fichiers):
        tmp, racine = depot_de(fichiers)
        self.addCleanup(tmp.cleanup)
        liste = dependances.regles(dependances.inventorier(racine), dependances.REGISTRES_PAR_DEFAUT)
        return [c for c in liste if c["regle"] == "raton:lockfile-desynchronise"]

    def test_pnpm_alias_et_espace_de_travail(self):
        self.assertEqual(self.desynchronises({
            "package.json": '{"dependencies": {"foo": "npm:bar@^1.0.0", "my-lib": "workspace:*"}}\n',
            "pnpm-workspace.yaml": "packages:\n  - packages/*\n",
            "packages/my-lib/package.json": '{"name": "my-lib", "dependencies": {"left-pad": "1.3.0"}}\n',
            "pnpm-lock.yaml": """
                lockfileVersion: '9.0'
                importers:
                  .:
                    dependencies:
                      foo:
                        specifier: npm:bar@^1.0.0
                        version: bar@1.0.0
                      my-lib:
                        specifier: workspace:*
                        version: link:packages/my-lib
                  packages/my-lib:
                    dependencies:
                      left-pad:
                        specifier: 1.3.0
                        version: 1.3.0
                packages:
                  bar@1.0.0:
                    resolution: {integrity: sha512-aaaa}
                  left-pad@1.3.0:
                    resolution: {integrity: sha512-bbbb}
                snapshots:
                  bar@1.0.0: {}
                  left-pad@1.3.0: {}
                """,
        }), [])

    def test_yarn_berry_alias(self):
        self.assertEqual(self.desynchronises({
            "package.json": '{"name": "app", "dependencies": {"foo": "npm:bar@^1.0.0", "zod": "^3.23.8"}}\n',
            "yarn.lock": """
                __metadata:
                  version: 8
                  cacheKey: 10c0

                "foo@npm:bar@^1.0.0":
                  version: 1.0.0
                  resolution: "bar@npm:1.0.0"
                  checksum: 10c0/aaaa
                  languageName: node
                  linkType: hard

                "zod@npm:^3.23.8":
                  version: 3.23.8
                  resolution: "zod@npm:3.23.8"
                  checksum: 10c0/bbbb
                  languageName: node
                  linkType: hard

                "app@workspace:.":
                  version: 0.0.0-use.local
                  resolution: "app@workspace:."
                  languageName: unknown
                  linkType: soft
                """,
        }), [])

    def test_yarn_v1_membres_freres(self):
        trouves = self.desynchronises({
            "package.json": '{"private": true, "workspaces": ["packages/*"]}\n',
            "packages/a/package.json": '{"name": "a", "dependencies": {"b": "^1.0.0", "left-pad": "^1.3.0", '
                                       '"zod": "^3.23.8"}}\n',
            "packages/b/package.json": '{"name": "b", "version": "1.0.0"}\n',
            "yarn.lock": """
                # yarn lockfile v1


                left-pad@^1.3.0:
                  version "1.3.0"
                  resolved "https://registry.yarnpkg.com/left-pad/-/left-pad-1.3.0.tgz#5b8a3a7765dfe001261dde915589e782f8c94d1e"
                """,
        })
        self.assertEqual([[p["paquet"] for p in c["preuves"]] for c in trouves], [["zod"]])


if __name__ == "__main__":
    unittest.main()
