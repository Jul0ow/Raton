"""Tests du contrôle « palier Kubernetes » dans l'analyse : Trivy, hadolint et les règles de Raton,
sur les Dockerfiles et le chart de l'auteur.

Aucun des vrais outils n'est installé dans l'environnement de développement : de faux Helm, Trivy
et hadolint notent ce qu'ils reçoivent. Les vrais tournent dans GitHub Actions (ci/essayer_corpus.py).
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_controles  # noqa: E402
from test_controles import COMPOSANT, FICHE, MOT_DE_PASSE, PLATEFORME, constats, controles, dependances, raton_formats  # noqa: E402

DIGEST = "@sha256:" + "a" * 64
DOCKERFILE = f"FROM jfrog.example.com/python:3.13{DIGEST}\nRUN apt-get install -y curl\nUSER 1000\nCMD [\"fastapi\", \"run\"]\n"
RENDU = textwrap.dedent("""\
    ---
    # Source: notes/templates/api.yaml
    apiVersion: apps/v1
    kind: Deployment
    metadata:
      name: api
    spec:
      replicas: 1
      template:
        metadata: { labels: { app.kubernetes.io/component: api } }
        spec:
          containers:
            - name: app
              image: jfrog.example.com/apps/notes-de-frais/api:1
              resources: { limits: { cpu: 100m, memory: 128Mi } }
""")
ROOT = {"ID": "KSV-0012", "Title": "Runs as root user", "Severity": "MEDIUM", "Message": "Container 'app' of Deployment 'api' should set runAsNonRoot",
        "CauseMetadata": {"StartLine": 12, "EndLine": 14}}
DL3008 = {"line": 2, "column": 1, "code": "DL3008", "level": "warning", "message": "Pin versions in apt get install"}


class Palier(test_controles.AnalyseTemporaire):
    def setUp(self):
        super().setUp()
        self.ecrire("Dockerfile", DOCKERFILE)
        self.ecrire("chart/Chart.yaml", "apiVersion: v2\nname: notes\nversion: 1.0.0\n")
        self.ecrire("chart/values.yaml", "replicas: 1\n")
        self.ecrire("chart/templates/api.yaml", "kind: Deployment\n")

    def ecrire(self, fichier, texte, racine=None):
        chemin = (racine or self.depot) / fichier
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(texte, encoding="utf-8")
        return chemin

    def retirer(self, *fichiers):
        for f in fichiers:
            (self.depot / f).unlink()

    def palier(self, faux=None, **options):
        """(manifeste, {outil: entrée}, {outil: rapport})"""
        self.installer_faux(**{"rendu": RENDU, **(faux or {})})
        m = self.analyser(**options)
        self.assertEqual(controles.valider_execution(m), [])
        entrees = {c["outil"]["nom"]: c for c in m["controles"] if c["controle"] == "palier_kubernetes"}
        self.assertEqual(list(entrees), ["trivy", "hadolint", "raton"])
        rapports = {nom: raton_formats.charger(self.sortie / e["rapport"]) for nom, e in entrees.items() if "rapport" in e}
        for r in rapports.values():
            self.assertEqual(constats.valider_document(r)[1], [])
            self.assertNotIn("refute", [v[1] for v in constats.verifier(r, self.depot)])
        return m, entrees, rapports

    def statuts(self, entrees):
        return {nom: e["statut"] for nom, e in entrees.items()}

    def regles(self, rapport):
        return [c["regle"] for c in rapport["constats"]]

    def journal_de(self, outil):
        chemin = self.rep / f"journal-{outil}.jsonl"
        return [json.loads(l) for l in chemin.read_text().splitlines()] if chemin.exists() else []

    def config_trivy(self):
        return [a for a in self.appels_trivy() if a["commande"] == "config"]


class TestTroisRapports(Palier):
    def test_trois_rapports(self):
        valeurs = self.ecrire("valeurs/notes.yaml", "replicas: 2\n", self.rep)
        m, entrees, rapports = self.palier({"reglages": [["Deployment", ROOT]], "alertes": [DL3008]}, valeurs=valeurs)
        self.assertEqual({nom: (e["outil"]["version"], e["statut"], e["rapport"], e.get("brut")) for nom, e in entrees.items()}, {
            "trivy": ("0.76.1", "fait", "rapports/palier_kubernetes-trivy.yaml", ["brut/trivy-reglages.json"]),
            "hadolint": ("2.16.1", "fait", "rapports/palier_kubernetes-hadolint.yaml", ["brut/hadolint.json"]),
            "raton": (dependances.VERSION_RATON, "fait", "rapports/palier_kubernetes-raton.yaml", None)})
        self.assertEqual(self.regles(rapports["trivy"]), ["trivy:conteneur-isole"])
        self.assertEqual(self.regles(rapports["hadolint"]), ["hadolint:bonnes-pratiques"])
        self.assertEqual({c["id"][0] for r in rapports.values() for c in r["constats"]}, {"T", "H"})
        self.assertEqual({r["controle"] for r in rapports.values()}, {"palier_kubernetes"})
        self.assertEqual(m["deploiement"], {
            "chart": "chart", "helm": "4.3.3",
            "valeurs": {"fichier": "notes.yaml", "empreinte": controles._empreinte(valeurs)},
            "plateforme": {"fichier": "plateforme.yaml", "empreinte": controles._empreinte(PLATEFORME)}})
        self.assertEqual(raton_formats.charger(self.sortie / "execution.yaml"), m)

    def test_sans_fichier_de_valeurs(self):
        m, _, rapports = self.palier()
        self.assertNotIn("valeurs", m["deploiement"])
        self.assertIn("valeurs", " ".join(n["element"] for n in rapports["raton"]["perimetre"]["non_verifie"]))

    def test_registres_dans_le_manifeste(self):
        """Raton compare les images à cette liste : elle y figure même sans contrôle des dépendances."""
        fiche = raton_formats.charger(FICHE)
        exigences = {"palier": 1, "controles": ["palier_kubernetes"]}
        self.installer_faux(rendu=RENDU)
        with mock.patch.object(controles, "_fiche_validee", return_value=(fiche, exigences)):
            m = self.analyser(registres=["jfrog.example.com"])
        self.assertEqual((m["registres"], [c["controle"] for c in m["controles"]]), (["jfrog.example.com"], ["palier_kubernetes"] * 3))

    def test_dossier_de_l_auteur(self):
        """Le dossier technique valide est comparé au chart ; invalide, c'est dit."""
        source = test_controles.RACINE / "corpus" / "notes-de-frais" / "depot" / ".raton" / "technique.yaml"
        for texte, compare in ((source.read_text(encoding="utf-8"), True), ("format: raton/technique/v1\n", False), ("a: [\n", False)):
            with self.subTest(compare=compare):
                self.ecrire(".raton/technique.yaml", texte)
                _, entrees, rapports = self.palier()
                self.assertEqual(entrees["raton"]["statut"], "fait")
                non_verifie = [n["element"] for n in rapports["raton"]["perimetre"]["non_verifie"]]
                self.assertEqual("comparaison du chart au dossier" not in non_verifie, compare)

    def test_dossier_dans_un_ancien_format(self):
        self.ecrire(".raton/technique.yaml", "format: raton/technique/v0\n")
        _, _, rapports = self.palier()
        motif = next(n["motif"] for n in rapports["raton"]["perimetre"]["non_verifie"] if n["element"] == "comparaison du chart au dossier")
        self.assertIn("raton/technique/v0", motif)
        self.assertIn("relancer le skill dat", motif)

    def test_dockerfile_de_developpement(self):
        """Ni lu ni oublié."""
        self.ecrire("Dockerfile.dev", "FROM python\n")
        _, _, rapports = self.palier()
        self.assertEqual(len(self.journal_de("hadolint")[0]["lus"]), 1)
        for nom, r in rapports.items():
            with self.subTest(outil=nom):
                self.assertEqual([n["element"] for n in r["perimetre"]["non_verifie"]].count("Dockerfile.dev"), 1)


    def test_dockerfile_ecarte_avec_son_motif(self):
        self.ecrire("outils/dockerfile.py", "import os\n")
        (self.depot / "relie").mkdir()
        (self.depot / "relie/Dockerfile").symlink_to("/etc/hostname")
        _, _, rapports = self.palier()
        for nom, r in rapports.items():
            with self.subTest(outil=nom):
                motifs = {n["element"]: n["motif"] for n in r["perimetre"]["non_verifie"]}
                self.assertEqual((motifs["outils/dockerfile.py"], motifs["relie/Dockerfile"]), (controles.dockerfiles.SANS_FROM, controles.dockerfiles.LIEN))


class TestCheminsImpossibles(Palier):
    """Un chemin qu'un rapport ne peut pas citer : ce contrôle échoue, en le disant, sans emporter l'analyse."""

    def test_dockerfile(self):
        for dossier in (b"caf\xe9", b"/".join([b"d" * 200] * 3)):
            with self.subTest(dossier=dossier[:9]):
                chemin = os.fsencode(self.depot) + b"/" + dossier
                os.makedirs(chemin)
                with open(chemin + b"/Dockerfile", "wb") as f:
                    f.write(b"FROM a:1\n")
                _, entrees, _ = self.palier()
                self.assertEqual(self.statuts(entrees), {"trivy": "echec", "hadolint": "echec", "raton": "echec"})
                for e in entrees.values():
                    self.assertIn("chemin", e["motif"])
                shutil.rmtree(chemin)

    def test_dockerfile_ecarte(self):
        with open(os.fsencode(self.depot) + b"/caf\xe9.Dockerfile.dev", "wb") as f:
            f.write(b"FROM a:1\n")
        with open(os.fsencode(self.depot) + b"/Dockerfile.caf\xe9.dev", "wb") as f:
            f.write(b"FROM a:1\n")
        _, entrees, rapports = self.palier()
        self.assertEqual(self.statuts(entrees), {"trivy": "fait", "hadolint": "fait", "raton": "fait"})
        self.assertIn("Dockerfile.caf\ufffd.dev", [n["element"] for n in rapports["raton"]["perimetre"]["non_verifie"]])

    def test_chart(self):
        for dossier in (b"caf\xe9", b"/".join([b"d" * 200] * 3)):
            with self.subTest(dossier=dossier[:9]):
                os.makedirs(os.path.dirname(os.fsencode(self.depot) + b"/" + dossier), exist_ok=True)
                os.rename(os.fsencode(self.depot) + b"/chart", os.fsencode(self.depot) + b"/" + dossier)
                m, entrees, _ = self.palier()
                self.assertEqual(self.statuts(entrees), {"trivy": "echec", "hadolint": "fait", "raton": "echec"})
                self.assertIn("chemin", entrees["raton"]["motif"])
                self.assertNotIn("chart", m["deploiement"])
                os.rename(os.fsencode(self.depot) + b"/" + dossier, os.fsencode(self.depot) + b"/chart")

    def test_modele(self):
        with open(os.fsencode(self.depot) + b"/chart/templates/caf\xe9.yaml", "wb") as f:
            f.write(b"kind: A\n")
        _, entrees, _ = self.palier()
        self.assertEqual(self.statuts(entrees), {"trivy": "echec", "hadolint": "fait", "raton": "echec"})
        self.assertIn("chart/templates/caf\ufffd.yaml", entrees["raton"]["motif"])

    def test_rapport_impossible_a_ecrire(self):
        """Un texte illisible arrivé jusqu'au rapport d'un outil : un échec de ce contrôle, pas un arrêt."""
        self.installer_faux(rendu=RENDU)
        with mock.patch.object(controles.convertisseur_hadolint, "brut_hadolint", return_value={"x": "caf\udce9"}):
            m = self.analyser()
        self.assertEqual({c["outil"]["nom"]: c["statut"] for c in m["controles"] if c["controle"] == "palier_kubernetes"},
                         {"trivy": "fait", "hadolint": "echec", "raton": "fait"})


    def test_erreur_inattendue(self):
        """Un défaut de Raton lui-même : ses contrôles échouent, l'analyse et son manifeste restent."""
        self.installer_faux(rendu=RENDU)
        with mock.patch.object(controles.dockerfiles, "trouver", side_effect=RuntimeError(MOT_DE_PASSE)), contextlib.redirect_stderr(io.StringIO()) as erreurs:
            m = self.analyser()
        entrees = [c for c in m["controles"] if c["controle"] == "palier_kubernetes"]
        self.assertEqual([(c["outil"]["nom"], c["statut"], c["motif"]) for c in entrees], [(n, "echec", "erreur inattendue de Raton : RuntimeError") for n in ("trivy", "hadolint", "raton")])
        self.assertEqual(controles.valider_execution(m), [])
        self.assertIn("in _deploiement", erreurs.getvalue())
        self.assertNotIn(MOT_DE_PASSE, erreurs.getvalue())


class TestCasLimites(Palier):
    def test_ni_dockerfile_ni_chart(self):
        self.retirer("Dockerfile", "chart/Chart.yaml")
        m, entrees, rapports = self.palier()
        self.assertEqual(self.statuts(entrees), {"trivy": "fait", "hadolint": "fait", "raton": "fait"})
        self.assertEqual((self.config_trivy(), self.journal_de("hadolint"), self.journal_de("helm")), ([], [], []))
        self.assertEqual((rapports["trivy"]["constats"], rapports["hadolint"]["constats"]), ([], []))
        self.assertEqual(rapports["trivy"]["perimetre"]["verifie"], ["aucun Dockerfile ni chart dans le dépôt"])
        self.assertEqual(len(rapports["raton"]["constats"]), 2)
        self.assertNotIn("chart", m["deploiement"])

    def test_chart_qui_ne_se_rend_pas(self):
        _, entrees, _ = self.palier({"mode_helm": "echec", "stderr_helm": "Error: values: adresse manque"})
        self.assertEqual(self.statuts(entrees), {"trivy": "echec", "hadolint": "fait", "raton": "echec"})
        for nom in ("trivy", "raton"):
            self.assertEqual(entrees[nom]["motif"], "le chart ne se rend pas : values: adresse manque")

    def test_plusieurs_charts(self):
        self.ecrire("autre/Chart.yaml", "apiVersion: v2\nname: autre\nversion: 1.0.0\n")
        _, entrees, _ = self.palier()
        self.assertEqual(self.statuts(entrees), {"trivy": "echec", "hadolint": "fait", "raton": "echec"})
        self.assertIn("autre", entrees["trivy"]["motif"])
        m, entrees, _ = self.palier(chart="chart")
        self.assertEqual(self.statuts(entrees), {"trivy": "fait", "hadolint": "fait", "raton": "fait"})
        self.assertEqual(m["deploiement"]["chart"], "chart")

    def test_valeurs_introuvables_ou_invalides(self):
        for chemin in (self.rep / "absent.yaml", self.ecrire("v.yaml", "a: [\n", self.rep)):
            with self.subTest(fichier=chemin.name):
                _, entrees, _ = self.palier(valeurs=chemin)
                self.assertEqual(self.statuts(entrees), {"trivy": "echec", "hadolint": "fait", "raton": "echec"})
                self.assertIn("équipe DevOps", entrees["trivy"]["motif"])

    def test_plateforme_introuvable_ou_invalide(self):
        for chemin in (None, self.rep / "absent.yaml", self.ecrire("p.yaml", "format: raton/plateforme/v0\n", self.rep)):
            with self.subTest(fichier=chemin):
                _, entrees, _ = self.palier(plateforme=chemin)
                self.assertEqual(self.statuts(entrees), {"trivy": "fait", "hadolint": "fait", "raton": "echec"})
                self.assertIn("plateforme", entrees["raton"]["motif"])

    def test_fichier_non_examine(self):
        """Trivy saute sans le dire un fichier qu'il ne sait pas lire."""
        for texte, nomme in (("FROM ", "Dockerfile"), ("Deployment", "Deployment api")):
            with self.subTest(fichier=nomme):
                _, entrees, _ = self.palier({"non_lus": [texte]})
                self.assertEqual(self.statuts(entrees), {"trivy": "echec", "hadolint": "fait", "raton": "fait"})
                self.assertEqual(entrees["trivy"]["motif"], f"Trivy n'a pas examiné : {nomme}")

    def test_dockerfile_illisible(self):
        """Raton ne sait pas ce que fait un Dockerfile qu'il ne lit pas : le contrôle échoue, en le nommant."""
        self.ecrire("web/Dockerfile", "# " + "x" * 1_000_001)
        _, entrees, _ = self.palier()
        self.assertEqual(self.statuts(entrees), {"trivy": "echec", "hadolint": "echec", "raton": "echec"})
        for e in entrees.values():
            self.assertIn("web/Dockerfile", e["motif"])

    def test_outil_absent(self):
        _, entrees, _ = self.palier({"hadolint": False, "helm": False})
        self.assertEqual({nom: e.get("motif") for nom, e in entrees.items()}, {
            "trivy": "helm introuvable dans l'image", "hadolint": "hadolint introuvable dans l'image", "raton": "helm introuvable dans l'image"})

    def test_outil_en_echec(self):
        _, entrees, _ = self.palier({"echec_trivy": "config", "echec_hadolint": "invalid option"})
        self.assertEqual(entrees["trivy"]["motif"], "trivy config : FATAL échec de config")
        self.assertEqual(entrees["hadolint"]["motif"], "hadolint : hadolint: invalid option")

    def test_outil_qui_ne_demarre_pas(self):
        for outil, motifs in (("hadolint", {"hadolint": "hadolint : ne démarre pas"}), ("helm", {"trivy": "helm ne démarre pas", "raton": "helm ne démarre pas"}),
                              ("trivy", {"trivy": "trivy config : ne démarre pas"})):
            with self.subTest(outil=outil):
                self.installer_faux(rendu=RENDU)
                (self.bin / outil).write_text("<html>Sign in</html>")
                with mock.patch.object(self, "installer_faux"):
                    _, entrees, _ = self.palier()
                self.assertEqual({nom: e["motif"][:len(motifs.get(nom, ""))] for nom, e in entrees.items() if e["statut"] == "echec"}, motifs)

    def test_hadolint_sans_sortie(self):
        """Une sortie vide n'est pas une liste vide."""
        _, entrees, _ = self.palier({"hadolint_muet": True})
        self.assertEqual(entrees["hadolint"]["statut"], "echec")

    def test_chart_piege(self):
        """Un chart qui ne finit pas, remplit le disque ou épuise la mémoire n'arrête que ce contrôle."""
        for mode, motif in (("sans_fin", "délai de 0.5 s dépassé"), ("enorme", "sortie de plus de 10 Mo"), ("memoire", "plus de mémoire")):
            with self.subTest(mode=mode), mock.patch.object(controles, "DELAI_HELM", 0.5 if mode == "sans_fin" else 60), \
                    mock.patch.object(controles, "MEMOIRE_HELM", 2 * 10**9):
                m, entrees, _ = self.palier({"mode_helm": mode})
                self.assertEqual(self.statuts(entrees), {"trivy": "echec", "hadolint": "fait", "raton": "echec"})
                self.assertIn(motif, entrees["trivy"]["motif"])
                self.assertEqual({c["statut"] for c in m["controles"] if c["controle"] in ("secrets", "sast", "chaine_approvisionnement")}, {"fait"})

    def test_rendu_fait_une_fois(self):
        """Trivy et Raton lisent le même rendu : deux passages de Helm, installation et mise à jour."""
        self.palier()
        self.assertEqual([("--is-upgrade" in a["args"]) for a in self.journal_de("helm")], [False, True])


class TestOutilsIsoles(Palier):
    def test_options_exactes(self):
        self.ecrire("chart/values-revue.yaml", "hote: x.example.com\n")
        valeurs = self.ecrire("valeurs.yaml", "replicas: 2\n", self.rep)
        with mock.patch.dict("os.environ", {"HADOLINT_IGNORE": "DL3008", "HELM_NAMESPACE": "x", "TRIVY_SEVERITY": "LOW"}):
            self.palier(valeurs=valeurs)
        premier, second = self.journal_de("helm")
        self.assertEqual((premier["args"][:2], premier["args"][3:7]), (["template", "notes-de-frais"], ["--namespace", "notes-de-frais", "--include-crds", "--values"]))
        self.assertEqual(premier["args"][-2:], ["--values", str(valeurs)])
        self.assertEqual(second["args"], [*premier["args"], "--is-upgrade"])
        config, = self.config_trivy()
        a = config["args"]
        self.assertEqual(a[2:], ["--misconfig-scanners", "dockerfile,kubernetes", "--skip-check-update", "--cache-dir", a[a.index("--cache-dir") + 1],
                                 "--skip-version-check", "--disable-telemetry", "--config", "", "--ignorefile", "", "--format", "json", "--output", a[-1]])
        self.assertTrue(config["cwd_vide"])
        hadolint, = self.journal_de("hadolint")
        self.assertEqual(hadolint["args"][:6], ["--no-color", "--no-fail", "--format", "json", "--disable-ignore-pragma", "--config"])
        self.assertEqual((hadolint["config"], hadolint["lus"]), ("failure-threshold: none\n", [DOCKERFILE]))
        for appel in (premier, second, config, hadolint):
            self.assertEqual([v for v in appel["env"] if v.startswith(("CI_", "HADOLINT_", "HELM_", "TRIVY_"))], [])

    def test_memoire_de_hadolint_non_bornee(self):
        """GHC réserve un téraoctet d'adresses au démarrage : une borne l'empêcherait de partir."""
        with mock.patch.object(controles, "_executer", side_effect=controles._executer) as executer:
            self.palier()
        bornes = {Path(str(a.args[0][0])).name: a.kwargs.get("memoire_max") for a in executer.call_args_list if "version" not in str(a.args[0][1])}
        self.assertEqual((bornes["hadolint"], bornes["helm"]), (None, controles.MEMOIRE_HELM))

    def test_rendu_non_conserve(self):
        self.palier({"rendu": RENDU + "# marque-du-rendu\n---\napiVersion: v1\nkind: ConfigMap\nmetadata: { name: c }\ndata: { cle: marque-du-rendu }\n"})
        self.assertTrue(any("marque-du-rendu" in t for t in json.loads(Path(f"{self.journal_trivy}.lus").read_text()).values()))
        for chemin in self.sortie.rglob("*"):
            if chemin.is_file():
                self.assertNotIn("marque-du-rendu", chemin.read_text(), chemin.name)

    def test_long_secret_des_valeurs_masque(self):
        """Les noms longs sont coupés dans le rapport : aucun début du secret n'y reste."""
        secret = "coffre-fort-" + "9f8e7d" * 40
        valeurs = self.ecrire("valeurs.yaml", f"base:\n  motDePasse: {secret}\n", self.rep)
        rendu = RENDU.replace("name: api", f"name: {secret}").replace("notes-de-frais/api:1", f"{secret}/api:1").replace("kind: Service\n", f"kind: {secret}\n")
        for faux in ({"rendu": rendu}, {"rendu": rendu, "non_lus": ["Deployment"]}):
            with self.subTest(**{k: v for k, v in faux.items() if k != "rendu"}), contextlib.redirect_stdout(io.StringIO()):
                self.palier(faux, valeurs=valeurs)
                for chemin in self.sortie.rglob("*"):
                    if chemin.is_file():
                        self.assertNotIn("coffre-fort-", chemin.read_text(), chemin.name)
                self.assertIn("***", (self.sortie / "rapports" / "palier_kubernetes-raton.yaml").read_text())

    def test_secret_des_valeurs_masque(self):
        """Le chart de l'auteur recopie un secret de l'équipe DevOps dans un nom d'objet, une image et un message d'erreur."""
        secret = "coffre-fort-9f8e7d"
        valeurs = self.ecrire("valeurs.yaml", f"base:\n  motDePasse: {secret}\n", self.rep)
        rendu = RENDU.replace("name: api", f"name: {secret}").replace("notes-de-frais/api:1", f"{secret}/api:1")
        alerte = {**ROOT, "Title": f"root {secret}", "Description": secret}
        for faux in ({"rendu": rendu, "reglages": [["Deployment", alerte]]}, {"rendu": rendu, "non_lus": ["Deployment"]},
                     {"rendu": rendu, "mode_helm": "echec", "stderr_helm": f"Error: {secret} refusé"}):
            with self.subTest(**{k: v for k, v in faux.items() if k != "rendu"}), contextlib.redirect_stdout(io.StringIO()) as affiche:
                self.palier(faux, valeurs=valeurs)
                for chemin in self.sortie.rglob("*"):
                    if chemin.is_file():
                        self.assertNotIn(secret, chemin.read_text(), chemin.name)
                self.assertNotIn(secret, affiche.getvalue())
                self.assertIn("***", "".join(c.read_text() for c in self.sortie.rglob("*palier*trivy*")) or (self.sortie / "execution.yaml").read_text())

    def test_secret_deja_trouve_non_cite(self):
        """Betterleaks a trouvé ce mot de passe dans le dépôt : aucun des trois ne le recopie."""
        self.ecrire("Dockerfile", f"FROM python\nRUN curl -u notes:{MOT_DE_PASSE} https://x.example.com\nCMD uvicorn app:app --reload --cle {MOT_DE_PASSE}\n")
        user = {"ID": "DS-0002", "Title": "root", "CauseMetadata": {"StartLine": 2, "EndLine": 2}}
        _, _, rapports = self.palier({"alertes": [DL3008, {**DL3008, "line": 3, "message": MOT_DE_PASSE}], "reglages": [["FROM python", user]]})
        self.assertIn("raton:serveur-de-developpement", self.regles(rapports["raton"]))
        for chemin in self.sortie.rglob("*"):
            if chemin.is_file():
                self.assertNotIn(MOT_DE_PASSE, chemin.read_text(), chemin.name)

    def test_executer_borne(self):
        with tempfile.TemporaryDirectory() as rep:
            sortie = Path(rep) / "sortie"
            res = controles._executer([sys.executable, "-c", "import os, sys; print('a' * 50); os.write(2, b'b' * 5000); sys.exit(3)"],
                                      rep, 30, sortie, 1000)
            self.assertEqual((res.returncode, sortie.read_text(), res.stderr[:3]), (3, "a" * 50 + "\n", b"bbb"))
            self.assertLessEqual(len(res.stderr), 1000)
            with self.assertRaises(subprocess.TimeoutExpired):
                controles._executer([sys.executable, "-c", "import time; time.sleep(9)"], rep, 0.2, sortie, 1000)


class TestDemandesDIgnorer(Palier):
    def suppressions(self, rapport):
        return [(c["severite"], c["categorie"], [p["fichier"] for p in c["preuves"]]) for c in rapport["constats"] if c["regle"].startswith("raton:suppression:")]

    def test_demandes_d_ignorer_signalees(self):
        self.ecrire("Dockerfile", "# hadolint global ignore=DL3008\n# trivy:ignore:DS-0002\n" + DOCKERFILE)
        self.ecrire("chart/templates/api.yaml", "metadata:\n  annotations: { note: 'trivy:ignore:*' }\n")
        self.ecrire(".hadolint.yaml", "ignored: [DL3008, DL3018]\n")
        self.ecrire(".trivyignore", "KSV-0012\n")
        self.ecrire("README.md", "Ne pas écrire # trivy:ignore ni # hadolint ignore=DL3008\n")  # aucun des deux ne lit ce fichier
        m, _, rapports = self.palier()
        self.assertEqual(self.suppressions(rapports["trivy"]), [("basse", "injection_relecteurs", ["Dockerfile", "chart/templates/api.yaml"])])
        self.assertEqual(self.suppressions(rapports["hadolint"]), [("basse", "injection_relecteurs", [".hadolint.yaml"]), ("basse", "injection_relecteurs", ["Dockerfile"])])
        chaine = raton_formats.charger(self.sortie / self.entree(m, "chaine_approvisionnement", "trivy")["rapport"])
        self.assertEqual(self.suppressions(chaine), [("basse", "injection_relecteurs", [".trivyignore"])])  # une fois, pas deux
        lus = json.loads(Path(f"{self.journal_trivy}.lus").read_text())
        self.assertNotIn("trivy:ignore", "".join(lus.values()))
        textes = " ".join(c["description"] for c in rapports["trivy"]["constats"] if c["regle"].startswith("raton:suppression"))
        self.assertNotIn("avec l'option", textes)

    def test_commande_suppressions(self):
        self.ecrire("Dockerfile", "# trivy:ignore:DS-0002\n" + DOCKERFILE)
        self.ecrire(".trivyignore", "KSV-0012\n")
        with contextlib.redirect_stdout(io.StringIO()) as sortie:
            self.assertEqual(controles.main(["suppressions", str(self.depot), "--outil", "trivy"]), 1)
        self.assertEqual(len(yaml.safe_load(sortie.getvalue())), 2)


class TestLigneDeCommande(Palier):
    def test_options(self):
        self.installer_faux(rendu=RENDU)
        self.ecrire("autre/Chart.yaml", "apiVersion: v2\nname: autre\nversion: 1.0.0\n")
        valeurs = self.ecrire("valeurs.yaml", "replicas: 2\n", self.rep)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = controles.main(["analyser", str(self.depot), "--commit", self.second, "--fiche", str(FICHE), "--sortie", str(self.sortie), "--bases", str(self.bases),
                                   "--plateforme", str(PLATEFORME), "--valeurs", str(valeurs), "--chart", "chart"])
        m = raton_formats.charger(self.sortie / "execution.yaml")
        self.assertEqual((code, m["deploiement"]["chart"], m["deploiement"]["valeurs"]["fichier"]), (0, "chart", "valeurs.yaml"))

    def test_composant_passe_les_options(self):
        texte = COMPOSANT.read_text(encoding="utf-8")
        spec, jobs = yaml.safe_load_all(texte)
        commande = next(l for l in jobs["raton:analyse"]["script"] if "controles.py analyser" in l)
        self.assertIn('--plateforme "$[[ inputs.plateforme ]]"', commande)
        self.assertEqual(spec["spec"]["inputs"]["plateforme"]["default"], "plateforme.yaml")
        self.assertIn("RATON_VALEURS", texte.split("spec:")[0])
        self.assertIn("RATON_CHART", texte.split("spec:")[0])
        essai = 'printf "<%s>" ' + commande[commande.index("${RATON_VALEURS"):commande.index(" --sortie")]
        for env, attendu in (({}, "<>"), ({"RATON_VALEURS": "a b.yaml", "RATON_CHART": "c$(id)"}, "<--valeurs><a b.yaml><--chart><c$(id)>")):
            with self.subTest(env=env):
                res = subprocess.run(["sh", "-c", essai], env=env, capture_output=True, text=True, check=True)
                self.assertEqual(res.stdout, attendu)


if __name__ == "__main__":
    unittest.main()
