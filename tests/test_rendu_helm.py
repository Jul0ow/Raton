"""Tests du rendu du chart de l'auteur (rendu_helm.py), avec un faux Helm.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests
"""

import base64
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import rendu_helm  # noqa: E402

EXEMPLE = RACINE / "tests" / "exemples" / "palier_kubernetes" / "helm.yaml"  # sortie du vrai Helm 4.3.3
SECRET = "Ete2026!Prod"


class Depot(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.addCleanup(self._rep.cleanup)
        self.rep = Path(self._rep.name)
        self.depot = self.rep / "depot"
        self.travail = self.rep / "travail"
        self.travail.mkdir()

    def ecrire(self, fichier, texte=""):
        chemin = self.depot / fichier
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(texte, encoding="utf-8")
        return chemin

    def chart(self, valeurs="", **modeles):
        self.ecrire("chart/Chart.yaml", "apiVersion: v2\nname: essai\nversion: 0.1.0\n")
        self.ecrire("chart/values.yaml", valeurs)
        for nom, texte in modeles.items():
            self.ecrire(f"chart/templates/{nom}.yaml", texte)


class TestTrouver(Depot):
    def test_un_seul_chart(self):
        self.assertIsNone(rendu_helm.trouver(self.depot))
        self.ecrire("deploiement/Chart.yaml")
        self.ecrire("deploiement/charts/redis/Chart.yaml")
        self.ecrire("node_modules/x/Chart.yaml")
        self.assertEqual(rendu_helm.trouver(self.depot), "deploiement")
        self.assertEqual(rendu_helm.trouver(self.depot, "./deploiement/"), "deploiement")

    def test_chart_a_la_racine(self):
        self.ecrire("Chart.yaml")
        self.assertEqual(rendu_helm.trouver(self.depot), ".")

    def test_plusieurs_charts(self):
        self.ecrire("a/Chart.yaml")
        self.ecrire("b/Chart.yaml")
        with self.assertRaisesRegex(rendu_helm.ErreurRendu, r"plusieurs charts \(a, b\).*RATON_CHART"):
            rendu_helm.trouver(self.depot)
        self.assertEqual(rendu_helm.trouver(self.depot, "b"), "b")

    def test_chart_choisi_hors_du_depot(self):
        self.ecrire("a/Chart.yaml")
        (self.rep / "ailleurs").mkdir()
        (self.rep / "ailleurs" / "Chart.yaml").write_text("")
        (self.depot / "lien").symlink_to(self.rep / "ailleurs")
        for choisi in ("../ailleurs", "lien", str(self.rep / "ailleurs"), "absent"):
            with self.subTest(choisi=choisi), self.assertRaisesRegex(rendu_helm.ErreurRendu, "RATON_CHART.*charts trouvés : a"):
                rendu_helm.trouver(self.depot, choisi)


class TestValeurs(unittest.TestCase):
    def test_la_revue_complete_sans_corriger(self):
        self.assertEqual(rendu_helm.completer({"base": {"hote": "", "port": 5432}, "egal": 1}, {"base": {"hote": "x", "port": 1}, "cle": "y", "egal": 1}),
                         ({"base": {"hote": "x"}, "cle": "y"}, ["base.port"]))
        self.assertEqual(rendu_helm.completer({"securite": {"privileged": True}}, {"securite": {"privileged": False}}), ({}, ["securite.privileged"]))

    def test_valeurs_vides(self):
        """null, "", {} et [] sont vides ; faux et zéro sont des valeurs."""
        for vide in (None, "", {}, []):
            self.assertEqual(rendu_helm.completer({"a": vide}, {"a": {"b": 1}}), ({"a": {"b": 1}}, []))
        for plein in (False, 0, "x"):
            self.assertEqual(rendu_helm.completer({"a": plein}, {"a": {"b": 1}}), ({}, ["a"]))

    def test_fictives_restantes(self):
        self.assertEqual(rendu_helm.fictives({"base": {"hote": "x", "port": 1}, "cle": "y"}, {"base": {"hote": "pg.exemple"}}), ["base.port", "cle"])
        self.assertEqual(rendu_helm.fictives({"base": {"hote": "x"}}, {"base": None}), [])


class TestLire(unittest.TestCase):
    def lire(self, texte, fichiers=("chart/templates/a.yaml",)):
        return rendu_helm.lire_manifestes(texte, "chart", frozenset(fichiers))

    def un(self, texte):
        (objet,) = self.lire(texte)
        return objet.doc

    def test_sortie_reelle(self):
        objets = self.lire(EXEMPLE.read_text(encoding="utf-8"), ("chart/templates/api.yaml", "chart/templates/hook.yaml", "chart/crds/objet.yaml"))
        self.assertEqual([(o.doc["kind"], o.modele) for o in objets], [
            ("CustomResourceDefinition", "chart/crds/objet.yaml"), ("ConfigMap", "chart/templates/api.yaml"),
            ("Deployment", "chart/templates/api.yaml"), ("Service", None), ("Job", "chart/templates/hook.yaml")])
        self.assertIs(objets[2].doc["spec"]["template"]["spec"]["containers"][0]["securityContext"]["privileged"], True)
        self.assertIsNone(objets[2].doc["spec"]["template"]["spec"]["containers"][1]["image"])

    def test_booleens_comme_helm(self):
        self.assertEqual(self.un("a: y\nb: 'y'\nc: Off\nd: NO\ne: 2026-01-01\nf: yEs\ny: 1\n1: x\n"),
                         {"a": True, "b": "y", "c": False, "d": False, "e": "2026-01-01", "f": "yEs", "true": 1, "1": "x"})

    def test_nombres_comme_helm(self):
        self.assertEqual(self.un("a: 0x10\nb: 017\nc: 0o17\nd: 1_000\ne: 1e3\nf: 089\ng: 0b11\nh: 10001\ni: 1.5\nj: +.5\nk: 1:30\nl: ~\nm: 1e\n"),
                         {"a": 16, "b": 15, "c": 15, "d": 1000, "e": 1000.0, "f": 89.0, "g": 3, "h": 10001, "i": 1.5, "j": 0.5, "k": "1:30", "l": None, "m": "1e"})

    def test_cle_repetee_et_fusion(self):
        self.assertEqual(self.un("a: 1\na: 2\nb: &b { c: 1, d: 1 }\ne: { <<: *b, d: 2 }\n"), {"a": 2, "b": {"c": 1, "d": 1}, "e": {"c": 1, "d": 2}})

    def test_liste_developpee(self):
        objets = self.lire("""---
# Source: essai/templates/a.yaml
apiVersion: v1
kind: List
items:
- { kind: A }
- kind: List
  items: [{ kind: B }]
- kind: DeploymentList
  items: [{ kind: C }]
""")
        self.assertEqual([(o.doc["kind"], o.modele) for o in objets], [(k, "chart/templates/a.yaml") for k in "ABC"])

    def test_modele_d_un_objet(self):
        """Un « Source » inventé par l'auteur ne désigne jamais un fichier absent du chart."""
        for source in ("essai/templates/autre.yaml", "essai/../../etc/passwd", "essai"):
            self.assertIsNone(self.lire(f"---\n# Source: {source}\nkind: A\n")[0].modele)

    def test_documents_vides(self):
        self.assertEqual(self.lire("---\n# Source: essai/templates/a.yaml\n\n---\n# rien\n--- \n"), [])

    def test_illisibles(self):
        for texte, motif in (("a: [", "chart/templates/a.yaml"), ("- a\n", "pas un objet"), ("a: !mechant x\n", "chart/templates/a.yaml"),
                             ("a: " + "[" * 3000 + "]" * 3000, "imbriqué")):
            with self.subTest(motif=motif), self.assertRaisesRegex(rendu_helm.ErreurRendu, motif):
                self.lire("---\n# Source: essai/templates/a.yaml\n" + texte)

    def test_bombe_d_alias(self):
        lignes = ["a0: &a0 [x, x, x, x, x, x, x, x, x, x]"] + [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 10)}]" for i in range(1, 12)]
        fusions = ["m0: &m0 { a: 1, b: 2 }"] + [f"m{i}: &m{i} {{ <<: [{', '.join([f'*m{i - 1}'] * 10)}], k{i}: 1 }}" for i in range(1, 12)]
        for texte in (lignes, fusions):
            with self.assertRaisesRegex(rendu_helm.ErreurRendu, "trop gros"):
                self.lire("\n".join(texte))


    def test_rendu_geant(self):
        """Refusé pendant la lecture : lire 10 Mo de « a, » prendrait plusieurs minutes et des Go de mémoire."""
        document = "---\na: [" + "a," * 90 + "]\n"
        with mock.patch.multiple(rendu_helm, NOEUDS_MAX=100, NOEUDS_RENDU_MAX=250):
            self.assertEqual(len(self.lire(document * 2)), 2)
            with self.assertRaisesRegex(rendu_helm.ErreurRendu, "trop gros"):
                self.lire(document * 3)
            with mock.patch.object(rendu_helm._Chargeur, "construct_document") as construire, \
                    self.assertRaisesRegex(rendu_helm.ErreurRendu, "trop gros"):
                self.lire("a: [" + "a," * 100 + "]")
            construire.assert_not_called()


class TestPods(unittest.TestCase):
    def test_pods_de_chaque_type(self):
        modele = {"metadata": {"labels": {"app": "x"}}, "spec": {"containers": []}}
        cas = [
            ({"kind": "Pod", **modele}, 1),
            ({"kind": "Deployment", "spec": {"template": modele}}, 1),
            ({"kind": "StatefulSet", "spec": {"replicas": 3, "template": modele}}, 3),
            ({"kind": "ReplicaSet", "spec": {"replicas": 0, "template": modele}}, 0),
            ({"kind": "ReplicationController", "spec": {"template": modele}}, 1),
            ({"kind": "DaemonSet", "spec": {"template": modele}}, None),
            ({"kind": "Job", "spec": {"parallelism": 2, "template": modele}}, 2),
            ({"kind": "CronJob", "spec": {"jobTemplate": {"spec": {"template": modele}}}}, 1),
        ]
        objets = [rendu_helm.Objet(doc, None, False) for doc, _ in cas]
        obtenus = rendu_helm.pods([*objets, rendu_helm.Objet({"kind": "Service", "spec": {"template": modele}}, None, False)])
        self.assertEqual([(p.objet.doc["kind"], p.instances, p.etiquettes) for p in obtenus], [(d["kind"], n, {"app": "x"}) for d, n in cas])

    def test_objets_mal_formes(self):
        docs = [{"kind": "Deployment"}, {"kind": "Deployment", "spec": []}, {"kind": "Pod", "metadata": "x", "spec": None},
                {"kind": "Deployment", "spec": {"replicas": "deux", "template": {"metadata": {"labels": ["a"]}, "spec": {}}}}]
        obtenus = rendu_helm.pods([rendu_helm.Objet(d, None, False) for d in docs])
        self.assertEqual([(p.etiquettes, p.spec, p.instances) for p in obtenus], [({}, {}, 1), ({}, {}, 1), ({}, {}, 1), ({}, {}, None)])


class TestRendre(Depot):
    def lancer(self, sorties=("kind: A\n", "kind: A\n"), code=0, erreur=b""):
        """Un faux Helm, qui rend une sortie par appel et note ce qu'il a reçu."""
        self.appels = []

        def faux(argv, sortie):
            chart = Path(argv[3])
            self.appels.append((argv, sorted(p.relative_to(chart).as_posix() for p in chart.rglob("*") if p.is_file())))
            sortie.write_text(sorties[len(self.appels) - 1], encoding="utf-8")
            return subprocess.CompletedProcess(argv, code, b"", erreur)
        return faux

    def rendre(self, lancer=None, devops=None):
        if devops is not None:
            chemin = self.rep / "devops.yaml"
            chemin.write_text(devops, encoding="utf-8")
            devops = chemin
        return rendu_helm.rendre(self.depot, "chart", devops, "essai", self.travail, lancer or self.lancer())

    def test_options_de_helm(self):
        self.chart("a: 1\nb: \"\"\n", api="kind: A\n")
        self.ecrire("chart/values-revue.yaml", "a: 2\nb: y\n")
        r = self.rendre(devops="c: 3\n")
        (installation, fichiers), (mise_a_jour, _) = self.appels
        complement = self.travail / "complement.yaml"
        attendu = ["helm", "template", "essai", str(self.travail / "chart"), "--namespace", "essai", "--include-crds",
                   "--values", str(complement), "--values", str(self.rep / "devops.yaml")]
        self.assertEqual(installation, attendu)
        self.assertEqual(mise_a_jour, [*attendu, "--is-upgrade"])
        self.assertEqual(json.loads(complement.read_text()), {"b": True})  # y : un booléen pour Helm
        self.assertEqual((r.fictives, r.ignorees, r.devops), (("b",), ("a",), True))
        self.assertEqual(fichiers, ["Chart.yaml", "templates/api.yaml", "values-revue.yaml", "values.yaml"])
        self.assertEqual(set(r.textes), {"chart/templates/api.yaml", "chart/values.yaml"})

    def test_sous_chart_compresse(self):
        """Rendu par Helm, mais ses modèles ne sont pas relus : c'est dit."""
        self.chart()
        self.ecrire("chart/charts/redis-1.0.0.tgz")
        r = self.rendre()
        self.assertEqual(r.archives, ("chart/charts/redis-1.0.0.tgz",))
        self.assertIn("chart/charts/redis-1.0.0.tgz", [e for e, _ in rendu_helm.non_verifies(r)])

    def test_sans_valeurs_de_plus(self):
        self.chart(api="kind: A\n")
        r = self.rendre()
        self.assertNotIn("--values", self.appels[0][0])
        self.assertFalse(r.devops)

    def test_chart_a_la_racine_du_depot(self):
        self.ecrire("Chart.yaml", "name: essai\n")
        self.ecrire("templates/a.yaml", "kind: A\n")
        self.ecrire(".git/config", "x")
        r = rendu_helm.rendre(self.depot, ".", None, "essai", self.travail, self.lancer(["---\n# Source: essai/templates/a.yaml\nkind: A\n"] * 2))
        self.assertEqual([o.modele for o in r.objets], ["templates/a.yaml"])
        self.assertEqual(self.appels[0][1], ["Chart.yaml", "templates/a.yaml"])

    def test_lien_symbolique_ecarte(self):
        self.chart(api="kind: A\n")
        (self.depot / "chart/templates/fuite.yaml").symlink_to("/etc/passwd")
        (self.depot / "chart/files").symlink_to("/etc")
        self.rendre()
        self.assertEqual(self.appels[0][1], ["Chart.yaml", "templates/api.yaml", "values.yaml"])

    def test_mise_a_jour_seule(self):
        self.chart()
        r = self.rendre(self.lancer(("kind: A\n---\nkind: B\n", "kind: A\n---\nkind: C\n")))
        self.assertEqual([(o.doc["kind"], o.mise_a_jour_seule) for o in r.objets], [("A", False), ("B", False), ("C", True)])

    def test_rendus_identiques_lus_une_fois(self):
        self.chart()
        with mock.patch.object(rendu_helm, "lire_manifestes", wraps=rendu_helm.lire_manifestes) as lire:
            self.rendre()
        self.assertEqual(lire.call_count, 1)

    def test_erreur_de_helm_citee(self):
        self.chart()
        erreur = b"Error: execution error at (e/templates/a.yaml:1:6): donner base.hote\n\nUse --debug flag to render out invalid YAML\n"
        with self.assertRaises(rendu_helm.ErreurRendu) as e:
            self.rendre(self.lancer(code=1, erreur=erreur))
        self.assertEqual(str(e.exception), "le chart ne se rend pas : execution error at (e/templates/a.yaml:1:6): donner base.hote")

    def test_dependance_absente(self):
        self.chart()
        with self.assertRaisesRegex(rendu_helm.ErreurRendu, "missing in charts/ directory: redis"):
            self.rendre(self.lancer(code=1, erreur=b"Error: an error occurred while checking for chart dependencies. found in Chart.yaml, but "
                                                   b"missing in charts/ directory: redis\n"))

    def test_erreur_sans_secret(self):
        """Le chart de l'auteur recopie une valeur de l'équipe DevOps dans son message."""
        self.chart()
        with self.assertRaises(rendu_helm.ErreurRendu) as e:
            self.rendre(self.lancer(code=1, erreur=f"Error: perdu {SECRET} https://u:mdp@x/ {'A1b2' * 12}\n".encode()), devops=f"libre: {SECRET}\n")
        for secret in (SECRET, "u:mdp", "A1b2A1b2"):
            self.assertNotIn(secret, str(e.exception))
        self.assertIn("perdu ***", str(e.exception))

    def test_rendu_borne(self):
        self.chart()

        def delai(argv, sortie):
            raise subprocess.TimeoutExpired(argv, 60)

        def trop_gros(argv, sortie):  # Helm rend 0 même quand la fin de sa sortie est perdue
            sortie.write_bytes(b"#" * rendu_helm.RENDU_MAX)
            return subprocess.CompletedProcess(argv, 0, b"", b"")

        def absent(argv, sortie):
            raise FileNotFoundError(2, "No such file or directory")
        memoire = self.lancer(code=2, erreur=b"runtime: out of memory: cannot allocate 918552576-byte block\nfatal error: out of memory\n\ngoroutine 1\n")
        for faux, motif in ((delai, "délai de 60 s dépassé"), (trop_gros, "plus de 10 Mo"), (memoire, "mémoire"), (absent, "ne démarre pas")):
            with self.subTest(motif=motif), self.assertRaisesRegex(rendu_helm.ErreurRendu, motif):
                self.rendre(faux)

    def test_valeurs_illisibles(self):
        self.chart()
        self.ecrire("chart/values-revue.yaml", "a: [")
        with self.assertRaisesRegex(rendu_helm.ErreurRendu, "chart/values-revue.yaml"):
            self.rendre()
        self.ecrire("chart/values-revue.yaml", "- a\n")
        with self.assertRaisesRegex(rendu_helm.ErreurRendu, "chart/values-revue.yaml"):
            self.rendre()
        self.ecrire("chart/values-revue.yaml", "# rien\n")
        for devops in ("a: [", "- a\n"):
            with self.assertRaisesRegex(rendu_helm.ErreurRendu, "fichier de valeurs de l'équipe DevOps"):
                self.rendre(devops=devops)
        with self.assertRaisesRegex(rendu_helm.ErreurRendu, "fichier de valeurs de l'équipe DevOps"):
            rendu_helm.rendre(self.depot, "chart", self.rep / "absent.yaml", "essai", self.travail, self.lancer())

    def test_secret_coupe(self):
        """Un nom trop long est coupé : le début du secret qu'il contient ne doit pas rester."""
        secret = "Zq7-" + "abcdEFGH1234" * 8
        for texte in (rendu_helm.nom_lisible(f"api-{secret}"), rendu_helm.nom_lisible(secret, 12)):
            masque = rendu_helm.masquer(f"Service {texte} (port)", {secret})
            self.assertIn("***", masque)
            self.assertNotIn("Zq7-", masque)
        self.assertEqual(rendu_helm.masquer("StatefulSet postgres, …", {"postgres://raton:motdepasse@base"}), "StatefulSet postgres, …")

    def test_tres_nombreux_secrets(self):
        """Un chart peut créer un Secret de centaines de milliers de lignes : le masquage ne doit pas bloquer le job."""
        secrets = rendu_helm._longs(f"ligne-secrete-{i:07d}" for i in range(50_000))
        doc = {"constats": [{"titre": f"api-{i} ligne-secrete-{i:07d}, ligne-secr…"} for i in range(2000)]}
        debut = time.perf_counter()
        res = rendu_helm.masquer_rapport(doc, secrets)
        self.assertLess(time.perf_counter() - debut, 5)
        self.assertEqual(res["constats"][3]["titre"], "api-3 ***, ***…")

    def test_secrets_qui_se_chevauchent(self):
        """Aucun morceau de l'un ne reste quand l'autre est masqué ; le plus long l'emporte."""
        self.assertEqual(rendu_helm.masquer("x abcdefgh12345678xx y", {"abcdefgh12", "gh12345678xx"}), "x *** y")
        self.assertEqual(rendu_helm.masquer("abcdefgh-suite", {"abcdefgh", "abcdefgh-suite"}), "***")
        self.assertEqual(rendu_helm.masquer("abcdefghabcdefgh", {"abcdefgh"}), "******")

    def test_secret_sur_plusieurs_lignes(self):
        """Une clé recopiée ligne par ligne, ou dont les blancs ont changé, reste masquée."""
        cle = "-----BEGIN KEY-----\nligneUNsecrete123\n  ligneDEUXsecrete456\n-----END KEY-----\n"
        self.chart()
        r = self.rendre(devops=json.dumps({"base": {"mot_de_passe": cle, "motDePasse": "mot`de  passe`long"}}))
        for texte in (cle, " / ".join(cle.splitlines()), rendu_helm.nom_lisible(cle, 200), rendu_helm.nom_lisible("mot`de  passe`long")):
            masque = rendu_helm.masquer(texte, r.secrets)
            for morceau in ("secrete", "passe"):
                self.assertNotIn(morceau, masque)

    def test_secrets(self):
        """Ce qu'il faut masquer : les valeurs DevOps données à un nom de secret, et le contenu des objets Secret."""
        self.chart()
        encode = base64.b64encode(b"dans-le-Secret-1").decode()
        sortie = f"kind: Secret\ndata: {{ a: {encode} }}\nstringData: {{ b: en-clair-dans-Secret }}\n"
        r = self.rendre(self.lancer((sortie, sortie)), devops="""
base: { hote: pg.exemple.interne, motDePasse: Ete2026!Prod, port: 5432 }
api: { token: court, jetons: { a: valeur-imbriquee } }
env: [{ name: DB_PASSWORD, value: valeur-de-liste }, { name: NIVEAU, value: information }]
""")
        self.assertEqual(r.secrets, {SECRET, "valeur-imbriquee", "valeur-de-liste", encode, "dans-le-Secret-1", "en-clair-dans-Secret"})


if __name__ == "__main__":
    unittest.main()
