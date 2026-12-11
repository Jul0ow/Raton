"""Tests du contrôle de la chaîne d'approvisionnement : lecture des fichiers de dépendances,
règles de Raton et leur rapport.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

Les lecteurs ne lancent aucun gestionnaire de paquets : ils lisent des textes. Les tests
leur donnent des textes écrits en ligne, au format de chaque fichier.
"""

import sys
import textwrap
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import dependances_npm  # noqa: E402
import dependances_python  # noqa: E402
from dependances_modele import ErreurLecture, Inventaire, hors_du_depot, masquer_identifiants_url  # noqa: E402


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
                    "uv.toml", "poetry.toml"):
            self.assertTrue(dependances_python.reconnait(nom), nom)
        for nom in ("package.json", "README.md", "pylock.json", "constraints.txt"):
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

            outil@github:o/outil#abc:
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
        lire_npm("yarn.lock", 'o@https://u:jeton-e@h.example/o.tgz:\n  version "1.0.0"\n'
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


if __name__ == "__main__":
    unittest.main()
