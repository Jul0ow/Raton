"""Tests du convertisseur de la sortie JSON d'Opengrep en rapport d'analyse du code.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

Opengrep n'est pas lancé dans l'environnement de développement : on n'y exécute pas de code
téléchargé. Les sorties sont construites selon son format JSON 2.1.0, vérifié sur son code
(semgrep_output_v1.atd) ; le vrai Opengrep est essayé dans GitHub Actions.
"""

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import constats  # noqa: E402
from convertisseur_opengrep import (  # noqa: E402
    ErreurOpengrep, brut_opengrep, erreurs, masquer_extrait, rapport_opengrep,
)

COMMIT = "1" * 40
COPIE = "/travail/copie"
SQL = "raton-fastapi-injection-sql"
SECRET = "raton-configuration-secret-par-defaut"

DEPOT_PY = '''from sqlalchemy import text


class Depot:
    def __init__(self, session):
        self.session = session

    def chercher(self, nom):
        return self.session.execute(text(f"SELECT * FROM fournisseurs WHERE nom = '{nom}'"))
'''
ROUTES_PY = '''@app.get("/fournisseurs")
def chercher(nom: str):
    return Depot(session).chercher(nom)
'''


def place(fichier, ligne, col=1, fin=None, col_fin=200):
    return {"path": f"{COPIE}/{fichier}", "start": {"line": ligne, "col": col, "offset": 0},
            "end": {"line": fin or ligne, "col": col_fin, "offset": 0}}


def resultat(regle=SQL, fichier="app/depot.py", ligne=9, col=1, fin=None, col_fin=200, severite="ERROR",
             message="Une donnée entre dans une requête SQL.", cwe=("CWE-89: SQL Injection",), confiance="MEDIUM",
             titre="Requête SQL construite avec une donnée de l'appelant", variables=None, trajet=None, lignes=""):
    metadata = {"category": "security", "confidence": confiance}
    if cwe is not None:
        metadata["cwe"] = list(cwe) if isinstance(cwe, tuple) else cwe
    if titre:
        metadata["titre"] = titre
    extra = {"message": message, "severity": severite, "metadata": metadata, "lines": lignes, "fingerprint": "f",
             "metavars": {k: {"start": {}, "end": {}, "abstract_content": v} for k, v in (variables or {}).items()}}
    if trajet:
        extra["dataflow_trace"] = trajet
    return {"check_id": regle, **place(fichier, ligne, col, fin, col_fin), "extra": extra}


def etape(kind, fichier, ligne, contenu="", enfants=()):
    p = place(fichier, ligne)
    return {"kind": kind, "location": p, "content": contenu, "children": list(enfants)}


def sortie(*resultats, erreurs=(), lus=("app/depot.py", "app/routes.py")):
    return {"version": "2.1.0", "results": list(resultats), "errors": list(erreurs),
            "paths": {"scanned": [f"{COPIE}/{f}" for f in lus]}}


class Base(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.addCleanup(self._rep.cleanup)
        self.depot = Path(self._rep.name)
        self.ecrire("app/depot.py", DEPOT_PY)
        self.ecrire("app/routes.py", ROUTES_PY)

    def ecrire(self, relatif, contenu):
        chemin = self.depot / relatif
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(contenu, encoding="utf-8")

    def rapport(self, *resultats, sortie_=None, **options):
        r = rapport_opengrep(self.depot, COMMIT, "2.1.0", sortie_ or sortie(*resultats), date="2026-12-26T10:00:00Z",
                             racines=[COPIE], **options)
        format_, trouvees, _ = constats.valider_document(r)
        self.assertEqual((format_, trouvees), ("raton/rapport/v0", []))
        for c in r["constats"]:
            for p in (p for p in c["preuves"] if p["type"] == "code"):
                self.assertEqual(constats._verifier_code(self.depot, p), (True, None), p)
        return r

    def constat(self, *resultats, **options):
        trouves = self.rapport(*resultats, **options)["constats"]
        self.assertEqual(len(trouves), 1)
        return trouves[0]


class TestConstats(Base):
    def test_constat_maison(self):
        trajet = [etape("source_in_call", "app/routes.py", 3, enfants=[etape("source", "app/routes.py", 2, "nom")]),
                  etape("sink", "app/depot.py", 9)]
        c = self.constat(resultat(trajet=trajet))
        self.assertEqual((c["id"], c["categorie"], c["severite"], c["confiance"], c["regle"], c["cwe"], c["titre"]),
                         ("S01", "vulnerabilite", "haute", "moyenne", SQL, "CWE-89",
                          "Requête SQL construite avec une donnée de l'appelant"))
        self.assertEqual(c["preuves"], [{"type": "code", "fichier": "app/depot.py", "lignes": [9, 9], "extrait":
                         "return self.session.execute(text(f\"SELECT * FROM fournisseurs WHERE nom = '{nom}'\"))"}])
        self.assertIn("Une donnée entre dans une requête SQL.", c["description"])
        self.assertIn("app/depot.py:9, depuis app/routes.py:2", c["description"])

    def test_en_tete(self):
        r = self.rapport()
        self.assertEqual((r["controle"], r["producteur"], r["commit"], r["date"], r["constats"]),
                         ("sast", {"type": "outil", "nom": "opengrep", "version": "2.1.0"}, COMMIT,
                          "2026-12-26T10:00:00Z", []))

    def test_un_constat_par_regle(self):
        self.ecrire("app/long.py", "".join(f"executer(requete_{i})\n" for i in range(1, 26)))
        c = self.constat(*[resultat(fichier="app/long.py", ligne=i) for i in range(25, 0, -1)],
                         resultat(fichier="app/long.py", ligne=3))  # le même endroit deux fois
        self.assertEqual([p["lignes"][0] for p in c["preuves"]], list(range(1, 21)))
        self.assertTrue(c["titre"].endswith(" (25 endroits)"), c["titre"])
        self.assertIn("5 autres endroits", c["description"])

    def test_severites_et_confiances(self):
        for donnee, attendue in {"ERROR": "haute", "CRITICAL": "haute", "HIGH": "haute", "WARNING": "moyenne",
                                 "MEDIUM": "moyenne", "INFO": "basse", "LOW": "basse", "AUTRE": "basse"}.items():
            self.assertEqual(self.constat(resultat(severite=donnee))["severite"], attendue, donnee)
        for donnee, attendue in {"HIGH": "elevee", "high": "elevee", "MEDIUM": "moyenne", "LOW": "faible", None: "faible"}.items():
            self.assertEqual(self.constat(resultat(confiance=donnee))["confiance"], attendue, donnee)

    def test_categories(self):
        self.ecrire("app/config.py", 'CLE = os.environ.get("CLE", "abcd")\n')
        for numeros, attendue in {("798", "259", "321"): "secret_expose",
                                  ("285", "287", "306", "862", "863"): "controle_acces",
                                  ("89", "532", "1004"): "vulnerabilite"}.items():
            for n in numeros:
                c = self.constat(resultat(fichier="app/config.py", ligne=1, cwe=(f"CWE-{n}: Titre",)))
                self.assertEqual((c["categorie"], c["cwe"]), (attendue, f"CWE-{n}"))
        self.assertEqual(self.constat(resultat(cwe="CWE-79: Cross-site"))["cwe"], "CWE-79")  # chaîne, non liste
        for absente in (None, "sans numéro", 12, ()):
            c = self.constat(resultat(cwe=absente))
            self.assertEqual((c["categorie"], "cwe" in c), ("vulnerabilite", False))

    def test_regle_publiee(self):
        c = self.constat(resultat("python.requests.security.no-verify", cwe=("CWE-295: Improper Certificate Validation",),
                                  titre="Titre ignoré", message="Certificate verification is disabled.\nDon't do that."))
        self.assertEqual(c["titre"], "Certificat du serveur non vérifié")
        self.assertIn("message d'origine", c["description"])
        self.assertIn("Certificate verification is disabled. Don't do that.", c["description"])
        self.assertEqual(self.constat(resultat("python.a.b", cwe=("CWE-99999: X",)))["titre"], "Faille signalée par Opengrep")

    def test_doublon_maison_publiee(self):
        publiee = "python.sqlalchemy.security.sqlalchemy-execute-raw-query"
        self.assertEqual(self.constat(resultat(), resultat(publiee, ligne=9))["regle"], SQL)
        # Un second endroit, que la règle maison ne voit pas, reste.
        r = self.rapport(resultat(), resultat(publiee, ligne=9), resultat(publiee, ligne=6))
        self.assertEqual([(c["regle"], [p["lignes"] for p in c["preuves"]]) for c in r["constats"]],
                         [(SQL, [[9, 9]]), (publiee, [[6, 6]])])
        # Autre faille au même endroit : deux constats.
        self.assertEqual(len(self.rapport(resultat(), resultat(publiee, cwe=("CWE-327: Crypto",)))["constats"]), 2)
        # Deux numéros pour la même faille : code exécuté.
        eval_ = resultat("raton-fastapi-code-execute", cwe=("CWE-95: Eval Injection",))
        self.assertEqual(len(self.rapport(eval_, resultat("python.eval", cwe=("CWE-94: Code Injection",)))["constats"]), 1)

    def test_ordre(self):
        r = self.rapport(resultat("python.b"), resultat("python.a"), resultat("raton-x", severite="WARNING"),
                         resultat("raton-z", cwe=("CWE-22: Path",)),
                         supplementaires=[{"id": "X", "categorie": "injection_relecteurs", "severite": "basse",
                                           "confiance": "elevee", "titre": "t", "description": "d",
                                           "preuves": [{"type": "code", "fichier": "app/depot.py", "lignes": [1, 1],
                                                        "extrait": "from sqlalchemy"}]}])
        self.assertEqual([(c["id"], c.get("regle")) for c in r["constats"]],
                         [("S01", "raton-z"), ("S02", "raton-x"), ("S03", None)])
        r = self.rapport(resultat("python.b"), resultat("python.a"), resultat("raton-z", cwe=("CWE-22: Path",)))
        self.assertEqual([c["regle"] for c in r["constats"]], ["raton-z", "python.a", "python.b"])


class TestExtraits(Base):
    def test_plage_trop_longue(self):
        self.ecrire("app/long.py", "appel(\n" + "    argument,\n" * 398 + ")\n")
        c = self.constat(resultat(fichier="app/long.py", ligne=1, fin=400))
        self.assertEqual((c["preuves"][0]["lignes"], c["preuves"][0]["extrait"]), ([1, 1], "appel("))

    def test_plage_trop_longue_sans_rien_a_la_premiere_ligne(self):
        self.ecrire("app/x.py", 'session.execute(\n    f"""\n' + "    SELECT nom FROM fournisseur\n" * 25 + '    WHERE nom = {nom}\n    """\n)\n')
        c = self.constat(resultat(fichier="app/x.py", ligne=2, fin=29))
        self.assertEqual((c["preuves"][0]["lignes"], c["preuves"][0]["extrait"]), ([2, 3], 'f"""\nSELECT nom FROM fournisseur'))
        # Rien à citer dans les vingt premières lignes : le constat est déclaré perdu.
        self.ecrire("app/x.py", "\n" * 30)
        self.assertEqual(self.rapport(resultat(fichier="app/x.py", ligne=1, fin=30))["constats"], [])

    def test_endroit_perdu_declare(self):
        """Un endroit que rien ne permet de citer, à côté d'un autre : il ne disparaît pas."""
        r = self.rapport(resultat(), resultat(ligne=500), resultat(fichier="absent.py", ligne=3))
        c, = r["constats"]
        self.assertEqual(len(c["preuves"]), 1)
        self.assertIn("(3 endroits)", c["titre"])
        self.assertIn("2 autres endroits ne sont pas cités.", c["description"])
        motif = f"signalé par {SQL} : endroit introuvable, ou sans rien à citer une fois masqué"
        declares = {n["element"]: n["motif"] for n in r["perimetre"]["non_verifie"]}
        self.assertEqual((declares.get("app/depot.py:500"), declares.get("absent.py:3")), (motif, motif))
        r = self.rapport(resultat(), *(resultat(ligne=500 + i) for i in range(30)))
        self.assertEqual(sum(n["motif"] == motif for n in r["perimetre"]["non_verifie"]), 21)
        self.assertIn({"element": "10 autre(s) endroit(s)", "motif": motif}, r["perimetre"]["non_verifie"])

    def test_plusieurs_lignes(self):
        self.ecrire("app/x.py", "def f():\n    subprocess.run(\n        commande,\n        shell=True,\n    )\n")
        c = self.constat(resultat(fichier="app/x.py", ligne=2, fin=5))
        self.assertEqual((c["preuves"][0]["lignes"], c["preuves"][0]["extrait"]),
                         ([2, 5], "subprocess.run(\n    commande,\n    shell=True,\n)"))

    def test_ligne_geante(self):
        ligne = "var é=1;" * 125_000 + 'fetch(req.query.u,{t:"' + "x9" * 40 + '"});' + "var b=2;" * 125_000
        self.ecrire("web/app.min.js", ligne + "\n")
        debut = time.monotonic()
        c = self.constat(resultat("raton-x", fichier="web/app.min.js", ligne=1, col=1_125_001, col_fin=1_125_030))
        extrait = c["preuves"][0]["extrait"]
        self.assertLessEqual(len(extrait), 300)
        self.assertIn("fetch(req.query.u", extrait)
        self.assertNotIn("x9x9", extrait)
        self.assertLess(time.monotonic() - debut, 20)

    def test_supplementaire_hors_du_format(self):
        bon = {"categorie": "injection_relecteurs", "severite": "basse", "confiance": "elevee", "titre": "t", "description": "d",
               "regle": "raton:suppression:opengrep", "preuves": [{"type": "absence", "attendu": "rien"}]}
        mauvais = {**bon, "preuves": [{"type": "code", "fichier": "c:x.py", "lignes": [1, 1], "extrait": "# nosemgrep"}]}
        r = self.rapport(supplementaires=[mauvais, bon])
        self.assertEqual([c["preuves"][0]["type"] for c in r["constats"]], ["absence"])
        self.assertIn("constat écarté : raton:suppression:opengrep", [n["element"] for n in r["perimetre"]["non_verifie"]])

    def test_ligne_piegee(self):
        for motif in ("\\'", "'\"", "token", "token(", "password=", "***", "`", "://", "(", "password=\\\n", "\n"):
            self.ecrire("web/a.js", motif * (1_000_000 // len(motif)) + "\n")
            masquer_extrait("password=" + motif * (300_000 // len(motif)), False)
            debut = time.monotonic()
            for cwe in ("CWE-89: x", "CWE-798: x"):
                rapport_opengrep(self.depot, COMMIT, "2.1.0", sortie(resultat(fichier="web/a.js", ligne=1, col=500_000, cwe=(cwe,))),
                                 racines=[COPIE])
            self.assertLess(time.monotonic() - debut, 20, motif)

    def test_lignes_comptees_comme_opengrep(self):
        """Python compte un saut de page comme une fin de ligne, Opengrep non."""
        self.ecrire("app/x.py", "a = 1\n\x0c\nb = '\u2028'\neval(donnee)\n")
        p = self.constat(resultat(fichier="app/x.py", ligne=4))["preuves"][0]
        self.assertEqual(p["extrait"], "eval(donnee)")

    def test_endroit_introuvable(self):
        r = self.rapport(resultat(ligne=500), resultat("raton-b", fichier="absent.py", cwe=None))
        self.assertEqual(r["constats"], [])
        self.assertEqual([n["element"] for n in r["perimetre"]["non_verifie"] if "écarté" in n["element"]],
                         ["constat écarté : raton-b", f"constat écarté : {SQL}"])

    def test_chemin_hors_du_depot_ignore(self):
        r = resultat()
        r["path"] = "/etc/passwd"
        rapport = self.rapport(r)
        self.assertEqual(rapport["constats"], [])
        self.assertIn({"element": "1 résultat(s) d'Opengrep", "motif": "chemin hors du dépôt : ignoré(s)"},
                      rapport["perimetre"]["non_verifie"])


class TestMasques(Base):
    def test_secret_masque(self):
        self.ecrire("app/config.py", 'MOT = os.environ.get("BASE_MOT", "Ete2026!")\n')
        c = self.constat(resultat(SECRET, fichier="app/config.py", ligne=1, col=7, col_fin=45, cwe=("CWE-798: x",),
                                  message="La valeur Ete2026! de BASE_MOT est dans le code.",
                                  variables={"$V": '"Ete2026!"', "$NOM": "BASE_MOT"}))
        self.assertEqual(c["preuves"][0]["extrait"], 'MOT = os.environ.get("***", "***")')
        self.assertNotIn("Ete2026", json.dumps(c))

    def test_secret_sans_guillemets(self):
        """Un secret que rien ne délimite : la valeur, à droite du signe égal, est masquée."""
        self.ecrire("app/config.py", "CODE_PIN = 482915\n")
        c = self.constat(resultat("python.pin", fichier="app/config.py", ligne=1, cwe=("CWE-798: x",)))
        self.assertEqual(c["preuves"][0]["extrait"], "CODE_PIN = ***")

    def test_secret_a_cote_d_une_faille(self):
        appels = ['requests.get(url, auth=("admin", "Ete2026!"), verify=False)',
                  'requests.get(url, auth=HTTPBasicAuth("admin", "Ete2026!"), verify=False)',
                  'requests.get(url, password="Ete2026!", verify=False)',
                  "requests.get(url, {'password': 'Ete2026!'}, verify=False)",
                  'connecter(url, "Server=base;Password=Ete2026!;Timeout=3", verify=False)',
                  'requests.get("https://admin:Ete2026!@interne/x", verify=False)',
                  'se_connecter(url) if mot_de_passe == "Ete2026!" else refuser(url)',
                  'requests.get(url, headers={"Authorization": "Basic Ete2026!"}, verify=False)',
                  'requests.get(url, headers={"X-Api-Key": f"Ete2026!{x}"}, verify=False)',
                  "requests.get(url, token=os.environ.get('T') or 'Ete2026!', verify=False)",
                  "requests.get(url, os.getenv('API_TOKEN') or 'Ete2026!', verify=False)",
                  'fetch(url, process.env.API_TOKEN ?? "Ete2026!")',
                  "fetch(url, process.env['API_TOKEN'] || 'Ete2026!')"]
        for appel in appels:
            with self.subTest(appel):
                self.ecrire("app/x.py", f"r = {appel}\n")
                r = resultat("python.verify", fichier="app/x.py", ligne=1, cwe=("CWE-295: x",), lignes=f"r = {appel}",
                             message=f"Found {appel} here", variables={"$A": appel})
                self.assertNotIn("Ete2026", json.dumps(self.rapport(r)))
                self.assertNotIn("Ete2026", json.dumps(brut_opengrep(sortie(r), [COPIE])))

    def test_le_reste_du_code_reste_lisible(self):
        for texte in ("return session.execute(text(f\"SELECT nom FROM fournisseurs WHERE id = {i}\"))",
                      "<div dangerouslySetInnerHTML={{ __html: biographie }} />",
                      "rechercher_fournisseurs_par_nom(fournisseur_demande_par_l_appelant)",
                      "subprocess.run(['ping', '-c', '1', hote], shell=True)"):
            self.assertEqual(masquer_extrait(texte, False), texte)

    def test_masquer_extrait(self):
        for texte, secret, attendu in [
            ('f("a", \'b\')', True, 'f("***", \'***\')'),
            ('f("", x)', True, 'f("", x)'),
            ('f("a\\"b", c)', True, 'f("***", c)'),
            ("f(`a ${b}`)", True, "f(`***`)"),
            ('x = """a\nb"""', True, 'x = """***"""'),
            ('x = "a', True, 'x = "***'),  # chaîne coupée : masquée jusqu'à la fin de la ligne
            ("x = 'a\ny = b", True, "x = '***\ny = b"),
            ('cle = "abcdefghijklmnopqrstu"', False, 'cle = "***"'),
            ("# ancienne : AKIA0123456789ABCDEF", False, "# ancienne : ***"),
            ('password: str = "abc", b="c"', False, 'password: str = "***", b="c"'),
            ('f(password="abc")\ng("d")', False, 'f(password="***")\ng("d")'),
            ('author="Jean"', False, 'author="Jean"'),
            ("/******** titre ********/", False, "/*** titre ***/"),
            ("f(*ab0123456789cdefghi)", False, "f(***)"),  # une étoile collée au masque le rendrait introuvable
        ]:
            with self.subTest(texte):
                obtenu = masquer_extrait(texte, secret)
                self.assertEqual(obtenu, attendu)
                self.assertTrue(constats.extrait_present(obtenu, texte))

    def test_valeur_a_la_ligne_suivante(self):
        for code in ('password:\n    "vT7!k#9z$Q2@mB4&x"', 'password = \\\n    "vT7!k#9z$Q2@mB4&x"',
                     'const password =\n  "vT7!k#9z$Q2@mB4&x";', 'const password = // celui de la base\n  "vT7!k#9z$Q2@mB4&x";',
                     '"password":\r\n    "vT7!k#9z$Q2@mB4&x",', 'password = "un" +\n  "vT7!k#9z$Q2@mB4&x"',
                     'const password = lire()\n  ?? "vT7!k#9z$Q2@mB4&x"', 'password = lire() or \\\n  "vT7!k#9z$Q2@mB4&x"',
                     'const password = test\n  ? lire()\n  : "vT7!k#9z$Q2@mB4&x"'):
            self.assertNotIn("vT7", masquer_extrait(code, False), code)
        # Une instruction finie ne cache pas la suivante.
        self.assertEqual(masquer_extrait('password = lire()\nnom = "Durand"', False), 'password = lire()\nnom = "Durand"')
        self.assertEqual(masquer_extrait('def f(password: str):\n    nom = "Durand"', False), 'def f(password: str):\n    nom = "Durand"')

    def test_message_d_une_ligne_coupee(self):
        """Une ligne trop longue n'est pas gardée : elle ne dit plus si la valeur est un mot de passe."""
        r = resultat(message='Valeur rosebud-bis trouvée', variables={"$X": "'rosebud-bis'"})
        r["extra"]["lignes_coupees"] = True
        self.assertNotIn("rosebud", self.constat(r)["description"])

    def test_beaucoup_de_valeurs(self):
        """Chaque valeur était cherchée à part dans tout le texte."""
        texte = "[" + ", ".join(f'"valeur-{i}"' for i in range(40_000)) + "]"
        r = resultat("publiee", message=f"Voir {texte}", cwe=("CWE-798: x",), variables={"$X": texte}, lignes=texte)
        debut = time.monotonic()
        self.rapport(r)
        self.assertNotIn("valeur-1", json.dumps(brut_opengrep(sortie(r), [COPIE])))
        self.assertLess(time.monotonic() - debut, 5)

    def test_plus_de_dix_masques(self):
        self.ecrire("app/x.py", "liste = [" + ", ".join(f'"v{i}"' for i in range(30)) + "]\n")
        extrait = self.constat(resultat(SECRET, fichier="app/x.py", ligne=1, cwe=("CWE-798: x",)))["preuves"][0]["extrait"]
        self.assertEqual(extrait.count("***"), 10)

    def test_secrets_connus_masques(self):
        self.ecrire("app/x.py", "eval(rosebud-1941, abc)\n")
        c = self.constat(resultat("raton-x", fichier="app/x.py", ligne=1, message="Valeur rosebud-1941, abc."),
                         connus={"rosebud-1941", "abc", ""})
        self.assertEqual(c["preuves"][0]["extrait"], "eval(***, abc)")
        self.assertIn("Valeur ***, abc.", c["description"])
        r = sortie(resultat(variables={"$X": "rosebud-1941"}), erreurs=[
            {"code": 3, "level": "warn", "type": "Syntax error", "message": "près de rosebud-1941", "path": f"{COPIE}/a.py"}])
        self.assertNotIn("rosebud", json.dumps(brut_opengrep(r, [COPIE], {"rosebud-1941"})))
        self.assertNotIn("rosebud", json.dumps(self.rapport(sortie_=r, connus={"rosebud-1941"})))

    def test_brut_sans_secret(self):
        trajet = [etape("source", "app/config.py", 1, 'MOT = "Ete2026!"'), etape("sink", "app/config.py", 1)]
        r = sortie(resultat(SECRET, fichier="app/config.py", ligne=1, cwe=("CWE-798: x",), lignes='MOT = "Ete2026!"',
                            message="Valeur Ete2026! et 'Ete2026!'", variables={"$V": "Ete2026!", "$N": "MOT"}, trajet=trajet))
        r["results"][0]["extra"]["metavars"]["$V"]["propagated_value"] = {"svalue_abstract_content": '"Ete2026!"'}
        r["results"][0]["extra"]["fix"] = 'MOT = "Ete2026!"'
        b = brut_opengrep(r, [COPIE])
        self.assertNotIn("Ete2026", json.dumps(b))
        self.assertNotIn(COPIE, json.dumps(b))
        self.assertEqual((b["version"], b["paths"], b["results"][0]["path"], b["results"][0]["check_id"]),
                         ("2.1.0", {"scanned": ["app/depot.py", "app/routes.py"]}, "app/config.py", SECRET))
        self.assertEqual(b["results"][0]["extra"]["metavars"]["$N"]["abstract_content"], "MOT")
        self.assertEqual(b["results"][0]["extra"]["lines"], 'MOT = "***"')
        self.assertEqual(b["results"][0]["extra"]["dataflow_trace"][0]["location"]["path"], "app/config.py")


def erreur(type_, chemin="app/piege.py", niveau="warn", regle=None, message="détail", **autres):
    e = {"code": 3, "level": niveau, "type": type_, "message": message, **autres}
    if chemin:
        e["path"] = chemin if chemin.startswith("/") else f"{COPIE}/{chemin}"
    if regle:
        e["rule_id"] = regle
    return e


class TestErreurs(unittest.TestCase):
    def erreurs(self, *e):
        return erreurs(sortie(erreurs=e), [COPIE])

    def test_fichier_non_verifie(self):
        syntaxe, interne = "non lu : syntaxe non reconnue", "analyse incomplète : erreur interne d'Opengrep"
        for type_, niveau, motif in [
            ("AST builder error", "error", syntaxe), ("Syntax error", "warn", syntaxe), ("Other syntax error", "warn", syntaxe),
            ("Lexical error", "warn", syntaxe), ("Fatal error", "error", interne), ("Internal matching error", "error", interne),
            ("Out of memory", "warn", "abandonné : mémoire insuffisante"), ("Stack overflow", "warn", "abandonné : code trop imbriqué"),
            ("Too many matches", "warn", "trop de résultats : aucun n'est donné"), ("Nouveau", "warn", "analyse incomplète : Nouveau")]:
            self.assertEqual(self.erreurs(erreur(type_, niveau=niveau)), ([], [("app/piege.py", motif)]), type_)
        self.assertEqual(self.erreurs(erreur(["PartialParsing", [{"path": "x"}]])), ([], [("app/piege.py", "lu en partie : syntaxe non reconnue")]))

    def test_delais(self):
        t = [erreur("Timeout", regle=f"r{i}") for i in range(3)]
        self.assertEqual(self.erreurs(t[0], t[0]), ([], [("app/piege.py", "délai dépassé : 1 règle(s) non appliquée(s)")]))
        self.assertEqual(self.erreurs(*t), ([], [("app/piege.py", "abandonné : délai dépassé par trois règles")]))

    def test_un_motif_par_fichier(self):
        self.assertEqual(self.erreurs(erreur("Syntax error"), erreur("Syntax error"), erreur("Syntax error", "b.py")),
                         ([], [("app/piege.py", "non lu : syntaxe non reconnue"), ("b.py", "non lu : syntaxe non reconnue")]))

    def test_erreurs_graves(self):
        for type_ in ("Rule parse error", ["PatternParseError", ["rules"]], "Pattern parse error", "Invalid YAML",
                      "Missing config", "InvalidRuleSchemaError", "UnknownLanguageError", "Missing plugin",
                      ["IncompatibleRule", {}], "Incompatible rule"):
            graves, non_verifies = self.erreurs(erreur(type_, niveau="warn", regle="raton-x", message="motif\ninvalide"))
            self.assertEqual((len(graves), non_verifies), (1, []), type_)
            self.assertIn("raton-x", graves[0])
            self.assertIn("motif invalide", graves[0])
        # Une erreur grave qui ne désigne aucun fichier de l'application.
        for chemin in (None, "/opt/raton/regles/opengrep-publiees.yaml", "/etc/passwd"):
            graves, non_verifies = self.erreurs(erreur("Fatal error", chemin, "error"))
            self.assertEqual((len(graves), non_verifies), (1, []), chemin)

    def test_analyse_entre_fichiers(self):
        suivi = "suivi d'une donnée d'un fichier à l'autre"
        # Une règle arrêtée par --interfile-timeout ou par la mémoire : l'erreur ne désigne aucun fichier.
        for type_, motif in (("Timeout", "délai dépassé"), ("Out of memory", "mémoire insuffisante"), ("Stack overflow", "code trop imbriqué")):
            self.assertEqual(self.erreurs(erreur(type_, None, regle="raton-x")), ([], [(suivi, f"{motif} : règle raton-x non appliquée")]))
        for type_ in ("Timeout during interfile analysis", "OOM during interfile analysis"):
            self.assertEqual(self.erreurs(erreur(type_, None, "error"))[0], [], type_)
            self.assertEqual([f for f, _ in self.erreurs(erreur(type_, None, "error"))[1]], [suivi], type_)
        graves, non_verifies = self.erreurs(erreur(
            "SemgrepWarning", None, message=f"2 Python targets under {COPIE} absent from the interfile graph: {COPIE}/tests/a.py"))
        self.assertEqual(graves, [])
        self.assertEqual(non_verifies[0][0], suivi)
        self.assertIn("2 Python targets", non_verifies[0][1])
        self.assertNotIn(COPIE, non_verifies[0][1])

    def test_message_sans_secret(self):
        graves, _ = self.erreurs(erreur("Fatal error", None, "error", message='près de password="Ete2026!"'))
        self.assertNotIn("Ete2026", graves[0])


class TestPerimetre(Base):
    def perimetre(self, *lus, **options):
        return self.rapport(sortie_=sortie(lus=lus), **options)["perimetre"]

    def test_langages(self):
        self.assertEqual(self.perimetre("a.py", "b.pyi", "README.md", "../x.py")["verifie"],
                         ["code Python : règles publiées et règles de Raton, 2 fichier(s) lu(s)"])
        self.assertEqual(self.perimetre("a.py", "b.mjs", "c.TSX")["verifie"],
                         ["code Python, JavaScript et TypeScript : règles publiées et règles de Raton, 3 fichier(s) lu(s)"])
        self.assertEqual(self.perimetre("README.md")["verifie"], ["aucun fichier de code à analyser"])

    def test_langages_partiels(self):
        p = self.perimetre("a.py", "src/A.java", "src/B.java", "m.go")
        self.assertEqual(p["verifie"], ["code Python : règles publiées et règles de Raton, 1 fichier(s) lu(s)",
                                        "code Java et Go : règles publiées seulement, 3 fichier(s) lu(s)"])
        for langage in ("Java", "Go"):
            n = next(n for n in p["non_verifie"] if n["element"] == f"code {langage}")
            self.assertIn("vérifié en partie : règles publiées seulement", n["motif"])

    def test_elements_fixes(self):
        elements = [n["element"] for n in self.perimetre("a.py", non_verifies=[("b.py", "non lu")])["non_verifie"]]
        self.assertEqual(elements, ["failles de logique métier et d'autorisation propres à l'application",
                                    "règles publiées de faible confiance", "contenu des dépendances installées", "b.py"])

    def test_erreurs_declarees(self):
        r = self.rapport(sortie_=sortie(erreurs=[erreur("Syntax error")]))
        self.assertIn({"element": "app/piege.py", "motif": "non lu : syntaxe non reconnue"}, r["perimetre"]["non_verifie"])

    def test_sortie_inattendue(self):
        bonne = sortie(resultat())
        sans_regle = json.loads(json.dumps(bonne))
        del sans_regle["results"][0]["check_id"]
        ligne = json.loads(json.dumps(bonne))
        ligne["results"][0]["start"] = {"line": "9"}
        for s in ([], {}, None, {**bonne, "results": {}}, {**bonne, "results": [1]}, {**bonne, "errors": None},
                  {**bonne, "paths": []}, {**bonne, "paths": {}}, {**bonne, "paths": {"scanned": [1]}}, sans_regle, ligne):
            with self.assertRaises(ErreurOpengrep, msg=str(s)[:80]):
                rapport_opengrep(self.depot, COMMIT, "2.1.0", s, racines=[COPIE])
        for s in ([], {}):
            with self.assertRaises(ErreurOpengrep):
                brut_opengrep(s, [COPIE])
            with self.assertRaises(ErreurOpengrep):
                erreurs(s, [COPIE])


if __name__ == "__main__":
    unittest.main()
