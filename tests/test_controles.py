"""Tests des contrôles déterministes : script controles.py, manifeste d'exécution, image et pipeline.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

Betterleaks n'est pas installé dans l'environnement de développement : les conversions
sont testées sur des sorties construites selon le format JSON de Betterleaks 1.x (celui de
gitleaks), et l'orchestration avec un faux Betterleaks qui note ce qu'il reçoit.
"""

import base64
import contextlib
import hashlib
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
import tomllib
import unittest
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import constats  # noqa: E402
import controles  # noqa: E402
import raton_formats  # noqa: E402

FICHE = RACINE / "corpus" / "notes-de-frais" / "qualification.yaml"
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


class TestAnalyser(DepotTemporaire):
    def setUp(self):
        super().setUp()
        self.bin = self.rep / "bin"
        self.bin.mkdir()
        self.journal = self.rep / "journal.jsonl"
        self.sortie = self.rep / "revue"
        self._env = dict(os.environ)
        os.environ["PATH"] = f"{self.bin}{os.pathsep}{os.environ['PATH']}"
        os.environ["CI_JOB_TOKEN"] = "jeton-du-job-a-ne-pas-transmettre"

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        super().tearDown()

    def installer_faux(self, echec=False):
        exe = self.bin / "betterleaks"
        exe.write_text(FAUX_BETTERLEAKS.format(journal=str(self.journal), arbre=sortie_arbre(),
                                            historique=sortie_historique(self.premier, self.second), echec=echec))
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)

    def appels(self):
        return [json.loads(l) for l in self.journal.read_text().splitlines()]

    def analyser(self, **kw):
        return controles.analyser(self.depot, self.second, FICHE, self.sortie, **kw)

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
            [(c["controle"], c["statut"]) for c in m["controles"][1:]],
            [("chaine_approvisionnement", "non_outille"), ("sast", "non_outille"),
             ("identite_acces", "non_outille"), ("palier_kubernetes", "non_outille")],
        )
        self.assertEqual(m["fiche"]["palier"], 3)
        rapport = raton_formats.charger(self.sortie / secrets["rapport"])
        self.assertEqual(constats.valider_document(rapport)[1], [])
        self.assertEqual(raton_formats.charger(self.sortie / "execution.yaml"), m)

    def test_rien_de_secret_dans_la_sortie(self):
        self.installer_faux()
        self.analyser()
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
        self.assertFalse((self.sortie / "rapports").exists())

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
        bases = self.rep / "bases" / "trivy" / "db"
        bases.mkdir(parents=True)
        (bases / "trivy.db").write_bytes(b"base")
        (bases / "metadata.json").write_text('{"Version": 2, "UpdatedAt": "2026-11-13T06:12:34.5Z"}')
        self.installer_faux()
        m = self.analyser(bases=self.rep / "bases")
        par_fichier = {b["fichier"]: b for b in m["bases"]}
        self.assertEqual(par_fichier["trivy/db/metadata.json"]["date"], "2026-11-13T06:12:34.5Z")
        self.assertRegex(par_fichier["trivy/db/trivy.db"]["empreinte"], r"^sha256:[0-9a-f]{64}$")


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

    def test_exemple_de_la_doc(self):
        blocs = re.findall(r"```yaml\n(format: raton/execution/v0\n.*?)```", DOC.read_text(encoding="utf-8"), re.S)
        self.assertEqual(len(blocs), 1)
        exemple = raton_formats.dates_en_texte(yaml.safe_load(blocs[0]))
        self.assertEqual(controles.valider_execution(exemple), [])
        self.assertEqual(exemple["fiche"]["empreinte"], controles._empreinte(FICHE))


class TestInventaire(unittest.TestCase):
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

    def test_image_lit_le_manifeste(self):
        self.assertRegex(self.dockerfile, r"ARG IMAGE_PYTHON=\S+@sha256:[0-9a-f]{64}")
        boucle = re.search(r"for outil in ([a-z ]+); do", self.dockerfile).group(1).split()
        self.assertEqual(sorted(boucle), sorted(self.manifeste["outils"]))
        self.assertIn("telecharger.py verifier", self.dockerfile)
        sommes = re.findall(r"[0-9a-f]{64}", self.dockerfile)
        self.assertEqual(len(sommes), 1)  # le digest de l'image de base
        self.assertIn("--require-hashes", self.dockerfile)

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

    def test_entrees_du_script_contraintes(self):
        """Une entrée insérée dans une ligne de commande a une expression qui n'y laisse
        passer ni guillemet ni substitution."""
        texte = COMPOSANT.read_text(encoding="utf-8")
        spec, jobs = yaml.safe_load_all(texte)
        entrees = spec["spec"]["inputs"]
        scripts = "\n".join(l for job in jobs.values() if isinstance(job, dict) for l in job.get("script", []))
        dans_le_shell = set(re.findall(r"\$\[\[ inputs\.([a-z_]+) \]\]", scripts))
        self.assertEqual(dans_le_shell, {"base_trivy"})
        for nom in dans_le_shell:
            # GitLab évalue l'expression avec RE2, où $ est la fin du texte : \Z en Python.
            regex = re.sub(r"\$$", r"\\Z", entrees[nom]["regex"])
            for valeur in ("jfrog.example.com/ghcr/aquasecurity/trivy-db:2", "jfrog.example.com:8443/ghcr/trivy-db",
                           "jfrog.example.com/ghcr/trivy-db@sha256:" + "a" * 64):
                self.assertRegex(valeur, regex)
            for valeur in ('x" ; curl https://ailleurs ; "', "jfrog.example.com/$(id)", "jfrog.example.com/`id`",
                           "jfrog.example.com/a b", "jfrog.example.com", "jfrog.example.com/db\n"):
                self.assertNotRegex(valeur, regex)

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
        (gestionnaire,) = config["customManagers"]
        self.assertTrue(any(re.search(m.strip("/"), "ci/outils.toml") for m in gestionnaire["managerFilePatterns"]))
        self.assertEqual(gestionnaire["datasourceTemplate"], "artifactory")  # dossiers de versions de JFrog, avec leur date
        # Renovate écrit les groupes nommés (?<nom>…), Python (?P<nom>…).
        motif = re.compile(gestionnaire["matchStrings"][0].replace("(?<", "(?P<"))
        trouves = {m["depName"]: m["currentValue"] for m in motif.finditer(MANIFESTE_OUTILS.read_text(encoding="utf-8"))}
        self.assertEqual(trouves, {e["depot"]: e["version"] for e in self.manifeste["outils"].values()})
        # Renovate liste le dossier où la construction prend les archives.
        miroir = re.search(r"^ARG MIROIR_GITHUB=(\S+)$", self.dockerfile, re.M).group(1)
        self.assertEqual(gestionnaire["registryUrlTemplate"].rstrip("/"), miroir)
        outil = self.manifeste["outils"]["betterleaks"]
        dossier = gestionnaire["registryUrlTemplate"] + gestionnaire["packageNameTemplate"].replace("{{{depName}}}", outil["depot"])
        self.assertTrue(telecharger.adresse(outil, "amd64", miroir).startswith(dossier + outil["version"] + "/"))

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


class TestTelecharger(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.rep = Path(self._rep.name)

    def tearDown(self):
        self._rep.cleanup()

    def manifeste(self, depot="editeur/outil", url="{miroir}/{depot}/releases/download/{version}/outil_{arch}.tar.gz"):
        chemin = self.rep / "outils.toml"
        chemin.write_text(
            "[outils.outil]\n"
            f'depot = "{depot}"\n'
            'version = "v1.0.0"\n'
            f'url = "{url}"\n'
            'membre = "outil"\n'
            'arch = { amd64 = "x64", arm64 = "arm64" }\n'
        )
        return chemin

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
