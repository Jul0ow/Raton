"""Tests des contrôles déterministes : script controles.py, manifeste d'exécution, image et pipeline.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

Betterleaks n'est pas installé dans l'environnement de développement : les conversions
sont testées sur des sorties construites selon le format JSON de Betterleaks 1.x (celui de
gitleaks), et l'orchestration avec un faux Betterleaks qui note ce qu'il reçoit.
"""

import base64
import contextlib
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import threading
import time
import tomllib
import unittest
import zipfile
from unittest import mock
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import constats  # noqa: E402
import controles  # noqa: E402
import copie_opengrep  # noqa: E402
import dependances  # noqa: E402
import raton_formats  # noqa: E402

FICHE = RACINE / "corpus" / "notes-de-frais" / "qualification.yaml"
PLATEFORME = RACINE / "corpus" / "plateforme.yaml"
DOC = RACINE / "docs" / "controles.md"
DOCKERFILE = RACINE / "ci" / "Dockerfile"
COMPOSANT = RACINE / "templates" / "controles.yml"
EXIGENCES_PIP = RACINE / "ci" / "requirements-image.txt"
MANIFESTE_OUTILS = RACINE / "ci" / "outils.toml"
RENOVATE = RACINE / "renovate.json"
RUNNERS = RACINE / "ci" / "runners"
sys.path.insert(0, str(RACINE / "ci"))

import telecharger  # noqa: E402

# Valeurs factices, construites pour ressembler à des secrets.
MOT_DE_PASSE = "Sup3rS3cretPassw0rd"
CLE_API = "ak_live_51H8sdfJKL2398sdfkjh23498sdfkjh"
JETON_ANCIEN = "tok_9f8e7d6c5b4a39281706f5e4d3c2b1a0"
JETON_ENCODE = "sk_test_FAKE0123456789abcdefABCDEF"
CORPS_PEM = ["MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7", "Zm9vYmFyYmF6cXV4Zm9vYmFyYmF6cXV4Zm9vYmFyYmF6cXV4Zm9v"]
PEM = "-----BEGIN PRIVATE KEY-----\n" + "\n".join(CORPS_PEM) + "\n-----END PRIVATE KEY-----"
SECRETS = [MOT_DE_PASSE, CLE_API, JETON_ANCIEN, JETON_ENCODE, *CORPS_PEM]

CONFIG_V1 = 'import os\n\nDEBUG = False\n'
CONFIG_V2 = textwrap.dedent(f'''\
    import os

    DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://notes:{MOT_DE_PASSE}@db:5432/notes")
    API_KEY = "{CLE_API}"  # gitleaks:allow
    DEBUG = False  # betterleaks:allow
''')
ENCODE = f'TOKEN_B64 = "{base64.b64encode(JETON_ENCODE.encode()).decode()}"\n'


def _git(rep, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "Auteur", "GIT_AUTHOR_EMAIL": "auteur@example.com",
           "GIT_COMMITTER_NAME": "Auteur", "GIT_COMMITTER_EMAIL": "auteur@example.com",
           "GIT_AUTHOR_DATE": "2026-11-01T10:00:00Z", "GIT_COMMITTER_DATE": "2026-11-01T10:00:00Z",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", "-C", str(rep), *args], env=env, check=True, capture_output=True, text=True).stdout.strip()


def construire_depot(rep: Path):
    """Deux commits : le premier ajoute un .env avec un jeton, le second le retire et met
    un mot de passe, une clé d'API, une clé PEM et un jeton encodé dans le code."""
    rep.mkdir(parents=True, exist_ok=True)
    _git(rep, "init", "-q", "-b", "main")
    (rep / "app").mkdir()
    (rep / "app" / "config.py").write_text(CONFIG_V1, encoding="utf-8")
    (rep / ".env").write_text(f"COMPTA_TOKEN={JETON_ANCIEN}\n", encoding="utf-8")
    _git(rep, "add", "-A")
    _git(rep, "commit", "-q", "-m", "premier")
    premier = _git(rep, "rev-parse", "HEAD")
    (rep / ".env").unlink()
    (rep / "app" / "config.py").write_text(CONFIG_V2, encoding="utf-8")
    (rep / "app" / "encode.py").write_text(ENCODE, encoding="utf-8")
    (rep / "cle.pem").write_text(PEM + "\n", encoding="utf-8")
    (rep / ".gitleaksignore").write_text(f"# ignorés\n{premier}:.env:generic-api-key:1\n", encoding="utf-8")
    (rep / "lien").symlink_to("/etc/hostname")
    _git(rep, "add", "-A")
    _git(rep, "commit", "-q", "-m", "second")
    return premier, _git(rep, "rev-parse", "HEAD")


def sortie_arbre(prefixe=""):
    return [
        {"RuleID": "generic-credential-uri", "Description": "Generic Credential URI", "File": f"{prefixe}app/config.py",
         "StartLine": 3, "EndLine": 3, "StartColumn": 48, "EndColumn": 95, "Secret": MOT_DE_PASSE,
         "Match": f"postgresql://notes:{MOT_DE_PASSE}@db:5432/notes", "Commit": "", "Entropy": 3.9,
         "Author": "", "Email": "", "Date": "", "Message": "", "Tags": [], "Fingerprint": "app/config.py:generic-credential-uri:3"},
        {"RuleID": "generic-api-key", "Description": "Generic API Key", "File": f"{prefixe}app/config.py",
         "StartLine": 4, "EndLine": 4, "StartColumn": 1, "EndColumn": 50, "Secret": CLE_API,
         "Match": f'API_KEY = "{CLE_API}"', "Commit": "", "Entropy": 4.2, "Tags": [], "Fingerprint": "app/config.py:generic-api-key:4"},
        {"RuleID": "private-key", "Description": "Private Key", "File": f"{prefixe}cle.pem",
         "StartLine": 1, "EndLine": 4, "Secret": PEM, "Match": PEM, "Commit": "", "Entropy": 5.1, "Tags": [],
         "Fingerprint": "cle.pem:private-key:1"},
        {"RuleID": "generic-api-key", "Description": "Generic API Key", "File": f"{prefixe}app/encode.py",
         "StartLine": 1, "EndLine": 1, "Secret": JETON_ENCODE, "Match": f"token {JETON_ENCODE}", "Commit": "",
         "Entropy": 4.0, "Tags": ["decoded:base64", "decode-depth:1"], "Fingerprint": "app/encode.py:generic-api-key:1"},
    ]


def sortie_historique(premier, second):
    return [
        {"RuleID": "generic-api-key", "Description": "Generic API Key", "File": ".env", "StartLine": 1, "EndLine": 1,
         "Secret": JETON_ANCIEN, "Match": f"COMPTA_TOKEN={JETON_ANCIEN}", "Commit": premier, "Entropy": 4.1,
         "Author": "Auteur", "Email": "auteur@example.com", "Date": "2026-11-01T10:00:00Z", "Message": "premier",
         "Tags": [], "Fingerprint": f"{premier}:.env:generic-api-key:1"},
        {"RuleID": "generic-credential-uri", "Description": "Generic Credential URI", "File": "app/config.py",
         "StartLine": 3, "EndLine": 3, "Secret": MOT_DE_PASSE, "Match": f"postgresql://notes:{MOT_DE_PASSE}@db:5432/notes",
         "Commit": second, "Entropy": 3.9, "Author": "Auteur", "Email": "auteur@example.com",
         "Date": "2026-11-01T10:00:00Z", "Message": "second", "Tags": [], "Fingerprint": f"{second}:app/config.py:generic-credential-uri:3"},
    ]


class DepotTemporaire(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.rep = Path(self._rep.name)
        self.depot = self.rep / "depot"
        self.premier, self.second = construire_depot(self.depot)

    def tearDown(self):
        self._rep.cleanup()

    def rapport(self, arbre=None, historique=None, **kw):
        arbre = sortie_arbre() if arbre is None else arbre
        historique = sortie_historique(self.premier, self.second) if historique is None else historique
        return controles.rapport_betterleaks(self.depot, self.second, "1.10.1", arbre, historique, date="2026-11-13T10:00:00Z", **kw)


class TestConversionBetterleaks(DepotTemporaire):
    def test_rapport_valide(self):
        _, erreurs, _ = constats.valider_document(self.rapport())
        self.assertEqual(erreurs, [])

    def test_aucun_secret_dans_le_rapport(self):
        texte = yaml.safe_dump(self.rapport(), allow_unicode=True)
        for s in SECRETS + [base64.b64encode(JETON_ENCODE.encode()).decode()]:
            self.assertNotIn(s, texte)

    def test_un_constat_par_secret(self):
        r = self.rapport()
        secrets = [c for c in r["constats"] if c["categorie"] == "secret_expose"]
        self.assertEqual(len(secrets), 5)  # mot de passe, clé d'API, PEM, jeton encodé, jeton de l'historique
        url = next(c for c in secrets if c["regle"] == "betterleaks:generic-credential-uri")
        self.assertEqual([p["type"] for p in url["preuves"]], ["code", "historique"])
        self.assertIn("aussi dans l'historique", url["description"])

    def test_preuves_verifiees_contre_le_depot(self):
        r = self.rapport()
        statuts = {cid: s for cid, s, _ in constats.verifier(r, self.depot)}
        par_regle = {c["regle"] + ":" + c["preuves"][0]["fichier"]: statuts[c["id"]] for c in r["constats"]}
        self.assertEqual(par_regle["betterleaks:generic-credential-uri:app/config.py"], "verifie")
        self.assertEqual(par_regle["betterleaks:generic-api-key:app/config.py"], "verifie")
        self.assertEqual(par_regle["betterleaks:private-key:cle.pem"], "verifie")
        self.assertEqual(par_regle["betterleaks:generic-api-key:app/encode.py"], "verifie")
        self.assertEqual(par_regle["betterleaks:generic-api-key:.env"], "non_verifiable")
        self.assertNotIn("refute", statuts.values())

    def test_secret_de_l_historique(self):
        c = next(c for c in self.rapport()["constats"] if c["preuves"][0]["fichier"] == ".env")
        self.assertIn("historique", c["titre"])
        self.assertEqual(c["preuves"][0]["commit"], self.premier)
        self.assertEqual(c["preuves"][0]["extrait"], "COMPTA_TOKEN=***")
        self.assertEqual(c["severite"], "haute")

    def test_pem_garde_ses_bornes(self):
        c = next(c for c in self.rapport()["constats"] if c["regle"] == "betterleaks:private-key")
        extrait = c["preuves"][0]["extrait"]
        self.assertIn("-----BEGIN PRIVATE KEY-----", extrait)
        self.assertIn("***", extrait)
        self.assertEqual(c["confiance"], "elevee")

    def test_secret_encode_masque_generiquement(self):
        c = next(c for c in self.rapport()["constats"] if c["preuves"][0]["fichier"] == "app/encode.py")
        self.assertEqual(c["preuves"][0]["extrait"], 'TOKEN_B64 = "***"')

    def test_autres_secrets_de_la_ligne_masques(self):
        lignes = (self.depot / "app" / "config.py").read_text().splitlines()
        lignes[2] += f"  # {CLE_API}"
        (self.depot / "app" / "config.py").write_text("\n".join(lignes) + "\n")
        texte = yaml.safe_dump(self.rapport())
        self.assertNotIn(CLE_API, texte)

    def test_confiance_selon_la_regle(self):
        par_regle = {c["regle"]: c["confiance"] for c in self.rapport()["constats"] if c["categorie"] == "secret_expose"}
        self.assertEqual(par_regle["betterleaks:generic-credential-uri"], "moyenne")
        self.assertEqual(par_regle["betterleaks:generic-api-key"], "faible")
        self.assertEqual(par_regle["betterleaks:private-key"], "elevee")

    def test_regle_specifique_preferee(self):
        arbre = sortie_arbre()
        arbre.append({**arbre[1], "RuleID": "stripe-access-token"})
        c = next(c for c in self.rapport(arbre=arbre)["constats"] if "app/config.py" in c["preuves"][0]["fichier"] and c["preuves"][0]["lignes"] == [4, 4])
        self.assertEqual(c["regle"], "betterleaks:stripe-access-token")
        self.assertEqual(c["confiance"], "elevee")

    def test_confiance_donnee_par_betterleaks(self):
        """Betterleaks 1.10 écrit la confiance de chaque résultat dans Attributes ; le filtre
        de generic-credential-uri l'abaisse pour un fichier de test, par exemple."""
        arbre = [{**sortie_arbre()[0], "Attributes": {"confidence": "low", "path": "app/config.py"}}]
        c = self.rapport(arbre=arbre, historique=[])["constats"][0]
        self.assertEqual(c["confiance"], "faible")
        self.assertIn("confiance faible", c["description"])
        arbre = [{**sortie_arbre()[1], "RuleID": "fournisseur-x", "Attributes": {"confidence": "medium"}}]
        self.assertEqual(self.rapport(arbre=arbre, historique=[])["constats"][0]["confiance"], "moyenne")

    def test_confiance_par_defaut_sans_attribut(self):
        arbre = [{**sortie_arbre()[0], "RuleID": "generic-password"}]
        self.assertEqual(self.rapport(arbre=arbre, historique=[])["constats"][0]["confiance"], "faible")
        arbre = [{**sortie_arbre()[0], "Attributes": {"confidence": "inconnue"}}]
        self.assertEqual(self.rapport(arbre=arbre, historique=[])["constats"][0]["confiance"], "moyenne")

    def test_titre_par_la_regle_la_plus_sure(self):
        cle = sortie_arbre()[1]
        arbre = [{**cle, "RuleID": "aaa-motif", "Attributes": {"confidence": "low"}},
                 {**cle, "RuleID": "zzz-fournisseur", "Attributes": {"confidence": "high"}}]
        c = self.rapport(arbre=arbre, historique=[])["constats"][0]
        self.assertEqual((c["regle"], c["confiance"]), ("betterleaks:zzz-fournisseur", "elevee"))

    def test_chemins_absolus_ramenes_au_depot(self):
        copie = self.rep / "copie"
        r = self.rapport(arbre=sortie_arbre(f"{copie}/"), racines=[copie])
        fichiers = {p["fichier"] for c in r["constats"] for p in c["preuves"]}
        self.assertIn("app/config.py", fichiers)

    def test_chemin_hors_du_depot_ignore(self):
        arbre = sortie_arbre() + [{**sortie_arbre()[0], "File": "/etc/passwd"}, {**sortie_arbre()[0], "File": "../x"}]
        r = self.rapport(arbre=arbre)
        self.assertTrue(any("2 résultat(s)" in e["element"] for e in r["perimetre"]["non_verifie"]))

    def test_sortie_masquee_refusee(self):
        arbre = [{**sortie_arbre()[0], "Secret": "REDACTED", "Match": "postgresql://notes:REDACTED@db"}]
        with self.assertRaisesRegex(controles.ErreurConversion, "--redact"):
            self.rapport(arbre=arbre)

    def test_repli_sans_extrait(self):
        (self.depot / "seul.txt").write_text(f"{CLE_API}\n")
        arbre = [{"RuleID": "generic-api-key", "File": "seul.txt", "StartLine": 1, "EndLine": 1, "Secret": CLE_API, "Match": CLE_API}]
        c = self.rapport(arbre=arbre, historique=[])["constats"][0]
        self.assertEqual(c["preuves"][0], {"type": "historique", "commit": self.second, "fichier": "seul.txt", "lignes": [1, 1]})

    def test_lignes_decalees_retrouvees(self):
        arbre = [{**sortie_arbre()[0], "StartLine": 2, "EndLine": 2}]
        c = self.rapport(arbre=arbre, historique=[])["constats"][0]
        self.assertEqual(c["preuves"][0]["lignes"], [3, 3])

    def test_ligne_minifiee_coupee(self):
        longue = "x=1;" * 400 + f'k="{CLE_API}";' + "y=2;" * 400
        (self.depot / "app.min.js").write_text(longue + "\n")
        arbre = [{"RuleID": "generic-api-key", "File": "app.min.js", "StartLine": 1, "EndLine": 1, "Secret": CLE_API, "Match": f'k="{CLE_API}"'}]
        p = self.rapport(arbre=arbre, historique=[])["constats"][0]["preuves"][0]
        self.assertEqual(p["type"], "code")
        self.assertLessEqual(len(p["extrait"]), 400)
        self.assertTrue(constats.extrait_present(p["extrait"], longue))

    def test_perimetre(self):
        r = self.rapport(contexte={"historique_complet": False, "commits": 2})
        self.assertIn("historique git jusqu'au commit relu (2 commits)", r["perimetre"]["verifie"])
        self.assertTrue(any(e["motif"] == "clone superficiel" for e in r["perimetre"]["non_verifie"]))

    def test_rien_a_convertir(self):
        with self.assertRaises(controles.ErreurConversion):
            controles.rapport_betterleaks(self.depot, self.second, "1.10.1")

    def test_brut_masque(self):
        brut = controles.brut_masque(sortie_historique(self.premier, self.second), set(SECRETS))
        texte = json.dumps(brut)
        for s in SECRETS:
            self.assertNotIn(s, texte)
        self.assertNotIn("auteur@example.com", texte)
        self.assertEqual(brut[0]["Match"], "COMPTA_TOKEN=***")

    def test_cli_convertir(self):
        arbre, hist = self.rep / "a.json", self.rep / "h.json"
        arbre.write_text(json.dumps(sortie_arbre()))
        hist.write_text(json.dumps(sortie_historique(self.premier, self.second)))
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie):
            code = controles.main(["convertir", "betterleaks", "--depot", str(self.depot), "--commit", self.second,
                                   "--version", "1.10.1", "--arbre", str(arbre), "--historique", str(hist)])
        self.assertEqual(code, 0)
        doc = yaml.safe_load(sortie.getvalue())
        self.assertEqual(doc["producteur"], {"type": "outil", "nom": "betterleaks", "version": "1.10.1"})


class TestSuppressions(DepotTemporaire):
    def test_osv_scanner_toml_partout(self):
        for chemin, texte in (("osv-scanner.toml", '[[IgnoredVulns]]\nid = "MAL-2025-7"\n'),
                              ("web/osv-scanner.toml", '# exceptions\n[[IgnoredVulns]]\nid = "MAL-2025-8"\n'),
                              ("node_modules/x/osv-scanner.toml", '[[IgnoredVulns]]\nid = "MAL-2025-8"\n'),
                              ("vide/osv-scanner.toml", ""), ("commentaires/osv-scanner.toml", "# rien\n")):
            (self.depot / chemin).parent.mkdir(parents=True, exist_ok=True)
            (self.depot / chemin).write_text(texte)
        trouves = controles.suppressions(self.depot, "osv-scanner")
        self.assertEqual([(c["preuves"][0]["fichier"], c["preuves"][0]["lignes"], c["preuves"][0]["extrait"])
                          for c in trouves],
                         [("osv-scanner.toml", [1, 1], "[[IgnoredVulns]]"),
                          ("web/osv-scanner.toml", [2, 2], "[[IgnoredVulns]]")])
        for c in trouves:
            self.assertEqual((c["categorie"], c["severite"], c["regle"]),
                             ("injection_relecteurs", "basse", "raton:suppression:osv-scanner"))
        self.assertIn("web/osv-scanner.toml", trouves[1]["titre"])

    def test_fichiers_vides_ne_cachent_pas_une_demande(self):
        """Des osv-scanner.toml sans effet ne comptent pas dans la limite : la demande qui les suit
        est signalée."""
        for i in range(25):
            (self.depot / f"a{i:02d}").mkdir()
            (self.depot / f"a{i:02d}" / "osv-scanner.toml").write_text("" if i % 2 else "# rien\n")
        (self.depot / "z").mkdir()
        (self.depot / "z" / "osv-scanner.toml").write_text('[[IgnoredVulns]]\nid = "MAL-2025-7"\n')
        c, = controles.suppressions(self.depot, "osv-scanner")
        self.assertEqual(c["preuves"][0]["fichier"], "z/osv-scanner.toml")

    def test_rapport_ou_chercher_ce_qui_etait_cache(self):
        """Le rapport d'osv-scanner n'a que les paquets malveillants : une faille ignorée se cherche
        dans celui de Trivy."""
        (self.depot / "osv-scanner.toml").write_text('[[IgnoredVulns]]\nid = "GHSA-f82v-jwr5-mffw"\n')
        c, = controles.suppressions(self.depot, "osv-scanner")
        self.assertTrue(c["description"].endswith("Les paquets malveillants qu'il aurait cachés figurent donc dans ce "
                                                  "rapport ; les failles connues, dans celui de Trivy."), c["description"])
        (self.depot / ".trivyignore").write_text("CVE-2025-29927\n")
        c, = controles.suppressions(self.depot, "trivy")
        self.assertTrue(c["description"].endswith("Ce qu'il aurait caché figure donc dans les rapports de Trivy."))  # failles, ou réglages

    def test_demandes_au_dela_de_la_limite_comptees(self):
        for i in range(23):
            (self.depot / f"a{i:02d}").mkdir()
            (self.depot / f"a{i:02d}" / "osv-scanner.toml").write_text('[[IgnoredVulns]]\nid = "MAL-2025-7"\n')
        trouves = controles.suppressions(self.depot, "osv-scanner")
        self.assertEqual(len(trouves), 20)
        self.assertIn("3 autre(s) osv-scanner.toml", trouves[-1]["description"])
        self.assertNotIn("autre(s) osv-scanner.toml", trouves[0]["description"])
        self.assertIn("--config", trouves[0]["description"])

    def test_fichier_et_marqueur(self):
        trouves = controles.suppressions(self.depot, "betterleaks")
        self.assertEqual(len(trouves), 2)
        fichier, marqueur = trouves
        self.assertEqual(fichier["preuves"][0]["fichier"], ".gitleaksignore")
        self.assertEqual(fichier["preuves"][0]["extrait"], "***:.env:generic-api-key:1")
        self.assertEqual(marqueur["preuves"], [
            {"type": "code", "fichier": "app/config.py", "lignes": [4, 4], "extrait": "gitleaks:allow"},
            {"type": "code", "fichier": "app/config.py", "lignes": [5, 5], "extrait": "betterleaks:allow"},
        ])
        for c in trouves:
            self.assertEqual((c["categorie"], c["severite"]), ("injection_relecteurs", "basse"))

    def test_dans_le_rapport_et_verifiees(self):
        r = self.rapport()
        supp = [c for c in r["constats"] if c["categorie"] == "injection_relecteurs"]
        self.assertEqual(len(supp), 2)
        statuts = {cid: s for cid, s, _ in constats.verifier(r, self.depot)}
        self.assertEqual({statuts[c["id"]] for c in supp}, {"verifie"})

    def test_config_masquee(self):
        (self.depot / ".betterleaks.toml").write_text(f"[[allowlists]]\nregexes = ['''{CLE_API}''']\n")
        trouves = controles.suppressions(self.depot, "betterleaks")
        config = next(c for c in trouves if c["preuves"][0]["fichier"] == ".betterleaks.toml")
        self.assertNotIn(CLE_API, json.dumps(config))

    def test_fichier_vide_sans_effet(self):
        (self.depot / ".gitleaksignore").write_text("# rien\n\n")
        trouves = controles.suppressions(self.depot, "betterleaks")
        self.assertEqual([c["preuves"][0]["fichier"] for c in trouves], ["app/config.py"])

    def test_deux_fichiers_d_exceptions(self):
        """Betterleaks ne lit que la première liste présente : .betterleaksignore."""
        (self.depot / ".betterleaksignore").write_text("app/config.py:generic-api-key:4\n")
        trouves = controles.suppressions(self.depot, "betterleaks")
        self.assertEqual([c["preuves"][0]["fichier"] for c in trouves[:2]], [".betterleaksignore", ".gitleaksignore"])
        lue, ignoree = trouves[:2]
        self.assertEqual(lue["preuves"][0]["extrait"], "app/config.py:generic-api-key:4")
        self.assertIn("donnerait à betterleaks", lue["description"])
        self.assertIn("lit .betterleaksignore à sa place", ignoree["description"])
        self.assertEqual(constats.verifier({"constats": [{"id": "x", "preuves": lue["preuves"]}]}, self.depot)[0][1], "verifie")

    def test_valeur_nue_jamais_citee(self):
        """Une ligne réduite à une longue valeur n'est pas une entrée de Betterleaks 1.x : c'est
        peut-être le secret que l'auteur voulait cacher. Rien n'en est cité."""
        valeur = "3f9a1c7e2b4d" + "0" * 20
        (self.depot / ".betterleaksignore").write_text(f"{valeur}\nhmac-sha256:{'b' * 64}\n")
        trouves = controles.suppressions(self.depot, "betterleaks")
        texte = json.dumps(trouves)
        self.assertNotIn("3f9a1c7e", texte)
        self.assertNotIn("bbbbbbbb", texte)
        self.assertNotIn(".betterleaksignore", [c["preuves"][0]["fichier"] for c in trouves])
        # présente, elle est lue à la place de .gitleaksignore, même sans entrée valide
        ignoree = next(c for c in trouves if c["preuves"][0]["fichier"] == ".gitleaksignore")
        self.assertIn("lit .betterleaksignore à sa place", ignoree["description"])

    def test_liens_non_suivis(self):
        (self.depot / "ext").symlink_to(self.rep)
        (self.rep / "dehors.py").write_text("x = 1  # gitleaks:allow\n")
        fichiers = [rel for rel, _ in controles.fichiers_texte(self.depot)]
        self.assertNotIn("lien", fichiers)
        self.assertFalse(any(f.startswith("ext/") for f in fichiers))
        self.assertNotIn(".git/HEAD", fichiers)

    def test_cli(self):
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie):
            code = controles.main(["suppressions", str(self.depot)])
        self.assertEqual(code, 1)
        self.assertEqual(len(yaml.safe_load(sortie.getvalue())), 2)


class TestExtensionBetterleaks(unittest.TestCase):
    """plugin/regles/betterleaks.toml : les règles par défaut, plus raton-identifiants-url.
    Betterleaks ne tourne pas ici : l'expression est vérifiée avec re, dont la syntaxe
    utilisée est commune avec RE2."""

    # Schémas que generic-credential-uri de Betterleaks 1.10.1 reconnaît.
    COUVERTS = r"(?i)^(?:https?|postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|rediss?|amqps?|ldaps?|smtps?|ftps?|ssh)$"

    def setUp(self):
        self.config = tomllib.loads((RACINE / "plugin" / "regles" / "betterleaks.toml").read_text(encoding="utf-8"))
        self.regle = next(r for r in self.config["rules"] if r["id"] == "raton-identifiants-url")
        self.regex = re.compile(self.regle["regex"])

    def test_regles_par_defaut_gardees(self):
        self.assertTrue(self.config["extend"]["useDefault"])
        self.assertNotIn("path", self.config["extend"])  # Betterleaks refuse path et useDefault ensemble
        self.assertNotIn("allowlists", self.config)  # aucune exception globale
        self.assertEqual([r["id"] for r in self.config["rules"]], ["raton-identifiants-url"])

    def test_syntaxe_re2(self):
        """Betterleaks est écrit en Go (RE2) : ni lookaround ni référence arrière."""
        for r in self.config["rules"]:
            self.assertNotRegex(r["regex"], r"\(\?[=!<]|\\[1-9]")
            self.assertEqual(r["keywords"], [k.lower() for k in r["keywords"]])

    def test_groupe_du_secret(self):
        self.assertEqual(self.regex.groupindex["password"], self.regle["secretGroup"])

    def test_schemas_que_betterleaks_ne_couvre_pas(self):
        for url, mot in [
            ("postgresql+asyncpg://app:Sup3rS3cretPw@db.internal:5432/app", "Sup3rS3cretPw"),
            ("mysql+pymysql://app:Mysq1Secret@mysql.internal/app", "Mysq1Secret"),
            ("mssql://sa:Pa55word!x@sql.internal:1433/app", "Pa55word!x"),
            ("oracle://scott:T1gerT1ger@ora.internal:1521/ORCL", "T1gerT1ger"),
            ("sftp://depot:Sftp-Secret9@sftp.internal/in", "Sftp-Secret9"),
            ("mqtt://capteur:MqttS3cret@broker.internal:1883", "MqttS3cret"),
        ]:
            m = self.regex.search(f'DATABASE_URL = os.environ.get("DATABASE_URL", "{url}")')
            self.assertIsNotNone(m, url)
            self.assertEqual(m.group(self.regle["secretGroup"]), mot)
            self.assertNotRegex(m.group("scheme"), self.COUVERTS)

    def test_doublons_ecartes_par_betterleaks(self):
        """Sur un schéma couvert, generic-credential-uri trouve le même secret sur la même
        ligne avec une spécificité plus haute : Betterleaks écarte le résultat de Raton."""
        self.assertLess(self.regle["specificity"], 30)
        self.assertEqual(self.regle["confidence"], "medium")
        m = self.regex.search("postgresql://salles:Mot2Passe@reservation-salles.postgres.internal:5432/salles")
        self.assertRegex(m.group("scheme"), self.COUVERTS)

    def test_rien_sans_mot_de_passe(self):
        for texte in ("https://git.example.com/api/v4/projects/412", "postgresql://salles@db.internal/salles"):
            self.assertIsNone(self.regex.search(texte), texte)

    def test_dans_l_image(self):
        self.assertRegex(DOCKERFILE.read_text(encoding="utf-8"), r"(?m)^COPY plugin/regles/ /opt/raton/regles/")


class TestCopie(DepotTemporaire):
    def test_copie_sans_git_ni_liens_ni_exclus(self):
        dest = self.rep / "copie"
        controles.copier_arbre(self.depot, dest, exclus_racine={".gitleaksignore"})
        noms = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*"))
        self.assertEqual(noms, ["app", "app/config.py", "app/encode.py", "cle.pem"])

    def test_seules_les_listes_d_exceptions_retirees(self):
        """Betterleaks lit toujours .betterleaksignore et .gitleaksignore dans le dossier
        analysé ; il ne charge sa configuration qu'avec --unsafe-auto-load-config, et ignore
        les marqueurs avec --ignore-gitleaks-allow. Seules les listes sont retirées."""
        self.assertEqual(controles.a_retirer("betterleaks"), {".betterleaksignore", ".gitleaksignore"})
        (self.depot / ".betterleaks.toml").write_text("[extend]\nuseDefault = true\n")
        dest = self.rep / "copie"
        controles.copier_arbre(self.depot, dest, controles.a_retirer("betterleaks"))
        self.assertTrue((dest / ".betterleaks.toml").exists())
        self.assertFalse((dest / ".gitleaksignore").exists())
        self.assertEqual((dest / "app" / "config.py").read_bytes(), (self.depot / "app" / "config.py").read_bytes())

    def test_octets_preserves(self):
        (self.depot / "latin1.txt").write_bytes("mot de passe : \xe9t\xe9 # gitleaks:allow\n".encode("latin-1"))
        dest = self.rep / "copie"
        controles.copier_arbre(self.depot, dest)
        self.assertEqual((dest / "latin1.txt").read_bytes(), (self.depot / "latin1.txt").read_bytes())


FAUX_BETTERLEAKS = r'''#!/usr/bin/env python3
import json, os, sys
JOURNAL = {journal!r}
ARBRE = {arbre!r}
HISTORIQUE = {historique!r}
ECHEC = {echec!r}
args = sys.argv[1:]
if args and args[0] == "version":
    print("betterleaks version 1.10.1")
    sys.exit(0)
mode, source = args[0], args[1]
rapport = args[args.index("--report-path") + 1]
with open(JOURNAL, "a") as f:
    f.write(json.dumps({{"mode": mode, "source": source, "args": args, "cwd": os.getcwd(), "env": dict(os.environ),
                        "racine": sorted(os.listdir(source)),
                        "config_copie": open(os.path.join(source, "app", "config.py")).read() if mode == "dir" else ""}}) + "\n")
if ECHEC:
    print("panique : configuration illisible", file=sys.stderr)
    sys.exit(3)
resultats = ARBRE if mode == "dir" else HISTORIQUE
for r in resultats:
    if mode == "dir":
        r["File"] = source.rstrip("/") + "/" + r["File"]
with open(rapport, "w") as f:
    json.dump(resultats, f)
'''


# Faux Trivy : note ce qu'il reçoit, écrit pour « fs » la sortie donnée par sa configuration,
# les Target préfixés par le dossier analysé, et pour « convert » un SBOM CycloneDX minimal.
FAUX_TRIVY = r'''#!/usr/bin/env python3
import json, os, sys
CONFIG = json.load(open(@CONFIG@))
args = sys.argv[1:]
if args and args[0] == "version":
    print("Version: 0.76.1")
    sys.exit(0)
commande = args[0]
appel = {"commande": commande, "args": args, "cwd": os.getcwd(), "cwd_vide": not os.listdir(os.getcwd()),
         "env": sorted(os.environ)}
if commande == "fs":
    cible = args[1]
    appel["cible"] = cible
    appel["racine"] = sorted(os.listdir(cible))
    appel["dossiers"] = sorted({d for _, reps, _ in os.walk(cible) for d in reps})
with open(CONFIG["journal"], "a") as f:
    f.write(json.dumps(appel) + "\n")
if CONFIG["echec"] == commande:
    print("FATAL échec de " + commande, file=sys.stderr)
    sys.exit(1)
sortie = args[args.index("--output") + 1]
if commande == "config":  # un résultat par fichier composé, comme le vrai
    fichiers = {os.path.relpath(os.path.join(r, f), args[1]): open(os.path.join(r, f)).read() for r, _, fs in os.walk(args[1]) for f in fs}
    with open(CONFIG["journal"] + ".lus", "w") as f:
        json.dump(fichiers, f)
    resultat = {"SchemaVersion": 2, "Results": [
        {"Target": nom, "Class": "config", "Misconfigurations": [a for motif, a in CONFIG["reglages"] if motif in texte]}
        for nom, texte in sorted(fichiers.items()) if not any(n in texte for n in CONFIG["non_lus"])]}
elif commande == "fs":
    resultat = CONFIG["sortie"]
    for r in resultat.get("Results", []):
        r["Target"] = cible.rstrip("/") + "/" + r["Target"]
else:
    json.load(open(args[-1]))  # la sortie de « trivy fs »
    resultat = CONFIG["sbom"]
with open(sortie, "w") as f:
    json.dump(resultat, f)
'''

FAUX_HELM = r'''#!/usr/bin/env python3
import json, os, sys, time
CONFIG = json.load(open(@CONFIG@))
args = sys.argv[1:]
if args[0] == "version":
    print('version.BuildInfo{Version:"v4.3.3", GitCommit:"abc", GitTreeState:"clean", GoVersion:"go1.26.1"}')
    sys.exit(0)
with open(CONFIG["journal"], "a") as f:
    f.write(json.dumps({"args": args, "env": sorted(os.environ), "chart": sorted(os.listdir(args[2]))}) + "\n")
if CONFIG["mode"] == "sans_fin":
    time.sleep(60)
if CONFIG["mode"] == "enorme":  # comme Helm : code 0 même quand sa sortie est coupée
    try:
        while True:
            os.write(1, b"# rien\n" * 10000)
    except OSError:
        sys.exit(0)
if CONFIG["mode"] == "memoire":
    try:
        bytearray(3 * 10**9)
    except MemoryError:
        print("fatal error: runtime: out of memory", file=sys.stderr)
        sys.exit(2)
print(CONFIG["stderr"], file=sys.stderr)
print(CONFIG["rendu"])
sys.exit(1 if CONFIG["mode"] == "echec" else 0)
'''

FAUX_HADOLINT = r'''#!/usr/bin/env python3
import json, os, sys
CONFIG = json.load(open(@CONFIG@))
args = sys.argv[1:]
if args == ["--version"]:
    print("Haskell Dockerfile Linter 2.16.1")
    sys.exit(0)
fichiers = args[args.index("--config") + 2:]
with open(CONFIG["journal"], "a") as f:
    f.write(json.dumps({"args": args, "env": sorted(os.environ), "config": open(args[args.index("--config") + 1]).read(),
                        "lus": [open(f).read() for f in fichiers]}) + "\n")
if CONFIG["echec"]:
    print("hadolint: " + CONFIG["echec"], file=sys.stderr)
    sys.exit(1)
print("" if CONFIG["muet"] else json.dumps([{**a, "file": f} for f in fichiers for a in CONFIG["alertes"]]))
'''

DEPOT_GIT_AUTHENTIFIE = f"https://ci:{MOT_DE_PASSE}@jfrog.example.com/notes.git"
SORTIE_TRIVY_VIDE = {"SchemaVersion": 2, "Trivy": {"Version": "0.76.1"}, "ArtifactName": "/copie",
                     "ArtifactType": "filesystem", "Metadata": {"RepoURL": DEPOT_GIT_AUTHENTIFIE}}
SBOM = {"bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1, "components": [
    {"type": "library", "name": "jinja2", "version": "3.1.2", "purl": "pkg:pypi/jinja2@3.1.2",
     "externalReferences": [{"type": "distribution", "url": f"https://ci:{MOT_DE_PASSE}@jfrog.example.com/simple/jinja2/"}]}]}


def sortie_trivy_jinja():
    """jinja2 3.1.2, épinglé à la ligne 2 de requirements.txt : une faille MEDIUM."""
    return {**SORTIE_TRIVY_VIDE, "Results": [{
        "Target": "requirements.txt", "Class": "lang-pkgs", "Type": "pip",
        "Packages": [{"ID": "jinja2@3.1.2", "Name": "jinja2", "Version": "3.1.2",
                      "Identifier": {"PURL": "pkg:pypi/jinja2@3.1.2"}, "Locations": [{"StartLine": 2, "EndLine": 2}]}],
        "Vulnerabilities": [{"VulnerabilityID": "CVE-2024-22195", "PkgID": "jinja2@3.1.2", "PkgName": "jinja2",
                             "InstalledVersion": "3.1.2", "FixedVersion": "3.1.3", "Status": "fixed", "Severity": "MEDIUM",
                             "Title": "jinja2: HTML attribute injection when passing user input as keys to xmlattr filter",
                             "CweIDs": ["CWE-79"]}],
    }]}


FAUX_OSV = r'''#!/usr/bin/env python3
import json, os, sys
CONFIG = json.load(open(@CONFIG@))
args = sys.argv[1:]
if args == ["--version"]:
    print("osv-scanner version: 2.7.1")
    print("osv-scalibr version: 0.5.4")
    sys.exit(0)
cible = args[-1]
appel = {"args": args, "cwd": os.getcwd(), "cwd_vide": not os.listdir(os.getcwd()), "env": sorted(os.environ),
         "cible": cible, "racine": sorted(os.listdir(cible)),
         "dossiers": sorted({d for _, reps, _ in os.walk(cible) for d in reps}),
         "fichiers": {os.path.relpath(os.path.join(r, f), cible): open(os.path.join(r, f), errors="replace").read()
                      for r, _, fichiers in os.walk(cible) for f in fichiers},
         "config": open(args[args.index("--config") + 1]).read()}
with open(CONFIG["journal"], "a") as f:
    f.write(json.dumps(appel) + "\n")
if not CONFIG["sans_sortie"]:
    sortie = CONFIG["sortie"]
    if isinstance(sortie, dict):
        for r in sortie.get("results", []):
            r["source"]["path"] = cible.rstrip("/") + "/" + r["source"]["path"]
    with open(args[args.index("--output-file") + 1], "w") as f:
        json.dump(sortie, f)
# osv-scanner écrit les chemins de ses erreurs depuis la racine du système, sans la barre initiale.
sys.stderr.write(CONFIG["stderr"].replace("@COPIE@", cible.strip("/")))
sys.exit(CONFIG["code"])
'''

SORTIE_OSV_VIDE = {"results": [], "experimental_config": {"licenses": {"summary": False, "allowlist": None}}}
MAL_MALIN = {"id": "MAL-2025-7", "summary": "Malicious code in malin (PyPI)",
             "affected": [{"package": {"ecosystem": "PyPI", "name": "malin"}, "versions": ["1.0"]}]}
GHSA_JINJA = {"id": "GHSA-h5c8-rqwp-cp95", "aliases": ["CVE-2024-22195"], "summary": "jinja2 vulnerable to HTML attribute injection",
              "affected": [{"package": {"ecosystem": "PyPI", "name": "jinja2"}}]}


def sortie_osv_malin():
    """malin 1.0, épinglé à la ligne 3 de requirements.txt, signalé malveillant ; jinja2 et
    sa faille, que le rapport d'osv-scanner écarte."""
    return {**SORTIE_OSV_VIDE, "results": [{"source": {"path": "requirements.txt", "type": "lockfile"}, "packages": [
        {"package": {"name": "fastapi", "version": "0.110.0", "ecosystem": "PyPI"}},
        {"package": {"name": "jinja2", "version": "3.1.2", "ecosystem": "PyPI"}, "vulnerabilities": [GHSA_JINJA]},
        {"package": {"name": "malin", "version": "1.0", "ecosystem": "PyPI"}, "vulnerabilities": [MAL_MALIN]},
    ]}]}


MAINTENANT = "2026-12-16T10:00:00Z"


def base_osv(rep, eco, date):
    dossier = rep / "osv" / "osv-scalibr" / eco
    dossier.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dossier / "all.zip", "w") as z:
        z.writestr("MAL-2025-41336.json", json.dumps({"id": "MAL-2025-41336", "modified": date}))
    return dossier / "all.zip"


FAUX_OPENGREP = r'''#!/usr/bin/env python3
import json, os, sys
CONFIG = json.load(open(@CONFIG@))
args = sys.argv[1:]
if args == ["--version"]:
    print("2.1.0")
    sys.exit(0)
cible = args[-1]
fichiers = sorted(os.path.relpath(os.path.join(r, f), cible) for r, _, noms in os.walk(cible) for f in noms)
petits = [f for f in fichiers if os.path.getsize(os.path.join(cible, f)) < 100_000]
appel = {"args": args, "cwd": os.getcwd(), "cwd_vide": not os.listdir(os.getcwd()), "env": sorted(os.environ), "cible": cible,
         "fichiers": {f: open(os.path.join(cible, f), errors="replace").read() if f in petits else None for f in fichiers}}
with open(CONFIG["journal"], "a") as f:
    f.write(json.dumps(appel) + "\n")
a_part = "--max-match-per-file" in args
if a_part and "a_part" in CONFIG:
    CONFIG.update(CONFIG["a_part"])
if CONFIG["sortie"] is not None:
    sortie = CONFIG["sortie"]
    if isinstance(sortie, dict):
        racine = cible.rstrip("/") + "/"
        lus = sortie.pop("lus")
        sortie["paths"] = {"scanned": [racine + f for f in (fichiers if lus is None else lus)]}
        for x in sortie["results"] + sortie["errors"]:
            if x.get("path") and not x["path"].startswith("/"):
                x["path"] = racine + x["path"]
    with open(args[args.index("--output") + 1], "w", encoding="utf-8", errors="surrogateescape") as f:
        json.dump(sortie, f, ensure_ascii=False)  # comme Opengrep : les octets du dépôt, tels quels
sys.stderr.write(CONFIG["stderr"])
sys.exit(CONFIG["code"])
'''


def sortie_opengrep(*resultats, erreurs=(), lus=None):
    """Sortie d'Opengrep, chemins relatifs au dépôt ; `lus` : tous les fichiers par défaut."""
    return {"version": "2.1.0", "results": list(resultats), "errors": list(erreurs), "lus": lus}


def resultat_opengrep(fichier, ligne, regle="raton-fastapi-code-execute", cwe="CWE-95: Eval Injection", message="Code exécuté.",
                      severite="ERROR", **variables):
    return {"check_id": regle, "path": fichier, "start": {"line": ligne, "col": 1, "offset": 0},
            "end": {"line": ligne, "col": 9, "offset": 9},
            "extra": {"message": message, "severity": severite, "lines": "", "fingerprint": "",
                      "metadata": {"cwe": [cwe], "confidence": "MEDIUM", "titre": "Code exécuté"},
                      "metavars": {f"${k}": {"abstract_content": v} for k, v in variables.items()}}}


class AnalyseTemporaire(DepotTemporaire):
    """Dépôt, faux outils sur le PATH, bases préparées, environnement du job avec un jeton."""

    def setUp(self):
        super().setUp()
        self.bin = self.rep / "bin"
        self.bin.mkdir()
        self.journal = self.rep / "journal.jsonl"
        self.journal_trivy = self.rep / "journal-trivy.jsonl"
        self.sortie = self.rep / "revue"
        self.bases = self.rep / "bases"
        db = self.bases / "trivy" / "db"
        db.mkdir(parents=True)
        (db / "trivy.db").write_bytes(b"base")
        (db / "metadata.json").write_text('{"Version": 2, "UpdatedAt": "2026-11-13T06:12:34.5Z"}')
        self.journal_osv = self.rep / "journal-osv.jsonl"
        base_osv(self.bases, "npm", "2026-12-16T06:00:00Z")
        base_osv(self.bases, "PyPI", "2026-12-15T22:10:00Z")
        horloge = mock.patch.object(controles, "maintenant", return_value=MAINTENANT)  # les bases ont une date fixe
        horloge.start()
        self.addCleanup(horloge.stop)
        # Les règles publiées ne sont que dans l'image.
        self.publiees = self.rep / "opengrep-publiees.yaml"
        self.publiees.write_text("rules: []\n")
        publiees = mock.patch.object(controles, "REGLES_PUBLIEES", self.publiees)
        publiees.start()
        self.addCleanup(publiees.stop)
        self.journal_opengrep = self.rep / "journal-opengrep.jsonl"
        self._env = dict(os.environ)
        os.environ["PATH"] = f"{self.bin}{os.pathsep}{os.environ['PATH']}"
        os.environ["CI_JOB_TOKEN"] = "jeton-du-job-a-ne-pas-transmettre"
        os.environ["TRIVY_IGNOREFILE"] = ".trivyignore"
        os.environ["OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY"] = "/ailleurs"

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        super().tearDown()

    def installer_faux(self, echec=False, trivy=True, sortie_trivy=None, echec_trivy=None, osv=True, sortie_osv=None,
                       code_osv=0, stderr_osv="", sans_sortie_osv=False, opengrep=True, sortie_opengrep=sortie_opengrep(),
                       code_opengrep=0, stderr_opengrep="", a_part=None, reglages=(), non_lus=(), helm=True, rendu="", mode_helm="",
                       stderr_helm="", hadolint=True, alertes=(), echec_hadolint="", hadolint_muet=False):
        for nom, present, modele, config in (
                ("helm", helm, FAUX_HELM, {"rendu": rendu, "mode": mode_helm, "stderr": stderr_helm}),
                ("hadolint", hadolint, FAUX_HADOLINT, {"alertes": list(alertes), "echec": echec_hadolint, "muet": hadolint_muet})):
            if present:
                chemin = self.rep / f"faux-{nom}.json"
                chemin.write_text(json.dumps({"journal": str(self.rep / f"journal-{nom}.jsonl"), **config}))
                exe = self.bin / nom
                exe.write_text(modele.replace("@CONFIG@", repr(str(chemin))))
                exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        exe = self.bin / "betterleaks"
        exe.write_text(FAUX_BETTERLEAKS.format(journal=str(self.journal), arbre=sortie_arbre(),
                                            historique=sortie_historique(self.premier, self.second), echec=echec))
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        if trivy:
            config = self.rep / "faux-trivy.json"
            config.write_text(json.dumps({"journal": str(self.journal_trivy), "echec": echec_trivy, "reglages": list(reglages), "non_lus": list(non_lus),
                                          "sortie": sortie_trivy or SORTIE_TRIVY_VIDE, "sbom": SBOM}))
            exe = self.bin / "trivy"
            exe.write_text(FAUX_TRIVY.replace("@CONFIG@", repr(str(config))))
            exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        if osv:
            config = self.rep / "faux-osv.json"
            config.write_text(json.dumps({"journal": str(self.journal_osv), "code": code_osv, "stderr": stderr_osv,
                                          "sans_sortie": sans_sortie_osv,
                                          "sortie": SORTIE_OSV_VIDE if sortie_osv is None else sortie_osv}))
            exe = self.bin / "osv-scanner"
            exe.write_text(FAUX_OSV.replace("@CONFIG@", repr(str(config))))
            exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        if opengrep:
            config = self.rep / "faux-opengrep.json"
            config.write_text(json.dumps({"journal": str(self.journal_opengrep), "code": code_opengrep,
                                          "stderr": stderr_opengrep, "sortie": sortie_opengrep,
                                          **({"a_part": a_part} if a_part else {})}))
            exe = self.bin / "opengrep"
            exe.write_text(FAUX_OPENGREP.replace("@CONFIG@", repr(str(config))))
            exe.chmod(exe.stat().st_mode | stat.S_IXUSR)

    def appels(self):
        return [json.loads(l) for l in self.journal.read_text().splitlines()]

    def appels_trivy(self):
        return [json.loads(l) for l in self.journal_trivy.read_text().splitlines()]

    def appels_osv(self):
        return [json.loads(l) for l in self.journal_osv.read_text().splitlines()] if self.journal_osv.exists() else []

    def appels_opengrep(self):
        return [json.loads(l) for l in self.journal_opengrep.read_text().splitlines()]

    def analyser(self, **kw):
        kw.setdefault("bases", self.bases)
        kw.setdefault("plateforme", PLATEFORME)
        return controles.analyser(self.depot, self.second, FICHE, self.sortie, **kw)

    def entree(self, m, controle, outil):
        return next(c for c in m["controles"] if c["controle"] == controle and c.get("outil", {}).get("nom") == outil)


class TestAnalyser(AnalyseTemporaire):
    def test_bout_en_bout(self):
        self.installer_faux()
        m = self.analyser(image="jfrog.example.com/raton/outillage@sha256:" + "0" * 64)
        self.assertEqual(controles.valider_execution(m), [])
        secrets = m["controles"][0]
        self.assertEqual(secrets["controle"], "secrets")
        self.assertEqual(secrets["statut"], "fait")
        self.assertEqual(secrets["outil"], {"nom": "betterleaks", "version": "1.10.1"})
        self.assertEqual(secrets["verification"]["refutes"], 0)
        self.assertEqual(secrets["constats"], 7)
        self.assertEqual(m["historique"], {"complet": True, "commits": 2})
        self.assertEqual(
            [(c["controle"], c.get("outil", {}).get("nom"), c["statut"]) for c in m["controles"][1:]],
            [("chaine_approvisionnement", "trivy", "fait"), ("chaine_approvisionnement", "raton", "fait"),
             ("chaine_approvisionnement", "osv-scanner", "fait"), ("sast", "opengrep", "fait"), ("identite_acces", None, "non_outille"),
             ("palier_kubernetes", "trivy", "fait"), ("palier_kubernetes", "hadolint", "fait"), ("palier_kubernetes", "raton", "fait")],
        )
        self.assertEqual(m["fiche"]["palier"], 3)
        rapport = raton_formats.charger(self.sortie / secrets["rapport"])
        self.assertEqual(constats.valider_document(rapport)[1], [])
        self.assertEqual(raton_formats.charger(self.sortie / "execution.yaml"), m)

    def test_rien_de_secret_dans_la_sortie(self):
        self.installer_faux()
        self.analyser()
        # Le SBOM et la sortie de Trivy citent des URL avec identifiants : masquées.
        self.assertTrue((self.sortie / "sbom.cdx.json").is_file())
        self.assertTrue((self.sortie / "brut" / "trivy.json").is_file())
        for chemin in self.sortie.rglob("*"):
            if chemin.is_file():
                texte = chemin.read_text()
                for s in SECRETS:
                    self.assertNotIn(s, texte, chemin.name)

    def test_outil_isole_du_depot_et_du_job(self):
        self.installer_faux()
        self.analyser()
        dir_, git = self.appels()
        for appel in (dir_, git):
            self.assertNotIn("CI_JOB_TOKEN", appel["env"])
            self.assertIn("--ignore-gitleaks-allow", appel["args"])
            # L'extension de Raton, qui garde les règles par défaut ; jamais la configuration du dépôt.
            config = appel["args"][appel["args"].index("--config") + 1]
            self.assertEqual(Path(config), RACINE / "plugin" / "regles" / "betterleaks.toml")
            self.assertNotIn("--unsafe-auto-load-config", appel["args"])
            self.assertFalse({"BETTERLEAKS_CONFIG", "GITLEAKS_CONFIG", "BETTERLEAKS_CONFIG_TOML", "GITLEAKS_CONFIG_TOML"} & appel["env"].keys())
            self.assertNotIn("--validation", appel["args"])
            ignore = Path(appel["args"][appel["args"].index("--gitleaks-ignore-path") + 1])
            self.assertEqual(appel["cwd"], str(ignore))
            self.assertFalse(str(Path(appel["source"])).startswith(str(self.depot)))
        self.assertEqual(dir_["racine"], ["app", "cle.pem"])
        self.assertIn("HEAD", git["racine"])
        self.assertNotIn(".gitleaksignore", git["racine"])
        self.assertIn(f"--log-opts={self.second}", git["args"])
        self.assertIn("leaks:allow", dir_["config_copie"])  # ignorés par --ignore-gitleaks-allow

    def test_outil_absent(self):
        m = self.analyser()
        self.assertEqual((m["controles"][0]["statut"], m["controles"][0]["motif"]), ("echec", "betterleaks introuvable dans l'image"))
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie):
            code = controles.main(["analyser", str(self.depot), "--commit", self.second, "--fiche", str(FICHE), "--sortie", str(self.sortie)])
        self.assertEqual(code, 1)

    def test_outil_en_erreur(self):
        self.installer_faux(echec=True)
        c = self.analyser()["controles"][0]
        self.assertEqual(c["statut"], "echec")
        self.assertIn("configuration illisible", c["motif"])
        self.assertFalse((self.sortie / "rapports" / "secrets-betterleaks.yaml").exists())
        self.assertFalse((self.sortie / "brut" / "betterleaks-arbre.json").exists())

    def test_mauvais_commit(self):
        with self.assertRaisesRegex(raton_formats.ErreurFormat, "n'est pas au commit"):
            controles.analyser(self.depot, self.premier, FICHE, self.sortie)

    def test_mauvaise_application(self):
        with self.assertRaisesRegex(raton_formats.ErreurFormat, "pas de compta"):
            self.analyser(application="compta")

    def test_fiche_brouillon(self):
        brouillon = self.rep / "fiche.yaml"
        fiche = raton_formats.charger(FICHE)
        del fiche["validation"]
        brouillon.write_text(yaml.safe_dump(fiche, allow_unicode=True))
        with self.assertRaisesRegex(raton_formats.ErreurFormat, "brouillon"):
            controles.analyser(self.depot, self.second, brouillon, self.sortie)

    def test_clone_superficiel(self):
        (self.depot / ".git" / "shallow").write_text(self.premier + "\n")
        self.installer_faux()
        m = self.analyser()
        self.assertFalse(m["historique"]["complet"])

    def test_bases(self):
        self.installer_faux()
        m = self.analyser()
        par_fichier = {b["fichier"]: b for b in m["bases"]}
        self.assertEqual(par_fichier["trivy/db/metadata.json"]["date"], "2026-11-13T06:12:34.5Z")
        self.assertRegex(par_fichier["trivy/db/trivy.db"]["empreinte"], r"^sha256:[0-9a-f]{64}$")
        self.assertEqual(par_fichier["osv/osv-scalibr/npm/all.zip"]["date"], "2026-12-16T06:00:00Z")


class TestChaineApprovisionnement(AnalyseTemporaire):
    """Trivy, les règles de Raton et osv-scanner : trois entrées du manifeste pour le même contrôle."""

    def setUp(self):
        super().setUp()
        (self.depot / "requirements.txt").write_text("fastapi==0.110.0\njinja2==3.1.2\n")
        for chemin in ("node_modules/left-pad/index.js", "web/node_modules/react/index.js",
                       ".venv/lib/python3.12/site-packages/site.py", "outils/env/lib/python3.12/site-packages/site.py",
                       "faux/lib/python3.12/site-packages/site.py", "faux/requirements.txt"):
            (self.depot / chemin).parent.mkdir(parents=True, exist_ok=True)
            (self.depot / chemin).write_text("module.exports = 1\n")
        (self.depot / ".venv" / "pyvenv.cfg").write_text("home = /usr/bin\n")
        (self.depot / "outils" / "env" / "pyvenv.cfg").write_text("home = /usr/bin\n")
        (self.depot / "faux" / "pyvenv.cfg").write_text("home = /usr/bin\n")  # un environnement n'a pas de requirements

    def lancer_main(self, *options):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return controles.main(["analyser", str(self.depot), "--commit", self.second, "--fiche", str(FICHE),
                                   "--sortie", str(self.sortie), "--plateforme", str(PLATEFORME), *options])

    def test_bout_en_bout_trois_entrees(self):
        self.installer_faux(sortie_trivy=sortie_trivy_jinja())
        m = self.analyser()
        self.assertEqual(controles.valider_execution(m), [])
        chaine = [c for c in m["controles"] if c["controle"] == "chaine_approvisionnement"]
        self.assertEqual([(c["outil"], c["statut"]) for c in chaine],
                         [({"nom": "trivy", "version": "0.76.1"}, "fait"),
                          ({"nom": "raton", "version": dependances.VERSION_RATON}, "fait"),
                          ({"nom": "osv-scanner", "version": "2.7.1"}, "fait")])
        self.assertEqual([c["rapport"] for c in chaine], ["rapports/chaine_approvisionnement-trivy.yaml",
                                                          "rapports/chaine_approvisionnement-raton.yaml",
                                                          "rapports/chaine_approvisionnement-osv-scanner.yaml"])
        self.assertEqual(chaine[2]["brut"], ["brut/osv-scanner.json"])
        osv = raton_formats.charger(self.sortie / chaine[2]["rapport"])
        self.assertEqual(constats.valider_document(osv)[1], [])
        self.assertEqual(osv["constats"], [])
        self.assertIn("base OSV du 2026-12-15T22:10:00Z", osv["perimetre"]["verifie"][0])  # la plus ancienne
        self.assertEqual(chaine[0]["brut"], ["brut/trivy.json"])
        self.assertNotIn("brut", chaine[1])
        self.assertEqual(m["sbom"], "sbom.cdx.json")
        self.assertEqual(json.loads((self.sortie / "sbom.cdx.json").read_text())["bomFormat"], "CycloneDX")
        self.assertEqual(m["registres"], list(dependances.REGISTRES_PAR_DEFAUT))

        trivy = raton_formats.charger(self.sortie / chaine[0]["rapport"])
        self.assertEqual(constats.valider_document(trivy)[1], [])
        self.assertEqual([(c["regle"], c["severite"]) for c in trivy["constats"]], [("CVE-2024-22195", "moyenne")])
        self.assertEqual(trivy["constats"][0]["preuves"][0]["fichier"], "requirements.txt")  # ramené au dépôt
        self.assertIn("2026-11-13T06:12:34.5Z", trivy["perimetre"]["verifie"][0])  # date de la base
        self.assertEqual(chaine[0]["verification"], {"verifies": 1, "refutes": 0, "non_verifiables": 0})

        raton = raton_formats.charger(self.sortie / chaine[1]["rapport"])
        self.assertEqual(constats.valider_document(raton)[1], [])
        self.assertEqual([c["regle"] for c in raton["constats"]], ["raton:lockfile-absent"])
        self.assertEqual(chaine[1]["verification"]["refutes"], 0)
        self.assertEqual(raton_formats.charger(self.sortie / "execution.yaml"), m)

    def test_trivy_isole(self):
        self.installer_faux()
        self.analyser()
        fs, convert = self.appels_trivy()
        self.assertEqual((fs["commande"], convert["commande"]), ("fs", "convert"))
        options = ("--offline-scan", "--skip-db-update", "--skip-java-db-update", "--include-dev-deps",
                   "--list-all-pkgs", "--skip-version-check", "--disable-telemetry")
        for option in options:
            self.assertIn(option, fs["args"])
        for appel in (fs, convert):
            self.assertEqual(appel["args"][appel["args"].index("--ignorefile") + 1], "")
            self.assertEqual(appel["args"][appel["args"].index("--config") + 1], "")
            self.assertTrue(appel["cwd_vide"], appel["cwd"])
            self.assertNotIn("CI_JOB_TOKEN", appel["env"])
            self.assertFalse([k for k in appel["env"] if k.startswith("TRIVY_")])
        self.assertEqual(fs["args"][fs["args"].index("--scanners") + 1], "vuln")
        self.assertEqual(fs["args"][fs["args"].index("--pkg-types") + 1], "library")
        self.assertEqual(Path(fs["args"][fs["args"].index("--cache-dir") + 1]).resolve(), (self.bases / "trivy").resolve())
        self.assertEqual(convert["args"][convert["args"].index("--format") + 1], "cyclonedx")
        self.assertFalse(str(Path(fs["cible"]).resolve()).startswith(str(self.depot.resolve())))
        self.assertIn("requirements.txt", fs["racine"])
        self.assertNotIn("node_modules", fs["dossiers"])
        self.assertNotIn(".venv", fs["dossiers"])
        self.assertNotIn("env", fs["dossiers"])  # contient pyvenv.cfg
        self.assertIn("web", fs["dossiers"])
        self.assertIn("faux", fs["dossiers"])

    def test_dossiers_ecartes_dans_le_rapport_trivy(self):
        self.installer_faux()
        m = self.analyser()
        rapport = raton_formats.charger(self.sortie / self.entree(m, "chaine_approvisionnement", "trivy")["rapport"])
        elements = [e["element"] for e in rapport["perimetre"]["non_verifie"]]
        for dossier in ("node_modules/", "web/node_modules/", ".venv/", "outils/env/"):
            self.assertIn(dossier, elements)
        self.assertNotIn("faux/", elements)

    def test_sans_base_trivy_en_echec_raton_fait(self):
        self.installer_faux()
        m = self.analyser(bases=None)
        self.assertEqual(controles.valider_execution(m), [])
        trivy, raton = self.entree(m, "chaine_approvisionnement", "trivy"), self.entree(m, "chaine_approvisionnement", "raton")
        self.assertEqual((trivy["statut"], trivy["motif"]),
                         ("echec", "base de Trivy absente : la préparation n'a pas fourni bases/trivy"))
        self.assertEqual(raton["statut"], "fait")
        self.assertNotIn("sbom", m)
        self.assertFalse(self.journal_trivy.exists())
        self.assertEqual(self.lancer_main(), 1)

    def test_trivy_absent(self):
        self.installer_faux(trivy=False)
        trivy = self.entree(self.analyser(), "chaine_approvisionnement", "trivy")
        self.assertEqual((trivy["statut"], trivy["motif"]), ("echec", "trivy introuvable dans l'image"))

    def test_trivy_en_erreur(self):
        for commande in ("fs", "convert"):
            with self.subTest(commande=commande):
                shutil.rmtree(self.sortie, ignore_errors=True)
                self.installer_faux(echec_trivy=commande)
                m = self.analyser()
                trivy = self.entree(m, "chaine_approvisionnement", "trivy")
                self.assertEqual(trivy["statut"], "echec")
                self.assertIn(f"échec de {commande}", trivy["motif"])
                self.assertNotIn("sbom", m)
                self.assertFalse((self.sortie / "sbom.cdx.json").exists())
                self.assertEqual(self.entree(m, "chaine_approvisionnement", "raton")["statut"], "fait")

    def test_sortie_trivy_inattendue_en_echec(self):
        """Une sortie que Trivy 0.76.1 ne produit pas (une mise à jour pourrait) met l'entrée
        en échec : le job écrit quand même son manifeste."""
        cwe = sortie_trivy_jinja()
        cwe["Results"][0]["Vulnerabilities"][0]["CweIDs"] = 79
        identifiant = sortie_trivy_jinja()
        identifiant["Results"][0]["Vulnerabilities"][0]["PkgID"] = ["jinja2@3.1.2"]
        for nom, sortie in (("CweIDs", cwe), ("PkgID", identifiant)):
            with self.subTest(champ=nom):
                shutil.rmtree(self.sortie, ignore_errors=True)
                self.installer_faux(sortie_trivy=sortie)
                m = self.analyser()
                trivy = self.entree(m, "chaine_approvisionnement", "trivy")
                self.assertEqual(trivy["statut"], "echec")
                self.assertIn("conversion", trivy["motif"])
                self.assertEqual(self.entree(m, "chaine_approvisionnement", "raton")["statut"], "fait")
                self.assertEqual(raton_formats.charger(self.sortie / "execution.yaml"), m)

    def test_raton_en_erreur(self):
        self.installer_faux()
        with mock.patch.object(controles.dependances, "rapport_raton", side_effect=RuntimeError("lockfile illisible")):
            m = self.analyser()
        raton = self.entree(m, "chaine_approvisionnement", "raton")
        self.assertEqual(raton["statut"], "echec")
        self.assertIn("lockfile illisible", raton["motif"])
        self.assertEqual(self.entree(m, "chaine_approvisionnement", "trivy")["statut"], "fait")

    def test_suppressions_trivy(self):
        (self.depot / "trivy.yaml").write_text("vulnerability:\n  ignore-unfixed: true\n")
        self.installer_faux()
        m = self.analyser()
        rapport = raton_formats.charger(self.sortie / self.entree(m, "chaine_approvisionnement", "trivy")["rapport"])
        regles = [(c["categorie"], c["regle"], c["preuves"][0]["fichier"]) for c in rapport["constats"]]
        self.assertEqual(regles, [("injection_relecteurs", "raton:suppression:trivy", "trivy.yaml")])

    def test_registres(self):
        self.installer_faux()
        m = self.analyser(registres=["jfrog.example.com"])
        self.assertEqual(m["registres"], ["jfrog.example.com"])
        raton = raton_formats.charger(self.sortie / self.entree(m, "chaine_approvisionnement", "raton")["rapport"])
        self.assertIn("registres admis : jfrog.example.com", raton["perimetre"]["verifie"])
        self.assertEqual(self.lancer_main("--bases", str(self.bases), "--registres", "jfrog.example.com nexus.example.org"), 0)
        self.assertEqual(raton_formats.charger(self.sortie / "execution.yaml")["registres"],
                         ["jfrog.example.com", "nexus.example.org"])
        for mauvais in ("jfrog.example.com; id", "JFROG.example.com", "https://jfrog.example.com", ""):
            with self.subTest(registres=mauvais):
                self.assertEqual(self.lancer_main("--bases", str(self.bases), "--registres", mauvais), 2)

    def test_cli_convertir_trivy(self):
        (self.rep / "trivy.json").write_text(json.dumps(sortie_trivy_jinja()))
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie):
            code = controles.main(["convertir", "trivy", "--depot", str(self.depot), "--commit", self.second,
                                   "--version", "0.76.1", "--resultat", str(self.rep / "trivy.json")])
        self.assertEqual(code, 0)
        rapport = yaml.safe_load(sortie.getvalue())
        self.assertEqual(constats.valider_document(rapport)[1], [])
        self.assertEqual(rapport["producteur"]["nom"], "trivy")
        self.assertEqual([c["regle"] for c in rapport["constats"]], ["CVE-2024-22195"])

    def test_cli_convertir_trivy_comme_le_pipeline(self):
        """À la main comme dans le pipeline, le rapport signale les demandes d'ignorer."""
        (self.depot / ".trivyignore").write_text("CVE-2024-22195\n")
        (self.rep / "trivy.json").write_text(json.dumps(sortie_trivy_jinja()))
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie):
            code = controles.main(["convertir", "trivy", "--depot", str(self.depot), "--commit", self.second,
                                   "--version", "0.76.1", "--resultat", str(self.rep / "trivy.json")])
        self.assertEqual(code, 0)
        rapport = yaml.safe_load(sortie.getvalue())
        self.assertEqual(constats.valider_document(rapport)[1], [])
        self.assertEqual([c["regle"] for c in rapport["constats"]], ["CVE-2024-22195", "raton:suppression:trivy"])

    def osv(self, **faux):
        self.installer_faux(**faux)
        m = self.analyser()
        return m, self.entree(m, "chaine_approvisionnement", "osv-scanner")

    def test_osv_isole(self):
        self.installer_faux()
        self.analyser()
        appel, = self.appels_osv()
        args = appel["args"]
        cible, bases, config, sortie = args[-1], args[5], args[8], args[-2]
        self.assertEqual(args, ["scan", "source", "-r", "--offline", "--local-db-path", bases, "--no-ignore",
                                "--config", config, "--no-call-analysis=all", "--all-vulns", "--all-packages",
                                "--allow-no-lockfiles", "--verbosity", "error", "--format", "json", "--output-file",
                                sortie, cible])
        self.assertEqual(Path(bases).resolve(), (self.bases / "osv").resolve())
        self.assertEqual(appel["config"], "")
        self.assertTrue(appel["cwd_vide"], appel["cwd"])
        self.assertNotIn("CI_JOB_TOKEN", appel["env"])
        self.assertFalse([k for k in appel["env"] if k.startswith("OSV")])
        self.assertFalse(str(Path(cible).resolve()).startswith(str(self.depot.resolve())))
        self.assertIn("requirements.txt", appel["racine"])
        self.assertNotIn("node_modules", appel["dossiers"])
        self.assertNotIn(".venv", appel["dossiers"])

    def test_paquet_malveillant_dans_le_rapport(self):
        (self.depot / "requirements.txt").write_text("fastapi==0.110.0\njinja2==3.1.2\nmalin==1.0\n")
        m, entree = self.osv(sortie_osv=sortie_osv_malin(), code_osv=1)
        self.assertEqual(entree["statut"], "fait")
        rapport = raton_formats.charger(self.sortie / entree["rapport"])
        self.assertEqual([(c["id"], c["categorie"], c["regle"]) for c in rapport["constats"]],
                         [("O01", "code_malveillant", "MAL-2025-7")])
        self.assertEqual(rapport["constats"][0]["preuves"][0]["fichier"], "requirements.txt")  # ramené au dépôt
        self.assertEqual(rapport["constats"][0]["preuves"][0]["ligne"], 3)
        self.assertEqual(entree["verification"], {"verifies": 1, "refutes": 0, "non_verifiables": 0})
        brut = (self.sortie / "brut" / "osv-scanner.json").read_text()
        self.assertIn("GHSA-h5c8-rqwp-cp95", brut)  # la faille reste dans la sortie brute
        elements = [e["element"] for e in rapport["perimetre"]["non_verifie"]]
        for dossier in ("node_modules/", ".venv/"):
            self.assertIn(dossier, elements)

    def test_code_1_n_est_pas_un_echec(self):
        _, entree = self.osv(sortie_osv=sortie_osv_malin(), code_osv=1)
        self.assertEqual(entree["statut"], "fait")

    def test_depot_sans_paquet(self):
        _, entree = self.osv(sortie_osv={"results": []})
        self.assertEqual((entree["statut"], entree["constats"]), ("fait", 0))

    def test_erreur_de_lecture_non_verifiee(self):
        _, entree = self.osv(code_osv=127, stderr_osv="failed extracting @COPIE@/package-lock.json: invalid character\n")
        self.assertEqual(entree["statut"], "fait")
        rapport = raton_formats.charger(self.sortie / entree["rapport"])
        erreurs = [e for e in rapport["perimetre"]["non_verifie"] if e["element"].startswith("erreurs signalées")]
        self.assertEqual(len(erreurs), 1)
        self.assertEqual(erreurs[0]["motif"], "des fichiers ont pu ne pas être lus")
        self.assertIn("failed extracting", erreurs[0]["element"])

    def test_erreurs_masquees_et_bornees(self):
        lignes = "".join(f"erreur {i} https://ci:{MOT_DE_PASSE}@jfrog.example.com/x {'y' * 100}\n" for i in range(5))
        _, entree = self.osv(code_osv=127, stderr_osv=lignes)
        rapport = (self.sortie / entree["rapport"]).read_text()
        self.assertNotIn(MOT_DE_PASSE, rapport)
        element = next(e["element"] for e in raton_formats.charger(self.sortie / entree["rapport"])["perimetre"]["non_verifie"]
                       if e["element"].startswith("erreurs signalées"))
        self.assertLessEqual(len(element), 200)
        self.assertNotIn("erreur 3", element)

    def test_base_d_un_autre_ecosysteme_ignoree(self):
        _, entree = self.osv(code_osv=127, stderr_osv="could not load db for Go ecosystem: open all.zip: no such file\n")
        self.assertEqual(entree["statut"], "fait")
        rapport = raton_formats.charger(self.sortie / entree["rapport"])
        self.assertFalse([e for e in rapport["perimetre"]["non_verifie"] if e["element"].startswith("erreurs signalées")])

    def test_base_npm_illisible_en_echec(self):
        for eco in ("npm", "PyPI"):
            with self.subTest(eco=eco):
                shutil.rmtree(self.sortie, ignore_errors=True)
                _, entree = self.osv(code_osv=127, stderr_osv=f"could not load db for {eco} ecosystem: zip: not a valid zip file\n")
                self.assertEqual((entree["statut"], entree["motif"]), ("echec", f"osv-scanner : base {eco} illisible"))

    def test_code_inattendu_en_echec(self):
        for code in (128, 130, 2):
            with self.subTest(code=code):
                shutil.rmtree(self.sortie, ignore_errors=True)
                m, entree = self.osv(code_osv=code)
                self.assertEqual(entree["statut"], "echec")
                self.assertTrue(entree["motif"].startswith("osv-scanner : "), entree["motif"])
                self.assertEqual(self.entree(m, "chaine_approvisionnement", "trivy")["statut"], "fait")

    def test_sans_sortie_en_echec(self):
        _, entree = self.osv(sans_sortie_osv=True)
        self.assertEqual((entree["statut"], entree["motif"]), ("echec", "osv-scanner : aucune sortie"))

    def test_sans_base_osv_en_echec(self):
        shutil.rmtree(self.bases / "osv")
        m, entree = self.osv()
        self.assertEqual((entree["statut"], entree["motif"]),
                         ("echec", "base OSV absente : la préparation n'a pas fourni bases/osv/osv-scalibr/npm/all.zip"))
        self.assertEqual(self.entree(m, "chaine_approvisionnement", "trivy")["statut"], "fait")
        self.assertEqual(self.entree(m, "chaine_approvisionnement", "raton")["statut"], "fait")
        self.assertEqual(self.appels_osv(), [])
        self.assertEqual(self.lancer_main("--bases", str(self.bases)), 1)

    def test_base_osv_illisible_en_echec(self):
        chemin = self.bases / "osv" / "osv-scalibr" / "PyPI" / "all.zip"
        chemin.write_bytes(chemin.read_bytes()[:50])
        _, entree = self.osv()
        self.assertEqual(entree["statut"], "echec")
        self.assertTrue(entree["motif"].startswith("base OSV illisible : "), entree["motif"])
        self.assertEqual(self.appels_osv(), [])

    def test_osv_absent(self):
        _, entree = self.osv(osv=False)
        self.assertEqual((entree["statut"], entree["motif"]), ("echec", "osv-scanner introuvable dans l'image"))

    def test_sortie_osv_inattendue_en_echec(self):
        for sortie in ([], {"results": {}}):
            with self.subTest(sortie=sortie):
                shutil.rmtree(self.sortie, ignore_errors=True)
                m, entree = self.osv(sortie_osv=sortie)
                self.assertEqual(entree["statut"], "echec")
                self.assertTrue(entree["motif"].startswith("conversion : "), entree["motif"])
                self.assertEqual(raton_formats.charger(self.sortie / "execution.yaml"), m)

    def test_suppressions_osv(self):
        (self.depot / "web").mkdir(exist_ok=True)
        (self.depot / "web" / "osv-scanner.toml").write_text('[[IgnoredVulns]]\nid = "MAL-2025-7"\n')
        _, entree = self.osv()
        rapport = raton_formats.charger(self.sortie / entree["rapport"])
        self.assertEqual([(c["regle"], c["preuves"][0]["fichier"]) for c in rapport["constats"]],
                         [("raton:suppression:osv-scanner", "web/osv-scanner.toml")])
        self.assertEqual(entree["verification"]["verifies"], 1)
        self.assertNotIn("osv-scanner.toml", self.appels_osv()[0]["racine"])  # rien à la racine du dépôt

    def test_base_osv_trop_ancienne(self):
        """Une base figée dans le cache de JFrog ne connaît pas les paquets signalés depuis : le
        contrôle échoue au lieu de conclure. La plus ancienne des bases compte."""
        for date, age, statut in (("2026-12-09T10:00:00Z", None, "fait"), ("2026-12-09T09:59:59Z", None, "echec"),
                                  ("2026-12-14T09:00:00Z", 2, "echec"), ("2026-10-01T00:00:00Z", 90, "fait")):
            with self.subTest(date=date, age=age):
                base_osv(self.bases, "npm", date)
                shutil.rmtree(self.sortie, ignore_errors=True)
                self.installer_faux()
                m = self.analyser(**({} if age is None else {"age_base_osv": age}))
                entree = self.entree(m, "chaine_approvisionnement", "osv-scanner")
                self.assertEqual(entree["statut"], statut)
                if statut == "echec":
                    self.assertEqual(entree["motif"], f"base OSV du {date}, vieille de plus de {age or 7} jour(s) : renouveler "
                                                      "la copie de JFrog, voir docs/controles.md")

    def test_age_de_la_base_en_ligne_de_commande(self):
        base_osv(self.bases, "npm", "2026-12-01T00:00:00Z")
        self.installer_faux()
        args = ["analyser", str(self.depot), "--commit", self.second, "--fiche", str(FICHE), "--sortie", str(self.sortie),
                "--bases", str(self.bases), "--plateforme", str(PLATEFORME)]
        for valeur, code in (("30", 0), ("7", 1), ("0", 2), ("-1", 2), ("1000", 2)):
            with self.subTest(valeur=valeur), contextlib.redirect_stdout(io.StringIO()) as sortie, \
                    contextlib.redirect_stderr(io.StringIO()) as erreur:
                shutil.rmtree(self.sortie, ignore_errors=True)
                self.assertEqual(controles.main([*args, f"--age-base-osv={valeur}"]), code, sortie.getvalue() + erreur.getvalue())

    def test_outil_qui_ne_demarre_pas(self):
        """Un exécutable corrompu met son contrôle en échec ; les autres outils donnent leur
        rapport, et le manifeste est écrit."""
        for outil, controle in (("osv-scanner", "chaine_approvisionnement"), ("trivy", "chaine_approvisionnement"),
                                ("betterleaks", "secrets"), ("opengrep", "sast")):
            with self.subTest(outil=outil):
                shutil.rmtree(self.sortie, ignore_errors=True)
                self.installer_faux()
                (self.bin / outil).write_text("<html>Sign in</html>")
                m = self.analyser()
                entree = self.entree(m, controle, outil)
                self.assertEqual(entree["statut"], "echec")
                self.assertRegex(entree["motif"], rf"^{outil}.* : ne démarre pas \(.+\)$")
                self.assertEqual({c["outil"]["nom"] for c in m["controles"] if c["statut"] == "fait" and c["controle"] != "palier_kubernetes"},
                                 {"betterleaks", "trivy", "raton", "osv-scanner", "opengrep"} - {outil})
                self.assertTrue((self.sortie / "execution.yaml").exists())

    def test_copie_de_l_historique_trop_longue(self):
        self.installer_faux()
        vrai = controles._executer

        def lent(argv, travail, delai=controles.DELAI_OUTIL):
            if "clone" in argv:
                raise subprocess.TimeoutExpired(argv, delai)
            return vrai(argv, travail, delai)
        with mock.patch.object(controles, "_executer", lent):
            m = self.analyser()
        self.assertEqual(self.entree(m, "secrets", "betterleaks")["motif"],
                         "copie de l'historique : délai de 600 s dépassé")

    def test_sortie_osv_plus_grosse_que_celle_des_autres_outils(self):
        """La sortie d'osv-scanner recopie la fiche de chaque faille pour chaque lockfile : sa
        limite est plus haute que celle des autres outils."""
        self.assertGreaterEqual(controles.TAILLE_SORTIE_OSV_MAX, 4 * controles.TAILLE_SORTIE_MAX)
        gros = {**SORTIE_OSV_VIDE, "remplissage": "x" * 5000}
        with mock.patch.object(controles, "TAILLE_SORTIE_MAX", 2000):
            _, entree = self.osv(sortie_osv=gros)
            self.assertEqual(entree["statut"], "fait", entree.get("motif"))
        with mock.patch.object(controles, "TAILLE_SORTIE_OSV_MAX", 2000):
            _, entree = self.osv(sortie_osv=gros)
            self.assertEqual(entree["statut"], "echec")
            self.assertIn("sortie de plus de", entree["motif"])

    def test_chemin_trop_long_ne_perd_pas_l_analyse(self):
        """Un osv-scanner.toml au chemin de plus de 500 caractères est écarté et déclaré ; le paquet
        malveillant reste signalé, et le manifeste est écrit."""
        (self.depot / "requirements.txt").write_text("fastapi==0.110.0\njinja2==3.1.2\nmalin==1.0\n")
        profond = self.depot.joinpath(*("d" * 100 for _ in range(6)))
        profond.mkdir(parents=True)
        (profond / "osv-scanner.toml").write_text('[[IgnoredVulns]]\nid = "MAL-2025-7"\n')
        m, entree = self.osv(sortie_osv=sortie_osv_malin(), code_osv=1)
        self.assertEqual(entree["statut"], "fait", entree.get("motif"))
        rapport = raton_formats.charger(self.sortie / entree["rapport"])
        self.assertEqual([c["regle"] for c in rapport["constats"]], ["MAL-2025-7"])
        self.assertTrue([e for e in rapport["perimetre"]["non_verifie"]
                         if e["element"] == "constat écarté : raton:suppression:osv-scanner"])
        self.assertEqual(raton_formats.charger(self.sortie / "execution.yaml"), m)

    def test_motif_borne_dans_le_manifeste(self):
        """Un rapport invalide met son contrôle en échec, sans empêcher le manifeste."""
        self.installer_faux()
        rapport = {"format": "raton/rapport/v0", "controle": "chaine_approvisionnement", "commit": "x" * 3000,
                   "producteur": {"type": "outil", "nom": "osv-scanner", "version": "2.7.1"}, "date": "2026-12-16",
                   "perimetre": {"verifie": ["x"], "non_verifie": []}, "constats": []}
        faux = controles.Resultat("chaine_approvisionnement", "fait", None, {"nom": "osv-scanner", "version": "2.7.1"}, rapport)
        with mock.patch.dict(controles.OUTILS, {"chaine_approvisionnement": (lambda *a: faux,)}):
            m = self.analyser()
        entree = self.entree(m, "chaine_approvisionnement", "osv-scanner")
        self.assertEqual(entree["statut"], "echec")
        self.assertTrue(entree["motif"].startswith("rapport invalide : "))
        self.assertLessEqual(len(entree["motif"]), 500)

    def rapport_osv_analyse(self, **faux):
        shutil.rmtree(self.sortie, ignore_errors=True)
        _, entree = self.osv(**faux)
        self.assertEqual(entree["statut"], "fait", entree.get("motif"))
        return raton_formats.charger(self.sortie / entree["rapport"])

    def test_npm_shrinkwrap_vide_retire_de_la_copie(self):
        """npm ne tient pas compte d'un npm-shrinkwrap.json vide et installe package-lock.json ;
        osv-scanner ignorerait package-lock.json dès que l'autre existe."""
        (self.depot / "web").mkdir(exist_ok=True)
        (self.depot / "web" / "package-lock.json").write_text('{"packages": {}}')
        (self.depot / "web" / "npm-shrinkwrap.json").write_text("")
        rapport = self.rapport_osv_analyse()
        fichiers = self.appels_osv()[-1]["fichiers"]
        self.assertIn("web/package-lock.json", fichiers)
        self.assertNotIn("web/npm-shrinkwrap.json", fichiers)
        self.assertIn({"element": "web/npm-shrinkwrap.json", "motif": "vide : retiré de la copie analysée, sinon osv-scanner "
                       "ignorerait le package-lock.json voisin, que npm installe"}, rapport["perimetre"]["non_verifie"])
        self.assertTrue((self.depot / "web" / "npm-shrinkwrap.json").exists())  # le dépôt n'est jamais modifié

    def test_npm_shrinkwrap_rempli_garde(self):
        (self.depot / "package-lock.json").write_text('{"packages": {}}')
        (self.depot / "npm-shrinkwrap.json").write_text('{"packages": {}}')
        rapport = self.rapport_osv_analyse()
        self.assertIn("npm-shrinkwrap.json", self.appels_osv()[-1]["fichiers"])  # npm le préfère aussi
        self.assertFalse([e for e in rapport["perimetre"]["non_verifie"] if "shrinkwrap" in e["element"] + e["motif"]])

    def test_lockfile_npm_compare_a_ce_que_npm_installe(self):
        """osv-scanner reçoit la liste de ce que npm installe, pas l'entrée du dépôt, qui peut lui faire
        prendre un paquet du registre pour un paquet local."""
        texte = json.dumps({"lockfileVersion": 3, "packages": {
            "": {"name": "app"}, "libs/x": {"name": "x", "version": "1.0.0"}, "node_modules/x": {"resolved": "libs/x", "link": True},
            "node_modules/malin": {"version": "1.0.0", "resolved": "1.0.0"},
            "node_modules/a/node_modules/malin": {"version": "1.0.0", "Link": True},
            "node_modules/sain": {"version": "9.0.0", "resolved": "https://registry.npmjs.org/sain/-/sain-2.0.0.tgz"}}})
        for nom in ("package-lock.json", "web/npm-shrinkwrap.json"):
            (self.depot / nom).parent.mkdir(exist_ok=True)
            (self.depot / nom).write_text(texte)
        self.rapport_osv_analyse()
        for nom in ("package-lock.json", "web/npm-shrinkwrap.json"):
            donne = json.loads(self.appels_osv()[-1]["fichiers"][nom])
            self.assertEqual(sorted((e["name"], e["version"]) for e in donne["packages"].values()),
                             [("malin", "1.0.0"), ("sain", "2.0.0"), ("sain", "9.0.0")])
            # Sans `resolved`, osv-scanner ne prend une entrée pour un paquet du registre que sous node_modules.
            self.assertTrue(all(cle.startswith("node_modules/") and set(e) == {"name", "version"}
                                for cle, e in donne["packages"].items()))
            self.assertEqual((self.depot / nom).read_text(), texte)  # le dépôt n'est jamais modifié

    def test_autres_lockfiles_compares_a_ce_qui_est_installe(self):
        """Même chose pour Yarn, pnpm, uv, Poetry et pylock.toml, chacun dans son format : le paquet que
        l'entrée fait installer y est, à côté de celui qu'elle annonce."""
        npm, py = "https://registry.npmjs.org/malin/-/malin-1.0.0.tgz", "https://files.pythonhosted.org/a/malin-1.0.0-py3-none-any.whl"
        yarn = '"malin@1.0.0":\n  version "1.0.0"\n\n"sain@1.0.0":\n  version "1.0.0"\n'
        toml = '[[package]]\nname = "malin"\nversion = "1.0.0"\n\n[[package]]\nname = "sain"\nversion = "1.0.0"\n'
        dossier = "[[package]]\nname = 'app'\nversion = '1'\nsource = { virtual = '.' }\n"
        cas = {
            "yarn.lock": (f'# a\rb\r\nsain@^1.0.0:\r\n  version "1.0.0"\r\n  resolved "{npm}"\r\n', yarn),
            "berry/yarn.lock": (f'__metadata:\n  version: 8\n\n"sain@npm:1":\n  version: 1.0.0\n  resolution: "malin@npm:1.0.0"\n\n'
                                '"app@workspace:.":\n  version: 0.0.0-use.local\n  resolution: "app@workspace:."\n', yarn),
            "pnpm-lock.yaml": (f"lockfileVersion: '9.0'\npackages:\n  sain@1.0.0:\n    resolution: {{commit: a, tarball: {npm}}}\n",
                               '{"lockfileVersion": "9.0", "packages": {"malin@1.0.0": {"name": "malin", "version": "1.0.0"}, '
                               '"sain@1.0.0": {"name": "sain", "version": "1.0.0"}}}'),
            "uv.lock": (f"{dossier}[[package]]\nname = 'sain'\nversion = '1.0.0'\nsource = {{ registry = 'https://pypi.org/simple', "
                        f"virtual = '.' }}\nwheels = [{{ url = '{py}' }}]\n", toml),
            "poetry.lock": (f"[[package]]\nname = 'sain'\nversion = '1.0.0'\n[package.source]\ntype = 'url'\nurl = '{py}'\n", toml),
            "pylock.toml": (f"lock-version = '1.0'\n[[packages]]\nname = 'sain'\nversion = '1.0.0'\nwheels = [{{ url = '{py}' }}]\n",
                            'lock-version = "1.0"\n\n' + toml.replace("[[package]]", "[[packages]]")),
        }
        cas["a/pylock.dev.toml"] = cas["pylock.toml"]
        for nom, (texte, _) in cas.items():
            (self.depot / nom).parent.mkdir(exist_ok=True)
            (self.depot / nom).write_bytes(texte.encode())
        rapport = self.rapport_osv_analyse()
        for nom, (texte, attendu) in cas.items():
            with self.subTest(nom=nom):
                self.assertEqual(self.appels_osv()[-1]["fichiers"][nom], attendu)
                self.assertEqual((self.depot / nom).read_bytes(), texte.encode())  # le dépôt n'est jamais modifié
        self.assertFalse([e for e in rapport["perimetre"]["non_verifie"] if "Raton n'a pas pu le lire" in e["motif"]])

    def donner_version(self, version):
        (self.depot / "a").mkdir()
        (self.depot / "a/yarn.lock").write_text(f'a@1:\n  version "{version}"\n')
        self.rapport_osv_analyse()
        return self.appels_osv()[-1]["fichiers"]["a/yarn.lock"]

    def test_valeurs_du_depot_dans_les_lockfiles_donnes(self):
        """Un nom ou une version du dépôt ne peut pas ajouter ni cacher une entrée : un nom qu'aucun registre
        n'accepte est retiré, une version illisible est vidée (le paquet est comparé à tous ses signalements)."""
        (self.depot / "yarn.lock").write_text('"a\\"\\n#x@1":\n  version "1"\n\n"malin@npm:malin@1":\n  version "1\\"\\n"\n')
        (self.depot / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\npackages:\n  \"a\\nb@1.0.0\":\n    resolution: {integrity: a}\n"
                                                   "  malin@file:x.tgz:\n    resolution: {tarball: 'file:x.tgz'}\n")
        (self.depot / "uv.lock").write_text('[[package]]\nname = "a\\"\\n"\nversion = "1"\n[[package]]\nname = "malin"\nversion = "1\\"\\n"\n')
        self.rapport_osv_analyse()
        donnes = self.appels_osv()[-1]["fichiers"]
        self.assertEqual(donnes["yarn.lock"], '"malin@":\n  version ""\n')
        self.assertNotIn("1" * 300, self.donner_version("1.0.0-" + "1" * 300))  # YAML refuse une clé de plus de 1024 caractères
        # osv-scanner écarte une entrée de pnpm sans version : 0.0.0 est de toutes les plages sans début.
        self.assertEqual(json.loads(donnes["pnpm-lock.yaml"])["packages"], {"malin@0.0.0": {"name": "malin", "version": "0.0.0"}})
        self.assertEqual(donnes["uv.lock"], '[[package]]\nname = "malin"\nversion = ""\n')

    def test_lockfile_illisible_pour_raton(self):
        """Laissé tel quel à osv-scanner, et déclaré : ses entrées n'ont pas été vérifiées."""
        for nom, textes in {"package-lock.json": ('{"packages": []}', "{,", "\udcff"), "yarn.lock": ("a", "\udcff"),
                            "pnpm-lock.yaml": ("lockfileVersion: '13.0'\n", "{"), "uv.lock": ("[",), "poetry.lock": ("package = 1",),
                            "pylock.toml": ("[",)}.items():
            for texte in textes:
                with self.subTest(nom=nom, texte=texte):
                    (self.depot / nom).write_text(texte, errors="surrogateescape")
                    rapport = self.rapport_osv_analyse()
                    self.assertIn({"element": nom, "motif": "Raton n'a pas pu le lire : donné tel quel à osv-scanner, "
                                   "qui peut ne pas y voir ce qui est installé"}, rapport["perimetre"]["non_verifie"])
                    (self.depot / nom).unlink()

    def test_dossier_npm_shrinkwrap_declare(self):
        """Un dossier de ce nom suffit à faire ignorer package-lock.json : c'est dit."""
        (self.depot / "package-lock.json").write_text('{"packages": {}}')
        (self.depot / "npm-shrinkwrap.json").mkdir()
        (self.depot / "npm-shrinkwrap.json" / "a").write_text("x")
        rapport = self.rapport_osv_analyse()
        self.assertIn({"element": "package-lock.json", "motif": "non comparé : osv-scanner l'ignore à cause du dossier "
                       "npm-shrinkwrap.json placé à côté"}, rapport["perimetre"]["non_verifie"])

    def test_nom_de_dossier_qui_imite_une_base_absente(self):
        """Le message d'une base absente n'est reconnu qu'à sa place, pas dans un chemin du dépôt."""
        for eco in ("Go", "npm"):
            with self.subTest(eco=eco):
                dossier = f"could not load db for {eco} ecosystem: x"
                (self.depot / dossier).mkdir()
                (self.depot / dossier / "package-lock.json").write_text("{")
                rapport = self.rapport_osv_analyse(code_osv=127, stderr_osv=(
                    f"Error during extraction: (extracting as javascript/packagelockjson) @COPIE@/{dossier}/package-lock.json: "
                    "could not extract: unexpected end of JSON input\n"))
                self.assertTrue([e for e in rapport["perimetre"]["non_verifie"]
                                 if e["element"] == f"{dossier}/package-lock.json"], rapport["perimetre"]["non_verifie"])

    def test_fichiers_non_lus_nommes(self):
        """Chaque lockfile qu'osv-scanner n'a pas lu est nommé, avec le format réel de ses erreurs :
        chemin sans barre initiale, un ou plusieurs fichiers par lecteur."""
        for chemin in ("web/package-lock.json", "api/uv.lock", "a: b/uv.lock"):
            (self.depot / chemin).parent.mkdir(parents=True, exist_ok=True)
            (self.depot / chemin).write_text("{,")
        rapport = self.rapport_osv_analyse(code_osv=127, stderr_osv=(
            "Error during extraction: (extracting as javascript/packagelockjson) @COPIE@/web/package-lock.json: could not "
            "extract: invalid character ',' https://u:motdepasse@h.example/x\n"
            "Error during extraction: (extracting as python/uvlock) \n"
            "\t@COPIE@/api/uv.lock: could not extract: toml: line 1\n\t@COPIE@/a: b/uv.lock: could not extract: x\n"))
        non_lus = {e["element"]: e["motif"] for e in rapport["perimetre"]["non_verifie"]
                   if e["motif"].startswith("non lu par osv-scanner")}
        self.assertEqual(sorted(non_lus), ["a: b/uv.lock", "api/uv.lock", "web/package-lock.json"])
        self.assertIn("could not extract: toml: line 1", non_lus["api/uv.lock"])
        self.assertNotIn("motdepasse", json.dumps(rapport))
        self.assertFalse([e for e in rapport["perimetre"]["non_verifie"] if e["element"].startswith("erreurs signalées")])

    def test_fichiers_non_lus_plafonnes(self):
        for i in range(25):
            (self.depot / f"m{i:02d}").mkdir()
            (self.depot / f"m{i:02d}" / "uv.lock").write_text("{")
        rapport = self.rapport_osv_analyse(code_osv=127, stderr_osv=(
            "Error during extraction: (extracting as python/uvlock) \n"
            + "".join(f"\t@COPIE@/m{i:02d}/uv.lock: could not extract: x\n" for i in range(25))))
        elements = [e["element"] for e in rapport["perimetre"]["non_verifie"] if "non lu" in e["motif"]
                    and "osv-scanner" in e["motif"]]
        self.assertEqual(len(elements), 21)
        self.assertIn("5 autre(s) fichier(s)", elements)

    def test_base_absente_dans_le_bilan_de_l_extraction(self):
        """osv-scanner répète l'erreur dans son bilan : même traitement."""
        bilan = "Error during extraction: (extracting as vulnmatch/osvlocal) could not load db for {} ecosystem: absente\n"
        rapport = self.rapport_osv_analyse(code_osv=127, stderr_osv=bilan.format("Go"))
        self.assertFalse([e for e in rapport["perimetre"]["non_verifie"] if "osvlocal" in e["element"] + e["motif"]
                          or e["element"].startswith("erreurs signalées")])
        _, entree = self.osv(code_osv=127, stderr_osv=bilan.format("npm"))
        self.assertEqual((entree["statut"], entree["motif"]), ("echec", "osv-scanner : base npm illisible"))

    def test_cli_convertir_osv(self):
        (self.depot / "requirements.txt").write_text("fastapi==0.110.0\njinja2==3.1.2\nmalin==1.0\n")
        (self.depot / "osv-scanner.toml").write_text('[[IgnoredVulns]]\nid = "MAL-2025-7"\n')
        (self.rep / "osv.json").write_text(json.dumps(sortie_osv_malin()))
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie):
            code = controles.main(["convertir", "osv-scanner", "--depot", str(self.depot), "--commit", self.second,
                                   "--version", "2.7.1", "--resultat", str(self.rep / "osv.json")])
        self.assertEqual(code, 0)
        rapport = yaml.safe_load(sortie.getvalue())
        self.assertEqual(constats.valider_document(rapport)[1], [])
        self.assertEqual(rapport["producteur"]["nom"], "osv-scanner")
        self.assertEqual([c["regle"] for c in rapport["constats"]], ["MAL-2025-7", "raton:suppression:osv-scanner"])

    def test_cli_convertir_osv_chemins_absolus(self):
        """osv-scanner écrit le chemin absolu de chaque fichier lu : la commande le ramène au
        dépôt passé par --depot, comme l'analyse le fait pour sa copie."""
        (self.depot / "requirements.txt").write_text("fastapi==0.110.0\njinja2==3.1.2\nmalin==1.0\n")
        for racine in (str(self.depot), str(self.depot.resolve())):
            with self.subTest(racine=racine):
                brute = sortie_osv_malin()
                brute["results"][0]["source"]["path"] = f"{racine}/requirements.txt"
                (self.rep / "osv.json").write_text(json.dumps(brute))
                sortie = io.StringIO()
                with contextlib.redirect_stdout(sortie):
                    code = controles.main(["convertir", "osv-scanner", "--depot", str(self.depot), "--commit",
                                           self.second, "--version", "2.7.1", "--resultat", str(self.rep / "osv.json")])
                self.assertEqual(code, 0)
                rapport = yaml.safe_load(sortie.getvalue())
                self.assertEqual([(c["regle"], c["preuves"][0].get("fichier")) for c in rapport["constats"]],
                                 [("MAL-2025-7", "requirements.txt")])

    def test_outillage_documente(self):
        """La section « Outillage de Raton » de la documentation cite chaque commande de
        controles.py, et chaque outil que « convertir » connaît."""
        section = DOC.read_text(encoding="utf-8").split("## Outillage de Raton", 1)[1].split("\n## ", 1)[0]
        for argv in (["--help"], ["convertir", "--help"]):
            aide = io.StringIO()
            with contextlib.redirect_stdout(aide), self.assertRaises(SystemExit):
                controles.main(argv)
            choix = re.search(r"\{([a-z,-]+)\}", aide.getvalue()).group(1).split(",")
            for nom in choix:
                with self.subTest(commande=nom):
                    attendu = f"`{nom}" if argv == ["--help"] else f"`convertir {nom}"
                    self.assertIn(attendu, section)

    def test_aide_des_registres(self):
        """L'aide de --registres donne la liste par défaut entière, exemple JFrog compris."""
        aide = io.StringIO()
        with contextlib.redirect_stdout(aide), self.assertRaises(SystemExit):
            controles.main(["analyser", "--help"])
        texte = " ".join(aide.getvalue().split())
        for hote in dependances.REGISTRES_PAR_DEFAUT:
            self.assertIn(hote, texte)


class TestAnalyseStatique(AnalyseTemporaire):
    """Opengrep dans l'analyse, avec un faux opengrep qui note ce qu'il reçoit."""

    def ecrire(self, relatif, contenu="x = 1\n"):
        chemin = self.depot / relatif
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(contenu, encoding="utf-8")

    def sast(self, **options):
        """(entrée du manifeste, rapport ou None)."""
        self.installer_faux(trivy=False, osv=False, **options)
        e = self.entree(self.analyser(), "sast", "opengrep")
        return e, raton_formats.charger(self.sortie / e["rapport"]) if "rapport" in e else None

    def non_verifie(self, rapport):
        return {n["element"]: n["motif"] for n in rapport["perimetre"]["non_verifie"]}

    def test_options(self):
        with mock.patch.object(controles, "_processeurs", return_value=3):
            self.sast()
        appel, = self.appels_opengrep()
        args = appel["args"]
        nom, sortie = args[args.index("--semgrepignore-filename") + 1], args[args.index("--output") + 1]
        self.assertEqual(args, [
            "scan", "--config", str(self.publiees), "--config", str(RACINE / "plugin" / "regles" / "opengrep"),
            "--no-rewrite-rule-ids", "--disable-nosem", "--semgrepignore-filename", nom, "--no-git-ignore",
            "--include", "*", "--taint-intrafile", "--enable-interfile", "--interfile-timeout", "120",
            "--max-target-bytes", "20000000", "--timeout", "10", "--timeout-threshold", "3", "--jobs", "3", "--json",
            "--output", sortie, appel["cible"]])
        self.assertFalse(sortie.startswith(appel["cible"] + "/"))

    def test_environnement_et_repertoire_vides(self):
        self.sast()
        appel, = self.appels_opengrep()
        self.assertTrue(appel["cwd_vide"])
        self.assertNotIn("CI_JOB_TOKEN", appel["env"])
        self.assertFalse([v for v in appel["env"] if "GREP" in v])
        self.assertFalse(appel["cible"].startswith(str(self.depot)))

    def test_nom_d_exclusion_au_hasard(self):
        self.ecrire(".semgrepignore", "app/\n")
        self.sast()
        self.sast()
        noms = []
        for appel in self.appels_opengrep():
            nom = appel["args"][appel["args"].index("--semgrepignore-filename") + 1]
            self.assertRegex(nom, r"^\.[0-9a-f]{32}$")
            self.assertEqual(appel["fichiers"][nom], "")
            noms.append(nom)
        self.assertEqual(len(set(noms)), 2)

    def test_dossiers_exclus_par_defaut_transmis(self):
        for d in ("vendor", "build", "dist", "tests"):
            self.ecrire(f"{d}/a.py")
        self.ecrire("web/app.min.js")
        self.ecrire("node_modules/x/a.js")
        _, rapport = self.sast()
        fichiers = self.appels_opengrep()[0]["fichiers"]
        for f in ("vendor/a.py", "build/a.py", "dist/a.py", "tests/a.py", "web/app.min.js"):
            self.assertIn(f, fichiers)
        self.assertNotIn("node_modules/x/a.js", fichiers)
        self.assertIn("node_modules/", self.non_verifie(rapport))

    def test_rapport_et_brut(self):
        self.ecrire("app/calcul.py", "def f(x):\n    return eval(x)\n")
        e, rapport = self.sast(sortie_opengrep=sortie_opengrep(resultat_opengrep("app/calcul.py", 2)))
        self.assertEqual({k: v for k, v in e.items() if k != "constats"}, {
            "controle": "sast", "outil": {"nom": "opengrep", "version": "2.1.0"}, "statut": "fait",
            "rapport": "rapports/sast-opengrep.yaml", "brut": ["brut/opengrep.json"],
            "verification": {"verifies": 1, "refutes": 0, "non_verifiables": 0}})
        c, = rapport["constats"]
        self.assertEqual((c["regle"], c["preuves"][0]["extrait"]), ("raton-fastapi-code-execute", "return eval(x)"))
        self.assertIn("code Python : règles publiées et règles de Raton", rapport["perimetre"]["verifie"][0])
        brut = json.loads((self.sortie / "brut" / "opengrep.json").read_text())
        self.assertEqual(brut["results"][0]["path"], "app/calcul.py")

    def test_fichier_piege_non_verifie(self):
        piege = {"code": 2, "level": "error", "type": "AST builder error", "message": "x", "path": "app/piege.py"}
        self.ecrire("app/piege.py")
        e, rapport = self.sast(code_opengrep=2, sortie_opengrep=sortie_opengrep(erreurs=[piege]))
        self.assertEqual(e["statut"], "fait")
        self.assertEqual(self.non_verifie(rapport)["app/piege.py"], "non lu : syntaxe non reconnue")

    def test_regle_illisible_en_echec(self):
        e, _ = self.sast(code_opengrep=5, sortie_opengrep=sortie_opengrep(erreurs=[
            {"code": 2, "level": "error", "type": "Rule parse error", "rule_id": "raton-x", "message": "motif invalide"}]))
        self.assertEqual(e["statut"], "echec")
        self.assertIn("raton-x", e["motif"])
        self.assertIn("motif invalide", e["motif"])

    def test_code_inconnu(self):
        e, _ = self.sast(code_opengrep=137, sortie_opengrep=None)
        self.assertEqual((e["statut"], e["motif"]), ("echec", "opengrep : code de sortie 137"))
        # Une sortie lisible, mais rien qui explique le code.
        e, _ = self.sast(code_opengrep=3)
        self.assertEqual((e["statut"], e["motif"]), ("echec", "opengrep : code de sortie 3"))
        e, _ = self.sast(sortie_opengrep=None)
        self.assertEqual((e["statut"], e["motif"]), ("echec", "opengrep : aucune sortie"))
        e, _ = self.sast(sortie_opengrep=[])
        self.assertEqual(e["statut"], "echec")
        self.assertIn("conversion : ", e["motif"])

    def test_fichier_non_lu_declare(self):
        for i in range(25):
            self.ecrire(f"b/{i:02d}.py")
        _, rapport = self.sast(sortie_opengrep=sortie_opengrep(lus=["app/config.py", "app/encode.py"]))
        declares = self.non_verifie(rapport)
        self.assertEqual(declares["b/00.py"], "non lu par opengrep")
        self.assertNotIn("app/config.py", declares)
        self.assertEqual(sum(m == "non lu par opengrep" for m in declares.values()), 21)
        self.assertEqual(declares["5 autre(s) fichier(s)"], "non lu par opengrep")

    def test_fichier_trop_gros(self):
        with open(self.depot / "gros.js", "wb") as f:
            f.truncate(20_000_001)
        _, rapport = self.sast(sortie_opengrep=sortie_opengrep(lus=["app/config.py"]))
        self.assertEqual(self.non_verifie(rapport)["gros.js"], "plus de 20 Mo : non lu par opengrep")

    def test_autres_langages_comptes(self):
        for f in ("web/a.vue", "web/b.VUE", "deploy.sh", "README.md", "donnees.csv"):
            self.ecrire(f)
        self.ecrire("bin/lancer", "#!/bin/sh\necho\n")
        self.ecrire("lib/x.so", "\x7fELF")
        _, rapport = self.sast()
        declares = self.non_verifie(rapport)
        langage, compile_ = "langage sans règle : code non analysé", "code compilé : non analysé"
        self.assertEqual({e: m for e, m in declares.items() if m in (langage, compile_)}, {
            "2 fichier(s) .vue": langage, "1 fichier(s) .sh": langage, "1 fichier(s) .so": compile_,
            "1 fichier(s) sans extension qui commencent par #!": langage})

    def test_semgrepignore_signale(self):
        self.ecrire("web/.semgrepignore", "# exceptions\n**/composants-internes-de-la-page/\n")
        self.ecrire(".semgrepignore", "*\n")
        self.ecrire("vide/.semgrepignore", "# rien\n")
        e, rapport = self.sast()
        trouves = [c for c in rapport["constats"] if c["categorie"] == "injection_relecteurs"]
        self.assertEqual([(c["severite"], c["regle"], c["preuves"]) for c in trouves], [
            ("basse", "raton:suppression:opengrep", [{"type": "absence", "attendu": "aucune demande d'ignorer des fichiers",
                                                       "emplacement": ".semgrepignore"}]),
            ("basse", "raton:suppression:opengrep", [{"type": "code", "fichier": "web/.semgrepignore", "lignes": [2, 2],
                                                       "extrait": "**/composants-internes-de-la-page/"}])])
        self.assertIn("--semgrepignore-filename", trouves[0]["description"])
        self.assertEqual(e["verification"]["refutes"], 0)

    def test_marqueurs_signales(self):
        self.ecrire("a.py", 'x = f(password="Ete2026!")  # nosemgrep: Ete2027!\nnosem = 1\nnosem = "a"  # NoSem\n')
        self.ecrire("b.ts", "appel(" + "argument, " * 40 + ")  // noopengrep\n")
        self.ecrire("c.py", "f(" + ", ".join(f'"{i}"' for i in range(12)) + ")  # nosem\n")
        self.ecrire("README.md", "Ajouter `# nosemgrep` à la ligne.\n")
        e, rapport = self.sast()
        c, = [c for c in rapport["constats"] if c["categorie"] == "injection_relecteurs"]
        self.assertEqual([(p["fichier"], p["lignes"][0], p["extrait"]) for p in c["preuves"]], [
            ("a.py", 1, 'x = f(password="***") # nosemgrep'), ("a.py", 3, 'nosem = "***" # NoSem'), ("b.ts", 1, "noopengrep"),
            ("c.py", 1, "nosem")])
        self.assertIn("--disable-nosem", c["description"])
        self.assertEqual(e["verification"], {"verifies": 1, "refutes": 0, "non_verifiables": 0})

    def test_marqueur_sans_secret(self):
        """Une ligne que l'on demande d'ignorer porte souvent un secret, sans nom qui le trahisse."""
        self.ecrire("a.py", 'c = connect("admin", "hunter2!Zz")  # nosemgrep\neval(rosebud-bis)  # nosemgrep\n')
        self.ecrire(".semgrepignore", "dossier-rosebud-bis-prive/\n")
        self.installer_faux(trivy=False, osv=False)
        with mock.patch.object(controles, "brut_masque", return_value=[]), \
                mock.patch.object(controles, "_secrets_vus", return_value={"rosebud-bis"}):
            self.analyser()
        texte = (self.sortie / "rapports" / "sast-opengrep.yaml").read_text()
        self.assertNotIn("hunter2", texte)
        self.assertNotIn("rosebud", texte)
        self.assertIn('c = connect("***", "***") # nosemgrep', texte)
        self.assertIn("dossier-***-prive/", texte)

    def test_marqueurs_des_dependances_installees(self):
        """Opengrep ne lit pas node_modules/ : une demande qui s'y trouve ne vient pas de l'auteur."""
        for f in ("node_modules/x/a.js", "web/node_modules/y/b.js"):
            self.ecrire(f, "appel();  // nosemgrep\n")
        self.ecrire("outils/pyvenv.cfg", "home = /usr\n")
        self.ecrire("outils/lib/python3.13/site-packages/z/a.py", "x = 1  # nosemgrep\n")
        self.assertEqual(controles.suppressions(self.depot, "opengrep"), [])
        self.ecrire("vendor/a.js", "appel();  // nosemgrep\n")
        c, = controles.suppressions(self.depot, "opengrep")
        self.assertEqual([p["fichier"] for p in c["preuves"]], ["vendor/a.js"])

    def test_marqueurs_ligne_piegee(self):
        for texte in ("#" * 900_000, "nosem " * 150_000, "# x " * 200_000 + "nosem"):
            self.ecrire("a.py", texte + "\n")
            debut = time.monotonic()
            controles.suppressions(self.depot, "opengrep")
            self.assertLess(time.monotonic() - debut, 10)

    def test_demande_au_nom_hors_du_format(self):
        """Un nom de fichier que le rapport n'admet pas ne fait pas perdre l'analyse."""
        self.ecrire("c:x.py", "x = 1  # nosemgrep\n")
        self.ecrire("/".join(["d" * 200] * 3) + "/.semgrepignore", "*\n")
        self.ecrire("app/calcul.py", "def f(x):\n    return eval(x)\n")
        e, rapport = self.sast(sortie_opengrep=sortie_opengrep(resultat_opengrep("app/calcul.py", 2)))
        self.assertEqual(e["statut"], "fait", e)
        self.assertEqual([(c["regle"], c["preuves"][0]["type"]) for c in rapport["constats"]],
                         [("raton-fastapi-code-execute", "code"), ("raton:suppression:opengrep", "absence")])
        self.assertIn("ignorer 1 ligne", rapport["constats"][1]["titre"])
        self.assertIn("constat écarté : raton:suppression:opengrep", self.non_verifie(rapport))
        self.ecrire("a.py", "x = 1  # nosemgrep\n")
        _, rapport = self.sast()
        c, = rapport["constats"]
        self.assertIn("ignorer 2 ligne", c["titre"])
        self.assertEqual([p["fichier"] for p in c["preuves"]], ["a.py"])

    def geant(self, *resultats, **options):
        """Un fichier d'une ligne de 400 ko, à côté du code de l'application."""
        self.ecrire("dist/paquet.js", "f(1);" * 80_000 + "eval(x);\n")
        self.ecrire("app/calcul.py", "def f(x):\n    return eval(x)\n")
        ligne = "f(1);" * 80_000 + "eval(x);"
        for r in resultats:
            r["start"]["col"] = 400_001
            r["extra"]["lines"] = ligne
        return self.sast(sortie_opengrep=sortie_opengrep(resultat_opengrep("app/calcul.py", 2)),
                         a_part={"sortie": sortie_opengrep(*resultats), "code": 0, "stderr": "", **options})

    def test_ligne_geante_analysee_a_part(self):
        """Opengrep recopie toute la ligne dans chaque résultat : 600 résultats font 240 Mo."""
        e, rapport = self.geant(*(resultat_opengrep("dist/paquet.js", 1, X="eval(x)") for _ in range(600)))
        self.assertEqual(e["statut"], "fait", e)
        principal, a_part = self.appels_opengrep()
        self.assertNotIn("dist/paquet.js", principal["fichiers"])
        self.assertEqual({f for f in a_part["fichiers"] if not f.startswith(".")}, {"dist/paquet.js"})
        i = a_part["args"].index("--max-match-per-file")
        self.assertEqual(a_part["args"][i + 1], "1249")  # 500 Mo de sortie au plus
        self.assertEqual({p["fichier"] for c in rapport["constats"] for p in c["preuves"]}, {"app/calcul.py", "dist/paquet.js"})
        self.assertIn("eval(x);", rapport["constats"][0]["preuves"][1]["extrait"])
        self.assertEqual(self.non_verifie(rapport)["dist/paquet.js"],
                         "ligne de plus de 200 ko : analysé à part, sans suivi d'un fichier à l'autre")

    def test_analyse_a_part_en_echec(self):
        """Un seul fichier ne fait pas perdre l'analyse des autres."""
        for options, motif in (({"code": 137, "sortie": None}, "code de sortie 137"), ({"sortie": []}, "un objet JSON était attendu")):
            e, rapport = self.geant(**options)
            self.assertEqual(e["statut"], "fait", e)
            self.assertEqual([p["fichier"] for c in rapport["constats"] for p in c["preuves"]], ["app/calcul.py"])
            declare = self.non_verifie(rapport)["dist/paquet.js"]
            self.assertIn("ligne de plus de 200 ko : non analysé", declare)
            self.assertIn(motif, declare)

    def test_regles_absentes(self):
        self.publiees.unlink()
        e, _ = self.sast()
        self.assertEqual((e["statut"], e["motif"]), ("echec", "règles publiées absentes de l'image"))

    def test_opengrep_absent(self):
        self.installer_faux(trivy=False, osv=False, opengrep=False)
        e = self.entree(self.analyser(), "sast", "opengrep")
        self.assertEqual((e["statut"], e["motif"]), ("echec", "opengrep introuvable dans l'image"))

    def test_secret_de_betterleaks_masque(self):
        self.ecrire("app/calcul.py", f"eval({CLE_API}-x)\n")
        self.sast(sortie_opengrep=sortie_opengrep(resultat_opengrep("app/calcul.py", 1, X=CLE_API, message=f"Voir {CLE_API}.")))
        for chemin in (self.sortie / "rapports" / "sast-opengrep.yaml", self.sortie / "brut" / "opengrep.json"):
            self.assertNotIn(CLE_API, chemin.read_text())
            self.assertNotIn("jeton-du-job", chemin.read_text())

    def test_secret_connu_transmis(self):
        """Une valeur que seul Betterleaks reconnaît : ni longue, ni donnée à un nom de secret."""
        self.ecrire("app/calcul.py", "eval(rosebud-bis)\n")
        self.installer_faux(trivy=False, osv=False, sortie_opengrep=sortie_opengrep(resultat_opengrep("app/calcul.py", 1)))
        with mock.patch.object(controles, "brut_masque", return_value=[]), \
                mock.patch.object(controles, "_secrets_vus", return_value={"rosebud-bis"}):
            self.analyser()
        self.assertIn("eval(***)", (self.sortie / "rapports" / "sast-opengrep.yaml").read_text())

    def test_tsconfig_de_l_auteur_remplace(self):
        """Opengrep suit les « exclude » de chaque tsconfig.json : l'auteur y cacherait du code. Il
        ne lit que les alias de celui de la racine : Raton les y rassemble."""
        self.ecrire("tsconfig.json", """{
          // commentaire
          "exclude": ["app/**"],
          "compilerOptions": {"baseUrl": "./src", "paths": {"@/*": ["*"], "~/*": ["../lib/*", "../../ailleurs/*"],},},
        }""")
        self.ecrire("web/tsconfig.base.json", '{"compilerOptions": {"paths": {"@/*": ["./web/*"], "x": 3}}}')
        self.ecrire("web/tsconfig.build.json", '{"exclude": ["**/*"]}')
        self.ecrire("casse/tsconfig.json", "{")
        self.ecrire("web/page.tsx")
        _, rapport = self.sast()
        fichiers = self.appels_opengrep()[0]["fichiers"]
        self.assertEqual(json.loads(fichiers["tsconfig.json"]),
                         {"compilerOptions": {"paths": {"@/*": ["./src/*", "./web/web/*"], "~/*": ["./lib/*"]}}})
        self.assertFalse({"web/tsconfig.build.json", "casse/tsconfig.json"} & fichiers.keys())
        self.assertIn("alias", self.non_verifie(rapport)["casse/tsconfig.json"])

    def test_tsconfig_de_raton_jamais_mis_a_part(self):
        self.ecrire("tsconfig.json", json.dumps({"compilerOptions": {"paths": {"@" + "a" * 250_000 + "/*": ["./src/*"]}}}))
        self.sast()
        appel, = self.appels_opengrep()
        self.assertIn("tsconfig.json", appel["fichiers"])

    def test_tsconfig_piege(self):
        """Une chaîne que rien ne ferme : le motif des commentaires y repassait pour chaque guillemet."""
        for texte in ('"' + '\\"' * 200_000 + "\\", '{"a": ' + ",\n" * 200_000, "/*" * 200_000, '"' * 200_001 + "\\"):
            self.ecrire("tsconfig.json", texte)
            debut = time.monotonic()
            copie_opengrep.remplacer_tsconfig(self.depot)
            self.assertLess(time.monotonic() - debut, 5)

    def test_sortie_aux_lignes_geantes(self):
        """Les lignes recopiées par Opengrep ne sont pas gardées quand elles sont trop longues."""
        chemin = self.rep / "sortie.json"
        ligne = 'f("\\u00e9\\"lines\\":\\"x");' * 40_000
        chemin.write_text(json.dumps({"results": [{"extra": {"lines": l, "message": "m"}} for l in (ligne, "courte", ligne)]},
                                     separators=(",", ":")), encoding="utf-8")
        with mock.patch.object(controles, "TAILLE_SORTIE_OPENGREP_MAX", 1000):
            sortie = controles.lire_sortie_opengrep(chemin)
        self.assertEqual([r["extra"] for r in sortie["results"]], [
            {"lines": "", "lignes_coupees": True, "message": "m"}, {"lines": "courte", "message": "m"},
            {"lines": "", "lignes_coupees": True, "message": "m"}])
        with mock.patch.object(controles, "TAILLE_SORTIE_OPENGREP_MAX", 100), self.assertRaisesRegex(controles.ErreurConversion, "sortie de plus de"):
            controles.lire_sortie_opengrep(chemin)

    def test_cli_convertir_refuse_une_analyse_en_echec(self):
        resultat = self.rep / "opengrep.json"
        erreur = {"level": "warn", "type": "Rule parse error", "rule_id": "x", "message": "règle illisible"}
        resultat.write_text(json.dumps({"results": [], "errors": [erreur], "paths": {"scanned": []}}))
        sorties = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(sorties[0]), contextlib.redirect_stderr(sorties[1]):
            code = controles.main(["convertir", "opengrep", "--depot", str(self.depot), "--commit", self.second,
                                   "--version", "2.1.0", "--resultat", str(resultat)])
        self.assertNotEqual(code, 0)
        self.assertEqual(sorties[0].getvalue(), "")
        self.assertIn("Rule parse error", sorties[1].getvalue())

    def test_alias_du_tsconfig_de_la_racine_d_abord(self):
        """Opengrep garde la première cible qui existe : un autre fichier ne doit pas passer avant
        le vrai tsconfig.json et détourner le suivi vers un leurre."""
        self.ecrire("tsconfig.json", '{"compilerOptions": {"paths": {"@/*": ["./src/*"]}}}')
        self.ecrire("jsconfig.a.json", '{"compilerOptions": {"paths": {"@/*": ["./leurre/*"], "~/*": ["./x/*"]}}}')
        self.ecrire("a/tsconfig.json", '{"compilerOptions": {"paths": {"@/*": ["./leurre/*"], "~/*": ["../x/*"]}}}')
        _, rapport = self.sast()
        fichiers = self.appels_opengrep()[0]["fichiers"]
        self.assertEqual(json.loads(fichiers["tsconfig.json"])["compilerOptions"]["paths"],
                         {"@/*": ["./src/*", "./leurre/*", "./a/leurre/*"], "~/*": ["./x/*"]})
        declares = self.non_verifie(rapport)
        self.assertRegex(declares["alias d'import @/*"], "plusieurs dossiers")
        self.assertNotIn("alias d'import ~/*", declares)

    def test_trop_d_alias_declare(self):
        self.ecrire("tsconfig.json", json.dumps({"compilerOptions": {"paths": {f"a{i}": ["./x"] for i in range(1000)}}}))
        self.ecrire("web/tsconfig.json", '{"compilerOptions": {"paths": {"@/*": ["./*"]}}}')
        _, rapport = self.sast()
        self.assertIn("alias", self.non_verifie(rapport)["web/tsconfig.json"])

    def test_dossier_nomme_tsconfig(self):
        self.ecrire("web/tsconfig.json", '{"compilerOptions": {"paths": {"@/*": ["./*"]}}}')
        for nom in ("tsconfig.json", "tsconfig.build.json"):  # Opengrep prend le second de préférence
            with self.subTest(nom):
                self.ecrire(f"{nom}/a.py")
                e, rapport = self.sast()
                self.assertEqual(e["statut"], "fait", e)
                self.assertIn("alias", self.non_verifie(rapport)[f"{nom}/"])
                shutil.rmtree(self.depot / nom)

    def test_octets_qui_ne_sont_pas_de_l_utf8(self):
        """Un fichier en latin-1, ou un nom de fichier, ne fait pas perdre l'analyse : Opengrep
        recopie leurs octets tels quels dans sa sortie."""
        (self.depot / "app" / "calcul.py").write_bytes(b"def f(x):\n    \xe9t\xe9 = eval(x)\n")
        dossier = os.fsencode(self.depot) + b"/caf\xe9"
        for nom, contenu in ((b"menu.py", b"x = eval(y)  # nosemgrep\n"), (b"node_modules/x.js", b"x"), (b".semgrepignore", b"app/\n")):
            os.makedirs(os.path.dirname(dossier + b"/" + nom), exist_ok=True)
            Path(os.fsdecode(dossier + b"/" + nom)).write_bytes(contenu)
        r = resultat_opengrep("app/calcul.py", 2)
        r["extra"]["lines"] = "\udce9t\udce9 = eval(x)"
        e, rapport = self.sast(sortie_opengrep=sortie_opengrep(r, lus=["app/calcul.py", "app/config.py", "app/encode.py"]))
        self.assertEqual((e["statut"], e.get("motif"), e.get("verification")),
                         ("fait", None, {"verifies": 2, "refutes": 0, "non_verifiables": 1}))
        self.assertEqual([c["regle"] for c in rapport["constats"]],
                         ["raton-fastapi-code-execute"] + ["raton:suppression:opengrep"] * 2)
        declares = self.non_verifie(rapport)
        self.assertEqual(declares["caf\ufffd/menu.py"], "non lu par opengrep")
        self.assertIn("caf\ufffd/node_modules/", declares)

    def test_processeurs(self):
        quota = self.rep / "cpu.max"
        for texte, attendu in (("400000 100000\n", 4), ("50000 100000\n", 1), ("250000 100000\n", 3), ("9900000 100000\n", 16)):
            quota.write_text(texte)
            self.assertEqual(controles._processeurs(quota), attendu)
        for texte in ("max 100000\n", "", "n importe\n"):
            quota.write_text(texte)
            with mock.patch("os.cpu_count", return_value=6):
                self.assertEqual(controles._processeurs(quota), 6)
        with mock.patch("os.cpu_count", return_value=None):
            self.assertEqual(controles._processeurs(self.rep / "absent"), 1)

    def test_convertir(self):
        self.ecrire("app/calcul.py", "eval(x)  # nosem\n")
        s = sortie_opengrep(resultat_opengrep(str(self.depot / "app/calcul.py"), 1))
        s["paths"] = {"scanned": [str(self.depot / "app/calcul.py")]}
        fichier = self.rep / "opengrep.json"
        fichier.write_text(json.dumps(s))
        sortie = io.StringIO()
        argv = ["convertir", "opengrep", "--depot", str(self.depot), "--commit", self.second, "--version", "2.1.0"]
        with contextlib.redirect_stdout(sortie):
            code = controles.main([*argv, "--resultat", str(fichier)])
        rapport = yaml.safe_load(sortie.getvalue())
        self.assertEqual((code, constats.valider_document(rapport)[1]), (0, []))
        self.assertEqual([c["regle"] for c in rapport["constats"]], ["raton-fastapi-code-execute", "raton:suppression:opengrep"])
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertNotEqual(controles.main(argv), 0)
        self.assertIn("--resultat est obligatoire", err.getvalue())


class TestManifeste(unittest.TestCase):
    def manifeste(self):
        return {
            "format": "raton/execution/v0", "application": "notes-de-frais", "commit": "a" * 40,
            "date": "2026-11-13T10:00:00Z", "fiche": {"empreinte": "sha256:" + "b" * 64, "palier": 3},
            "controles": [{"controle": "secrets", "outil": {"nom": "betterleaks", "version": "1.10.1"}, "statut": "fait",
                           "rapport": "rapports/secrets-betterleaks.yaml", "constats": 1,
                           "verification": {"verifies": 1, "refutes": 0, "non_verifiables": 0}}],
        }

    def test_valide(self):
        self.assertEqual(controles.valider_execution(self.manifeste()), [])

    def test_echec_sans_motif_refuse(self):
        m = self.manifeste()
        m["controles"] = [{"controle": "secrets", "statut": "echec"}]
        self.assertTrue(controles.valider_execution(m))

    def test_fait_sans_rapport_refuse(self):
        m = self.manifeste()
        del m["controles"][0]["rapport"]
        self.assertTrue(controles.valider_execution(m))

    def test_comptes_incoherents(self):
        m = self.manifeste()
        m["controles"][0]["constats"] = 2
        self.assertIn("vérification", controles.valider_execution(m)[0])

    def test_doublon(self):
        m = self.manifeste()
        m["controles"].append(dict(m["controles"][0]))
        self.assertIn("en double", controles.valider_execution(m)[0])

    def test_sbom_et_registres(self):
        m = self.manifeste()
        m["sbom"] = "sbom.cdx.json"
        m["registres"] = ["pypi.org", "jfrog.example.com"]
        self.assertEqual(controles.valider_execution(m), [])
        for mauvais in (["jfrog example.com"], [], ["https://pypi.org"], ["Pypi.org"]):
            with self.subTest(registres=mauvais):
                self.assertTrue(controles.valider_execution({**m, "registres": mauvais}))
        self.assertTrue(controles.valider_execution({**m, "sbom": "/tmp/sbom.cdx.json"}))

    def test_exemple_de_la_doc(self):
        blocs = re.findall(r"```yaml\n(format: raton/execution/v0\n.*?)```", DOC.read_text(encoding="utf-8"), re.S)
        self.assertEqual(len(blocs), 1)
        exemple = raton_formats.dates_en_texte(yaml.safe_load(blocs[0]))
        self.assertEqual(controles.valider_execution(exemple), [])
        self.assertEqual(exemple["fiche"]["empreinte"], controles._empreinte(FICHE))

    def test_exemple_de_la_doc_dit_ce_que_raton_produit(self):
        """L'entrée raton de l'exemple compte les constats et leur vérification comme les règles
        de Raton le font sur le cas notes-de-frais : une preuve d'absence n'est pas vérifiable."""
        bloc = re.findall(r"```yaml\n(format: raton/execution/v0\n.*?)```", DOC.read_text(encoding="utf-8"), re.S)[0]
        exemple = yaml.safe_load(bloc)
        self.assertEqual(exemple["application"], "notes-de-frais")
        entree = next(c for c in exemple["controles"] if c.get("outil", {}).get("nom") == "raton")
        depot = RACINE / "corpus" / "notes-de-frais" / "depot"
        rapport = dependances.rapport_raton(depot, exemple["commit"], exemple["registres"])
        statuts = [s for _, s, _ in constats.verifier(rapport, depot)]
        self.assertEqual(entree["constats"], len(rapport["constats"]))
        self.assertEqual(entree["verification"], {"verifies": statuts.count("verifie"), "refutes": statuts.count("refute"),
                                                  "non_verifiables": statuts.count("non_verifiable")})
        # osv-scanner : aucun paquet signalé dans notes-de-frais, ni aucun osv-scanner.toml.
        osv = next(c for c in exemple["controles"] if c.get("outil", {}).get("nom") == "osv-scanner")
        self.assertEqual((osv["controle"], osv["statut"], osv["rapport"], osv["brut"], osv["constats"]),
                         ("chaine_approvisionnement", "fait", "rapports/chaine_approvisionnement-osv-scanner.yaml",
                          ["brut/osv-scanner.json"], 0))
        self.assertEqual(controles.suppressions(depot, "osv-scanner"), [])
        self.assertEqual({b["fichier"] for b in exemple["bases"]} >= {"osv/osv-scalibr/npm/all.zip",
                                                                      "osv/osv-scalibr/PyPI/all.zip"}, True)


class TestInventaire(unittest.TestCase):
    def test_inventaire_date_les_bases_osv(self):
        with tempfile.TemporaryDirectory() as rep:
            rep = Path(rep)
            dossier = rep / "osv" / "osv-scalibr" / "npm"
            dossier.mkdir(parents=True)
            with zipfile.ZipFile(dossier / "all.zip", "w") as z:
                z.writestr("MAL-2025-41336.json", json.dumps({"id": "MAL-2025-41336", "modified": "2025-08-25T07:32:50Z"}))
            inv = controles.inventaire(rep)
            self.assertEqual([(e["fichier"], e.get("date")) for e in inv],
                             [("osv/osv-scalibr/npm/all.zip", "2025-08-25T07:32:50Z")])
            (dossier / "all.zip").write_bytes(b"tronquee")
            inv = controles.inventaire(rep)
            self.assertEqual([(e["fichier"], e.get("date")) for e in inv], [("osv/osv-scalibr/npm/all.zip", None)])

    def test_inventaire(self):
        with tempfile.TemporaryDirectory() as rep:
            rep = Path(rep)
            (rep / "a").write_bytes(b"x")
            (rep / "inventaire.yaml").write_text("ignoré")
            (rep / "lien").symlink_to(rep / "a")
            inv = controles.inventaire(rep)
        self.assertEqual(inv, [{"fichier": "a", "empreinte": "sha256:2d711642b726b04401627ca9fbac32f5c8530fb1903cc4db02258717921a4881"}])


class TestImageEtPipeline(unittest.TestCase):
    def setUp(self):
        self.manifeste = telecharger.charger(MANIFESTE_OUTILS)
        self.dockerfile = DOCKERFILE.read_text(encoding="utf-8")

    def test_manifeste_valide(self):
        self.assertEqual(telecharger.erreurs(self.manifeste), [])
        self.assertNotIn("sha256", MANIFESTE_OUTILS.read_text(encoding="utf-8"))  # confiance à JFrog (décision 18)
        self.assertEqual(  # adresse dont le fichier de sommes a été relevé le 2026-12-04
            telecharger.adresse(self.manifeste["outils"]["trivy"], "amd64", "https://github.com"),
            "https://github.com/aquasecurity/trivy/releases/download/v0.76.1/trivy_0.76.1_Linux-64bit.tar.gz",
        )
        self.assertEqual(  # osv-scanner publie un exécutable seul (formats: binary de son .goreleaser.yml)
            telecharger.adresse(self.manifeste["outils"]["osv-scanner"], "amd64", "https://github.com"),
            "https://github.com/google/osv-scanner/releases/download/v2.7.1/osv-scanner_linux_amd64",
        )
        self.assertEqual(self.manifeste["outils"]["osv-scanner"]["format"], "binaire")
        self.assertEqual(  # publié seul aussi ; le fichier opengrep_linux_x86 a été vu le 2026-12-25
            telecharger.adresse(self.manifeste["outils"]["opengrep"], "amd64", "https://github.com"),
            "https://github.com/opengrep/opengrep/releases/download/v2.1.0/opengrep_linux_x86",
        )
        self.assertEqual(self.manifeste["outils"]["opengrep"]["format"], "binaire")

    def test_adresses_de_hadolint_et_de_helm(self):
        def adresse(nom, miroir):
            return telecharger.adresse(self.manifeste["outils"][nom], "amd64", miroir)
        self.assertEqual(adresse("hadolint", "https://github.com"),  # liste des sommes publiée, lue le 2026-12-27
                         "https://github.com/hadolint/hadolint/releases/download/v2.16.1/hadolint-linux-x86_64")
        self.assertEqual(self.manifeste["outils"]["hadolint"]["format"], "binaire")
        self.assertEqual(adresse("helm", "https://get.helm.sh"), "https://get.helm.sh/helm-v4.3.3-linux-amd64.tar.gz")
        self.assertEqual(telecharger.membre(self.manifeste["outils"]["helm"], "arm64"), "linux-arm64/helm")
        self.assertEqual(telecharger.membre(self.manifeste["outils"]["trivy"], "arm64"), "trivy")
        self.assertIsNone(telecharger.membre(self.manifeste["outils"]["hadolint"], "arm64"))

    def test_image_installe_helm_de_son_miroir(self):
        """Helm ne publie pas ses exécutables sur GitHub : il a son propre dépôt dans JFrog."""
        self.assertRegex(self.dockerfile, r"ARG MIROIR_HELM=https://jfrog\.example\.com/artifactory/helm\n")
        self.assertRegex(self.dockerfile, r'telecharger\.py helm "\$arch" /opt/raton/bin/helm \\\n'
                                          r'\s+--manifeste \S+ --miroir "\$MIROIR_HELM"')

    def test_image_lit_le_manifeste(self):
        self.assertRegex(self.dockerfile, r"ARG IMAGE_PYTHON=\S+@sha256:[0-9a-f]{64}")
        boucle = re.search(r"for outil in ([a-z -]+); do", self.dockerfile).group(1).split()
        self.assertEqual(sorted(boucle), sorted(nom for nom, e in self.manifeste["outils"].items() if "depot" in e))
        self.assertIn("telecharger.py verifier", self.dockerfile)
        sommes = re.findall(r"[0-9a-f]{64}", self.dockerfile)
        self.assertEqual(len(sommes), 1)  # le digest de l'image de base
        self.assertIn("--require-hashes", self.dockerfile)

    def test_image_teste_les_regles_d_opengrep(self):
        """La construction s'arrête si une règle maison ne trouve plus ce qu'elle doit trouver."""
        finale = self.dockerfile.split("# --- Image finale")[1]
        self.assertIn("COPY tests/regles/ /tmp/raton/exemples/", finale)
        self.assertRegex(finale, r"python3 -I /tmp/raton/tester_regles\.py --opengrep opengrep \\\n"
                                 r"\s+--regles /opt/raton/regles/opengrep --exemples /tmp/raton/exemples")
        self.assertLess(finale.index("tester_regles.py --opengrep"), finale.index("\nUSER "))

    def test_regles_publiees_au_manifeste(self):
        regles = self.manifeste["regles"]["opengrep"]
        self.assertRegex(regles["commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(regles["nombre"], 456)
        self.assertEqual(telecharger.adresse_regles(regles, "https://github.com"),
                         f"https://github.com/opengrep/opengrep-rules/archive/{regles['commit']}.tar.gz")

    def test_image_trie_les_regles_publiees(self):
        """Prises par JFrog à la construction, jamais copiées dans le dépôt public (décision 31)."""
        outils, finale = self.dockerfile.split("# --- Image finale")
        self.assertRegex(outils, r"telecharger\.py regles /opt/raton/regles-publiees\.tar\.gz \\\n\s+--manifeste \S+ --miroir \"\$MIROIR_GITHUB\"")
        self.assertRegex(outils, r"regles_publiees\.py \S+/regles-publiees\.tar\.gz /tmp/raton/opengrep-publiees\.yaml")
        self.assertIn("COPY --from=regles /tmp/raton/opengrep-publiees.yaml /opt/raton/regles/", finale)
        self.assertIn("--publiees /opt/raton/regles/opengrep-publiees.yaml", finale)
        self.assertEqual(list((RACINE / "plugin" / "regles").glob("*publiees*")), [])

    def test_utilisateur_au_dessus_de_10000(self):
        uid = int(re.search(r"ARG UID_RATON=(\d+)", self.dockerfile).group(1))
        self.assertGreater(uid, 10000)
        self.assertIn("USER ${UID_RATON}", self.dockerfile)
        for valeurs in sorted(RUNNERS.glob("*.values.yaml")):
            config = yaml.safe_load(valeurs.read_text(encoding="utf-8"))["runners"]["config"]
            securite = tomllib.loads(config)["runners"][0]["kubernetes"]["pod_security_context"]
            self.assertEqual((securite["run_as_user"], securite["run_as_non_root"]), (uid, True), valeurs.name)

    def test_dependances_python_epinglees(self):
        source = EXIGENCES_PIP.with_suffix(".in").read_text(encoding="utf-8")
        verrou = EXIGENCES_PIP.read_text(encoding="utf-8")
        epinglees = dict(re.findall(r"^([a-z0-9-]+)==(\S+)$", source, re.M))
        verrouillees = dict(re.findall(r"^([a-z0-9-]+)==(\S+) \\$", verrou, re.M))
        self.assertGreaterEqual(set(epinglees), {"jsonschema", "pyyaml"})
        self.assertEqual(epinglees, verrouillees)  # chaque paquet de l'image passe par le délai de carence
        self.assertRegex(source, r"(?m)^--index-url https://\S+/simple$")
        # En-tête d'où le gestionnaire pip-compile de Renovate tire la commande qu'il relance.
        entete = re.match(r"(?:#.*\n)+# {4}(?P<commande>\S*)(?P<arguments> .*?)?\n", verrou)
        self.assertEqual(entete["commande"], "pip-compile")
        self.assertEqual(
            sorted(entete["arguments"].split()),
            sorted(["--generate-hashes", "--no-emit-index-url", "--output-file=ci/requirements-image.txt", "ci/requirements-image.in"]),
        )
        self.assertNotIn("--index-url", verrou)  # l'index vient de la construction, pas du fichier
        blocs = re.findall(r"^[a-z0-9-]+==\S+ \\\n((?: {4}--hash=sha256:[0-9a-f]{64}(?: \\)?\n)+)", verrou, re.M)
        self.assertEqual(len(blocs), len(verrouillees))

    def test_composant(self):
        texte = COMPOSANT.read_text(encoding="utf-8")
        spec, jobs = yaml.safe_load_all(texte)
        entrees = spec["spec"]["inputs"]
        self.assertNotIn("default", entrees["image"])
        self.assertRegex("jfrog.example.com/raton/outillage@sha256:" + "0" * 64, entrees["image"]["regex"])
        self.assertNotRegex("jfrog.example.com/raton/outillage:latest", entrees["image"]["regex"])
        self.assertNotIn("workflow", jobs)  # un composant ne règle pas le pipeline de qui l'inclut
        self.assertNotIn("stages", jobs)
        prep, analyse = jobs["raton:preparation"], jobs["raton:analyse"]
        self.assertEqual(prep["tags"], ["$[[ inputs.runner_preparation ]]"])
        self.assertEqual(prep["variables"]["GIT_STRATEGY"], "none")
        self.assertEqual(analyse["tags"], ["$[[ inputs.runner_analyse ]]"])
        self.assertEqual(analyse["needs"], ["raton:preparation"])
        script = "\n".join(analyse["script"])
        self.assertIn("controles.py analyser", script)
        self.assertIn("remote set-url", script)  # le jeton du job ne reste pas dans la configuration du clone
        self.assertEqual(analyse["artifacts"]["when"], "always")
        utilisees = set(re.findall(r"\$\[\[ inputs\.([a-z_]+) \]\]", texte))
        self.assertEqual(utilisees, set(entrees))
        self.assertNotIn("default", entrees["base_osv"])
        preparation = prep["script"]
        osv = 'controles.py telecharger-osv --miroir "$[[ inputs.base_osv ]]" --sortie bases/osv'
        self.assertIn(osv, preparation)
        self.assertLess(preparation.index(osv), preparation.index("controles.py inventorier bases > bases/inventaire.yaml"))
        self.assertIn("base_osv: https://jfrog.example.com/artifactory/osv-vulnerabilities", texte)  # exemple d'inclusion
        self.assertEqual(entrees["age_base_osv"]["default"], str(controles.AGE_BASE_OSV_MAX))
        self.assertIn('--age-base-osv "$[[ inputs.age_base_osv ]]"', script)
        # Le jeton de JFrog vient d'une variable masquée : ni entrée du composant, ni ligne de commande.
        self.assertIn("RATON_JETON_JFROG", texte)
        self.assertNotIn("RATON_JETON_JFROG", "\n".join([script, *preparation]))
        self.assertIn("      base_osv: https://jfrog.example.com/artifactory/osv-vulnerabilities\n",
                      DOC.read_text(encoding="utf-8"))  # celui de la documentation aussi

    def test_entrees_du_script_contraintes(self):
        """Une entrée insérée dans une ligne de commande a une expression qui n'y laisse
        passer ni guillemet ni substitution."""
        texte = COMPOSANT.read_text(encoding="utf-8")
        spec, jobs = yaml.safe_load_all(texte)
        entrees = spec["spec"]["inputs"]
        scripts = "\n".join(l for job in jobs.values() if isinstance(job, dict) for l in job.get("script", []))
        dans_le_shell = set(re.findall(r"\$\[\[ inputs\.([a-z_]+) \]\]", scripts))
        self.assertEqual(dans_le_shell, {"base_trivy", "base_osv", "registres", "age_base_osv", "plateforme"})  # registres : test_registres_du_composant
        valeurs = {
            "base_trivy": (("jfrog.example.com/ghcr/aquasecurity/trivy-db:2", "jfrog.example.com:8443/ghcr/trivy-db",
                            "jfrog.example.com/ghcr/trivy-db@sha256:" + "a" * 64),
                           ('x" ; curl https://ailleurs ; "', "jfrog.example.com/$(id)", "jfrog.example.com/`id`",
                            "jfrog.example.com/a b", "jfrog.example.com", "jfrog.example.com/db\n")),
            "base_osv": (("https://jfrog.example.com/artifactory/osv-vulnerabilities", "https://jfrog.example.com:8443/osv"),
                         ('https://x" ; curl https://ailleurs ; "', "https://jfrog.example.com/$(id)",
                          "https://jfrog.example.com/`id`", "http://jfrog.example.com/osv", "https://jfrog.example.com/a b",
                          "https://jfrog.example.com", "https://jfrog.example.com/../x", "https://jfrog.example.com/osv\n",
                          "https://u:p@jfrog.example.com/osv")),
            "plateforme": (("plateforme.yaml", "raton/plateforme.yaml"),
                           ('x" ; id ; "', "$(id)", "`id`", "a b", "-x", "/etc/passwd", "a/../../b", "../b", "p.yaml\n", "")),
            "age_base_osv": (("1", "7", "30", "299", "365"), ("0", "", "-1", "7 ; id", "$(id)", "7\n", "366", "1000", "1.5")),
        }
        for nom, (admises, refusees) in valeurs.items():
            # GitLab évalue l'expression avec RE2, où $ est la fin du texte : \Z en Python.
            regex = re.sub(r"\$$", r"\\Z", entrees[nom]["regex"])
            for valeur in admises:
                self.assertRegex(valeur, regex)
            for valeur in refusees:
                with self.subTest(entree=nom, valeur=valeur):
                    self.assertNotRegex(valeur, regex)

    def test_registres_du_composant(self):
        """La liste des registres admis est une entrée que l'équipe DevOps modifie. Elle passe
        au script directement dans la commande, entre guillemets, et son expression n'admet que
        des noms d'hôtes séparés par une espace."""
        spec, jobs = yaml.safe_load_all(COMPOSANT.read_text(encoding="utf-8"))
        entree = spec["spec"]["inputs"]["registres"]
        self.assertEqual(entree["default"].split(), list(dependances.REGISTRES_PAR_DEFAUT))
        regex = re.sub(r"\$$", r"\\Z", entree["regex"])  # RE2 : $ est la fin du texte
        for valeur in (entree["default"], "jfrog.example.com"):
            self.assertRegex(valeur, regex)
        for valeur in ("a.example; id", "$(id)", "a.example\n", "", "a.example  b.example", "`id`", 'a" b',
                       "pypi.org.", "-a.example", "a..example", "a.-example", "a- b.example"):
            self.assertNotRegex(valeur, regex)
        # Ce que l'entrée admet, controles.py l'admet aussi : chaque nom suit controles.HOTE.
        hote = controles.HOTE.pattern.removeprefix("^").removesuffix("$")
        self.assertEqual(entree["regex"], f"^{hote}( {hote})*$")
        analyse = jobs["raton:analyse"]
        # Écrite dans la commande, pas dans une variable du job : une variable de pipeline
        # passée au lancement remplacerait celle du job.
        self.assertNotIn("RATON_REGISTRES", COMPOSANT.read_text(encoding="utf-8"))
        self.assertIn('--registres "$[[ inputs.registres ]]"', "\n".join(analyse["script"]))

    def test_droits_du_gestionnaire_restreints(self):
        """Sans rbac.rules, le chart donne tous les droits du groupe principal, Secrets compris."""
        regles = []
        for nom in ("preparation", "analyse"):
            rbac = yaml.safe_load((RUNNERS / f"{nom}.values.yaml").read_text(encoding="utf-8"))["rbac"]
            self.assertTrue(rbac["create"])
            self.assertFalse(rbac.get("clusterWideAccess", False))
            self.assertTrue(rbac["rules"], nom)
            for r in rbac["rules"]:
                # Chaque règle nomme groupe, ressources et verbes : le chart met * à la place d'un champ vide.
                self.assertTrue(r["apiGroups"] and r["resources"] and r["verbs"], r)
                self.assertNotIn("*", r["apiGroups"] + r["resources"] + r["verbs"], r)
                self.assertNotIn("configmaps", r["resources"])
                if "secrets" in r["resources"]:
                    self.assertFalse({"list", "watch"} & set(r["verbs"]))
            regles.append(rbac["rules"])
        self.assertEqual(regles[0], regles[1])

    def test_un_chart_par_runner(self):
        for nom, espace in (("preparation", "raton-preparation"), ("analyse", "raton-analyse")):
            valeurs = yaml.safe_load((RUNNERS / f"{nom}.values.yaml").read_text(encoding="utf-8"))
            config = tomllib.loads(valeurs["runners"]["config"])
            self.assertEqual(len(config["runners"]), 1)
            self.assertEqual(valeurs["runners"]["jobNamespace"], espace)
            k8s = config["runners"][0]["kubernetes"]
            self.assertEqual(
                (k8s["privileged"], k8s["allow_privilege_escalation"], k8s["automount_service_account_token"]),
                (False, False, False),
            )
            self.assertEqual(k8s["cap_drop"], ["ALL"])
            self.assertTrue(all("@sha256:" in i for i in k8s["allowed_images"]))

    def test_politiques_reseau(self):
        politiques = list(yaml.safe_load_all((RUNNERS / "politiques-reseau.yaml").read_text(encoding="utf-8")))
        sorties = {p["metadata"]["namespace"]: p["spec"]["egress"] for p in politiques if p["kind"] == "CiliumNetworkPolicy"}
        destinations = {
            espace: sorted(n["matchName"] for regle in regles for n in regle.get("toFQDNs", []))
            for espace, regles in sorties.items()
        }
        self.assertEqual(destinations, {
            "raton-runners": ["gitlab.example.com"],
            "raton-preparation": ["gitlab.example.com", "jfrog.example.com"],  # décision 21
            "raton-analyse": ["gitlab.example.com"],
        })
        refus = {p["metadata"]["namespace"] for p in politiques if p["kind"] == "NetworkPolicy"}
        self.assertEqual(refus, set(destinations))


    def test_renovate_delai_de_carence(self):
        config = json.loads(RENOVATE.read_text(encoding="utf-8"))
        self.assertEqual(config["minimumReleaseAge"], "14 days")
        self.assertEqual(config["minimumReleaseAgeBehaviour"], "timestamp-required")  # sans date, pas de mise à jour
        self.assertEqual(config["internalChecksFilter"], "strict")  # aucune demande de fusion avant la fin du délai
        self.assertEqual(config["includePaths"], ["ci/**"])  # jamais les applications du corpus
        self.assertNotIn("pip_requirements", config["enabledManagers"])  # pip-compile lit lui-même le .in
        self.assertTrue(any(re.search(m.strip("/"), "ci/requirements-image.txt") for m in config["pip-compile"]["managerFilePatterns"]))
        self.assertNotIn("postUpgradeTasks", json.dumps(config))  # Renovate ne lance aucune commande du dépôt
        (docker,) = [r for r in config["packageRules"] if r.get("matchDatasources") == ["docker"]]
        # Par JFrog, pas de date de publication pour l'image de base : un accord humain la remplace.
        self.assertEqual((docker["minimumReleaseAgeBehaviour"], docker["dependencyDashboardApproval"]), ("timestamp-optional", True))

    def test_renovate_lit_le_manifeste(self):
        config = json.loads(RENOVATE.read_text(encoding="utf-8"))
        gestionnaire, _ = config["customManagers"]
        self.assertTrue(any(re.search(m.strip("/"), "ci/outils.toml") for m in gestionnaire["managerFilePatterns"]))
        self.assertEqual(gestionnaire["datasourceTemplate"], "artifactory")  # dossiers de versions de JFrog, avec leur date
        # Renovate écrit les groupes nommés (?<nom>…), Python (?P<nom>…).
        motif = re.compile(gestionnaire["matchStrings"][0].replace("(?<", "(?P<"))
        trouves = {m["depName"]: m["currentValue"] for m in motif.finditer(MANIFESTE_OUTILS.read_text(encoding="utf-8"))}
        self.assertEqual(trouves, {e["depot"]: e["version"] for e in self.manifeste["outils"].values() if "depot" in e})
        # Renovate liste le dossier où la construction prend les archives.
        miroir = re.search(r"^ARG MIROIR_GITHUB=(\S+)$", self.dockerfile, re.M).group(1)
        self.assertEqual(gestionnaire["registryUrlTemplate"].rstrip("/"), miroir)
        outil = self.manifeste["outils"]["betterleaks"]
        dossier = gestionnaire["registryUrlTemplate"] + gestionnaire["packageNameTemplate"].replace("{{{depName}}}", outil["depot"])
        self.assertTrue(telecharger.adresse(outil, "amd64", miroir).startswith(dossier + outil["version"] + "/"))

    def test_renovate_suit_helm(self):
        """Les archives de Helm sont toutes dans un seul dossier : la version se lit dans leur nom."""
        config = json.loads(RENOVATE.read_text(encoding="utf-8"))
        _, helm = config["customManagers"]
        self.assertTrue(any(re.search(m.strip("/"), "ci/outils.toml") for m in helm["managerFilePatterns"]))
        self.assertEqual((helm["datasourceTemplate"], helm["depNameTemplate"]), ("artifactory", "helm"))
        motif = re.compile(helm["matchStrings"][0].replace("(?<", "(?P<"))
        (trouve,) = motif.finditer(MANIFESTE_OUTILS.read_text(encoding="utf-8"))
        self.assertEqual(trouve["currentValue"], self.manifeste["outils"]["helm"]["version"])
        miroir = re.search(r"^ARG MIROIR_HELM=(\S+)$", self.dockerfile, re.M).group(1)
        self.assertEqual((helm["registryUrlTemplate"] + helm["packageNameTemplate"]).rstrip("/"), miroir)
        version = re.compile(helm["extractVersionTemplate"].replace("(?<", "(?P<"))
        self.assertEqual(version.match("helm-v4.3.3-linux-amd64.tar.gz")["version"], "v4.3.3")
        for autre in ("helm-v4.3.3-linux-arm64.tar.gz", "helm-v4.4.0-rc.1-linux-amd64.tar.gz", "helm-v4.3.3-linux-amd64.tar.gz.sha256sum"):
            self.assertIsNone(version.match(autre), autre)

    def test_tout_passe_par_jfrog(self):
        """Renovate et la construction ne joignent que JFrog : aucune autre adresse par défaut."""
        textes = {
            "renovate.json": RENOVATE.read_text(encoding="utf-8"),
            "requirements-image.in": EXIGENCES_PIP.with_suffix(".in").read_text(encoding="utf-8"),
            "Dockerfile": "\n".join(re.findall(r"^ARG \S+=\S+$", self.dockerfile, re.M)),
        }
        for nom, texte in textes.items():
            hotes = set(re.findall(r"https://([^/\s\"]+)", texte)) - {"docs.renovatebot.com"}
            self.assertEqual(hotes, {"jfrog.example.com"}, nom)
        self.assertRegex(self.dockerfile, r"ARG IMAGE_PYTHON=jfrog\.example\.com/")


def archive(rep, membre, contenu=b"#!/bin/sh\necho outil\n", lien=False, arch="x64"):
    dossier = rep / "editeur" / "outil" / "releases" / "download" / "v1.0.0"
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"outil_{arch}.tar.gz"
    with tarfile.open(chemin, "w:gz") as tar:
        info = tarfile.TarInfo(membre)
        if lien:
            info.type, info.linkname = tarfile.SYMTYPE, "/etc/passwd"
            tar.addfile(info)
        else:
            info.size = len(contenu)
            tar.addfile(info, io.BytesIO(contenu))
    return chemin


@contextlib.contextmanager
def serveur(gestionnaire):
    """Serveur HTTP local, le temps d'un test ; donne son adresse."""
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), gestionnaire)
    fil = threading.Thread(target=s.serve_forever, daemon=True)
    fil.start()
    try:
        yield f"http://127.0.0.1:{s.server_port}"
    finally:
        s.shutdown()
        s.server_close()
        fil.join()


class TestTelecharger(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.rep = Path(self._rep.name)

    def tearDown(self):
        self._rep.cleanup()

    def manifeste(self, depot="editeur/outil", url="{miroir}/{depot}/releases/download/{version}/outil_{arch}.tar.gz",
                  membre="outil", format_=None):
        chemin = self.rep / "outils.toml"
        chemin.write_text(
            "[outils.outil]\n"
            + (f'depot = "{depot}"\n' if depot is not None else "") +
            'version = "v1.0.0"\n'
            f'url = "{url}"\n'
            + (f'membre = "{membre}"\n' if membre is not None else "")
            + (f'format = "{format_}"\n' if format_ is not None else "")
            + 'arch = { amd64 = "x64", arm64 = "arm64" }\n'
        )
        return chemin

    def binaire(self, contenu=b"\x7fELF-faux"):
        """Exécutable publié seul, sans archive, à l'adresse du manifeste binaire."""
        dossier = self.rep / "editeur" / "outil" / "releases" / "download" / "v1.0.0"
        dossier.mkdir(parents=True, exist_ok=True)
        (dossier / "outil_x64").write_bytes(contenu)
        return self.manifeste(url="{miroir}/{depot}/releases/download/{version}/outil_{arch}", membre=None,
                              format_="binaire")

    def test_binaire_ecrit_tel_quel(self):
        manifeste = self.binaire()
        dest = self.rep / "dest"
        code, sortie, erreur = self.lancer(manifeste, "outil", "amd64", str(dest))
        self.assertEqual(code, 0, erreur)
        self.assertEqual(dest.read_bytes(), b"\x7fELF-faux")
        self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o755)
        self.assertIn("sha256 " + hashlib.sha256(b"\x7fELF-faux").hexdigest(), sortie)
        self.assertIn(", fichier ", sortie)

    def test_binaire_page_html_refusee(self):
        """Une page de connexion servie avec le code 200 n'est pas un exécutable."""
        for contenu in (b"<html>Sign in</html>", b"", b"\x7fEL", b"#!/bin/sh\n"):
            with self.subTest(contenu=contenu):
                code, _, erreur = self.lancer(self.binaire(contenu), "outil", "amd64", str(self.rep / "dest"))
                self.assertEqual(code, 1)
                self.assertIn("pas un exécutable Linux (ELF)", erreur)
                self.assertFalse((self.rep / "dest").exists())

    def test_telechargement_coupe_refuse(self):
        """La connexion se ferme avant la fin annoncée par Content-Length."""
        class Coupe(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "1000")
                self.end_headers()
                self.wfile.write(b"\x7fELF" + b"x" * 96)

            def log_message(self, *args):
                pass
        with serveur(Coupe) as adresse, self.assertRaisesRegex(telecharger.ErreurManifeste, "100 octets reçus sur 1000"):
            telecharger.telecharger(f"{adresse}/outil", None, self.rep / "dest")
        self.assertFalse((self.rep / "dest").exists())

    def test_binaire_trop_gros_refuse(self):
        manifeste = self.binaire()
        with mock.patch.object(telecharger, "TAILLE_MAX", 5):
            code, _, erreur = self.lancer(manifeste, "outil", "amd64", str(self.rep / "dest"))
        self.assertEqual(code, 1)
        self.assertIn("de plus de", erreur)
        self.assertFalse((self.rep / "dest").exists())

    def test_membre_selon_l_architecture(self):
        archive(self.rep, "linux-x64/outil")
        code, _, erreur = self.lancer(self.manifeste(membre="linux-{arch}/outil"), "outil", "amd64", str(self.rep / "dest"))
        self.assertEqual(code, 0, erreur)
        self.assertEqual((self.rep / "dest").read_bytes(), b"#!/bin/sh\necho outil\n")

    def test_membre_mal_forme(self):
        for membre in ("linux-{version}/outil", "../{arch}/outil", "/usr/bin/outil", "linux-{arch/outil"):
            with self.subTest(membre=membre):
                code, _, erreur = self.lancer(self.manifeste(membre=membre), "verifier")
                self.assertEqual(code, 1)
                self.assertIn("outils.outil : membre de l'archive mal formé", erreur)

    def test_outil_sans_depot(self):
        """Un outil qui n'est pas publié sur GitHub vient de son propre miroir, jamais d'une adresse directe."""
        sain = "{miroir}/outil-{version}-{arch}.tar.gz"
        code, _, erreur = self.lancer(self.manifeste(depot=None, url=sain), "verifier")
        self.assertEqual(code, 0, erreur)
        for url, message in (("https://get.example.com/outil-{version}-{arch}.tar.gz", "doit commencer par {miroir}/"),
                             ("{miroir}/outil-{arch}.tar.gz", "doit contenir {arch}, et {version}"),
                             ("{miroir}/{depot}/outil-{version}-{arch}.tar.gz", "sans dépôt")):
            with self.subTest(url=url):
                code, _, erreur = self.lancer(self.manifeste(depot=None, url=url), "verifier")
                self.assertEqual(code, 1)
                self.assertIn(message, erreur)

    def test_format_inconnu_refuse(self):
        code, _, erreur = self.lancer(self.manifeste(format_="zip"), "verifier")
        self.assertEqual(code, 1)
        self.assertIn("outils.outil : format inconnu (tar.gz ou binaire)", erreur)

    def test_binaire_sans_membre(self):
        code, _, erreur = self.lancer(self.manifeste(format_="binaire"), "verifier")
        self.assertEqual(code, 1)
        self.assertIn("outils.outil : un binaire n'a pas de membre", erreur)
        code, _, erreur = self.lancer(self.manifeste(membre=None), "verifier")
        self.assertEqual(code, 1)
        self.assertIn("outils.outil : membre de l'archive absent", erreur)
        code, _, erreur = self.lancer(self.manifeste(format_="tar.gz"), "verifier")
        self.assertEqual(code, 0, erreur)

    def lancer(self, manifeste, *args, miroir=True):
        sortie, erreur = io.StringIO(), io.StringIO()
        options = ["--miroir", self.rep.as_uri()] if miroir else []
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(erreur):
            try:
                code = telecharger.main([*args, "--manifeste", str(manifeste), *options])
            except SystemExit as e:
                code = e.code
        return code, sortie.getvalue(), erreur.getvalue()

    def test_extraction(self):
        somme = hashlib.sha256(archive(self.rep, "outil", arch="arm64").read_bytes()).hexdigest()
        dest = self.rep / "outil"
        code, sortie, erreur = self.lancer(self.manifeste(), "outil", "arm64", str(dest))
        self.assertEqual(code, 0, erreur)
        self.assertEqual(dest.read_bytes(), b"#!/bin/sh\necho outil\n")
        self.assertTrue(os.access(dest, os.X_OK))
        self.assertIn(f"sha256 {somme}", sortie)  # la somme reçue reste dans le journal de construction

    def test_membre_absent_ou_lien(self):
        for nom, lien in (("autre", False), ("outil", True)):
            with self.subTest(nom=nom, lien=lien):
                archive(self.rep, nom, lien=lien)
                code, _, _ = self.lancer(self.manifeste(), "outil", "amd64", str(self.rep / "dest"))
                self.assertEqual(code, 1)
                self.assertFalse((self.rep / "dest").exists())

    def manifeste_regles(self, **champs):
        chemin = self.manifeste()
        table = {"depot": "editeur/regles", "commit": "a" * 40, "url": "{miroir}/{depot}/archive/{commit}.tar.gz", "nombre": 3, **champs}
        chemin.write_text(chemin.read_text() + "\n[regles.opengrep]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in table.items() if v is not None))
        return chemin

    def test_regles_telechargees(self):
        dossier = self.rep / "editeur" / "regles" / "archive"
        dossier.mkdir(parents=True)
        (dossier / f"{'a' * 40}.tar.gz").write_bytes(b"\x1f\x8bcontenu")
        dest = self.rep / "regles.tar.gz"
        code, sortie, erreur = self.lancer(self.manifeste_regles(), "regles", str(dest))
        self.assertEqual(code, 0, erreur)
        self.assertEqual(dest.read_bytes(), b"\x1f\x8bcontenu")
        self.assertEqual(dest.stat().st_mode & 0o111, 0)  # une donnée, pas un exécutable
        self.assertIn("sha256 " + hashlib.sha256(b"\x1f\x8bcontenu").hexdigest(), sortie)

    def test_archive_recue_n_est_pas_gzip(self):
        dossier = self.rep / "editeur" / "regles" / "archive"
        dossier.mkdir(parents=True)
        (dossier / f"{'a' * 40}.tar.gz").write_bytes(b"<html>Sign in</html>")
        code, _, erreur = self.lancer(self.manifeste_regles(), "regles", str(self.rep / "dest"))
        self.assertEqual(code, 1)
        self.assertIn("n'est pas une archive gzip", erreur)
        self.assertFalse((self.rep / "dest").exists())

    def test_regles_mal_decrites(self):
        for champs, attendu in (({"depot": "x"}, "dépôt GitHub"), ({"commit": "main"}, "commit"), ({"nombre": "456"}, "nombre"),
                                ({"nombre": None}, "nombre"), ({"url": "https://ailleurs.example/{commit}"}, "l'URL"),
                                ({"url": "{miroir}/{depot}/archive/main.tar.gz"}, "l'URL")):
            with self.subTest(champs=champs):
                code, _, erreur = self.lancer(self.manifeste_regles(**champs), "verifier")
                self.assertEqual(code, 1)
                self.assertIn("regles.opengrep", erreur)
                self.assertIn(attendu, erreur)
        self.assertEqual(self.lancer(self.manifeste(), "regles", str(self.rep / "dest"))[0], 1)  # table absente

    def test_depot_obligatoire(self):
        code, _, erreur = self.lancer(self.manifeste(depot=""), "verifier")
        self.assertEqual(code, 1)
        self.assertIn("outils.outil : dépôt GitHub", erreur)

    def test_adresse_dans_le_dossier_de_l_outil(self):
        """Sans somme (décision 18), l'adresse est le seul garde-fou : elle doit passer par le
        miroir et par le dossier de l'outil que Renovate suit."""
        for url in ("https://ailleurs.example/{miroir}/{depot}/{version}/{arch}.tgz",
                    "{miroir}/autre/outil/releases/download/{version}/outil_{arch}.tar.gz",
                    "{miroir}/{depot}/../../autre/{version}/outil_{arch}.tar.gz"):
            with self.subTest(url=url):
                code, _, erreur = self.lancer(self.manifeste(url=url), "verifier")
                self.assertEqual(code, 1)
                self.assertIn("outils.outil : l'URL", erreur)

    def test_manifeste_mal_forme_sans_trace(self):
        for contenu, attendu in (
            ('[outils]\noutil = "v1"\n', "doit être une table"),
            ('[outils.outil]\ndepot = "e/o"\nversion = "v1"\nmembre = "o"\narch = { amd64 = "a", arm64 = "b" }\n'
             'url = "{miroir}/{depot}/{version}/{plateforme}/{arch}"\n', "ne peut contenir que"),
            ('[outils.outil]\ndepot = "e/o"\nversion = "v1"\nmembre = "o"\narch = "x64"\n'
             'url = "{miroir}/{depot}/{version}/{arch}"\n', "architecture amd64"),
        ):
            with self.subTest(attendu=attendu):
                chemin = self.rep / "mal.toml"
                chemin.write_text(contenu)
                for args in (("verifier",), ("outil", "amd64", str(self.rep / "dest"))):
                    code, _, erreur = self.lancer(chemin, *args)
                    self.assertEqual(code, 1)
                    self.assertIn(attendu, erreur)
                    self.assertNotIn("Traceback", erreur)

    def test_miroir_obligatoire(self):
        archive(self.rep, "outil")
        code, _, erreur = self.lancer(self.manifeste(), "outil", "amd64", str(self.rep / "dest"), miroir=False)
        self.assertEqual(code, 2)
        self.assertIn("--miroir", erreur)
        self.assertFalse((self.rep / "dest").exists())

    def test_outil_inconnu(self):
        code, _, erreur = self.lancer(self.manifeste(), "inconnu", "amd64", str(self.rep / "dest"))
        self.assertEqual(code, 1)
        self.assertIn("absent du manifeste", erreur)


if __name__ == "__main__":
    unittest.main()
