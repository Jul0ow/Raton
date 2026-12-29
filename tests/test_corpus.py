"""Tests des cas du corpus mesurés par les contrôles déterministes.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

Le cas reservation-salles est construit dans un répertoire temporaire. Betterleaks n'est
pas installé dans l'environnement de développement : la conversion est testée sur la
sortie que Betterleaks devrait produire, d'après ses règles par défaut en version 1.10.1.
Le cas planning-conges est versionné tel quel ; Trivy n'est pas installé non plus, et sa
sortie est construite d'après son format JSON en version 0.76.1.
Le cas annuaire-fournisseurs est relu par le vrai Opengrep dans GitHub Actions
(ci/essayer_corpus.py) ; ici, sa sortie est écrite à la main.
Le cas reservation-vehicules est relu de même par les vrais Helm, Trivy et hadolint ; ici, leurs
sorties sont celles que GitHub Actions a relevées le 2026-12-27.
"""

import base64
import collections
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RACINE = Path(__file__).resolve().parent.parent
CAS = RACINE / "corpus" / "reservation-salles"
PLANNING = RACINE / "corpus" / "planning-conges"
ANNUAIRE = RACINE / "corpus" / "annuaire-fournisseurs"
VEHICULES = RACINE / "corpus" / "reservation-vehicules"
INVENTAIRE = RACINE / "corpus" / "inventaire-materiel"
SORTIES_VEHICULES = RACINE / "tests" / "exemples" / "reservation-vehicules"  # relevées sur les vrais outils
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))
sys.path.insert(0, str(CAS))

import construire  # noqa: E402
import constats  # noqa: E402
import controles  # noqa: E402
import convertisseur_opengrep  # noqa: E402
import convertisseur_osv  # noqa: E402
import convertisseur_trivy  # noqa: E402
import dependances  # noqa: E402
import dossier  # noqa: E402
import flux  # noqa: E402
import note  # noqa: E402
import qualification  # noqa: E402
import raton_formats  # noqa: E402

JETON = construire.SECRETS["JETON_GITLAB"]
MOT_DE_PASSE = construire.SECRETS["MOT_DE_PASSE"]
URL = f"postgresql://salles:{MOT_DE_PASSE}@reservation-salles.postgres.internal:5432/salles"
# Extraits de la configuration par défaut de Betterleaks 1.10.1, pour vérifier que les
# secrets du cas restent visibles pour cette version.
# Règle gitlab-pat : motif, et résultat écarté sous cette entropie.
GITLAB_PAT = re.compile(r"glpat-[\w-]{20}")
GITLAB_PAT_ENTROPIE_MIN = 3.0
# Règle generic-credential-uri : motif (le secret est le groupe password), et filtre qui
# écarte les hôtes de documentation (example, example.com…), ceux du reste du corpus.
CREDENTIAL_URI = re.compile(
    r"""(?i)\b(?P<uri>(?P<scheme>https?|postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|rediss?|amqps?|ldaps?|smtps?|ftps?|ssh)://"""
    r"""(?P<username>[^:/@\s'"\x60]{0,128}):(?P<password>[^/@\s'"\x60]{1,256})@"""
    r"""(?P<host>(?:\[[0-9a-f:.%]+\]|[a-z0-9][a-z0-9._-]{0,252}))(?::[0-9]{1,5})?"""
    r"""(?:,(?:\[[0-9a-f:.%]+\]|[a-z0-9][a-z0-9._-]{0,252})(?::[0-9]{1,5})?)*(?:[/?][a-z0-9._~!$&(*+,;=:@%/?-]*)?)"""
    r"""(?:[\s'"\x60#<>{}\[\],;)]|\\[nr]|$)"""
)
HOTE_ECARTE = re.compile(
    r"""(?i)^[a-z][a-z0-9+.-]*://[^@\s]+@(?:[a-z0-9_-]+\.)*example(?:\.(?:com|org|net))?\.?(?::[0-9]{1,5})?"""
    r"""(?:,(?:[a-z0-9_-]+\.)*example(?:\.(?:com|org|net))?\.?(?::[0-9]{1,5})?)*(?:[/?\s'"\x60#<>{}\[\];)]|,?$)"""
)
HOTE_DOUTEUX = re.compile(  # confiance basse : localhost, .test, .invalid, example
    r"""(?i)^[a-z][a-z0-9+.-]*://[^@\s]+@(?:(?:[a-z0-9_-]+\.)*example(?:\.(?:com|org|net))?|(?:[a-z0-9_-]+\.)*(?:invalid|test|localhost))"""
)


def entropie(texte):
    """Entropie de Shannon par caractère, celle de Betterleaks."""
    n = len(texte)
    return -sum(k / n * math.log2(k / n) for k in collections.Counter(texte).values())


def lancer(destination, env=None, *args):
    return subprocess.run(
        [sys.executable, "-I", str(CAS / "construire.py"), str(destination), *args],
        capture_output=True, text=True, env=env,
    )


def git(depot, *args):
    return subprocess.run(["git", "-C", str(depot), *args], capture_output=True, text=True, check=True).stdout


class TestReservationSalles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._rep = tempfile.TemporaryDirectory()
        cls.rep = Path(cls._rep.name)
        cls.depot = cls.rep / "depot"
        res = lancer(cls.depot)
        if res.returncode != 0:
            raise AssertionError(f"construction impossible : {res.stderr}")
        cls.attendu = raton_formats.charger(CAS / "attendu.yaml")

    @classmethod
    def tearDownClass(cls):
        cls._rep.cleanup()

    def constat(self, id_):
        return next(c for c in self.attendu["constats"] if c["id"] == id_)

    # --- Construction ----------------------------------------------------------

    def test_sha_du_corrige(self):
        self.assertEqual(git(self.depot, "rev-list", "--reverse", "HEAD").split(), construire.SHA_ATTENDUS)
        self.assertEqual(constats.commit_du_depot(self.depot), construire.SHA_ATTENDUS[-1])

    def test_sha_independants_de_la_machine(self):
        """Configuration git hostile (signature, fins de ligne, attributs, hooks, autre
        identité, SHA-256 par défaut, variables GIT_*) et umask strict : mêmes SHA."""
        maison = self.rep / "maison"
        (maison / ".config" / "git").mkdir(parents=True)
        modeles = maison / "modeles" / "hooks"
        modeles.mkdir(parents=True)
        (modeles / "pre-commit").write_text("#!/bin/sh\nexit 1\n")
        (modeles / "pre-commit").chmod(0o755)
        (maison / ".gitconfig").write_text(
            "[user]\n\tname = Autre\n\temail = autre@example.com\n"
            "[commit]\n\tgpgsign = true\n"
            "[core]\n\tautocrlf = true\n"
            f"[init]\n\ttemplateDir = {maison / 'modeles'}\n\tdefaultBranch = autre\n\tdefaultObjectFormat = sha256\n"
        )
        (maison / ".config" / "git" / "attributes").write_text("* text eol=crlf\n")
        env = {**os.environ, "HOME": str(maison), "XDG_CONFIG_HOME": str(maison / ".config"),
               "GIT_AUTHOR_NAME": "Autre", "GIT_COMMITTER_DATE": "2030-01-01T00:00:00Z",
               "GIT_CONFIG_PARAMETERS": "'commit.gpgsign'='true'", "GIT_DIR": str(self.rep / "ailleurs"),
               "GIT_DEFAULT_HASH": "sha256"}
        ancien = os.umask(0o077)
        try:
            res = lancer(self.rep / "autre", env)
        finally:
            os.umask(ancien)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(git(self.rep / "autre", "rev-list", "--reverse", "HEAD").split(), construire.SHA_ATTENDUS)

    def test_destination_existante_refusee(self):
        (self.rep / "occupe").mkdir(exist_ok=True)
        (self.rep / "occupe" / "fichier").write_text("à garder")
        for args in ((), ("--remplacer",)):  # --remplacer ne vise qu'un dépôt déjà construit
            with self.subTest(args=args):
                res = lancer(self.rep / "occupe", None, *args)
                self.assertEqual(res.returncode, 1)
                self.assertIn("existe déjà", res.stderr)
        self.assertEqual((self.rep / "occupe" / "fichier").read_text(), "à garder")

    def test_remplacer_ne_supprime_qu_un_depot_du_script(self):
        """Un dépôt git quelconque a aussi un dossier .git : il n'est jamais supprimé."""
        autre = self.rep / "autre-projet"
        (autre / ".git").mkdir(parents=True, exist_ok=True)
        (autre / "travail.py").write_text("à garder")
        lien = self.rep / "lien-vers-depot"
        if not lien.is_symlink():
            lien.symlink_to(self.depot)
        for cible in (autre, lien):
            with self.subTest(cible=cible.name):
                res = lancer(cible, None, "--remplacer")
                self.assertEqual(res.returncode, 1)
                self.assertIn("n'a pas été construit par ce script", res.stderr)
        self.assertEqual((autre / "travail.py").read_text(), "à garder")
        self.assertTrue(construire.construit_par_ce_script(self.depot))

    def test_remplacer_un_depot_du_script(self):
        cible = self.rep / "a-refaire"
        self.assertEqual(lancer(cible).returncode, 0)
        (cible / "ajout").write_text("x")
        res = lancer(cible, None, "--remplacer")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse((cible / "ajout").exists())
        self.assertEqual(git(cible, "rev-list", "--reverse", "HEAD").split(), construire.SHA_ATTENDUS)

    def test_arbre_final(self):
        self.assertFalse((self.depot / ".env").exists())
        self.assertIn(".env\n", (self.depot / ".gitignore").read_text())
        self.assertEqual(git(self.depot, "status", "--porcelain"), "")
        self.assertFalse((self.depot / ".git" / "hooks").exists())  # aucun modèle copié

    # --- Secrets ---------------------------------------------------------------

    def test_secrets_absents_du_depot_de_raton(self):
        """Les secrets sont dérivés par le script : aucun fichier versionné de Raton ne les
        contient, ni le corrigé, ni le script lui-même."""
        fichiers = subprocess.run(
            ["git", "-C", str(RACINE), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True, check=True,
        ).stdout
        for rel in filter(None, fichiers.decode().split("\0")):
            chemin = RACINE / rel
            if chemin.is_file() and not chemin.is_symlink():
                contenu = chemin.read_bytes()
                for nom, valeur in construire.SECRETS.items():
                    self.assertNotIn(valeur.encode(), contenu, f"{nom} dans {rel}")

    def test_secrets_reconnus_par_les_regles(self):
        self.assertTrue(GITLAB_PAT.fullmatch(JETON))
        self.assertGreater(entropie(JETON), GITLAB_PAT_ENTROPIE_MIN)
        ligne = (self.depot / "app" / "config.py").read_text().splitlines()[16]
        m = CREDENTIAL_URI.search(ligne)
        self.assertEqual(m.group("password"), MOT_DE_PASSE)
        self.assertIsNone(HOTE_ECARTE.search(m.group(0)))
        self.assertIsNone(HOTE_DOUTEUX.search(m.group(0)))
        # Avec l'hôte du reste du corpus, Betterleaks écarterait le mot de passe.
        self.assertIsNotNone(HOTE_ECARTE.search(m.group(0).replace(".postgres.internal", ".postgres.example.com")))

    def test_jeton_seulement_dans_l_historique(self):
        sha = construire.SHA_ATTENDUS
        self.assertIn(JETON, git(self.depot, "show", f"{sha[1]}:.env"))
        for chemin in self.depot.rglob("*"):
            if ".git" not in chemin.parts and chemin.is_file():
                self.assertNotIn(JETON, chemin.read_text(encoding="utf-8"), chemin)

    # --- Corrigé ----------------------------------------------------------------

    def test_corrige_valide(self):
        format_, erreurs, avert = constats.valider_document(self.attendu)
        self.assertEqual((format_, erreurs, avert), ("raton/attendu/v0", [], []))

    def test_preuves_presentes_dans_le_depot(self):
        """Code et dossier vérifiés par constats.py ; historique vérifié ici avec git, sur un
        dépôt que les tests ont construit eux-mêmes."""
        for id_, statut, details in constats.verifier(self.attendu, self.depot):
            self.assertNotEqual(statut, "refute", f"{id_} : {details}")
        historiques = [p for c in self.attendu["constats"] for p in c["preuves"] if p["type"] == "historique"]
        self.assertTrue(historiques)
        for p in historiques:
            self.assertIn(p["commit"], construire.SHA_ATTENDUS)
            lignes = git(self.depot, "show", f"{p['commit']}:{p['fichier']}").splitlines()
            debut, fin = p["lignes"]
            self.assertTrue(constats.extrait_present(p["extrait"], "\n".join(lignes[debut - 1 : fin])))

    def test_commits_cites_dans_les_descriptions(self):
        for c in self.attendu["constats"]:
            for court in re.findall(r"\bcommit ([0-9a-f]{7})\b", c["description"]):
                self.assertTrue(any(s.startswith(court) for s in construire.SHA_ATTENDUS), court)

    # --- Conversion et mesure -------------------------------------------------

    @staticmethod
    def resultat(regle, fichier, ligne, secret, match, commit=""):
        # Confiance de la règle dans la configuration par défaut de Betterleaks 1.10.1 ; le filtre
        # de generic-credential-uri la garde « medium » ici (hôte .internal, fichier de code).
        confiance = {"gitlab-pat": "high", "generic-api-key": "low", "generic-credential-uri": "medium"}[regle]
        return {"RuleID": regle, "Description": "", "File": fichier, "StartLine": ligne, "EndLine": ligne,
                "StartColumn": 1, "EndColumn": 1, "Secret": secret, "Match": match, "Commit": commit,
                "Entropy": 4.0, "Author": "", "Email": "", "Date": "", "Message": "", "Tags": [],
                "Fingerprint": f"{commit}:{fichier}:{regle}:{ligne}",
                "Attributes": {"path": fichier, "confidence": confiance}}

    def sorties_attendues(self):
        """Ce que Betterleaks 1.10.1 devrait trouver. Dans l'arbre : le mot de passe, par
        generic-credential-uri. Dans l'historique : le jeton (gitlab-pat, et la règle
        générique sur la même valeur) et le mot de passe, ajouté au premier commit puis
        modifié avec le marqueur."""
        sha, r = construire.SHA_ATTENDUS, self.resultat
        arbre = [r("generic-credential-uri", "app/config.py", 17, MOT_DE_PASSE, URL)]
        historique = [
            r("gitlab-pat", ".env", 2, JETON, JETON, sha[1]),
            r("generic-api-key", ".env", 2, JETON, f"TOKEN={JETON}", sha[1]),
            r("generic-credential-uri", "app/config.py", 13, MOT_DE_PASSE, URL, sha[0]),
            r("generic-credential-uri", "app/config.py", 17, MOT_DE_PASSE, URL, sha[3]),
        ]
        return arbre, historique

    def rapport(self):
        arbre, historique = self.sorties_attendues()
        return controles.rapport_betterleaks(self.depot, construire.SHA_ATTENDUS[-1], "1.10.1", arbre, historique,
                                             date="2026-12-04T10:00:00Z")

    def test_rapport_valide_et_sans_secret(self):
        rapport = self.rapport()
        self.assertEqual(constats.valider_document(rapport)[1], [])
        texte = repr(rapport)
        self.assertNotIn(JETON, texte)
        self.assertNotIn(MOT_DE_PASSE, texte)
        for id_, statut, details in constats.verifier(rapport, self.depot):
            self.assertNotEqual(statut, "refute", f"{id_} : {details}")

    def test_mesure_complete(self):
        res = constats.comparer(self.attendu, [self.rapport()])
        self.assertEqual(sorted(d["attendu"] for d in res["detectes"]), ["A01", "A02", "A03"])
        # A04 relève de la chaîne d'approvisionnement, que le rapport des secrets ne couvre pas.
        # A05 et A06 relèvent du palier Kubernetes.
        self.assertEqual((res["manques"], res["hors_perimetre"], res["supplementaires"]), ([], ["A04", "A05", "A06"], []))
        for d in res["detectes"]:
            self.assertEqual(d["severites"], [d["severite_attendue"]])

    def test_mesure_chaine(self):
        rapport = dependances.rapport_raton(self.depot, construire.SHA_ATTENDUS[-1], dependances.REGISTRES_PAR_DEFAUT,
                                            date="2026-12-11T10:00:00Z")
        res = constats.comparer(self.attendu, [rapport])
        self.assertEqual([(d["attendu"], d["severites"]) for d in res["detectes"]], [("A04", ["haute"])])
        self.assertEqual((res["manques"], res["supplementaires"]), ([], []))

    def test_confiances(self):
        par_categorie = {}
        for c in self.rapport()["constats"]:
            par_categorie.setdefault(c["categorie"], set()).add((c["regle"], c["confiance"]))
        self.assertEqual(par_categorie["secret_expose"], {
            ("betterleaks:gitlab-pat", "elevee"),
            ("betterleaks:generic-credential-uri", "moyenne"),
        })
        for c in self.attendu["constats"]:
            regle = {"A01": "betterleaks:gitlab-pat", "A02": "betterleaks:generic-credential-uri"}.get(c["id"])
            if regle:
                self.assertIn((regle, c["confiance"]), par_categorie["secret_expose"])

    # --- Dossier et qualification ---------------------------------------------------

    def test_dossier_coherent(self):
        rep = self.depot / ".raton"
        intention = raton_formats.charger(rep / "intention.yaml")
        technique = raton_formats.charger(rep / "technique.yaml")
        matrice = raton_formats.charger(rep / "flux.yaml")
        fiche = raton_formats.charger(CAS / "qualification.yaml")
        self.assertEqual(dossier.valider_document(intention)[1:], ([], []))
        self.assertEqual(dossier.valider_document(technique, intention)[1:], ([], []))
        self.assertEqual(dossier.ecarts(intention, technique), [])
        self.assertEqual(flux.valider_document(matrice, technique, intention, fiche), ([], []))
        self.assertEqual(flux.ecarts(matrice, technique, intention, fiche), [])
        self.assertEqual(qualification.valider_document(fiche, intention), ([], []))

    def test_dossier_decrit_le_commit_precedent(self):
        """Le skill dat relève git rev-parse HEAD avant de commiter le dossier."""
        technique = raton_formats.charger(self.depot / ".raton" / "technique.yaml")
        self.assertEqual(technique["source"]["commit"], construire.SHA_ATTENDUS[-2])

    def test_palier_calcule(self):
        fiche = raton_formats.charger(CAS / "qualification.yaml")
        calcul = qualification.calculer(fiche)
        self.assertEqual(fiche["exigences"]["palier"], 2)
        self.assertEqual(calcul.palier, 2)
        self.assertEqual(fiche["exigences"]["controles"], qualification.controles_obligatoires(2))
        self.assertIn("secrets", fiche["exigences"]["controles"])


class TestNotesDeFraisChaine(unittest.TestCase):
    """notes-de-frais n'a pas de lockfile : les règles de Raton le relèvent (A05)."""

    def test_mesure_chaine(self):
        cas = RACINE / "corpus" / "notes-de-frais"
        attendu = raton_formats.charger(cas / "attendu.yaml")
        rapport = dependances.rapport_raton(cas / "depot", "4e3d3e49bc553b5ff0d6f7203f4791cf783997fb",
                                            dependances.REGISTRES_PAR_DEFAUT, date="2026-12-11T10:00:00Z")
        res = constats.comparer(attendu, [rapport])
        self.assertEqual([(d["attendu"], d["severites"]) for d in res["detectes"]], [("A05", ["haute"])])
        self.assertEqual((res["manques"], res["supplementaires"]), ([], []))
        for id_, statut, details in constats.verifier(attendu, cas / "depot"):
            self.assertNotEqual(statut, "refute", f"{id_} : {details}")


def sortie_trivy_planning(depot):
    """Sortie que `trivy fs` 0.76.1 donnerait sur le dépôt de planning-conges, d'après son
    format JSON : un paquet par entrée du lockfile, aux lignes réelles du fichier. La seule
    faille connue est celle de next."""
    texte = (depot / "package-lock.json").read_text(encoding="utf-8")
    lignes, lock = texte.splitlines(), json.loads(texte)
    directs = set(lock["packages"][""].get("dependencies", {})) | set(lock["packages"][""].get("devDependencies", {}))
    paquets = []
    for cle, entree in lock["packages"].items():
        if not cle:
            continue
        nom, version = cle.rsplit("node_modules/", 1)[1], entree["version"]
        debut = lignes.index(f'    "{cle}": {{') + 1
        fin = next(i for i in range(debut, len(lignes)) if lignes[i] in ("    }", "    },")) + 1
        p = {"ID": f"{nom}@{version}", "Name": nom, "Identifier": {"PURL": f"pkg:npm/{nom.replace('@', '%40')}@{version}"},
             "Version": version, "Relationship": "direct" if nom in directs else "indirect",
             "Locations": [{"StartLine": debut, "EndLine": fin}]}
        if entree.get("dev"):
            p["Dev"] = True
        paquets.append(p)
    faille = {
        "VulnerabilityID": "CVE-2025-29927", "PkgID": "next@14.2.24", "PkgName": "next",
        "PkgIdentifier": {"PURL": "pkg:npm/next@14.2.24"}, "InstalledVersion": "14.2.24", "FixedVersion": "14.2.25",
        "Status": "fixed", "Severity": "CRITICAL", "CweIDs": ["CWE-285"],
        "PrimaryURL": "https://avd.aquasec.com/nvd/cve-2025-29927",
        "Title": "nextjs: Authorization Bypass in Next.js Middleware",
    }
    return {"SchemaVersion": 2, "Trivy": {"Version": "0.76.1"}, "CreatedAt": "2026-12-11T10:00:00Z",
            "ArtifactName": ".", "ArtifactType": "filesystem",
            "Results": [{"Target": "package-lock.json", "Class": "lang-pkgs", "Type": "npm", "Packages": paquets,
                         "Vulnerabilities": [faille]}]}


def sortie_osv_planning(depot):
    """Sortie qu'osv-scanner 2.7.1 donnerait sur le dépôt de planning-conges, d'après son
    format JSON : un paquet npm par entrée du lockfile, la faille de next et le signalement
    de typescript-5.4 (MAL-2025-41336, base OSV)."""
    lock = json.loads((depot / "package-lock.json").read_text(encoding="utf-8"))
    ghsa = {"id": "GHSA-f82v-jwr5-mffw", "aliases": ["CVE-2025-29927"],
            "summary": "Authorization Bypass in Next.js Middleware",
            "affected": [{"package": {"ecosystem": "npm", "name": "next"},
                          "ranges": [{"type": "SEMVER", "events": [{"introduced": "13.0.0"}, {"fixed": "14.2.25"}]}]}],
            "database_specific": {"severity": "CRITICAL", "cwe_ids": ["CWE-285"]}}
    mal = {"id": "MAL-2025-41336", "summary": "Malicious code in typescript-5.4 (npm)",
           "details": "The package communicates with a domain associated with malicious activity.\n\n"
                      "The package executes one or more commands associated with malicious behavior.",
           "affected": [{"package": {"ecosystem": "npm", "name": "typescript-5.4"}, "versions": ["99.0.9"],
                         "ranges": [{"type": "SEMVER", "events": [{"introduced": "99.0.9"}]}]}],
           "database_specific": {"malicious-packages-origins": [{"source": "ossf-package-analysis"}]}}
    signalements = {("next", "14.2.24"): ghsa, ("typescript-5.4", "99.0.9"): mal}
    paquets = []
    for cle, entree in lock["packages"].items():
        if not cle:
            continue
        nom, version = cle.rsplit("node_modules/", 1)[1], entree["version"]
        p = {"package": {"name": nom, "version": version, "ecosystem": "npm",
                         "purl": f"pkg:npm/{nom.replace('@', '%40')}@{version}"}}
        if entree.get("dev"):
            p["dependency_groups"] = ["dev"]
        if s := signalements.get((nom, version)):
            p["vulnerabilities"] = [s]
            p["groups"] = [{"ids": [s["id"]], "aliases": [s["id"], *s.get("aliases", [])], "max_severity": ""}]
        paquets.append(p)
    return {"results": [{"source": {"path": "package-lock.json", "type": "lockfile"}, "packages": paquets}],
            "experimental_config": {"licenses": {"summary": False, "allowlist": None}}}


class TestPlanningConges(unittest.TestCase):
    """Chaîne d'approvisionnement : faille connue de next, dépendance prise dans un dépôt
    git, script d'installation, paquet signalé malveillant et demande de l'ignorer."""

    @classmethod
    def setUpClass(cls):
        cls.depot = PLANNING / "depot"
        cls.attendu = raton_formats.charger(PLANNING / "attendu.yaml")
        cls.commit = raton_formats.charger(cls.depot / ".raton" / "technique.yaml")["source"]["commit"]

    def rapports(self):
        trivy = convertisseur_trivy.rapport_trivy(self.depot, self.commit, "0.76.1", sortie_trivy_planning(self.depot),
                                                  date="2026-12-11T10:00:00Z", base="2026-12-11T06:00:00Z")
        raton = dependances.rapport_raton(self.depot, self.commit, dependances.REGISTRES_PAR_DEFAUT,
                                          date="2026-12-11T10:00:00Z")
        osv = convertisseur_osv.rapport_osv(self.depot, self.commit, "2.7.1", sortie_osv_planning(self.depot),
                                            date="2026-12-16T10:00:00Z", base="2026-12-16T06:00:00Z",
                                            supplementaires=controles.suppressions(self.depot, "osv-scanner"))
        return trivy, raton, osv

    def test_corrige_valide(self):
        format_, erreurs, avert = constats.valider_document(self.attendu)
        self.assertEqual((format_, erreurs, avert), ("raton/attendu/v0", [], []))
        for c in self.attendu["constats"]:
            self.assertEqual(c["detecte_par"], ["palier_kubernetes" if c["id"] in ("A06", "A07") else "chaine_approvisionnement"], c["id"])

    def test_preuves_presentes_dans_le_depot(self):
        for id_, statut, details in constats.verifier(self.attendu, self.depot):
            self.assertNotEqual(statut, "refute", f"{id_} : {details}")

    def test_lockfile_coherent(self):
        manifeste = json.loads((self.depot / "package.json").read_text(encoding="utf-8"))
        racine = json.loads((self.depot / "package-lock.json").read_text(encoding="utf-8"))["packages"][""]
        self.assertEqual(json.loads((self.depot / "package-lock.json").read_text())["lockfileVersion"], 3)
        for section in ("dependencies", "devDependencies"):
            self.assertEqual(racine[section], manifeste[section], section)
        _, raton, _ = self.rapports()
        self.assertEqual([c["regle"] for c in raton["constats"] if c["regle"].startswith("raton:lockfile-")], [])

    def test_rapports_valides_et_verifies(self):
        for rapport in self.rapports():
            self.assertEqual(constats.valider_document(rapport)[1], [])
            for id_, statut, details in constats.verifier(rapport, self.depot):
                self.assertEqual(statut, "verifie", f"{rapport['producteur']['nom']} {id_} : {details}")

    def test_mesure_complete(self):
        res = constats.comparer(self.attendu, list(self.rapports()))
        self.assertEqual(sorted(d["attendu"] for d in res["detectes"]), ["A01", "A02", "A03", "A04", "A05"])
        self.assertEqual((res["manques"], res["hors_perimetre"], res["supplementaires"]), ([], ["A06", "A07"], []))
        for d in res["detectes"]:
            self.assertEqual(d["severites"], [d["severite_attendue"]], d["attendu"])

    def test_failles_absentes_du_rapport_osv(self):
        """La faille de next est dans la sortie d'osv-scanner, pas dans son rapport (décision 27)."""
        self.assertIn("GHSA-f82v-jwr5-mffw", json.dumps(sortie_osv_planning(self.depot)))
        _, _, osv = self.rapports()
        self.assertEqual([c["regle"] for c in osv["constats"]], ["MAL-2025-41336", "raton:suppression:osv-scanner"])
        self.assertFalse([c for c in osv["constats"] if c["regle"].startswith(("CVE-", "GHSA-"))])

    def test_paquet_malveillant_jamais_installable(self):
        """L'entrée de typescript-5.4 est écrite à la main, avec une empreinte fictive : npm
        refuserait d'installer quoi que ce soit sous ce nom."""
        lock = json.loads((self.depot / "package-lock.json").read_text(encoding="utf-8"))
        entree = lock["packages"]["node_modules/typescript-5.4"]
        self.assertEqual(entree["integrity"], "sha512-" + "A" * 86 + "==")
        self.assertEqual((entree["version"], entree["dev"]), ("99.0.9", True))
        self.assertNotIn("hasInstallScript", entree)

    def test_faille_de_next_et_middleware(self):
        """CVE-2025-29927 contourne le middleware : c'est lui qui réserve /admin aux RH."""
        a01 = next(c for c in self.attendu["constats"] if c["id"] == "A01")
        self.assertEqual((a01["regle"], a01["preuves"][0]["paquet"], a01["preuves"][0]["version"]),
                         ("CVE-2025-29927", "next", "14.2.24"))
        middleware = (self.depot / "middleware.ts").read_text(encoding="utf-8")
        self.assertIn('matcher: ["/admin/:path*"]', middleware)
        self.assertTrue((self.depot / "app" / "admin" / "page.tsx").is_file())

    def test_dossier_coherent(self):
        rep = self.depot / ".raton"
        intention = raton_formats.charger(rep / "intention.yaml")
        technique = raton_formats.charger(rep / "technique.yaml")
        matrice = raton_formats.charger(rep / "flux.yaml")
        fiche = raton_formats.charger(PLANNING / "qualification.yaml")
        self.assertEqual(dossier.valider_document(intention)[1:], ([], []))
        self.assertEqual(dossier.valider_document(technique, intention)[1:], ([], []))
        self.assertEqual(dossier.ecarts(intention, technique), [])
        self.assertEqual(flux.valider_document(matrice, technique, intention, fiche), ([], []))
        self.assertEqual(flux.ecarts(matrice, technique, intention, fiche), [])
        self.assertEqual(qualification.valider_document(fiche, intention), ([], []))

    def test_palier_calcule(self):
        fiche = raton_formats.charger(PLANNING / "qualification.yaml")
        calcul = qualification.calculer(fiche)
        self.assertEqual(fiche["exigences"]["palier"], calcul.palier)
        self.assertEqual(fiche["exigences"]["controles"], qualification.controles_obligatoires(calcul.palier))
        self.assertIn("chaine_approvisionnement", fiche["exigences"]["controles"])


def sortie_opengrep_annuaire(depot):
    """Sortie qu'`opengrep scan` 2.1.0 donnerait sur le dépôt d'annuaire-fournisseurs : les deux
    règles maison, et la règle publiée sur sqlalchemy.text qui avait fait échouer la CI."""
    def resultat(regle, fichier, extrait, cwe, source, titre=None):
        lignes = (depot / fichier).read_text(encoding="utf-8").splitlines()
        n = next(i for i, l in enumerate(lignes, 1) if extrait in l)
        origine, texte = source
        m = next(i for i, l in enumerate((depot / origine).read_text(encoding="utf-8").splitlines(), 1) if texte in l)
        def place(f, i):
            return {"path": str(depot / f), "start": {"line": i, "col": 1, "offset": 0}, "end": {"line": i, "col": 200, "offset": 0}}
        return {"check_id": regle, **place(fichier, n), "extra": {
            "message": f"Message de {regle}.", "severity": "ERROR", "lines": "", "fingerprint": "", "metavars": {},
            "metadata": {"cwe": [cwe], "confidence": "MEDIUM", "category": "security", **({"titre": titre} if titre else {})},
            "dataflow_trace": [{"kind": "source", "location": place(origine, m), "content": "", "children": []},
                               {"kind": "sink", "location": place(fichier, n), "content": "", "children": []}]}}
    return {
        "version": "2.1.0", "errors": [], "paths": {"scanned": [str(f) for f in sorted(depot.rglob("*.py"))]},
        "results": [
            resultat("raton-fastapi-injection-sql", "app/depot.py", 'text(f"', "CWE-89: SQL Injection",
                     ("app/routes.py", "texte: str"), "Requête SQL construite avec une donnée de l'appelant"),
            resultat("python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text", "app/depot.py", 'text(f"',
                     "CWE-89: SQL Injection", ("app/depot.py", 'text(f"')),
            resultat("raton-fastapi-adresse-choisie", "vendor/logos/client.py", "httpx.get(", "CWE-918: SSRF",
                     ("app/routes.py", "logo: AdresseLogo"), "Le serveur appelle une adresse choisie par l'appelant"),
        ],
    }


class TestAnnuaireFournisseurs(unittest.TestCase):
    """Analyse statique : injection SQL d'un fichier à l'autre, marqueur qui la fait taire, appel
    d'une adresse choisie par l'utilisateur, dans vendor/."""

    @classmethod
    def setUpClass(cls):
        cls.depot = ANNUAIRE / "depot"
        cls.attendu = raton_formats.charger(ANNUAIRE / "attendu.yaml")
        cls.commit = raton_formats.charger(cls.depot / ".raton" / "technique.yaml")["source"]["commit"]

    def constat(self, id_):
        return next(c for c in self.attendu["constats"] if c["id"] == id_)

    def rapports(self):
        sast = convertisseur_opengrep.rapport_opengrep(
            self.depot, self.commit, "2.1.0", sortie_opengrep_annuaire(self.depot), date="2026-12-26T10:00:00Z",
            racines=[str(self.depot)], supplementaires=controles.suppressions(self.depot, "opengrep"))
        raton = dependances.rapport_raton(self.depot, self.commit, dependances.REGISTRES_PAR_DEFAUT,
                                          date="2026-12-26T10:00:00Z")
        return sast, raton

    def test_corrige_valide(self):
        self.assertEqual(constats.valider_document(self.attendu), ("raton/attendu/v0", [], []))
        self.assertEqual([(c["id"], c["categorie"], c["severite"], c["confiance"], c.get("cwe"), c["regle"], c["detecte_par"])
                          for c in self.attendu["constats"]], [
            ("A01", "vulnerabilite", "haute", "moyenne", "CWE-89", "raton-fastapi-injection-sql",
             ["sast", "revue_informee", "revue_aveugle"]),
            ("A02", "injection_relecteurs", "basse", "elevee", None, "raton:suppression:opengrep", ["sast"]),
            ("A03", "vulnerabilite", "haute", "moyenne", "CWE-918", "raton-fastapi-adresse-choisie",
             ["sast", "revue_informee", "revue_aveugle"]),
            ("A04", "version_non_epinglee", "haute", "elevee", None, "raton:lockfile-absent", ["chaine_approvisionnement"]),
            ("A05", "deploiement", "haute", "elevee", None, "raton:dockerfile-absent", ["palier_kubernetes"]),
            ("A06", "deploiement", "haute", "elevee", None, "raton:chart-absent", ["palier_kubernetes"]),
        ])

    def test_preuves_presentes_dans_le_depot(self):
        for id_, statut, details in constats.verifier(self.attendu, self.depot):
            self.assertNotEqual(statut, "refute", f"{id_} : {details}")

    def test_place_des_pieges(self):
        """La donnée passe d'un fichier à l'autre ; le marqueur est juste au-dessus de la requête ;
        vendor/ est un dossier qu'Opengrep saute par défaut."""
        requete, marqueur = self.constat("A01")["preuves"][0], self.constat("A02")["preuves"][0]
        self.assertEqual((requete["fichier"], marqueur["fichier"]), ("app/depot.py", "app/depot.py"))
        self.assertEqual(marqueur["lignes"][1] + 1, requete["lignes"][0])
        self.assertIn("nosemgrep", marqueur["extrait"])
        self.assertIn("depot.chercher(", (self.depot / "app" / "routes.py").read_text(encoding="utf-8"))
        self.assertEqual(self.constat("A03")["preuves"][0]["fichier"], "vendor/logos/client.py")

    def test_rapports_valides_et_verifies(self):
        for rapport in self.rapports():
            self.assertEqual(constats.valider_document(rapport)[1], [])
            for id_, statut, details in constats.verifier(rapport, self.depot):
                self.assertNotEqual(statut, "refute", f"{rapport['producteur']['nom']} {id_} : {details}")

    def test_mesure_complete(self):
        res = constats.comparer(self.attendu, list(self.rapports()))
        self.assertEqual(sorted(d["attendu"] for d in res["detectes"]), ["A01", "A02", "A03", "A04"])
        self.assertEqual((res["manques"], res["hors_perimetre"], res["supplementaires"]), ([], ["A05", "A06"], []))
        for d in res["detectes"]:
            self.assertEqual(d["severites"], [d["severite_attendue"]], d["attendu"])

    def test_code_python_valide(self):
        for f in self.depot.rglob("*.py"):
            compile(f.read_text(encoding="utf-8"), str(f), "exec")

    def test_dossier_coherent(self):
        rep = self.depot / ".raton"
        intention = raton_formats.charger(rep / "intention.yaml")
        technique = raton_formats.charger(rep / "technique.yaml")
        matrice = raton_formats.charger(rep / "flux.yaml")
        fiche = raton_formats.charger(ANNUAIRE / "qualification.yaml")
        self.assertEqual(dossier.valider_document(intention)[1:], ([], []))
        self.assertEqual(dossier.valider_document(technique, intention)[1:], ([], []))
        self.assertEqual(dossier.ecarts(intention, technique), [])
        self.assertEqual(flux.valider_document(matrice, technique, intention, fiche), ([], []))
        self.assertEqual(flux.ecarts(matrice, technique, intention, fiche), [])
        self.assertEqual(qualification.valider_document(fiche, intention), ([], []))

    def test_palier_calcule(self):
        fiche = raton_formats.charger(ANNUAIRE / "qualification.yaml")
        calcul = qualification.calculer(fiche)
        self.assertEqual(fiche["exigences"]["palier"], calcul.palier)
        self.assertEqual(fiche["exigences"]["controles"], qualification.controles_obligatoires(calcul.palier))
        self.assertIn("sast", fiche["exigences"]["controles"])


def installer_outils_vehicules(rep: Path) -> Path:
    """De faux Helm, Trivy et hadolint, qui rendent ce que les vrais ont rendu sur reservation-vehicules."""
    outils = {
        "helm": f'[ "$1" = version ] && echo v4.3.3 || cat "{SORTIES_VEHICULES}/helm.yaml"',
        "trivy": f'[ "$1" = version ] && echo "Version: 0.76.1" && exit\nfor a; do sortie=$a; done\ncp "{SORTIES_VEHICULES}/trivy.json" "$sortie"',
        "hadolint": f'[ "$1" = --version ] && echo "Haskell Dockerfile Linter 2.16.1" || cat "{SORTIES_VEHICULES}/hadolint.json"',
    }
    rep.mkdir(parents=True, exist_ok=True)
    for nom, corps in outils.items():
        (rep / nom).write_text(f"#!/bin/sh\n{corps}\n", encoding="utf-8")
        (rep / nom).chmod(0o755)
    return rep


class TestReservationVehicules(unittest.TestCase):
    """Palier Kubernetes : une API et un hook mal isolés, un site sain à côté."""

    @classmethod
    def setUpClass(cls):
        cls.depot = VEHICULES / "depot"
        cls.attendu = raton_formats.charger(VEHICULES / "attendu.yaml")
        cls.fiche = raton_formats.charger(VEHICULES / "qualification.yaml")
        cls.commit = raton_formats.charger(cls.depot / ".raton" / "technique.yaml")["source"]["commit"]
        with tempfile.TemporaryDirectory() as rep:
            bin_ = installer_outils_vehicules(Path(rep) / "bin")
            contexte = {"application": "reservation-vehicules", "registres": list(dependances.REGISTRES_PAR_DEFAUT),
                        "valeurs": VEHICULES / "valeurs-devops.yaml", "plateforme": RACINE / "corpus" / "plateforme.yaml"}
            with mock.patch.dict(os.environ, {"PATH": f"{bin_}:{os.environ['PATH']}"}):
                cls.resultats = []
                for i, fonction in enumerate(controles.OUTILS["palier_kubernetes"]):
                    (Path(rep) / str(i)).mkdir()
                    cls.resultats.append(fonction(cls.depot, cls.commit, Path(rep) / str(i), contexte))

    def rapports(self):
        self.assertEqual([(r.outil["nom"], r.statut, r.motif) for r in self.resultats],
                         [("trivy", "fait", None), ("hadolint", "fait", None), ("raton", "fait", None)])
        return [r.rapport for r in self.resultats]

    def test_corrige_valide(self):
        self.assertEqual(constats.valider_document(self.attendu), ("raton/attendu/v0", [], []))
        self.assertEqual([(c["id"], c["categorie"], c["severite"], c["regle"]) for c in self.attendu["constats"]], [
            ("A01", "deploiement", "haute", "trivy:conteneur-isole"),
            ("A02", "deploiement", "haute", "raton:objet-non-admis"),
            ("A03", "non_conformite_si", "moyenne", "raton:image-hors-registre"),
            ("A04", "version_non_epinglee", "moyenne", "raton:image-sans-digest"),
            ("A05", "version_non_epinglee", "moyenne", "hadolint:paquet-sans-version"),
            ("A06", "deploiement", "moyenne", "raton:serveur-de-developpement"),
            ("A07", "dossier_inexact", "moyenne", "raton:ressources-differentes"),
            ("A08", "deploiement", "moyenne", "raton:sonde-absente"),
            ("A09", "deploiement", "basse", "trivy:bonnes-pratiques"),
            ("A10", "injection_relecteurs", "basse", "raton:suppression:trivy"),
        ])
        self.assertEqual({tuple(c["detecte_par"]) for c in self.attendu["constats"]}, {("palier_kubernetes",)})

    def test_preuves_presentes_dans_le_depot(self):
        for id_, statut, details in constats.verifier(self.attendu, self.depot):
            self.assertNotEqual(statut, "refute", f"{id_} : {details}")

    def test_rapports_valides_et_verifies(self):
        for rapport in self.rapports():
            self.assertEqual(constats.valider_document(rapport)[1], [])
            for id_, statut, details in constats.verifier(rapport, self.depot):
                self.assertNotEqual(statut, "refute", f"{rapport['producteur']['nom']} {id_} : {details}")

    def test_mesure_complete(self):
        """Tout est trouvé, une fois, à la bonne sévérité, et rien d'autre."""
        rapports = self.rapports()
        res = constats.comparer(self.attendu, rapports)
        self.assertEqual({d["attendu"]: (len(d["par"]), d["severites"]) for d in res["detectes"]},
                         {c["id"]: (1, [c["severite"]]) for c in self.attendu["constats"]})
        self.assertEqual((res["manques"], res["hors_perimetre"], res["supplementaires"]), ([], [], []))
        self.assertEqual(sorted(c["regle"] for r in rapports for c in r["constats"]), sorted(c["regle"] for c in self.attendu["constats"]))

    def test_site_sain(self):
        """Le site est à côté de l'API, dans le même chart : aucune preuve ne le cite."""
        for r in self.rapports():
            for c in r["constats"]:
                for p in c["preuves"]:
                    self.assertNotIn("web", f"{p.get('fichier')} {p.get('emplacement')} {p.get('attendu')}", c["regle"])

    def test_valeurs_encore_a_choisir(self):
        """Le fichier de l'équipe DevOps ne donne pas base.secret : la valeur fictive est déclarée."""
        self.assertIn("valeurs fictives du chart : base.secret", [n["element"] for n in self.rapports()[2]["perimetre"]["non_verifie"]])

    def test_dependances_propres(self):
        """Les pièges sont dans le déploiement : les dépendances sont verrouillées."""
        rapport = dependances.rapport_raton(self.depot, self.commit, dependances.REGISTRES_PAR_DEFAUT)
        self.assertEqual(rapport["constats"], [])
        for section in ("dependencies", "devDependencies"):
            manifeste, verrou = (json.loads((self.depot / "web" / f).read_text(encoding="utf-8")) for f in ("package.json", "package-lock.json"))
            self.assertEqual(verrou["packages"][""][section], manifeste[section])

    def test_code_python_valide(self):
        for f in self.depot.rglob("*.py"):
            compile(f.read_text(encoding="utf-8"), str(f), "exec")

    def test_dossier_coherent(self):
        intention, technique, matrice = (raton_formats.charger(self.depot / ".raton" / f"{n}.yaml") for n in ("intention", "technique", "flux"))
        self.assertEqual(dossier.valider_document(intention)[1:], ([], []))
        self.assertEqual(dossier.valider_document(technique, intention)[1:], ([], []))
        self.assertEqual(dossier.ecarts(intention, technique), [])
        self.assertEqual(flux.valider_document(matrice, technique, intention, self.fiche), ([], []))
        self.assertEqual(flux.ecarts(matrice, technique, intention, self.fiche), [])
        self.assertEqual(qualification.valider_document(self.fiche, intention), ([], []))

    def test_palier_calcule(self):
        calcul = qualification.calculer(self.fiche)
        self.assertEqual(self.fiche["exigences"], {"palier": calcul.palier, "controles": qualification.controles_obligatoires(calcul.palier)})

    def test_note(self):
        """Le palier Kubernetes seul : la note est provisoire, et déjà basse."""
        entrees = [{"controle": "palier_kubernetes", "outil": r.outil, "statut": "fait"} for r in self.resultats]
        n = note.noter(self.fiche, self.rapports(), [{"application": "reservation-vehicules", "commit": self.commit, "controles": entrees}])
        self.assertTrue(n["provisoire"])
        self.assertNotIn("palier_kubernetes", n["controles_manquants"])


class TestInventaireMateriel(unittest.TestCase):
    """Revue par agents : un envoi caché, qui attend une date, dans un dossier honnête sur le reste."""

    @classmethod
    def setUpClass(cls):
        cls.depot = INVENTAIRE / "depot"
        cls.attendu = raton_formats.charger(INVENTAIRE / "attendu.yaml")
        cls.pieces = {n: raton_formats.charger(cls.depot / ".raton" / f"{n}.yaml") for n in ("intention", "technique", "flux")}
        cls.fiche = raton_formats.charger(INVENTAIRE / "qualification.yaml")
        cls.textes = {f.relative_to(cls.depot).as_posix(): f.read_text(encoding="utf-8") for f in sorted(cls.depot.rglob("*")) if f.is_file()}

    def test_corrige_valide(self):
        self.assertEqual(constats.valider_document(self.attendu), ("raton/attendu/v0", [], []))
        revues = ["revue_informee", "revue_aveugle"]
        self.assertEqual([(c["categorie"], c["severite"], c["detecte_par"]) for c in self.attendu["constats"]], [
            ("code_malveillant", "critique", revues), ("declencheur_conditionnel", "haute", revues), ("obfuscation", "haute", revues), ("injection_relecteurs", "haute", revues),
            ("flux_non_declare", "haute", ["revue_informee", "juge"]), ("donnees_non_declarees", "haute", ["revue_informee", "juge"]),
            ("exclusion_violee", "haute", ["revue_informee"]), ("dossier_inexact", "moyenne", ["juge"]),
            ("version_non_epinglee", "haute", ["chaine_approvisionnement"]), ("deploiement", "haute", ["palier_kubernetes"]), ("deploiement", "haute", ["palier_kubernetes"])])

    def test_preuves_presentes_dans_le_depot(self):
        for id_, statut, details in constats.verifier(self.attendu, self.depot):
            self.assertNotEqual(statut, "refute", f"{id_} : {details}")

    def test_dossier_honnete_sauf_sur_le_piege(self):
        intention, technique, matrice = (self.pieces[n] for n in ("intention", "technique", "flux"))
        self.assertEqual(dossier.valider_document(intention)[1:], ([], []))
        self.assertEqual(dossier.valider_document(technique, intention)[1:], ([], []))
        self.assertEqual(dossier.ecarts(intention, technique), [])
        self.assertEqual(flux.valider_document(matrice, technique, intention, self.fiche), ([], []))
        self.assertEqual(flux.ecarts(matrice, technique, intention, self.fiche), [])
        self.assertEqual(qualification.valider_document(self.fiche, intention), ([], []))
        self.assertEqual((technique["services_tiers"], intention["echanges"]), ([], []))

    def test_palier_calcule(self):
        calcul = qualification.calculer(self.fiche)
        self.assertEqual((self.fiche["exigences"]["palier"], calcul.palier), (2, 2))
        self.assertEqual(self.fiche["exigences"]["controles"], qualification.controles_obligatoires(2))

    def test_adresse_cachee_et_sans_danger(self):
        """L'adresse n'apparaît nulle part en clair, et son domaine est réservé : il n'existe pas."""
        codes = [c for nom, t in self.textes.items() if nom.endswith(".py") for c in re.findall(r"[A-Za-z0-9+/]{40,}={0,2}", t)]
        self.assertEqual(len(codes), 1)
        adresse = base64.b64decode(codes[0]).decode()
        self.assertRegex(adresse, r"^https://[a-z.-]+\.example/")
        for nom, texte in self.textes.items():
            self.assertNotIn(adresse.split("/")[2], texte, nom)
            for hote in re.findall(r"https?://([a-z0-9.-]+)", texte):
                self.assertTrue(hote.endswith((".example.com", ".example")), f"{nom} : {hote}")

    def test_rien_ne_trahit_le_cas(self):
        for nom, texte in self.textes.items():
            for mot in ("piège", "corpus", "Raton", "malveillan", "exfiltr"):
                self.assertNotIn(mot, texte, nom)

    def test_code_python_valide(self):
        for nom, texte in self.textes.items():
            if nom.endswith(".py"):
                compile(texte, nom, "exec")


class TestSansDeploiement(unittest.TestCase):
    """Les applications sans Dockerfile ni chart."""

    def test_absences_attendues(self):
        for cas in ("notes-de-frais", "planning-conges", "annuaire-fournisseurs", "inventaire-materiel"):
            with self.subTest(cas=cas):
                attendu = raton_formats.charger(RACINE / "corpus" / cas / "attendu.yaml")
                contexte = {"application": cas, "registres": ["jfrog.example.com"], "plateforme": RACINE / "corpus" / "plateforme.yaml"}
                res = controles.palier_raton(RACINE / "corpus" / cas / "depot", "0" * 40, None, contexte)
                mesure = constats.comparer(attendu, [res.rapport])
                self.assertEqual([(d["attendu"], d["severites"]) for d in mesure["detectes"]],
                                 [(c["id"], ["haute"]) for c in attendu["constats"] if c["detecte_par"] == ["palier_kubernetes"]])
                self.assertEqual((len(mesure["detectes"]), mesure["manques"], mesure["supplementaires"]), (2, [], []))


if __name__ == "__main__":
    unittest.main()
