"""Tests de la conversion des réglages vus par Trivy (convertisseur_trivy_config.py).

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests
"""

import json
import time
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import constats  # noqa: E402
import convertisseur_trivy_config as tc  # noqa: E402
import note  # noqa: E402
import raton_formats  # noqa: E402
import rendu_helm  # noqa: E402

EXEMPLES = RACINE / "tests" / "exemples" / "palier_kubernetes"
SHA = "4e3d3e49bc553b5ff0d6f7203f4791cf783997fb"
SECRET = "Ete2026!Prod"
CONTENEUR = ("KSV-0001", "KSV-0003", "KSV-0004", "KSV-0012", "KSV-0104", "KSV-0106")  # sans securityContext


def deploiement(nom="api", conteneurs=("un",), pod=None, **conteneur):
    return {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": nom}, "spec": {"template": {"spec": {
        "containers": [{"name": c, "image": "x:1", **conteneur} for c in conteneurs], **(pod or {})}}}}


class Base(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.addCleanup(self._rep.cleanup)
        self.depot = Path(self._rep.name) / "depot"
        self.dossier = Path(self._rep.name) / "compose"
        self.depot.mkdir()
        self.resultats = []

    def ecrire(self, fichier, texte):
        chemin = self.depot / fichier
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(texte, encoding="utf-8")

    def rendu(self, *docs, textes=None, modele="chart/templates/a.yaml", **autres):
        for fichier, texte in (textes or {}).items():
            self.ecrire(fichier, texte)
        valeurs = {"fictives": (), "ignorees": (), "devops": True, "secrets": frozenset(), **autres}
        return rendu_helm.Rendu("chart", tuple(rendu_helm.Objet(d, modele, False) for d in docs), textes=textes or {}, **valeurs)

    def composer(self, *fichiers, rendu=None):
        self.r = rendu
        self.c = tc.composer(self.depot, fichiers, rendu, self.dossier)

    def alerte(self, cible, *ids, debut=None, fin=None, **champs):
        """Des alertes de Trivy sur un des fichiers composés."""
        cause = {"StartLine": debut, "EndLine": fin or debut} if debut else {}
        self.resultats.append({"Target": cible, "Class": "config", "Misconfigurations": [
            {"ID": i, "Title": "titre", "Message": "message", "Severity": "LOW", "Status": "FAIL", "CauseMetadata": cause, **champs} for i in ids]})

    def ligne(self, cible, debut):
        """Numéro de la ligne du fichier composé qui commence ainsi."""
        lignes = (self.dossier / cible).read_text(encoding="utf-8").splitlines()
        (n,) = [i for i, l in enumerate(lignes, 1) if l.strip().startswith(debut)]
        return n

    def rapport(self, **options):
        r = tc.rapport_trivy_config(self.depot, SHA, "0.76.1", {"Results": self.resultats}, self.c, self.r, **options)
        self.assertEqual(constats.valider_document(r)[1], [])
        self.assertNotIn("refute", [v[1] for v in constats.verifier(r, self.depot)])
        return r

    def constats(self, **options):
        return self.rapport(**options)["constats"]


class TestRegles(unittest.TestCase):
    def test_toutes_les_regles_sont_rangees(self):
        regles = (EXEMPLES / "regles_trivy.txt").read_text().split()
        self.assertEqual(len(regles), 197)
        rangees = [i for e in tc.EXIGENCES.values() for i in e.attendus]
        self.assertEqual(len(rangees), len(set(rangees)))
        for regle in regles:
            with self.subTest(regle=regle):
                self.assertNotEqual(regle in rangees, tc.ecartee(regle) is not None)
        self.assertEqual(set(rangees) - set(regles), set())
        self.assertEqual(set(tc.ECARTEES) - set(regles), set())


class TestComposer(Base):
    def test_aucun_nom_choisi_par_l_auteur(self):
        self.ecrire("api/Dockerfile", "FROM a:1\n")
        self.composer("api/Dockerfile", rendu=self.rendu(deploiement("../../x")))
        self.assertEqual(sorted(p.relative_to(self.dossier).as_posix() for p in self.dossier.rglob("*") if p.is_file()),
                         ["dockerfiles/0/Dockerfile", "objets/0.yaml"])
        self.assertEqual(self.c.dockerfiles, {"dockerfiles/0/Dockerfile": "api/Dockerfile"})

    def test_annotation_qui_ignore(self):
        d = deploiement()
        d["metadata"]["annotations"] = {"note": "x\n# trivy:ignore:* #tfsec:ignore:*"}
        self.ecrire("Dockerfile", "#trivy:ignore:DS-0002\nFROM a:1\n")
        self.composer("Dockerfile", rendu=self.rendu(d))
        for chemin in ("dockerfiles/0/Dockerfile", "objets/0.yaml"):
            self.assertNotRegex((self.dossier / chemin).read_text(), "(trivy|tfsec):")

    def test_textes_restent_des_textes(self):
        """« yes » entre guillemets dans le chart est un texte : relu par Trivy, il doit le rester."""
        d = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "c"}, "data": {"on": "yes", "n": "0x10", "d": "2026-01-01", "v": "", "l": "a\nb"},
             "vrai": True, "rien": None, "nombre": 1.5}
        self.composer(rendu=self.rendu(d))
        texte = (self.dossier / "objets/0.yaml").read_text()
        del d["rien"]
        self.assertEqual(rendu_helm.lire_yaml(texte), [d])
        self.assertIn('"on": "yes"', texte)

    def test_cle_sans_valeur(self):
        """Pour Kubernetes, « memory: null » ne fixe rien ; Trivy y verrait un plafond."""
        self.composer(rendu=self.rendu(deploiement(resources={"limits": {"cpu": "1", "memory": None}, "requests": None})))
        (c,) = yaml.safe_load((self.dossier / "objets/0.yaml").read_text(encoding="utf-8"))["spec"]["template"]["spec"]["containers"]
        self.assertEqual(c, {"name": "un", "image": "x:1", "resources": {"limits": {"cpu": "1"}}})

    def test_objet_partage_recopie(self):
        commun = {"runAsNonRoot": True}
        self.composer(rendu=self.rendu(deploiement(conteneurs=("un", "deux"), securityContext=commun)))
        self.assertNotIn("&id", (self.dossier / "objets/0.yaml").read_text())

    def test_document_incomplet_ecarte(self):
        self.composer(rendu=self.rendu({"kind": "Pod"}, {"apiVersion": "v1", "kind": "Pod", "metadata": []}, deploiement()))
        self.assertEqual([o.doc["kind"] for o in self.c.objets.values()], ["Deployment"])


class TestManquants(Base):
    def test_fichier_non_examine(self):
        self.ecrire("api/Dockerfile", "FROM a:1\n")
        self.composer("api/Dockerfile", rendu=self.rendu(deploiement(), deploiement("web")))
        self.assertEqual(tc.manquants({}, self.c), ["api/Dockerfile", "Deployment api", "Deployment web"])
        self.assertEqual(tc.manquants({"Results": [{"Target": "dockerfiles/0/Dockerfile"}, {"Target": "objets/1.yaml"}]}, self.c), ["Deployment api"])

    def test_objet_inconnu_non_examine(self):
        self.composer(rendu=self.rendu({"apiVersion": "cilium.io/v2", "kind": "CiliumNetworkPolicy", "metadata": {"name": "p"}}))
        self.assertEqual(tc.manquants({"Results": []}, self.c), [])


class TestObjets(Base):
    def test_un_constat_par_exigence(self):
        self.composer(rendu=self.rendu(deploiement(conteneurs=("un", "deux"))))
        for nom in ("un", "deux"):
            debut = self.ligne("objets/0.yaml", f'- "name": "{nom}"')
            self.alerte("objets/0.yaml", *CONTENEUR, debut=debut, fin=debut + 1, Message="container should drop all")
        (c,) = self.constats()
        self.assertEqual((c["id"], c["regle"], c["severite"], c["categorie"], c["confiance"]), ("T01", "trivy:conteneur-isole", "haute", "deploiement", "elevee"))
        self.assertEqual(c["preuves"], [{"type": "absence", "emplacement": "chart/templates/a.yaml", "attendu":
                         "`allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`, `runAsNonRoot: true`, `seccompProfile.type: RuntimeDefault` "
                         f"(Deployment api, conteneur {n})"} for n in ("un", "deux")])

    def test_severite_de_l_exigence(self):
        self.composer(rendu=self.rendu(deploiement()))
        self.alerte("objets/0.yaml", "KSV-0106", debut=9, Severity="LOW")
        self.alerte("objets/0.yaml", "KSV-0014", debut=9, Severity="HIGH")
        self.assertEqual([(c["regle"], c["severite"]) for c in self.constats()], [("trivy:conteneur-isole", "haute"), ("trivy:bonnes-pratiques", "basse")])

    def test_ressources_absentes(self):
        """Trivy le vérifie, conteneurs de démarrage compris : Raton lui laisse ce contrôle (décision 19)."""
        self.composer(rendu=self.rendu(deploiement(pod={"initContainers": [{"name": "attente", "image": "x:1"}]})))
        for nom, regles in (("attente", ("KSV-0011", "KSV-0015", "KSV-0016", "KSV-0018")), ("un", ("KSV-0018",))):
            self.alerte("objets/0.yaml", *regles, debut=self.ligne("objets/0.yaml", f'- "name": "{nom}"'), Severity="LOW")
        (c,) = self.constats()
        self.assertEqual((c["regle"], c["severite"], c["categorie"]), ("trivy:ressources-absentes", "moyenne", "deploiement"))
        self.assertEqual([p["attendu"] for p in c["preuves"]], [
            "`limits.cpu`, `requests.cpu`, `requests.memory`, `limits.memory` (Deployment api, conteneur attente)", "`limits.memory` (Deployment api, conteneur un)"])

    def test_regle_inconnue(self):
        self.composer(rendu=self.rendu(deploiement()))
        self.alerte("objets/0.yaml", "KSV-9999", Title="Something new")
        (c,) = self.constats()
        self.assertEqual((c["regle"], c["severite"], c["preuves"][0]["attendu"]), ("trivy:regle-inconnue", "basse", "KSV-9999 : Something new (Deployment api)"))

    def test_regle_ecartee(self):
        self.composer(rendu=self.rendu(deploiement()))
        self.alerte("objets/0.yaml", "KSV-0125", "KSV-0110", "KCV-0001")
        self.assertEqual(self.constats(), [])

    def test_absence_de_security_context(self):
        """Trivy signale aussi un pod sans securityContext dont tous les conteneurs sont bien réglés :
        chaque réglage qui manque a déjà sa règle."""
        self.composer(rendu=self.rendu(deploiement()))
        self.alerte("objets/0.yaml", "KSV-0118")
        self.assertEqual(self.constats(), [])

    def test_reglage_dangereux_cite_au_modele(self):
        docs = [deploiement(securityContext={"privileged": True}, pod={"hostNetwork": True})]
        modele = {"chart/templates/a.yaml": "# privileged: true\nspec:\n  hostNetwork: {{ .Values.h }}\n  x: {privileged: yes}\n", "chart/values.yaml": "h: true\n"}
        self.composer(rendu=self.rendu(*docs, textes=modele))
        self.alerte("objets/0.yaml", "KSV-0017", debut=self.ligne("objets/0.yaml", "- "))
        self.alerte("objets/0.yaml", "KSV-0009")
        (c,) = self.constats()
        self.assertEqual(c["preuves"], [
            {"type": "code", "fichier": "chart/templates/a.yaml", "lignes": [4, 4], "extrait": "x: {privileged: yes}"},
            {"type": "absence", "emplacement": "chart/templates/a.yaml", "attendu": "`hostNetwork: false` (Deployment api)"}])

    def test_reglage_dangereux_deux_fois(self):
        textes = {"chart/templates/b.yaml": "privileged: true\n", "chart/templates/c.yaml": "privileged: true\n"}
        self.composer(rendu=self.rendu(deploiement(securityContext={"privileged": True}), textes=textes))
        self.alerte("objets/0.yaml", "KSV-0017", debut=self.ligne("objets/0.yaml", "- "))
        self.assertEqual([p["type"] for p in self.constats()[0]["preuves"]], ["absence"])

    def test_reglage_d_un_autre_modele(self):
        """Hors du modèle de l'objet, seul values.yaml peut être en cause."""
        for fichier, type_ in (("chart/templates/b.yaml", "absence"), ("chart/templates/_aides.tpl", "absence"), ("chart/values.yaml", "code"), ("chart/charts/x/values.yaml", "code")):
            with self.subTest(fichier=fichier):
                self.resultats.clear()
                self.composer(rendu=self.rendu(deploiement(securityContext={"privileged": True}), textes={"chart/templates/a.yaml": "x: 1\n", fichier: "privileged: true\n"}))
                self.alerte("objets/0.yaml", "KSV-0017", debut=self.ligne("objets/0.yaml", "- "))
                (p,) = self.constats()[0]["preuves"]
                self.assertEqual((p["type"], p.get("fichier", fichier)), (type_, fichier))

    def test_secret_connu_a_cote_du_reglage(self):
        """Le secret qu'un autre contrôle a trouvé sur la ligne citée est masqué ; seul, il ne le serait pas."""
        connu = "zq81kfpw"
        for connus, visible in (((), True), ((connu,), False)):
            with self.subTest(connus=connus):
                self.resultats.clear()
                self.composer(rendu=self.rendu(deploiement(securityContext={"privileged": True}), textes={"chart/templates/a.yaml": f"x: {{privileged: true, note: {connu}}}\n"}))
                self.alerte("objets/0.yaml", "KSV-0017", debut=self.ligne("objets/0.yaml", "- "))
                (p,) = self.constats(connus=connus)[0]["preuves"]
                self.assertEqual((p["type"], connu in p["extrait"]), ("code", visible))

    def test_reglage_oublie_n_est_pas_celui_du_voisin(self):
        """allowPrivilegeEscalation absent d'un conteneur, à vrai dans un autre du même modèle."""
        d = deploiement(conteneurs=("un", "deux"))
        d["spec"]["template"]["spec"]["containers"][1]["securityContext"] = {"allowPrivilegeEscalation": True}
        self.composer(rendu=self.rendu(d, textes={"chart/templates/a.yaml": "x\nallowPrivilegeEscalation: true\n"}))
        for nom in ("un", "deux"):
            self.alerte("objets/0.yaml", "KSV-0001", debut=self.ligne("objets/0.yaml", f'- "name": "{nom}"'))
        self.assertEqual([p["type"] for p in self.constats()[0]["preuves"]], ["absence", "code"])

    def test_seccomp_regle_sur_le_pod(self):
        """Trivy ne lit pas toujours le réglage du pod ; pour Kubernetes, il vaut pour ses conteneurs."""
        for type_, attendu in (("RuntimeDefault", 0), ("Unconfined", 1)):
            with self.subTest(type=type_):
                self.resultats.clear()
                self.composer(rendu=self.rendu(deploiement(pod={"securityContext": {"seccompProfile": {"type": type_}}})))
                self.alerte("objets/0.yaml", "KSV-0030", "KSV-0104", debut=self.ligne("objets/0.yaml", "- "))
                self.assertEqual(len(self.constats()), attendu)

    def test_capacite_ajoutee(self):
        self.composer(rendu=self.rendu(deploiement()))
        self.alerte("objets/0.yaml", "KSV-0106", Message="container should not add stuff")
        self.assertIn("`capabilities.add`", self.constats()[0]["preuves"][0]["attendu"])

    def test_role(self):
        self.composer(rendu=self.rendu({"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "Role", "metadata": {"name": "lit"}}))
        self.alerte("objets/0.yaml", "KSV-0113", "KSV-0112")
        (c,) = self.constats()
        self.assertEqual((c["regle"], len(c["preuves"])), ("trivy:droits-larges", 1))
        self.assertTrue(c["preuves"][0]["attendu"].endswith("(Role lit)"))

    def test_noms_hostiles(self):
        self.composer(rendu=self.rendu(deploiement("a`b\n" + "x" * 300, conteneurs=("c" * 300,)), modele=None))
        self.alerte("objets/0.yaml", *CONTENEUR, debut=self.ligne("objets/0.yaml", '- "name"'))
        (p,) = self.constats()[0]["preuves"]
        self.assertLessEqual(len(p["attendu"]), 200)
        self.assertNotIn("emplacement", p)

    def test_vingt_preuves_au_plus(self):
        self.composer(rendu=self.rendu(*(deploiement(f"d{i}") for i in range(25))))
        for i in range(25):
            self.alerte(f"objets/{i}.yaml", "KSV-0012", debut=9)
        (c,) = self.constats()
        self.assertEqual(len(c["preuves"]), 20)
        self.assertIn("25 endroits", c["description"])

    def test_secret_devops_masque(self):
        self.composer(rendu=self.rendu(deploiement(SECRET), secrets=frozenset({SECRET})))
        self.alerte("objets/0.yaml", "KSV-0012")
        self.assertNotIn(SECRET, json.dumps(self.rapport()))


class TestConfigMap(Base):
    def configmap(self, donnees, *cles, regle="KSV-0109"):
        self.resultats.clear()
        self.composer(rendu=self.rendu({"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "conf"}, "data": donnees}))
        self.alerte("objets/0.yaml", regle, Message="ConfigMap 'conf' in 'default' namespace stores secrets in key(s) or value(s) '{" + ", ".join(json.dumps(c) for c in cles) + "}'")
        return self.constats()

    def test_secret_d_une_configmap(self):
        (c,) = self.configmap({"DB_PASSWORD": SECRET, "conf.yaml": f"hote: x\n  api_token: {SECRET}\n"}, "DB_PASSWORD", "  api_token")
        self.assertEqual((c["regle"], c["severite"], c["categorie"]), ("trivy:secret-en-clair", "haute", "secret_expose"))
        self.assertEqual(c["preuves"][0]["attendu"], "aucun secret en clair (ConfigMap conf : DB_PASSWORD, api_token)")

    def test_formes_d_un_secret_de_configmap(self):
        """La clé telle que Trivy la cite, d'après sa règle : ce qui précède le premier « : » ou « = »."""
        for texte, cle, nom in ((f"- password: {SECRET}", "- password", "password"), (f"export API_TOKEN={SECRET}", "export API_TOKEN", "API_TOKEN"), (f'{{"user": "x", "password": "{SECRET}"}}', '{"user"', "password"),
                                (f"serveur --port=80 --password={SECRET}", "serveur --port", "password"), (f"{{a: 1, token: '{SECRET}'}}", "{a", "token"), (f"url: https://h/x?token={SECRET}", "url", "token"),
                                (f"# password: {SECRET}", "# password", "password"), (f'args: "--password={SECRET}"', "args", "password"), ("password: |\n  abc", "password", "password"), (f"password: ${{MDP:-{SECRET}}}", "password", "password"),
                                (f"password: ${{MDP:{SECRET}}}", "password", "password")):
            with self.subTest(texte=texte):
                (c,) = self.configmap({"conf": f"x: 1\n{texte}\n"}, cle)
                self.assertEqual(c["preuves"][0]["attendu"], f"aucun secret en clair (ConfigMap conf : {nom})")

    def test_secret_en_nombre(self):
        self.assertEqual(len(self.configmap({"DB_PASSWORD": 12345678}, "DB_PASSWORD")), 1)

    def test_cle_introuvable(self):
        """Raton ne retrouve pas ce que Trivy a vu : l'alerte reste, sans recopier ce que Trivy cite."""
        for cles in (("autre " + SECRET,), ()):
            (c,) = self.configmap({"conf": "x: 1\n"}, *cles)
            self.assertEqual(c["preuves"][0]["attendu"], "aucun secret en clair (ConfigMap conf)")

    def test_faux_secret_dans_un_fichier(self):
        for ligne, cle in (("- password: ${MDP}", "- password"), ("export TOKEN_URL=https://sso.exemple/token", "export TOKEN_URL"), ('{"token": "$(JETON)"}', '{"token"'), ("# password: voir le Secret app", "# password"),
                           ("password: {{ .Values.x }}", "password"), ("password: ${MDP:?absent}", "password"), ("password: ${MDP:-}", "password"), ("password: ${MDP:-$AUTRE}", "password")):
            with self.subTest(ligne=ligne):
                self.assertEqual(self.configmap({"conf": f"x: 1\n{ligne}\n"}, cle), [])

    def test_longue_ligne(self):
        debut = time.monotonic()
        self.configmap({"conf": "a" * 500_000 + " " * 500_000}, "x")
        self.configmap({"conf": "a:" * 300_000}, "a")
        self.assertLess(time.monotonic() - debut, 10)

    def test_faux_secret_d_une_configmap(self):
        """Trivy s'alarme d'un nom, ou de toute valeur en majuscules comme INFO."""
        for donnees in ({"ACCESS_TOKEN_EXPIRE_MINUTES": "30"}, {"TOKEN_URL": "https://sso.exemple/token"}, {"DB_PASSWORD": ""}, {"DB_PASSWORD_FILE": "/run/secrets/x"},
                        {"BYPASS_CACHE": "true"}, {"API_KEY": "$(CLE)"}, {"PASSWORD": "${MDP}"}, {"secretName": "app-secrets"}, {"LOG_LEVEL": "INFO"}):
            with self.subTest(donnees=donnees):
                self.assertEqual(self.configmap(donnees, *donnees, regle="KSV-01010"), [])

    def test_cle_d_api_vue_par_l_autre_regle(self):
        self.assertEqual(len(self.configmap({"API_KEY": "abcd1234"}, "API_KEY", regle="KSV-01010")), 1)


class TestDockerfile(Base):
    def dockerfile(self, texte, *ids, **options):
        self.ecrire("Dockerfile", texte)
        self.composer("Dockerfile")
        self.alerte("dockerfiles/0/Dockerfile", *ids, **options)

    def test_utilisateur_root(self):
        self.dockerfile("FROM a:1\n", "DS-0002")
        self.assertEqual(self.constats()[0]["preuves"], [{"type": "absence", "emplacement": "Dockerfile", "attendu": "`USER` autre que root"}])
        self.resultats.clear()
        self.dockerfile("FROM a:1\nUSER root\n", "DS-0002", debut=2)
        (c,) = self.constats()
        self.assertEqual((c["regle"], c["preuves"]), ("trivy:conteneur-isole", [{"type": "code", "fichier": "Dockerfile", "lignes": [2, 2], "extrait": "USER root"}]))

    def test_secret_du_dockerfile_masque(self):
        for texte in (f"ENV DB_PASSWORD={SECRET}", "ENV DB_PASSWORD=E", f"ENV DB_PASSWORD {SECRET}", f'ARG API_TOKEN="{SECRET}"', f"ENV A=1 \\\n  DB_PASSWORD={SECRET}"):
            with self.subTest(texte=texte):
                self.resultats.clear()
                nom = "API_TOKEN" if "ARG" in texte else "DB_PASSWORD"
                self.dockerfile(f"FROM a:1\n{texte}\n", "DS-0031", debut=2, fin=2 + texte.count("\n"), Message=f'Possible exposure of secret env "{nom}" in ENV')
                self.resultats[0]["Misconfigurations"][0]["CauseMetadata"]["Code"] = {"Lines": [{"Content": texte}]}
                r = self.rapport()
                self.assertEqual((r["constats"][0]["categorie"], r["constats"][0]["preuves"][0]["type"]), ("secret_expose", "code"))
                self.assertRegex(r["constats"][0]["preuves"][0]["extrait"], nom + """[= ]"?\\*\\*\\*"?$""")
                brut = tc.brut_trivy_config({"Results": self.resultats})
                self.assertNotIn(SECRET, json.dumps([r, brut]))
                self.assertEqual(brut["Results"][0]["Misconfigurations"][0]["ID"], "DS-0031")

    def test_secret_sans_valeur_a_citer(self):
        for ligne, message in (("ARG NPM_TOKEN", 'Possible exposure of secret env "NPM_TOKEN" in ARG'), (f"RUN aws configure set aws_secret_access_key {SECRET}", "Possible exposure of secret in RUN")):
            with self.subTest(ligne=ligne):
                self.resultats.clear()
                self.dockerfile(f"FROM a:1\n{ligne}\n", "DS-0031", debut=2, Message=message)
                (p,) = self.constats()[0]["preuves"]
                self.assertEqual((p["type"], p["emplacement"]), ("absence", "Dockerfile"))
                self.assertIn("ligne 2", p["attendu"])
                self.assertNotIn(SECRET, p["attendu"])

    def test_faux_secret_du_dockerfile(self):
        for ligne in ("ENV ACCESS_TOKEN_EXPIRE_MINUTES=30", "ENV AUTH_ENABLED=true", "ENV CACHE_KEY=v1", "ENV OIDC_TOKEN_URL=https://sso/x", "ENV DB_PASSWORD_FILE=/run/secrets/a", "ARG DB_PASSWORD="):
            with self.subTest(ligne=ligne):
                self.resultats.clear()
                nom = ligne.split()[1].split("=")[0]
                self.dockerfile(f"FROM a:1\n{ligne}\n", "DS-0031", debut=2, Message=f'Possible exposure of secret env "{nom}" in ENV')
                self.assertEqual(self.constats(), [])

    def test_secret_compte_une_fois_dans_la_note(self):
        self.dockerfile(f"FROM a:1\nENV DB_PASSWORD={SECRET}\n", "DS-0031", debut=2, Message='Possible exposure of secret env "DB_PASSWORD" in ENV')
        betterleaks = self.rapport()
        betterleaks = {**betterleaks, "controle": "secrets", "producteur": {"type": "outil", "nom": "betterleaks", "version": "1"}}
        betterleaks["constats"] = [{**betterleaks["constats"][0], "id": "B01", "preuves": [
            {"type": "code", "fichier": "Dockerfile", "lignes": [2, 2], "extrait": "ENV DB_PASSWORD=***"}]}]
        self.assertEqual(len(note.regrouper([self.rapport(), betterleaks])), 1)

    def test_ligne_hors_du_fichier(self):
        self.dockerfile("FROM a:1\n", "DS-0004", debut=9)
        self.assertEqual(self.constats()[0]["preuves"][0]["type"], "absence")


class TestSortieReelle(Base):
    def test_sortie_reelle(self):
        self.ecrire("api/Dockerfile", f"FROM python:3.13\nWORKDIR /app\nCOPY . .\nENV DB_PASSWORD={SECRET}\nRUN pip install uvicorn && cd /tmp\n")
        self.ecrire("web/Dockerfile", "FROM node:24\nUSER 10001\n")
        self.composer("api/Dockerfile", "web/Dockerfile", rendu=self.rendu(deploiement(securityContext={"privileged": True}), {
            "apiVersion": "v1", "kind": "Service", "metadata": {"name": "s"}}))
        sortie = json.loads((EXEMPLES / "trivy.json").read_text(encoding="utf-8"))
        self.assertEqual(tc.manquants(sortie, self.c), [])
        self.resultats = sortie["Results"]
        self.assertEqual([(c["id"], c["regle"], len(c["preuves"])) for c in self.constats()],
                         [("T01", "trivy:conteneur-isole", 2), ("T02", "trivy:secret-en-clair", 1)])
        self.assertNotIn(SECRET, json.dumps(tc.brut_trivy_config(sortie)))

    def test_sortie_inattendue(self):
        self.composer(rendu=self.rendu(deploiement()))
        for sortie in ({"Results": {}}, {"Results": ["x"]}, {"Results": [{"Target": 1}]}, {"Results": [{"Target": "objets/0.yaml", "Misconfigurations": [{}]}]}):
            with self.subTest(sortie=sortie), self.assertRaisesRegex(raton_formats.ErreurFormat, "Trivy"):
                tc.rapport_trivy_config(self.depot, SHA, "0.76.1", sortie, self.c, self.r)


class TestPerimetre(Base):
    def test_ce_qui_n_est_pas_verifie(self):
        self.ecrire("Dockerfile", "FROM a:1\n")
        self.composer("Dockerfile", rendu=self.rendu(deploiement(), fictives=("base.hote",), ignorees=("base.port",), devops=False))
        p = self.rapport(ignores=[("Dockerfile.dev", "développement : non examiné")])["perimetre"]
        self.assertEqual(p["verifie"], ["Dockerfile", "chart « chart » rendu par Helm : 1 objet"])
        elements = [n["element"] for n in p["non_verifie"]]
        self.assertEqual(elements[0], "Dockerfile.dev")
        for attendu in ("valeurs fictives du chart : base.hote", "valeurs de values-revue.yaml sans effet : base.port", "valeurs de production du chart", "contenu des images"):
            self.assertIn(attendu, elements)

    def test_rien_a_examiner(self):
        self.composer()
        self.assertEqual(self.rapport()["perimetre"]["verifie"], ["aucun Dockerfile ni chart dans le dépôt"])


if __name__ == "__main__":
    unittest.main()
