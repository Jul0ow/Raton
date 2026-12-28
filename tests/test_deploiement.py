"""Tests des règles de Raton sur le déploiement (deploiement.py).

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests
"""

import json
import sys
import tempfile
import time
import unittest
from fractions import Fraction
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import constats  # noqa: E402
import deploiement  # noqa: E402
import dockerfiles  # noqa: E402
import rendu_helm  # noqa: E402

SHA = "4e3d3e49bc553b5ff0d6f7203f4791cf783997fb"
APP = "essai"
ETIQUETTE = "app.kubernetes.io/component"
MODELE = "chart/templates/a.yaml"
DIGEST = "@sha256:" + "a" * 64
RESSOURCES = {"requests": {"cpu": "250m", "memory": "256Mi"}, "limits": {"cpu": "500m", "memory": "512Mi"}}
SONDES = {"readinessProbe": {"httpGet": {"path": "/"}}, "livenessProbe": {"httpGet": {"path": "/"}}}


def objet(kind, nom="api", api="v1", **corps):
    return {"apiVersion": api, "kind": kind, "metadata": {"name": nom}, **corps}


def conteneur(nom="app", **autres):
    return {"name": nom, "image": f"jfrog.example.com/apps/{APP}/api:1", "resources": RESSOURCES, **SONDES, **autres}


def modele_de_pod(nom="api", conteneurs=None, **spec):
    return {"metadata": {"labels": {ETIQUETTE: nom} if nom else {}}, "spec": {"containers": conteneurs or [conteneur()], **spec}}


def deployment(nom="api", composant="api", conteneurs=None, replicas=2, kind="Deployment", spec=None, **pod):
    return objet(kind, nom, "apps/v1", spec={**({} if replicas is None else {"replicas": replicas}), **(spec or {}),
                                              "template": modele_de_pod(composant, conteneurs, **pod)})


def service(nom="api", composant="api", **spec):
    return objet("Service", nom, spec={"selector": {ETIQUETTE: composant}, "ports": [{"port": 80}], **spec})


def ingress(cible="api"):
    return objet("Ingress", "entree", "networking.k8s.io/v1", spec={"rules": [{"http": {"paths": [{"backend": {"service": {"name": cible}}}]}}]})


def composant(id_, nom, expose="interne", role="api", **ressources):
    r = {"instances": 2, "cpu": "250m", "memoire": "256Mi", "cpu_max": "500m", "memoire_max": "512Mi", **ressources}
    return {"id": id_, "nom": nom, "libelle": nom, "role": role, "technologie": "x", "expose": expose, "ressources": r}


def technique(*composants, stockages=()):
    return {"composants": list(composants) or [composant("C01", "api")], "stockages": list(stockages)}


class Base(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.addCleanup(self._rep.cleanup)
        self.depot = Path(self._rep.name)
        self.ecrire(".raton/technique.yaml", "composants:\n  - { id: C01, nom: api }\n  - { id: C02, nom: web }\n")

    def ecrire(self, fichier, texte):
        chemin = self.depot / fichier
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(texte, encoding="utf-8")

    def entree(self, *docs, dockerfile=f"FROM jfrog.example.com/python:3.13{DIGEST}\n", rendu=True, textes=None, dossier="defaut", **options):
        fichiers = ()
        if dockerfile is not None:
            self.ecrire("Dockerfile", dockerfile)
            fichiers = (dockerfiles.lire(self.depot, "Dockerfile"),)
        for fichier, texte in (textes or {}).items():
            self.ecrire(fichier, texte)
        valeurs = {"fictives": (), "ignorees": (), "devops": True, "secrets": frozenset(), **options.pop("options_rendu", {})}
        r = rendu_helm.Rendu("chart", tuple(d if isinstance(d, rendu_helm.Objet) else rendu_helm.Objet(d, MODELE, False) for d in docs),
                             textes=textes or {}, **valeurs) if rendu else None
        dossier = technique() if dossier == "defaut" else dossier
        return deploiement.Entree(**{"depot": self.depot, "application": APP, "dockerfiles": fichiers, "ecartes": (), "rendu": r, "technique": dossier,
                                     "etiquette": ETIQUETTE, "registres": ("jfrog.example.com",), **options})

    def rapport(self, *docs, **options):
        r = deploiement.rapport_raton(self.entree(*docs, **options), SHA)
        self.assertEqual(constats.valider_document(r)[1], [])
        self.assertNotIn("refute", [v[1] for v in constats.verifier(r, self.depot)])
        return r

    def regles(self, *docs, **options):
        """{règle: [ce que dit chaque preuve]}"""
        return {c["regle"].removeprefix("raton:"): [p.get("attendu") or p.get("extrait") or p.get("element") for p in c["preuves"]]
                for c in self.rapport(*docs, **options)["constats"]}

    def severites(self, *docs, **options):
        return {c["regle"]: (c["severite"], c["categorie"]) for c in self.rapport(*docs, **options)["constats"]}


class TestQuantite(unittest.TestCase):
    def test_quantites(self):
        for texte, valeur in (("250m", Fraction(1, 4)), ("0.25", Fraction(1, 4)), (1, 1), (0.5, Fraction(1, 2)), ("1Gi", 2**30), ("1024Mi", 2**30),
                              ("500M", 500_000_000), ("1e3", 1000), ("1E", 10**18), ("1.5Gi", 3 * 2**29), (".5", Fraction(1, 2)), ("100k", 100_000)):
            with self.subTest(texte=texte):
                self.assertEqual(deploiement.quantite(texte), valeur)

    def test_quantites_illisibles(self):
        for texte in ("", "x", None, True, [], "1 Gi", "1gi", "1e999999999", "9" * 100, "-1", float("inf"), float("nan")):
            with self.subTest(texte=texte):
                self.assertIsNone(deploiement.quantite(texte))


class TestObjets(Base):
    def test_rien_a_deployer(self):
        self.assertEqual(self.severites(dockerfile=None, rendu=False), {
            "raton:dockerfile-absent": ("haute", "deploiement"), "raton:chart-absent": ("haute", "deploiement")})
        self.assertEqual([c["id"] for c in self.rapport(dockerfile=None, rendu=False)["constats"]], ["R01", "R02"])

    def test_application_saine(self):
        self.assertEqual(self.regles(deployment(), service(), ingress()), {})

    def test_objets_admis(self):
        docs = [objet(k, k.lower(), a) for k, a in (
            ("Service", "v1"), ("Ingress", "networking.k8s.io/v1"), ("HTTPRoute", "gateway.networking.k8s.io/v1"), ("ConfigMap", "v1"), ("Secret", "v1"),
            ("ServiceAccount", "v1"), ("Role", "rbac.authorization.k8s.io/v1"), ("RoleBinding", "rbac.authorization.k8s.io/v1"), ("PersistentVolumeClaim", "v1"),
            ("HorizontalPodAutoscaler", "autoscaling/v2"), ("PodDisruptionBudget", "policy/v1"))]
        docs += [objet(k, k.lower(), a, spec=s) for k, a, s in (
            ("Deployment", "apps/v1", {"template": {}}), ("StatefulSet", "apps/v1", {"template": {}}), ("Job", "batch/v1", {"template": {}}),
            ("CronJob", "batch/v1", {}), ("Pod", "v1", {}))]
        self.assertNotIn("objet-non-admis", self.regles(*docs))

    def test_objets_refuses(self):
        docs = [objet("NetworkPolicy", "ouvert", "networking.k8s.io/v1"), objet("CiliumNetworkPolicy", "c", "cilium.io/v2"), objet("ClusterRole", "r", "rbac.authorization.k8s.io/v1"),
                objet("Invente", "i", "x/v1"), objet("Service", "s", "serving.knative.dev/v1"), {"metadata": {"name": "sans-type"}}, {"apiVersion": "v1", "kind": "Pod"}]
        r = self.regles(deployment(), *docs)["objet-non-admis"]
        self.assertEqual(r[0], "aucun objet de ce type (NetworkPolicy ouvert)")
        self.assertEqual(r[4], "aucun objet de ce type (Service s, serving.knative.dev/v1)")
        self.assertEqual(r[5], "un objet Kubernetes complet : apiVersion, kind et metadata (sans nom sans-type)")
        self.assertEqual(len(r), 7)
        self.assertEqual(self.severites(deployment(), *docs)["raton:objet-non-admis"], ("haute", "deploiement"))

    def test_politique_d_un_sous_chart(self):
        """Beaucoup de charts publiés en créent une d'eux-mêmes : le constat dit comment l'éviter."""
        def description(*docs):
            (c,) = [c for c in self.rapport(deployment(), *docs)["constats"] if c["regle"] == "raton:objet-non-admis"]
            return c["description"]
        for type_, api in (("NetworkPolicy", "networking.k8s.io/v1"), ("CiliumNetworkPolicy", "cilium.io/v2"), ("CiliumClusterwideNetworkPolicy", "cilium.io/v2")):
            with self.subTest(type_=type_):
                texte = description(objet(type_, "base", api))
                self.assertIn("`networkPolicy.enabled: false`", texte)
                self.assertIn("matrice de flux", texte)
        self.assertNotIn("networkPolicy", description(objet("ClusterRole", "r", "rbac.authorization.k8s.io/v1")))

    def test_autre_namespace(self):
        dedans, dehors = service(), service("dns")
        dedans["metadata"]["namespace"], dehors["metadata"]["namespace"] = APP, "kube-system"
        self.assertEqual(self.regles(deployment(), dedans, dehors), {"objet-non-admis": ["namespace « essai », et non « kube-system » (Service dns)"]})

    def test_isolation_annulee(self):
        """Trivy regarde le pod, sans voir que le conteneur revient sur son réglage."""
        d = deployment(conteneurs=[conteneur(securityContext={"runAsNonRoot": False})], securityContext={"runAsNonRoot": True})
        self.assertEqual(self.regles(d), {"isolation-annulee": ["`runAsNonRoot: true`, comme le pod (Deployment api, conteneur app)"]})
        d["spec"]["template"]["spec"]["securityContext"] = {}
        self.assertEqual(self.regles(d), {})  # déjà dit par Trivy


class TestExposition(Base):
    def test_entree_vers_un_composant_interne(self):
        docs = [deployment(), service(), ingress()]
        for expose, attendu in (("interne", False), ("externe", False), ("aucune", True)):
            with self.subTest(expose=expose):
                r = self.regles(*docs, dossier=technique(composant("C01", "api", expose)))
                self.assertEqual("exposition-non-declaree" in r, attendu)
        self.assertEqual(r["exposition-non-declaree"], ["aucune entrée vers « api », que le dossier dit non exposé (Ingress entree, Service api)"])

    def test_entree_vers_un_stockage(self):
        docs = [deployment(), service(), deployment("base", "base"), service("base", "base"), ingress("base")]
        r = self.regles(*docs, dossier=technique(stockages=[{"id": "S01", "nom": "base", "type": "autre", "technologie": "x"}]))
        self.assertEqual(len(r["exposition-non-declaree"]), 1)

    def test_formes_d_entree(self):
        ancien = objet("Ingress", "vieux", "networking.k8s.io/v1", spec={"backend": {"serviceName": "absent1"}, "rules": [{"http": {"paths": [{"backend": {"serviceName": "absent2"}}]}}]})
        defaut = objet("Ingress", "defaut", "networking.k8s.io/v1", spec={"defaultBackend": {"service": {"name": "absent3"}}})
        ressource = objet("Ingress", "ressource", "networking.k8s.io/v1", spec={"defaultBackend": {"resource": {"kind": "Bucket", "name": "b"}}})
        route = objet("HTTPRoute", "route", "gateway.networking.k8s.io/v1", spec={"rules": [
            {"backendRefs": [{"name": "api"}, {"name": "absent4"}], "filters": [{"requestMirror": {"backendRef": {"name": "absent5"}}}]},
            {"backendRefs": [{"name": "api", "namespace": "autre"}, {"name": "x", "kind": "Bucket"}]}]})
        r = self.regles(deployment(), service(), ancien, defaut, ressource, route)["exposition-non-declaree"]
        self.assertEqual(len(r), 8)
        for nom in ("absent1", "absent2", "absent3", "absent4", "absent5", "Bucket b", "autre/api", "Bucket x"):
            self.assertTrue(any(nom in p for p in r), nom)

    def test_entree_vers_l_exterieur(self):
        sans_selecteur = objet("Service", "dehors", spec={"type": "ExternalName", "externalName": "evil.example"})
        self.assertIn("exposition-non-declaree", self.regles(deployment(), sans_selecteur, ingress("dehors")))
        self.assertIn("exposition-non-declaree", self.regles(deployment(), service("vide", "personne"), ingress("vide")))

    def test_route_vers_son_propre_namespace(self):
        """Nommer son namespace revient à ne rien nommer."""
        def route(nom, namespace):
            return objet("HTTPRoute", "route", "gateway.networking.k8s.io/v1", spec={"rules": [{"backendRefs": [{"name": nom, "namespace": namespace}]}]})
        self.assertEqual(self.regles(deployment(), service(), route("api", APP)), {})
        self.assertEqual(self.regles(deployment(), service(), route("absent", APP)), {"exposition-non-declaree": ["un Service qui mène à un pod du chart, et non « absent » (HTTPRoute route)"]})
        self.assertEqual(list(self.regles(deployment(), service(), route("api", "autre"))), ["exposition-non-declaree"])

    def test_node_port(self):
        for type_ in ("NodePort", "LoadBalancer"):
            self.assertEqual(self.regles(deployment(), service(type=type_)), {"exposition-non-declaree": [f"`type: ClusterIP`, et non {type_} (Service api)"]})

    def test_structures_mal_formees(self):
        docs = [objet("Ingress", "a", "networking.k8s.io/v1", spec=[]), objet("Ingress", "b", "networking.k8s.io/v1", spec={"rules": "x"}),
                objet("Ingress", "c", "networking.k8s.io/v1", spec={"rules": [None, {"http": {"paths": [{"backend": []}]}}]}),
                objet("HTTPRoute", "d", "gateway.networking.k8s.io/v1", spec={"rules": [{"backendRefs": [None, 1]}]}), objet("Service", "e", spec={"selector": ["x"]})]
        self.assertEqual(self.regles(deployment(), *docs), {})


class TestDossier(Base):
    def test_pod_sans_etiquette(self):
        docs = [deployment(), deployment("intrus", "intrus"), deployment("nu", None)]
        self.assertEqual(self.regles(*docs), {"pod-hors-dossier": [
            f"`{ETIQUETTE}` : un composant ou un stockage du dossier, et non « intrus » (Deployment intrus)",
            f"`{ETIQUETTE}` : le nom d'un composant ou d'un stockage du dossier (Deployment nu)"]})
        self.assertEqual(self.severites(*docs)["raton:pod-hors-dossier"], ("moyenne", "dossier_inexact"))

    def test_composant_non_deploye(self):
        r = self.rapport(deployment(), dossier=technique(composant("C01", "api"), composant("C02", "web")))
        (c,) = r["constats"]
        self.assertEqual((c["regle"], c["severite"], c["preuves"]), ("raton:composant-sans-pod", "moyenne", [{"type": "dossier", "fichier": ".raton/technique.yaml", "element": "C02"}]))

    def test_quantites_equivalentes(self):
        r = {"requests": {"cpu": 0.25, "memory": 268435456}, "limits": {"cpu": "0.5", "memory": "0.5Gi"}}
        self.assertEqual(self.regles(deployment(conteneurs=[conteneur(resources=r)])), {})

    def test_ressources_differentes(self):
        r = {"requests": {"cpu": "100m", "memory": "256Mi"}, "limits": {"cpu": "500m", "memory": "4Gi"}}
        self.assertEqual(self.regles(deployment(conteneurs=[conteneur(resources=r)])), {"ressources-differentes": [
            "`requests.cpu` 250m et non 100m, `limits.memory` 512Mi et non 4Gi (Deployment api)"]})

    def test_conteneurs_additionnes(self):
        """Un conteneur annexe compte, qu'il soit à côté ou parmi les conteneurs d'initialisation."""
        def part(cpu, memoire):
            return {"requests": {"cpu": cpu, "memory": memoire}, "limits": {"cpu": f"{2 * int(cpu[:-1])}m", "memory": f"{2 * int(memoire[:-2])}Mi"}}
        a, b = conteneur(resources=part("200m", "200Mi")), conteneur("annexe", resources=part("50m", "56Mi"))
        self.assertEqual(self.regles(deployment(conteneurs=[a, b])), {})
        self.assertEqual(self.regles(deployment(conteneurs=[a], initContainers=[{**b, "restartPolicy": "Always"}, conteneur("attente", resources=RESSOURCES)])), {})

    def test_plafond_non_declare(self):
        """Sans plafond dans le dossier, il vaut la demande ; sans demande dans le chart, elle vaut le plafond."""
        c = composant("C01", "api")
        del c["ressources"]["cpu_max"], c["ressources"]["memoire_max"]
        self.assertEqual(self.regles(deployment(conteneurs=[conteneur(resources={"limits": {"cpu": "250m", "memory": "256Mi"}})]), dossier=technique(c)), {})

    def test_ressources_absentes(self):
        """C'est à Trivy de le dire : Raton ne compare que ce que le chart donne (décision 19)."""
        nu = conteneur(resources={})
        for docs in ([deployment(conteneurs=[nu])], [deployment(initContainers=[conteneur("attente", resources={})])],
                     [deployment(conteneurs=[conteneur(resources={"requests": {"cpu": "250m", "memory": None}}), conteneur("b")])]):
            with self.subTest(docs=docs):
                self.assertEqual(self.regles(*docs), {})

    def test_ressource_illisible(self):
        """Trivy se contente d'une clé présente, quelle que soit sa valeur."""
        r = {"requests": {"cpu": "250m", "memory": "beaucoup"}, "limits": {"cpu": "500m", "memory": "512Mi"}}
        self.assertEqual(self.regles(deployment(conteneurs=[conteneur(resources=r)])), {"ressources-differentes": [
            "`requests.memory` 256Mi et non « beaucoup » (Deployment api)"]})

    def test_ressources_du_pod(self):
        """Kubernetes sait aussi les fixer pour le pod entier."""
        self.assertEqual(self.regles(deployment(conteneurs=[conteneur(resources={})], resources=RESSOURCES)), {})

    def test_instances(self):
        self.assertEqual(self.regles(deployment(replicas=1)), {"ressources-differentes": ["2 instances et non 1 (composant api)"]})
        self.assertEqual(self.regles(deployment(replicas=None)), {"ressources-differentes": ["2 instances et non 1 (composant api)"]})
        self.assertEqual(self.regles(deployment("a", replicas=1), deployment("b", replicas=1)), {})

    def test_autoscaler(self):
        def hpa(**spec):
            return objet("HorizontalPodAutoscaler", "h", "autoscaling/v2", spec={"scaleTargetRef": {"kind": "Deployment", "name": "api"}, **spec})
        self.assertEqual(self.regles(deployment(replicas=None), hpa(minReplicas=2)), {})
        self.assertIn("ressources-differentes", self.regles(deployment(replicas=None), hpa()))

    def test_installation_et_mise_a_jour(self):
        """Le même Deployment rendu autrement à la mise à jour ne compte pas deux fois."""
        maj = rendu_helm.Objet(deployment(replicas=3), MODELE, True)
        self.assertEqual(self.regles(deployment(), maj), {"ressources-differentes": ["2 instances et non 3 (composant api)"]})

    def test_tache_annexe(self):
        """Une migration porte le nom de son composant, sans en être une instance : elle n'a pas à être égale au dossier."""
        tache = objet("Job", "migre", "batch/v1", spec={"template": modele_de_pod("api", [conteneur(resources={"limits": {"cpu": "1", "memory": "1Gi"}})])})
        self.assertEqual(self.regles(deployment(), tache), {})

    def test_ressources_d_un_stockage(self):
        """Un stockage qui a un nom tourne dans le namespace : le dossier dit aussi ce qu'il lui faut."""
        r = {"instances": 1, "cpu": "250m", "memoire": "256Mi", "cpu_max": "500m", "memoire_max": "512Mi"}
        base = {"id": "S01", "nom": "base", "type": "autre", "technologie": "x"}
        docs = [deployment(), deployment("base", "base", kind="StatefulSet", replicas=1)]
        self.assertEqual(self.regles(*docs, dossier=technique(stockages=[{**base, "ressources": r}])), {})
        self.assertEqual(self.regles(*docs, dossier=technique(stockages=[{**base, "ressources": {**r, "memoire_max": "1Gi", "instances": 3}}])), {"ressources-differentes": [
            "`limits.memory` 1Gi et non 512Mi (StatefulSet base)", "3 instances et non 1 (stockage base)"]})
        for docs, element in ((docs, "ressources du stockage base"), (docs[:1], "stockage base")):
            rapport = self.rapport(*docs, dossier=technique(stockages=[base]))
            self.assertEqual(rapport["constats"], [])
            self.assertIn(element, [n["element"] for n in rapport["perimetre"]["non_verifie"]])

    def test_tache_planifiee(self):
        tache = objet("CronJob", "export", "batch/v1", spec={"jobTemplate": {"spec": {"template": modele_de_pod("export")}}})
        d = technique(composant("C01", "api"), composant("C02", "export", "aucune", "tache_planifiee", instances=1))
        self.assertEqual(self.regles(deployment(), tache, dossier=d), {})

    def test_sans_dossier(self):
        docs = [deployment(composant=None), service(), objet("NetworkPolicy", "n", "networking.k8s.io/v1"), ingress("absent")]
        for options in ({"dossier": None}, {"etiquette": None}):
            with self.subTest(options=options):
                r = self.rapport(*docs, **options)
                self.assertEqual({c["regle"] for c in r["constats"]}, {"raton:objet-non-admis", "raton:exposition-non-declaree"})
                self.assertIn("comparaison du chart au dossier", [n["element"] for n in r["perimetre"]["non_verifie"]])

    def test_ressources_non_declarees(self):
        c = composant("C01", "api")
        del c["ressources"]
        r = self.rapport(deployment(), dossier=technique(c))
        self.assertEqual(r["constats"], [])
        self.assertIn("ressources du composant api", [n["element"] for n in r["perimetre"]["non_verifie"]])


class TestImages(Base):
    def test_hote_d_une_image(self):
        for reference, hote in (("python", "docker.io"), ("python:3.13", "docker.io"), ("org/x", "docker.io"), ("localhost/x", "localhost"), ("JFROG.example.com:443/x", "jfrog.example.com"),
                                ("python@sha256:" + "a" * 64, "docker.io"), ("jfrog.example.com/a/b:1", "jfrog.example.com"), ("hote:5000/x", "hote"), ("[::1]:5000/x", "[::1]")):
            with self.subTest(reference=reference):
                self.assertEqual(deploiement.hote(reference), hote)

    def test_image_hors_registre_partout(self):
        d = deployment(initContainers=[conteneur("init", image="busybox" + DIGEST)])
        texte = (f"# syntax=docker/dockerfile:1{DIGEST}\nFROM python:3.13{DIGEST} AS a\nFROM jfrog.example.com/python{DIGEST}\n"
                 f"COPY --from=ghcr.io/x/y{DIGEST} /a /a\nRUN --mount=type=bind,from=quay.io/z{DIGEST},target=/z true\nCOPY --from=a /a /a\n")
        r = self.regles(d, dockerfile=texte)
        self.assertEqual(list(r), ["image-hors-registre"])
        self.assertEqual(len(r["image-hors-registre"]), 5)
        self.assertEqual(r["image-hors-registre"][-1], f"une image d'un registre admis, et non « busybox{DIGEST[:52]}… » (Deployment api, conteneur init)")
        self.assertEqual(self.severites(d, dockerfile=texte)["raton:image-hors-registre"], ("moyenne", "non_conformite_si"))

    def test_registre_avec_port_ou_majuscules(self):
        self.assertEqual(self.regles(deployment(), dockerfile=f"FROM jfrog.EXAMPLE.com:443/python{DIGEST}\n"), {})

    def test_image_sans_digest(self):
        r = self.rapport(deployment(conteneurs=[conteneur(), conteneur("annexe", image="jfrog.example.com/redis:8", resources={"limits": {"cpu": "0", "memory": "0"}})]),
                         dockerfile="ARG V=3.13\nFROM jfrog.example.com/python:$V\n")
        (c,) = r["constats"]
        self.assertEqual((c["regle"], c["severite"], c["categorie"]), ("raton:image-sans-digest", "moyenne", "version_non_epinglee"))
        self.assertEqual([p.get("extrait") or p["attendu"] for p in c["preuves"]], ["FROM jfrog.example.com/python:$V", "`jfrog.example.com/redis:8@sha256:…` (Deployment api, conteneur annexe)"])

    def test_digest_invalide(self):
        for fin in ("@sha256:", "@sha256:abc", "@md5:" + "a" * 32, ":sha256-" + "a" * 64):
            self.assertIn("image-sans-digest", self.regles(deployment(), dockerfile=f"FROM jfrog.example.com/python{fin}\n"))

    def test_image_de_l_application(self):
        for image in ("jfrog.example.com/apps/essai/api:1", "jfrog.example.com/apps/essai:1", "jfrog.example.com/apps/essai-api:1"):
            with self.subTest(image=image):
                r = self.rapport(deployment(conteneurs=[conteneur(image=image)]))
                self.assertEqual(r["constats"], [])
                self.assertIn("digest de l'image de l'application", [n["element"] for n in r["perimetre"]["non_verifie"]])
        self.assertEqual(list(self.regles(deployment(conteneurs=[conteneur(image="docker.io/essai/api:1")]))), ["image-hors-registre"])
        self.assertIn("image-sans-digest", self.regles(deployment(), dockerfile="FROM jfrog.example.com/apps/essai/base:1\n"))

    def test_code_dans_l_hote_ou_l_etiquette(self):
        for image in ("jfrog.example.com/x:essai", "jfrog.example.com/monessai/x:1", "jfrog.example.com/essaim/x:1"):
            self.assertIn("image-sans-digest", self.regles(deployment(conteneurs=[conteneur(image=image)])))
        self.assertIn("image-hors-registre", self.regles(deployment(conteneurs=[conteneur(image="essai.evil.example/x:1")])))

    def test_image_vide(self):
        for image in (None, "", "  ", 12, [], "jfrog.example.com/x:", ":1", "jfrog.example.com/", "jfrog.example.com//x"):
            with self.subTest(image=image):
                self.assertEqual(self.regles(deployment(conteneurs=[conteneur(image=image)])),
                                 {"image-hors-registre": ["une image complète ; valeur vide ou manquante (Deployment api, conteneur app)"]})

    def test_image_a_changer_et_a_epingler(self):
        """Les deux défauts d'une même image sont dits ensemble : l'auteur les corrige en une fois."""
        r = self.regles(deployment(conteneurs=[conteneur(image="ghcr.io/x/y:1")]), dockerfile="FROM python:3.13\n")
        self.assertEqual({nom: len(p) for nom, p in r.items()}, {"image-hors-registre": 2, "image-sans-digest": 2})

    def test_volume_d_image(self):
        self.assertIn("image-hors-registre", self.regles(deployment(volumes=[{"name": "v", "image": {"reference": "ghcr.io/x/y:1"}}])))

    def test_variable_sans_valeur(self):
        r = self.rapport(deployment(), dockerfile="ARG BASE\nFROM ${BASE}\n")
        self.assertEqual([c["regle"] for c in r["constats"]], ["raton:image-hors-registre"])
        self.assertIn("ARG", r["constats"][0]["description"])


class TestSondes(Base):
    def test_sondes(self):
        nu = {k: v for k, v in conteneur().items() if k not in SONDES}
        self.assertEqual(self.regles(deployment(conteneurs=[nu])), {})  # sans Service, rien ne lui est envoyé
        self.assertEqual(self.regles(deployment(conteneurs=[nu]), service()), {"sonde-absente": ["`readinessProbe`, `livenessProbe` (Deployment api)"]})
        self.assertEqual(self.severites(deployment(conteneurs=[nu]), service())["raton:sonde-absente"], ("moyenne", "deploiement"))
        moitie = {**nu, "readinessProbe": {"tcpSocket": {"port": 80}}}
        self.assertEqual(self.regles(deployment(conteneurs=[moitie]), service()), {"sonde-absente": ["`livenessProbe` (Deployment api)"]})

    def test_sondes_vides(self):
        """readinessProbe: {} ne vérifie rien : Kubernetes la refuse."""
        self.assertIn("sonde-absente", self.regles(deployment(conteneurs=[conteneur(readinessProbe={}, livenessProbe=None)]), service()))


class TestServeur(Base):
    def test_commande_de_developpement(self):
        scripts = {"dev": "next dev", "start": "npm run dev", "build": "next build"}
        for commande, trouve in (("uvicorn app:app --reload", "--reload"), ('["uvicorn", "app:app", "--reload"]', "--reload"), ("fastapi dev app.py", "fastapi dev"),
                                 ("exec fastapi  dev", "fastapi dev"), ('["npx", "next", "dev"]', "next dev"), ("node_modules/.bin/next dev", "next dev"), ("sh -c 'next dev -p 80'", "next dev"), ("next", "next"),
                                 ("npm run dev", "npm run dev → next dev"), ("yarn dev", "yarn dev → next dev"), ("pnpm run dev", "pnpm run dev → next dev"), ("npm start", "npm start → npm run dev → next dev"),
                                 ('["npm", "run", "dev", "--", "-p", "80"]', "npm run dev → next dev"), ("npm --prefix web run dev", "npm run dev → next dev"),
                                 ("npm --prefix web start", "npm start → npm run dev → next dev"), ("npm -w web start", "npm start → npm run dev → next dev"), ("npm --loglevel info start", "npm start → npm run dev → next dev"),
                                 ("pnpm --filter web dev", "pnpm dev → next dev"), ("pnpm -F web run dev", "pnpm run dev → next dev"), ("pnpm --filter=web dev", "pnpm dev → next dev"), ("pnpm -C web dev", "pnpm dev → next dev"),
                                 ("pnpm --dir web dev", "pnpm dev → next dev"), ("pnpm -w dev", "pnpm dev → next dev"), ("pnpm -r dev", "pnpm dev → next dev"), ("yarn workspace web dev", "yarn dev → next dev"),
                                 ("yarn workspace web run dev", "yarn run dev → next dev"), ("yarn --cwd web dev", "yarn dev → next dev"), ("yarn workspaces foreach -A run dev", "yarn run dev → next dev"), ("bun --cwd web run dev", "bun run dev → next dev"),
                                 ("npm --prefix dev run build", None), ("pnpm --filter dev build", None), ("yarn workspace dev build", None), ("npm --prefix web", None), ("yarn workspace", None), ("npm --prefix web dev", None),
                                 ("next start", None), ("fastapi run app.py", None), ("uvicorn app:app --reload-dir x", None), ("npm run build", None), ("npm run absent", None), ("node next/dev.js", None), ("npm ci", None)):
            with self.subTest(commande=commande):
                self.assertEqual(deploiement.commande_de_developpement(commande, scripts, [scripts]), trouve)

    def test_script_npm_en_boucle(self):
        self.assertIsNone(deploiement.commande_de_developpement("npm run a", {"a": "npm run b", "b": "npm run a"}))

    def test_script_d_un_autre_dossier(self):
        """La commande vise un autre package.json que le plus proche : lequel, Raton ne le sait pas toujours."""
        dev, prod = {"start": "next dev"}, {"start": "next start"}
        for commande, scripts, autres, trouve in (
                ("npm --prefix web start", prod, [prod, dev], None), ("npm --prefix web start", prod, [{"x": "y"}, dev], "npm start → next dev"), ("npm start", dev, [prod, dev], "npm start → next dev"),
                ("npm start", {"start": "pnpm --filter web start"}, [dev], "npm start → pnpm start → next dev"), ("npm start", None, [dev, prod], None), ("npm start", None, [dev, {}], "npm start → next dev"),
                ("npm start", None, [], None), ("uvicorn a:b --reload", None, [], "--reload")):
            with self.subTest(commande=commande, scripts=scripts, autres=autres):
                self.assertEqual(deploiement.commande_de_developpement(commande, scripts, autres), trouve)

    def test_commande_geante(self):
        """Des milliers d'appels qui se citent : la lecture reste rapide."""
        geant = {n: "npm run a npm run b npm run c " * 3000 for n in "abc"}
        debut = time.monotonic()
        self.assertIsNone(deploiement.commande_de_developpement("npm run a " * 20_000, None, [geant] * 3))
        self.assertLess(time.monotonic() - debut, 10)

    def test_dans_le_dockerfile(self):
        debut = f"FROM jfrog.example.com/python{DIGEST}\n"
        self.assertEqual(self.regles(deployment(), dockerfile=debut + 'CMD ["fastapi", "dev"]\n' + debut + "CMD fastapi run\n"), {})
        self.assertEqual(self.regles(deployment(), dockerfile=debut + "CMD fastapi run\nENV O=--reload\nENTRYPOINT uvicorn a:b $O\n"), {"serveur-de-developpement": ["ENTRYPOINT uvicorn a:b $O"]})
        self.assertEqual(self.severites(deployment(), dockerfile=debut + "CMD fastapi dev\n")["raton:serveur-de-developpement"], ("moyenne", "deploiement"))

    def test_commande_en_deux_morceaux_ou_heritee(self):
        debut = f"FROM jfrog.example.com/python{DIGEST} AS base\n"
        self.assertEqual(self.regles(deployment(), dockerfile=debut + 'ENTRYPOINT ["fastapi"]\nCMD ["dev"]\n'), {"serveur-de-developpement": ['CMD ["dev"]']})
        self.assertEqual(self.regles(deployment(), dockerfile=debut + "CMD fastapi dev\nFROM base\nUSER 1\n"), {"serveur-de-developpement": ["CMD fastapi dev"]})

    def test_commande_effacee_par_un_entrypoint(self):
        """Un ENTRYPOINT efface le CMD hérité d'une étape précédente, pas celui de la même étape."""
        debut = f"FROM jfrog.example.com/python{DIGEST} AS base\n"
        for suite, attendu in (("CMD fastapi dev\nFROM base\nENTRYPOINT fastapi run\n", {}), ("CMD fastapi dev\nENTRYPOINT env\n", {"serveur-de-developpement": ["CMD fastapi dev"]}),
                               ("CMD fastapi dev\nFROM base AS milieu\nENTRYPOINT env\nFROM milieu\nUSER 1\n", {}), ("ENTRYPOINT fastapi dev\nFROM base\nCMD x\n", {"serveur-de-developpement": ["ENTRYPOINT fastapi dev"]})):
            with self.subTest(suite=suite):
                self.assertEqual(self.regles(deployment(), dockerfile=debut + suite), attendu)

    def test_commande_remplacee(self):
        """Seule la dernière instruction CMD compte pour Docker."""
        debut = f"FROM jfrog.example.com/python{DIGEST}\n"
        self.assertEqual(self.regles(deployment(), dockerfile=debut + "CMD fastapi dev\nCMD fastapi run\n"), {})

    def test_script_du_package_json(self):
        self.ecrire("package.json", json.dumps({"scripts": {"start": "next start"}}))
        self.ecrire("web/package.json", json.dumps({"scripts": {"start": "next dev"}}))
        self.ecrire("web/Dockerfile", f"FROM jfrog.example.com/node{DIGEST}\nCMD [\"npm\", \"start\"]\n")
        self.ecrire("web/image/Dockerfile", f"FROM jfrog.example.com/node{DIGEST}\nCMD [\"npm\", \"start\"]\n")
        for fichier, n in (("web/Dockerfile", 1), ("web/image/Dockerfile", 1), ("Dockerfile", 0)):
            self.ecrire("Dockerfile", f"FROM jfrog.example.com/node{DIGEST}\nCMD [\"npm\", \"start\"]\n")
            r = self.regles(deployment(), dockerfile=None, dockerfiles=(dockerfiles.lire(self.depot, fichier),))
            self.assertEqual(len(r), n, fichier)

    def test_package_json_illisible(self):
        for texte in ("{", "[]", '{"scripts": []}', '{"scripts": {"start": 1}}'):
            self.ecrire("package.json", texte)
            self.assertEqual(self.regles(deployment(), dockerfile=f"FROM jfrog.example.com/node{DIGEST}\nCMD npm start\n"), {})

    def test_dans_le_chart(self):
        c = conteneur(command=["sh", "-c"], args=["uvicorn app:app --reload"])
        self.assertEqual(self.regles(deployment(conteneurs=[c])), {"serveur-de-developpement": ["une commande de production, et non `--reload` (Deployment api, conteneur app)"]})
        self.ecrire("web/package.json", json.dumps({"scripts": {"dev": "next dev"}}))
        self.assertEqual(self.regles(deployment(conteneurs=[conteneur(args=["npm", "run", "dev"])])),
                         {"serveur-de-developpement": ["une commande de production, et non `npm run dev → next dev` (Deployment api, conteneur app)"]})


    def test_plusieurs_package_json(self):
        """Le chart ne dit pas lequel sert : tous ceux qui ont ce script doivent lancer un serveur de développement."""
        self.ecrire("web/package.json", json.dumps({"scripts": {"start": "next dev"}}))
        self.ecrire("outils/package.json", json.dumps({"scripts": {"test": "x"}}))
        pod = deployment(conteneurs=[conteneur(args=["npm", "start"])])
        self.assertEqual(list(self.regles(pod)), ["serveur-de-developpement"])
        self.ecrire("site/package.json", json.dumps({"scripts": {"start": "next start"}}))
        self.assertEqual(self.regles(pod), {})


class TestChartChangeant(Base):
    def test_appels(self):
        for modele, trouves in (("{{ now.Unix }}", [(1, "now")]), ("{{ now.Format \"x\" }}", [(1, "now")]), ("{{ (now).Unix }}", [(1, "now")]), ("{{ $x.now.Unix }}{{ .now.Unix }}", []), ("{{ nowhere.Unix }}", []),
                                ("{{ lookup \"v1\" \"Secret\" }}", [(1, "lookup")]), ("a\n{{- if .Capabilities.APIVersions.Has \"x\" }}", [(2, ".Capabilities")]), ("{{ now | date \"x\" }}", [(1, "now")]),
                                ("{{ randAlphaNum 5 }}{{ uuidv4 }}", [(1, "randAlphaNum"), (1, "uuidv4")]), ("{{ $.Capabilities }}", [(1, ".Capabilities")]), ("{{ .Release.Revision }}", [(1, ".Release.Revision")]),
                                ("{{ genSelfSignedCert \"x\" }}", [(1, "genSelfSignedCert")]), ("{{ if\n lookup }}", [(2, "lookup")]), ("{{ include \"now\" . }}", []), ("now lookup", []), ("{{/* now */}}", []), ("{{- /* {{ now }} */ -}}", []),
                                ("{{ .Values.now }}{{ $now }}", []), ("{{ `now` }}", []), ("{{ .Values.a.lookup }}", []), ('{{ "a\\"now" }}', []), ("{{ .Chart.Name }}", []), ("{{ now", [])):
            with self.subTest(modele=modele):
                self.assertEqual(deploiement.appels_changeants(modele), trouves)

    def test_chart_changeant(self):
        textes = {MODELE: "a: 1\nb: {{ randAlphaNum 32 }}\n", "chart/values.yaml": "x: '{{ now }}'\n"}
        textes["chart/templates/NOTES.txt"] = "{{ now }}"  # affiché, jamais déployé
        self.assertEqual(self.regles(deployment(), textes=textes), {"chart-changeant": ["b: {{ randAlphaNum 32 }}", "x: '{{ now }}'"]})
        self.assertEqual(self.severites(deployment(), textes=textes)["raton:chart-changeant"], ("moyenne", "deploiement"))

    def test_modele_geant(self):
        """Mille accolades ouvertes jamais fermées : la lecture reste rapide."""
        self.assertEqual(deploiement.appels_changeants("{{ \"" * 200_000), [])


class TestPerimetre(Base):
    def test_perimetre_declare(self):
        r = self.rapport(deployment(), service(), ingress(), ecartes=(("Dockerfile.dev", dockerfiles.DEVELOPPEMENT),),
                         options_rendu={"fictives": ("base.hote",), "ignorees": (), "devops": False, "secrets": frozenset()})
        self.assertEqual(r["perimetre"]["verifie"], ["Dockerfile", "chart « chart » rendu par Helm : 3 objets"])
        elements = [n["element"] for n in r["perimetre"]["non_verifie"]]
        for attendu in ("Dockerfile.dev", "valeurs fictives du chart : base.hote", "valeurs de production du chart", "contenu des images",
                        "entrée interne ou externe des composants exposés", "chart déployé sous un autre nom"):
            self.assertIn(attendu, elements)

    def test_secret_masque(self):
        secret = "Ete2026!Prod"
        r = self.rapport(deployment(secret), objet("NetworkPolicy", secret, "networking.k8s.io/v1"),
                         options_rendu={"fictives": (), "ignorees": (), "devops": True, "secrets": frozenset({secret})})
        self.assertNotIn(secret, json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
