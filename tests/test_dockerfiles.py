"""Tests de la lecture des Dockerfiles (dockerfiles.py).

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests
"""

import sys
import tempfile
import time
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
    def test_sans_from_ecarte(self):
        """dockerfile.py ou Dockerfile.sh sont du code : Docker ne saurait pas les construire. Le contrôle continue, et le dit."""
        self.ecrire("Dockerfile", "FROM a:1\n")
        self.ecrire("ci/dockerfile.py", "import os\nMODELE = '\nFROM a:1\n'\n")
        self.ecrire("Dockerfile.sh", "#!/bin/sh\ndocker build .\n")
        self.ecrire("Dockerfile.frontal", "# syntax=mal/image:1\nimage: a\n")
        self.ecrire("Dockerfile.casse", "FROM a:1\nRUN <<EOF\n")
        examines, ecartes = dockerfiles.trouver(self.depot)
        self.assertEqual(examines, ["Dockerfile", "Dockerfile.casse", "Dockerfile.frontal"])
        self.assertEqual([f for f, _ in ecartes], ["Dockerfile.sh", "ci/dockerfile.py"])
        for _, motif in ecartes:
            self.assertIn("Docker", motif)
        self.ecrire("vide/Dockerfile", "RUN x\n")  # ce nom-là ne trompe pas : c'est un Dockerfile cassé
        self.assertIn("vide/Dockerfile", dockerfiles.trouver(self.depot)[0])

    def test_noms_reconnus(self):
        noms = ["Dockerfile", "api/Containerfile", "Dockerfile.api", "web.Dockerfile", "web/dockerfile", "Dockerfile.api.v2",
                "Dockerfile-api", "Dockerfile_web", "worker-Dockerfile", "batch_containerfile"]
        for nom in [*noms, "Dockerfile.dockerignore", "NotreDockerfile", "dockerfile_parser.py", "build-dockerfile.sh", "docker-compose.yml", ".git/Dockerfile", "node_modules/a/Dockerfile"]:
            self.ecrire(nom, "FROM a:1\n")
        self.assertEqual(dockerfiles.trouver(self.depot), (sorted(noms), []))

    def test_noms_ecartes(self):
        """Développement, modèles et documentation : pas examinés, mais nommés."""
        noms = ["Dockerfile.dev", "test.Dockerfile", "Dockerfile.api-local", "ci/Dockerfile.CI", ".devcontainer/Dockerfile", "Dockerfile-dev", "test_Dockerfile",
                "Dockerfile.j2", "Dockerfile.md"]
        for nom in noms:
            self.ecrire(nom)
        self.ecrire("Dockerfile.device", "FROM a:1\n")
        examines, ecartes = dockerfiles.trouver(self.depot)
        self.assertEqual((examines, [f for f, _ in ecartes]), (["Dockerfile.device"], sorted(noms)))
        self.assertEqual({motif for _, motif in ecartes}, {dockerfiles.DEVELOPPEMENT})

    def test_liens_symboliques(self):
        """Jamais suivis. Docker, lui, les suivrait : le rapport doit nommer celui que Raton n'a pas examiné."""
        self.ecrire("reel/Dockerfile", "FROM a:1\n")
        self.ecrire("image-api.txt", "FROM docker.io/x/y\n")
        (self.depot / "Dockerfile").symlink_to("image-api.txt")
        (self.depot / "web").mkdir()
        (self.depot / "web" / "Dockerfile").symlink_to("../reel/Dockerfile")  # sa cible est examinée
        (self.depot / "lien").symlink_to(self.depot / "reel")
        examines, ecartes = dockerfiles.trouver(self.depot)
        self.assertEqual((examines, [f for f, _ in ecartes]), (["reel/Dockerfile"], ["Dockerfile"]))
        self.assertIn("lien symbolique", ecartes[0][1])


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


class TestCommeBuildKit(Depot):
    """Chaque texte construirait à partir de mal.io/x : Raton doit voir cette image."""
    MAL = "mal.io/x:1"

    def voit(self, *cas):
        for texte in cas:
            with self.subTest(texte=texte):
                self.assertIn(self.MAL, [i.reference for i in self.lire("FROM a:1\n" + texte + "\n").images])

    def test_chevrons_sans_nom(self):
        """« << » sans mot n'ouvre rien ; un guillemet ou une accolade mal fermés annulent toute la lecture des « heredocs »."""
        self.voit("RUN cat <<\nFROM mal.io/x:1\n", "RUN cat <<-\nFROM mal.io/x:1\n",
                  "RUN <<EOF echo l'heure\nFROM mal.io/x:1\nRUN a \\\nEOF", "RUN <<EOF echo ${a[0]}\nFROM mal.io/x:1\nRUN a \\\nEOF",
                  "RUN 3<<${X:-EOF} cat\nFROM mal.io/x:1\nRUN a \\\n${X:-EOF}")

    def test_chevrons_puis_espace(self):
        """« << EOF » n'ouvre un texte que depuis BuildKit 0.21 : le contenu sert à trancher, et le doute fait échouer."""
        d = self.lire("FROM a:1\nRUN cat << EOF\nmal\nEOF\nUSER 1\n")
        self.assertEqual([i.nom for i in d.instructions], ["FROM", "RUN", "USER"])
        self.voit("RUN echo $((1 << 3))\nFROM mal.io/x:1")
        with self.assertRaisesRegex(dockerfiles.ErreurDockerfile, "selon la version"):
            self.lire("FROM a:1\nRUN echo << EOF\nFROM mal.io/x:1\nRUN a \\\nEOF\n")

    def test_fin_de_ligne_echappee(self):
        self.voit("RUN echo a\\\\\nFROM mal.io/x:1")

    def test_mot_coupe_en_deux_lignes(self):
        self.voit("FR\\\nOM mal.io/x:1", "FROM mal.io\\\n/x:1", "\\\nFROM mal.io/x:1")

    def test_options(self):
        self.voit("RUN --mount=type=bind,FROM=mal.io/x:1,target=/x /x/run", "RUN --mount=type=bind,\"from=mal.io/x:1\",target=/x /x/run",
                  "COPY --fr\"om\"=mal.io/x:1 /a /b", "COPY --fr\\om=mal.io/x:1 /a /b", "RUN --mount='type=bind,\"from=mal.io/x:1\"' /x/run",
                  "COPY --chown=aà--from=mal.io/x:1 /a /b", "ONBUILD\tCOPY --\"from\"=mal.io/x:1 /a /b")
        self.assertEqual([i.reference for i in self.lire("FROM a:1\nCOPY -- --from=b:1 /a /b\nRUN x --mount=from=c:1\n").images], ["a:1"])

    def test_directives(self):
        """Une directive inconnue arrête la lecture des suivantes ; escape ne vaut pas après #!, syntax si. « // syntax= » vaut « # syntax= »."""
        for tete in ("# autre=1\n# escape=`\n", "#!/bin/x\n# escape=`\n"):
            with self.subTest(tete=tete):
                self.assertEqual(self.images(tete + "FROM a:1\nRUN echo `\nFROM mal.io/x:1\n")[-1][0], self.MAL)
        with self.assertRaisesRegex(dockerfiles.ErreurDockerfile, "mal.io/x:1"):  # cette image lit le fichier à sa façon
            self.lire("// syntax=mal.io/x:1\nFROM a:1\n")
        with self.assertRaisesRegex(dockerfiles.ErreurDockerfile, "deux fois"):
            self.lire("# escape=`\n# escape=\\\nFROM a:1\n")

    def test_commentaire_qui_n_en_est_pas_un(self):
        self.voit("RUN echo \\\n\x1c# x\nFROM mal.io/x:1")

    def test_noms_des_arguments(self):
        """Un nom entre guillemets en est un autre ; « ARG A B=c » en déclare deux."""
        self.assertEqual([r for r, *_ in self.images('ARG R=a.io\nARG "R"=b.io\nFROM ${R}/x:1\n')], ["a.io/x:1"])
        self.assertEqual([r for r, *_ in self.images("ARG R=a.io\nARG X R=mal.io\nFROM ${R}/x:1\n")], [self.MAL])

    def test_numero_d_etape(self):
        for numero in ("²", "9" * 5000, "7"):
            with self.subTest(numero=numero[:9]):
                self.assertEqual([r for r, *_ in self.images(f"FROM a:1\nFROM b:1\nCOPY --from={numero} /a /b\n")], ["a:1", "b:1", numero])

    def test_formes_de_variable(self):
        """Toutes celles de BuildKit. Une forme à motif, ou une variable sans valeur, reste telle quelle : l'image sera signalée."""
        tete = "ARG R=b.io\nARG VIDE=\n"
        for ecrit, lu in (("${R-docker.io}/x", "b.io/x"), ("${R:?requis}/x", "b.io/x"), ("${R?}/x", "b.io/x"), ("${S:-${R}/y}/x", "b.io/y/x"), ("${VIDE:-c}/x", "c/x"),
                          ("${VIDE-c}/x", "/x"), ("${S-c}/x", "c/x"), ("${R+d}/x", "d/x"), ("${S:?requis}/x", "${S:?requis}/x"), ("${R%.io}/x", "${R%.io}/x"),
                          ("\"b.io/x\"", "b.io/x"), ("\\$R/x", "$R/x"), ("${R/x", "${R/x")):
            with self.subTest(ecrit=ecrit):
                self.assertEqual([r for r, *_ in self.images(f"{tete}FROM {ecrit}\n")], [lu])

    def test_imbrication_sans_fin(self):
        with self.assertRaises(dockerfiles.ErreurDockerfile):
            self.lire("FROM " + "${a:-" * 100_000 + "}" * 100_000 + "\n")

    def test_lignes_piegees(self):
        """Des espaces par milliers, là où une expression rationnelle reviendrait sans cesse en arrière."""
        blancs = " " * 100_000
        for texte in (f"# syntax=a{blancs}b\nFROM a\n", f"FROM a\nRUN x <<{blancs}<\n"):
            debut = time.monotonic()
            self.lire(texte)
            self.assertLess(time.monotonic() - debut, 5)

    def test_beaucoup_de_chevrons(self):
        """Chaque ligne cherche la fin de son texte : le temps ne doit pas croître comme le carré."""
        debut = time.perf_counter()
        self.lire("FROM a:1\n" + "RUN a << b\n" * 80_000)
        self.assertLess(time.perf_counter() - debut, 15)

    def test_instruction_inconnue(self):
        """Docker refuserait ce fichier : Raton ne fait pas comme s'il l'avait compris."""
        with self.assertRaisesRegex(dockerfiles.ErreurDockerfile, "ligne 2.*inconnue"):
            self.lire("FROM a:1\nRUNN x\n")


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
