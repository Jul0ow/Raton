"""Tests de la lecture des Dockerfiles (dockerfiles.py).

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests
"""

import sys
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import dockerfiles  # noqa: E402


class Depot(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.addCleanup(self._rep.cleanup)
        self.depot = Path(self._rep.name)

    def ecrire(self, fichier, texte=""):
        chemin = self.depot / fichier
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(texte, encoding="utf-8")

    def lire(self, texte):
        self.ecrire("Dockerfile", texte)
        return dockerfiles.lire(self.depot, "Dockerfile")

    def images(self, texte):
        return [(i.reference, i.ligne, i.origine) for i in self.lire(texte).images]


class TestTrouver(Depot):
    def test_noms_reconnus(self):
        noms = ["Dockerfile", "api/Containerfile", "Dockerfile.api", "web.Dockerfile", "web/dockerfile", "Dockerfile.api.v2",
                "Dockerfile-api", "Dockerfile_web", "worker-Dockerfile", "batch_containerfile"]
        for nom in [*noms, "Dockerfile.dockerignore", "NotreDockerfile", "dockerfile_parser.py", "build-dockerfile.sh", "docker-compose.yml", ".git/Dockerfile", "node_modules/a/Dockerfile"]:
            self.ecrire(nom)
        self.assertEqual(dockerfiles.trouver(self.depot), (sorted(noms), []))

    def test_noms_ecartes(self):
        """Développement, modèles et documentation : pas examinés, mais nommés."""
        noms = ["Dockerfile.dev", "test.Dockerfile", "Dockerfile.api-local", "ci/Dockerfile.CI", ".devcontainer/Dockerfile", "Dockerfile-dev", "test_Dockerfile",
                "Dockerfile.j2", "Dockerfile.md"]
        for nom in noms:
            self.ecrire(nom)
        self.ecrire("Dockerfile.device")
        self.assertEqual(dockerfiles.trouver(self.depot), (["Dockerfile.device"], sorted(noms)))

    def test_liens_symboliques(self):
        self.ecrire("reel/Dockerfile")
        (self.depot / "Dockerfile").symlink_to("/etc/passwd")
        (self.depot / "lien").symlink_to(self.depot / "reel")
        self.assertEqual(dockerfiles.trouver(self.depot), (["reel/Dockerfile"], []))


class TestImages(Depot):
    def test_images_de_chaque_origine(self):
        self.assertEqual(self.images("""# syntax=docker/dockerfile:1
ARG BASE=jfrog.example.com/docker/python:3.13
FROM ${BASE} AS build
RUN --mount=type=bind,from=alpine:3.22,target=/a true
FROM scratch
COPY --from=build /a /a
COPY --chown=1:1 --from=nginx:1.29 /b /b
"""), [("docker/dockerfile:1", 1, "# syntax="), ("jfrog.example.com/docker/python:3.13", 3, "FROM"),
            ("alpine:3.22", 4, "RUN --mount"), ("nginx:1.29", 7, "COPY --from")])

    def test_etapes(self):
        """Une étape se désigne par son nom, sans égard à la casse, ou par son numéro."""
        self.assertEqual(self.images("FROM a:1 AS Build\nFROM build AS suite\nCOPY --from=0 /a /a\nCOPY --from=BUILD /a /a\n"
                                     "FROM --platform=$BUILDPLATFORM b:1\nRUN --mount=from=suite,target=/x true\n"
                                     "COPY --from=plus-tard /a /a\nFROM c:1 AS plus-tard\n"),
                         [("a:1", 1, "FROM"), ("b:1", 5, "FROM"), ("plus-tard", 7, "COPY --from"), ("c:1", 8, "FROM")])

    def test_variables(self):
        self.assertEqual([r for r, *_ in self.images("""ARG HOTE=jfrog.example.com VERSION="3.13"
ARG COMPLETE=$HOTE/python:${VERSION}
ARG SANS_VALEUR
FROM ${COMPLETE}
FROM ${AUTRE:-x/y}:1
FROM ${SANS_VALEUR}
FROM x/${HOTE:+oui}
FROM ${VERSION#3}
ARG VERSION
COPY --from=z:$VERSION /a /a
""")], ["jfrog.example.com/python:3.13", "x/y:1", "${SANS_VALEUR}", "x/oui", "${VERSION#3}", "z:3.13"])

    def test_variables_qui_grossissent(self):
        """Trente lignes qui se citent dix fois chacune feraient 10^30 caractères."""
        with self.assertRaisesRegex(dockerfiles.ErreurDockerfile, "variables"):
            self.lire("ARG A0=" + "a" * 10 + "\n" + "".join(f"ARG A{i}={f'$A{i - 1}' * 10}\n" for i in range(1, 31)) + "FROM $A30\n")

    def test_directive_syntax(self):
        """Seulement en tête du fichier, avant toute autre ligne ; #! et l'ordre des directives n'y changent rien."""
        self.assertEqual(self.images("#!/usr/bin/env x\n# escape=\\\n#SYNTAX = mal/image:1\nFROM a:1\n")[0],
                         ("mal/image:1", 3, "# syntax="))
        self.assertEqual(self.images("# commentaire\n# syntax=mal/image:1\nFROM a:1\n"), [("a:1", 3, "FROM")])

    def test_onbuild(self):
        self.assertEqual(self.images("FROM a:1\nONBUILD COPY --from=b:1 /a /a\n")[1], ("b:1", 2, "COPY --from"))


class TestInstructions(Depot):
    def test_suite_de_lignes_et_commentaire(self):
        d = self.lire("FROM a:1\nRUN un \\\n  # note\n\n  && deux\nUSER 10001\n")
        run = d.instructions[1]
        self.assertEqual((run.nom, run.ligne, run.derniere, run.etape), ("RUN", 2, 5, 0))
        self.assertEqual(run.texte.split(), ["un", "&&", "deux"])
        self.assertEqual((d.instructions[2].nom, d.instructions[2].ligne), ("USER", 6))

    def test_heredoc(self):
        d = self.lire("FROM a:1\nRUN <<EOF\nFROM b:1\nEOF\nCOPY <<-'FIN' /x\n\tFROM c:1\n\tFIN\ncmd [\"x\"]\n")
        self.assertEqual([i.nom for i in d.instructions], ["FROM", "RUN", "COPY", "CMD"])
        self.assertIn("FROM b:1", d.instructions[1].texte)
        self.assertEqual([i.reference for i in d.images], ["a:1"])

    def test_faux_heredoc(self):
        """Entre guillemets, ou avec trois chevrons, ce n'en est pas un : rien n'est caché après."""
        for run in ('RUN echo "<<EOF"', "RUN echo 'a <<EOF'", "RUN cat <<<EOF", "ENV A=<<EOF"):
            with self.subTest(run=run):
                self.assertEqual([i.reference for i in self.lire(f"FROM a:1\n{run}\nFROM b:1\n").images], ["a:1", "b:1"])

    def test_caractere_d_echappement(self):
        d = self.lire("# escape=`\nFROM a:1\nRUN un `\n  deux\nRUN c:\\\nUSER 1\n")
        self.assertEqual([i.nom for i in d.instructions], ["FROM", "RUN", "RUN", "USER"])

    def test_etape_finale(self):
        d = self.lire("ARG A=1\nFROM a:1\nCMD [\"dev\"]\nFROM b:1\nENV O=--reload\nCMD uvicorn a:b $O\n")
        self.assertEqual(d.etapes, 2)
        self.assertEqual([(i.nom, i.texte, i.etape) for i in d.instructions if i.nom == "CMD"],
                         [("CMD", '["dev"]', 0), ("CMD", "uvicorn a:b --reload", 1)])

    def test_illisibles(self):
        for texte, motif in (("RUN x\n", "aucune étape"), ("", "aucune étape"), ("FROM a\nRUN <<EOF\nx\n", "EOF"), ("FROM a\n" + "#" * 1_100_000, "1 Mo")):
            with self.subTest(motif=motif), self.assertRaisesRegex(dockerfiles.ErreurDockerfile, motif):
                self.lire(texte)

    def test_texte_abime(self):
        (self.depot / "Dockerfile").write_bytes(b"\xef\xbb\xbfFROM a:1\r\nRUN \xff \\\r\n  b\r\n")
        d = dockerfiles.lire(self.depot, "Dockerfile")
        self.assertEqual(([i.reference for i in d.images], len(d.instructions)), (["a:1"], 2))


class TestNeutraliser(unittest.TestCase):
    def test_marqueurs_neutralises(self):
        self.assertEqual(dockerfiles.neutraliser('#trivy:ignore:DS-0002\n# tfsec:ignore:*\nENV A="x Trivy:ignore:*"\nFROM python:3.13\n'),
                         '#trivy.ignore:DS-0002\n# tfsec.ignore:*\nENV A="x Trivy.ignore:*"\nFROM python:3.13\n')


if __name__ == "__main__":
    unittest.main()
