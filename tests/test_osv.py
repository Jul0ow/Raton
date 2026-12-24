"""Tests d'osv-scanner : bases d'OSV (téléchargement, contrôle, date) et convertisseur de sa
sortie JSON en rapport de la chaîne d'approvisionnement.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

osv-scanner n'est pas installé dans l'environnement de développement : on n'y exécute pas de
code téléchargé. Les sorties sont construites selon le format JSON d'osv-scanner 2.7.1, vérifié
sur son code (pkg/models/results.go), et les bases selon l'export d'OSV
(<écosystème>/all.zip : une fiche <ID>.json par signalement).
"""

import contextlib
import http.server
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import bases_osv  # noqa: E402
import constats  # noqa: E402
import controles  # noqa: E402
import convertisseur_osv  # noqa: E402
from convertisseur_osv import ErreurOsv, brut_osv, rapport_osv  # noqa: E402

COMMIT = "1" * 40

FICHE_MAL = {"id": "MAL-2025-41336", "modified": "2025-08-25T07:32:50Z"}
FICHE_GHSA = {"id": "GHSA-f82v-jwr5-mffw", "modified": "2026-12-16T08:30:02.532232294Z"}


def archive(rep, fiches, nom="all.zip"):
    """Écrit une base au format de l'export d'OSV : {nom de l'entrée: fiche ou octets}."""
    rep = Path(rep)
    rep.mkdir(parents=True, exist_ok=True)
    chemin = rep / nom
    with zipfile.ZipFile(chemin, "w", zipfile.ZIP_DEFLATED) as z:
        for entree, contenu in fiches.items():
            z.writestr(entree, contenu if isinstance(contenu, bytes) else json.dumps(contenu))
    return chemin


class RepTemporaire(unittest.TestCase):
    def setUp(self):
        self._rep = tempfile.TemporaryDirectory()
        self.rep = Path(self._rep.name)

    def tearDown(self):
        self._rep.cleanup()


class TestBasesOsv(RepTemporaire):
    def test_date_de_la_fiche_la_plus_recente(self):
        z = archive(self.rep, {"MAL-2025-41336.json": FICHE_MAL, "GHSA-f82v-jwr5-mffw.json": FICHE_GHSA,
                               "LISEZMOI.txt": b"ignore"})
        self.assertEqual(bases_osv.date_base(z), "2026-12-16T08:30:02.532232294Z")

    def test_date_comparee_comme_un_instant(self):
        """Une fraction de seconde rend la date plus récente, même si le texte trie autrement."""
        z = archive(self.rep, {"a.json": {"modified": "2026-12-16T08:30:02Z"},
                               "b.json": {"modified": "2026-12-16T08:30:02.5Z"}})
        self.assertEqual(bases_osv.date_base(z), "2026-12-16T08:30:02.5Z")

    def test_archive_tronquee_refusee(self):
        z = archive(self.rep, {"MAL-2025-41336.json": FICHE_MAL})
        z.write_bytes(z.read_bytes()[:100])
        with self.assertRaises(bases_osv.ErreurBaseOsv):
            bases_osv.date_base(z)

    def test_fiche_trop_grande_refusee(self):
        z = archive(self.rep, {"MAL-2025-41336.json": FICHE_MAL})
        with mock.patch.object(bases_osv, "FICHE_MAX", 10), self.assertRaises(bases_osv.ErreurBaseOsv):
            bases_osv.date_base(z)

    def test_trop_de_fiches_refusee(self):
        z = archive(self.rep, {"a.json": FICHE_MAL, "b.json": FICHE_GHSA})
        with mock.patch.object(bases_osv, "FICHES_MAX", 1), self.assertRaises(bases_osv.ErreurBaseOsv):
            bases_osv.date_base(z)

    def test_total_decompresse_borne(self):
        z = archive(self.rep, {"a.json": FICHE_MAL, "b.json": FICHE_GHSA})
        with mock.patch.object(bases_osv, "TOTAL_DECOMPRESSE_MAX", 60), self.assertRaises(bases_osv.ErreurBaseOsv):
            bases_osv.date_base(z)

    def test_fiche_json_invalide_refusee(self):
        z = archive(self.rep, {"MAL-2025-41336.json": FICHE_MAL, "MAL-2025-1.json": b"{"})
        with self.assertRaises(bases_osv.ErreurBaseOsv):
            bases_osv.date_base(z)

    def test_sans_date_refusee(self):
        for fiches in ({"MAL-2025-41336.json": {"id": "MAL-2025-41336"}},
                       {"MAL-2025-41336.json": {"modified": "hier"}}, {}):
            with self.subTest(fiches=fiches):
                z = archive(self.rep, fiches)
                with self.assertRaises(bases_osv.ErreurBaseOsv):
                    bases_osv.date_base(z)

    def test_pas_un_zip(self):
        chemin = self.rep / "all.zip"
        chemin.write_bytes(b"pas une archive")
        with self.assertRaises(bases_osv.ErreurBaseOsv):
            bases_osv.date_base(chemin)
        with self.assertRaises(bases_osv.ErreurBaseOsv):
            bases_osv.date_base(self.rep / "absente.zip")

    def miroir(self, pypi_tronquee=False):
        miroir = self.rep / "miroir"
        archive(miroir / "npm", {"MAL-2025-41336.json": FICHE_MAL})
        pypi = archive(miroir / "PyPI", {"GHSA-f82v-jwr5-mffw.json": FICHE_GHSA})
        if pypi_tronquee:
            pypi.write_bytes(pypi.read_bytes()[:100])
        return miroir.as_uri()

    def test_chemin_base(self):
        self.assertEqual(bases_osv.chemin_base(Path("bases/osv"), "PyPI"), Path("bases/osv/osv-scalibr/PyPI/all.zip"))
        self.assertEqual(bases_osv.ECOSYSTEMES_OSV, ("npm", "PyPI"))

    def test_telecharger_depuis_le_miroir(self):
        res = bases_osv.telecharger(self.miroir(), self.rep / "osv")
        self.assertEqual([(p.relative_to(self.rep).as_posix(), d) for p, d in res],
                         [("osv/osv-scalibr/npm/all.zip", "2025-08-25T07:32:50Z"),
                          ("osv/osv-scalibr/PyPI/all.zip", "2026-12-16T08:30:02.532232294Z")])
        self.assertEqual(sorted(p.name for p in (self.rep / "osv").rglob("*") if p.is_file()), ["all.zip", "all.zip"])

    def test_telecharger_refuse_une_base_invalide(self):
        with self.assertRaises(bases_osv.ErreurBaseOsv):
            bases_osv.telecharger(self.miroir(pypi_tronquee=True), self.rep / "osv")
        dossier = self.rep / "osv" / "osv-scalibr" / "PyPI"
        self.assertEqual(list(dossier.iterdir()) if dossier.exists() else [], [])

    def test_telecharger_base_trop_grosse(self):
        with mock.patch.object(bases_osv, "TAILLE_ARCHIVE_MAX", 50), self.assertRaises(bases_osv.ErreurBaseOsv):
            bases_osv.telecharger(self.miroir(), self.rep / "osv")
        self.assertEqual([p for p in (self.rep / "osv").rglob("*") if p.is_file()], [])

    def test_miroir_en_https(self):
        for miroir in ("http://jfrog.example.com/osv", "jfrog.example.com/osv", ""):
            with self.subTest(miroir=miroir), self.assertRaises(bases_osv.ErreurBaseOsv):
                bases_osv.telecharger(miroir, self.rep / "osv")

    @contextlib.contextmanager
    def jfrog(self, jeton="jeton-de-lecture"):
        """Faux JFrog local : demande un jeton, puis renvoie vers un stockage sur un autre hôte,
        comme JFrog en SaaS. Donne l'adresse du dépôt et le journal (chemin, Authorization)."""
        journal, contenu = [], archive(self.rep / "stockage", {"MAL-2025-41336.json": FICHE_MAL}).read_bytes()

        class Jfrog(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                recu = self.headers.get("Authorization")
                journal.append((self.path, recu))
                if self.path.startswith("/osv/") and recu != f"Bearer {jeton}":
                    self.send_response(401)
                elif self.path.startswith("/osv/"):
                    self.send_response(302)
                    self.send_header("Location", f"http://localhost:{self.server.server_port}/stockage")
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(contenu)
                    return
                self.end_headers()

            def log_message(self, *args):
                pass
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Jfrog)
        fil = threading.Thread(target=s.serve_forever, daemon=True)
        fil.start()
        try:
            with mock.patch.object(bases_osv, "SCHEMAS", ("http://",)):  # https en production seulement
                yield f"http://127.0.0.1:{s.server_port}/osv", journal
        finally:
            s.shutdown()
            s.server_close()
            fil.join()

    def telecharger_osv(self, miroir, **env):
        sortie = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(sortie):
            code = controles.main(["telecharger-osv", "--miroir", miroir, "--sortie", str(self.rep / "osv")])
        return code, sortie.getvalue()

    def test_jeton_de_jfrog(self):
        """Le jeton vient d'une variable du job ; il ne part qu'à l'hôte du miroir, pas à celui
        vers lequel JFrog redirige, et n'est jamais affiché."""
        with self.jfrog() as (miroir, journal):
            code, texte = self.telecharger_osv(miroir, RATON_JETON_JFROG="jeton-de-lecture\n")
        self.assertEqual(code, 0, texte)
        self.assertEqual(journal, [("/osv/npm/all.zip", "Bearer jeton-de-lecture"), ("/stockage", None),
                                   ("/osv/PyPI/all.zip", "Bearer jeton-de-lecture"), ("/stockage", None)])
        self.assertNotIn("jeton-de-lecture", texte)

    def test_jeton_absent_ou_refuse(self):
        with self.jfrog() as (miroir, _):
            for env in ({}, {"RATON_JETON_JFROG": ""}, {"RATON_JETON_JFROG": "mauvais-jeton"}):
                with self.subTest(env=env):
                    code, texte = self.telecharger_osv(miroir, **env)
                    self.assertEqual(code, 2)
                    self.assertIn("HTTP 401", texte)
                    self.assertIn("RATON_JETON_JFROG", texte)
                    self.assertNotIn("mauvais-jeton", texte)
                    self.assertNotIn("Traceback", texte)

    def test_jeton_mal_forme_jamais_affiche(self):
        with self.jfrog() as (miroir, journal):
            for jeton in ("jeton\nX-Autre: 1", "jeton avec espace", "jeton-é"):
                with self.subTest(jeton=jeton):
                    code, texte = self.telecharger_osv(miroir, RATON_JETON_JFROG=jeton)
                    self.assertEqual(code, 2)
                    self.assertNotIn("jeton avec", texte)
                    self.assertNotIn("X-Autre", texte)
        self.assertEqual(journal, [])

    def test_cli_telecharger_osv(self):
        sortie, erreur = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(erreur):
            code = controles.main(["telecharger-osv", "--miroir", self.miroir(), "--sortie", str(self.rep / "osv")])
        self.assertEqual(code, 0, erreur.getvalue())
        self.assertIn("osv-scalibr/npm/all.zip : base OSV du 2025-08-25T07:32:50Z", sortie.getvalue())
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(erreur):
            code = controles.main(["telecharger-osv", "--miroir", self.miroir(pypi_tronquee=True),
                                   "--sortie", str(self.rep / "osv2")])
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", erreur.getvalue())


# --- Sorties d'osv-scanner ------------------------------------------------------------

MAL_TS = {
    "schema_version": "1.7.3",
    "id": "MAL-2025-41336",
    "modified": "2025-08-25T07:32:50Z",
    "published": "2025-08-23T14:05:12Z",
    "summary": "Malicious code in typescript-5.4 (npm)",
    "details": "\n---\n_-= Per source details. Do not edit below this line.=-_\n\n## Source: ossf-package-analysis\n"
               "The package communicates with a domain associated with malicious activity.\n\n"
               "The package executes one or more commands associated with malicious behavior.\n",
    "affected": [{"package": {"ecosystem": "npm", "name": "typescript-5.4"},
                  "ranges": [{"type": "SEMVER", "events": [{"introduced": "99.0.9"}]}],
                  "versions": ["99.0.9"]}],
    "database_specific": {"malicious-packages-origins": [{"source": "ossf-package-analysis",
                                                          "versions": ["99.0.9"]}]},
}
GHSA_NEXT = {
    "id": "GHSA-f82v-jwr5-mffw",
    "aliases": ["CVE-2025-29927"],
    "modified": "2025-09-10T21:49:25Z",
    "summary": "Authorization Bypass in Next.js Middleware",
    "affected": [{"package": {"ecosystem": "npm", "name": "next"},
                  "ranges": [{"type": "SEMVER", "events": [{"introduced": "13.0.0"}, {"fixed": "14.2.25"}]}]}],
    "database_specific": {"severity": "CRITICAL", "cwe_ids": ["CWE-285"]},
}


def signalement(id_, paquet, resume=None, aliases=()):
    s = {"id": id_, "summary": resume or f"Malicious code in {paquet}",
         "affected": [{"package": {"ecosystem": "npm", "name": paquet}}]}
    if aliases:
        s["aliases"] = list(aliases)
    return s


def paquet_osv(nom, version, eco="npm", signalements=(), groupes=None):
    """Entrée de results[].packages[] : le paquet, ses groupes de dépendances, ses résultats."""
    p = {"package": {"name": nom, "version": version, "ecosystem": eco,
                     "purl": f"pkg:{eco.lower()}/{nom}@{version}"}}
    if groupes:
        p["dependency_groups"] = list(groupes)
    if signalements:
        p["vulnerabilities"] = list(signalements)
        p["groups"] = [{"ids": [s["id"]], "aliases": [s["id"], *s.get("aliases", [])], "max_severity": ""}
                       for s in signalements]
    return p


def resultat_osv(chemin, *paquets):
    return {"source": {"path": chemin, "type": "lockfile"}, "packages": list(paquets)}


def sortie_osv(*resultats):
    return {"results": list(resultats), "experimental_config": {"licenses": {"summary": False, "allowlist": None}}}


def lock_npm(versions):
    """package-lock.json valide où `"node_modules/<nom>": {` est à la ligne 3 + 4 × rang."""
    lignes = ["{", '  "packages": {']
    for rang, (nom, version) in enumerate(versions.items()):
        fin = "    }" if rang == len(versions) - 1 else "    },"
        lignes += [f'    "node_modules/{nom}": {{', f'      "version": "{version}"', fin, ""]
    return "\n".join(lignes + ["  }", "}"]) + "\n"


def convertir(sortie, depot=None, **options):
    return rapport_osv(depot or Path("/nulle/part"), COMMIT, "2.7.1", sortie, date="2026-12-16T10:00:00Z", **options)


class TestConversionOsv(RepTemporaire):
    def depot(self, versions=None, **fichiers):
        (self.rep / "package-lock.json").write_text(lock_npm(versions or {"typescript": "5.7.3",
                                                                          "typescript-5.4": "99.0.9"}))
        for nom, texte in fichiers.items():
            (self.rep / nom.replace("__", ".")).write_text(texte)
        return self.rep

    def un_malveillant(self, chemin="package-lock.json", **options):
        return sortie_osv(resultat_osv(chemin, paquet_osv("typescript", "5.7.3"),
                                       paquet_osv("typescript-5.4", "99.0.9", signalements=[MAL_TS], **options)))

    def test_paquet_malveillant(self):
        depot = self.depot()
        r = convertir(self.un_malveillant(), depot)
        c, = r["constats"]
        self.assertEqual((c["id"], c["categorie"], c["severite"], c["confiance"], c["regle"], c["cwe"]),
                         ("O01", "code_malveillant", "haute", "elevee", "MAL-2025-41336", "CWE-506"))
        self.assertEqual(c["preuves"], [{"type": "dependance", "ecosysteme": "npm", "paquet": "typescript-5.4",
                                         "version": "99.0.9", "fichier": "package-lock.json", "ligne": 7}])
        self.assertEqual(c["titre"], "typescript-5.4 99.0.9 : paquet signalé malveillant (MAL-2025-41336)")
        self.assertIn("- MAL-2025-41336 : Malicious code in typescript-5.4 (npm)", c["description"])
        self.assertIn("poste de l'auteur", c["description"])
        self.assertEqual(r["producteur"], {"type": "outil", "nom": "osv-scanner", "version": "2.7.1"})
        self.assertEqual(constats.valider_document(r)[1], [])
        self.assertEqual([s for _, s, _ in constats.verifier(r, depot)], ["verifie"])

    def test_racine_de_la_copie_retiree(self):
        depot = self.depot()
        r = convertir(self.un_malveillant(chemin="/tmp/raton-x/copie/package-lock.json"), depot,
                      racines=["/tmp/raton-x/copie"])
        self.assertEqual(r["constats"][0]["preuves"][0]["fichier"], "package-lock.json")

    def test_failles_ecartees(self):
        depot = self.depot({"next": "14.2.24"})
        r = convertir(sortie_osv(resultat_osv("package-lock.json", paquet_osv("next", "14.2.24",
                                                                              signalements=[GHSA_NEXT]))), depot)
        self.assertEqual(r["constats"], [])
        self.assertIn("GHSA-f82v-jwr5-mffw", json.dumps(brut_osv(sortie_osv(resultat_osv(
            "package-lock.json", paquet_osv("next", "14.2.24", signalements=[GHSA_NEXT]))))))

    def test_alias_mal_retenu(self):
        depot = self.depot({"malin": "1.0.0"})
        s = signalement("GHSA-xxxx-xxxx-xxxx", "malin", aliases=["MAL-2025-1"])
        r = convertir(sortie_osv(resultat_osv("package-lock.json", paquet_osv("malin", "1.0.0", signalements=[s]))),
                      depot)
        c, = r["constats"]
        self.assertEqual((c["regle"], c["categorie"]), ("MAL-2025-1", "code_malveillant"))
        self.assertTrue(convertisseur_osv.malveillant(s))
        self.assertFalse(convertisseur_osv.malveillant(GHSA_NEXT))
        self.assertFalse(convertisseur_osv.malveillant({"id": "GHSA-1", "aliases": "MAL-2025-1"}))

    def test_dev_pas_abaisse(self):
        depot = self.depot()
        r = convertir(self.un_malveillant(groupes=["dev"]), depot)
        self.assertEqual(r["constats"][0]["severite"], "haute")

    def test_meme_paquet_deux_lockfiles(self):
        depot = self.depot()
        (depot / "web").mkdir()
        (depot / "web" / "package-lock.json").write_text(lock_npm({"typescript-5.4": "99.0.9"}))
        sortie = sortie_osv(resultat_osv("web/package-lock.json", paquet_osv("typescript-5.4", "99.0.9",
                                                                             signalements=[MAL_TS])),
                            resultat_osv("package-lock.json", paquet_osv("typescript-5.4", "99.0.9",
                                                                         signalements=[MAL_TS])))
        c, = convertir(sortie, depot)["constats"]
        self.assertEqual([(p["fichier"], p["ligne"]) for p in c["preuves"]],
                         [("package-lock.json", 7), ("web/package-lock.json", 3)])
        self.assertEqual(c["description"].count("- MAL-2025-41336 : "), 1)

    def test_deux_paquets_et_supplementaires(self):
        depot = self.depot({"zeta": "1.0.0", "alpha": "2.0.0"})
        sortie = sortie_osv(resultat_osv("package-lock.json",
                                         paquet_osv("zeta", "1.0.0", signalements=[signalement("MAL-2025-2", "zeta")]),
                                         paquet_osv("alpha", "2.0.0", signalements=[signalement("MAL-2025-3", "alpha")])))
        supplementaire = {"categorie": "injection_relecteurs", "severite": "basse", "confiance": "elevee",
                          "titre": "Le dépôt contient osv-scanner.toml", "description": "x",
                          "regle": "raton:suppression:osv-scanner",
                          "preuves": [{"type": "absence", "attendu": "x", "emplacement": "y"}]}
        r = convertir(sortie, depot, supplementaires=[supplementaire])
        self.assertEqual([(c["id"], c["regle"]) for c in r["constats"]],
                         [("O01", "MAL-2025-3"), ("O02", "MAL-2025-2"), ("O03", "raton:suppression:osv-scanner")])

    def test_chemin_hors_du_depot(self):
        depot = self.depot()
        sortie = sortie_osv(resultat_osv("/etc/passwd", paquet_osv("typescript-5.4", "99.0.9", signalements=[MAL_TS])),
                            resultat_osv("../x/package-lock.json",
                                         paquet_osv("typescript-5.4", "99.0.9", signalements=[MAL_TS])))
        sortie["results"].append(resultat_osv("/etc/autre", paquet_osv("typescript", "5.7.3")))
        r = convertir(sortie, depot)
        c, = r["constats"]  # osv-scanner ne lit que la copie : un signalement n'est jamais écarté pour son chemin
        self.assertEqual(c["preuves"], [{"type": "dependance", "ecosysteme": "npm", "paquet": "typescript-5.4",
                                         "version": "99.0.9"}])
        self.assertIn({"element": "3 résultat(s) d'osv-scanner",
                       "motif": "chemin hors du dépôt : seuls les paquets malveillants en sont repris"},
                      r["perimetre"]["non_verifie"])

    def test_dossier_au_nom_inhabituel(self):
        """`c:` ou `..\\x` sont des noms de dossier valides sous Linux : le paquet malveillant est
        signalé, avec son fichier quand le format des rapports admet ce chemin."""
        for dossier, cite in (("c:", False), ("..\\x", False), ("x\\..\\y", False), ("a\\b", True), ("web", True)):
            with self.subTest(dossier=dossier):
                (self.rep / dossier).mkdir()
                (self.rep / dossier / "package-lock.json").write_text(lock_npm({"typescript-5.4": "99.0.9"}))
                r = convertir(self.un_malveillant(chemin=f"/tmp/raton-x/arbre/{dossier}/package-lock.json"), self.rep,
                              racines=["/tmp/raton-x/arbre"])
                c, = r["constats"]
                self.assertEqual(c["preuves"][0].get("fichier"), f"{dossier}/package-lock.json" if cite else None)
                self.assertEqual(f"Lu par osv-scanner dans : {dossier}/package-lock.json." in c["description"], not cite)
                self.assertFalse([e for e in r["perimetre"]["non_verifie"] if "résultat(s)" in e["element"]])
                self.assertEqual(constats.valider_document(r)[1], [])

    def test_chemin_qui_sort_de_la_racine(self):
        r = convertir(self.un_malveillant(chemin="/tmp/raton-x/arbre/../../etc/x"), self.depot(),
                      racines=["/tmp/raton-x/arbre"])
        self.assertNotIn("fichier", r["constats"][0]["preuves"][0])

    def test_constat_supplementaire_hors_format(self):
        """Un constat bâti sur un chemin que le format refuse est écarté et déclaré : il
        n'invalide pas le rapport, ni les constats sur les paquets malveillants."""
        def demande(fichier):
            return {"categorie": "injection_relecteurs", "severite": "basse", "confiance": "elevee",
                    "titre": "Le dépôt contient osv-scanner.toml", "description": "x",
                    "regle": "raton:suppression:osv-scanner",
                    "preuves": [{"type": "code", "fichier": fichier, "lignes": [1, 1], "extrait": "[[IgnoredVulns]]"}]}
        longs = [demande("x" * 501), demande("..\\x/osv-scanner.toml")]
        r = convertir(self.un_malveillant(), self.depot(), supplementaires=[*longs, demande("osv-scanner.toml")])
        self.assertEqual([c["regle"] for c in r["constats"]], ["MAL-2025-41336", "raton:suppression:osv-scanner"])
        self.assertIn({"element": "2 constats écartés : raton:suppression:osv-scanner",
                       "motif": "valeur venue du dépôt hors du format des rapports"}, r["perimetre"]["non_verifie"])
        self.assertEqual(constats.valider_document(r)[1], [])

    def test_resume_borne_et_masque(self):
        depot = self.depot()
        resume = "voir https://u:motdepasse@h.example/x " + "a" * 5000
        sortie = sortie_osv(resultat_osv("package-lock.json", paquet_osv(
            "typescript-5.4", "99.0.9", signalements=[signalement("MAL-2025-41336", "typescript-5.4", resume)])))
        c, = convertir(sortie, depot)["constats"]
        self.assertLessEqual(len(c["description"]), 2000)
        self.assertNotIn("motdepasse", json.dumps(c))
        self.assertIn("https://***@h.example/x", c["description"])
        self.assertIn("poste de l'auteur", c["description"])
        self.assertNotIn("\n" + "a" * 300, c["description"])

    def test_nombreux_signalements_bornes(self):
        depot = self.depot()
        liste = [signalement(f"MAL-2025-{i:05d}", "typescript-5.4", "x" * 150) for i in range(40)]
        sortie = sortie_osv(resultat_osv("package-lock.json", paquet_osv("typescript-5.4", "99.0.9",
                                                                         signalements=liste)))
        c, = convertir(sortie, depot)["constats"]
        self.assertLessEqual(len(c["description"]), 2000)
        self.assertIn("autre(s) signalement(s)", c["description"])
        self.assertTrue(c["description"].endswith("une partie de la base vise du simple spam."))
        self.assertEqual(c["regle"], "MAL-2025-00000")

    def test_nom_tres_long_borne(self):
        nom = "x" * 3000
        depot = self.depot({nom: "1.0.0"})
        sortie = sortie_osv(resultat_osv("package-lock.json", paquet_osv(
            nom, "1.0.0", signalements=[signalement("MAL-2025-9", nom)])))
        c, = convertir(sortie, depot)["constats"]
        self.assertLessEqual(len(c["description"]), 2000)
        self.assertIn("- MAL-2025-9 : ", c["description"])

    def test_autres_ecosystemes_non_verifies(self):
        depot = self.depot()
        sortie = sortie_osv(resultat_osv("go.sum", *(paquet_osv(f"golang.org/x/m{i}", "v0.1.0", eco="Go")
                                                     for i in range(3))),
                            resultat_osv("package-lock.json", paquet_osv("typescript", "5.7.3")))
        r = convertir(sortie, depot)
        self.assertIn({"element": "3 paquet(s) Go de go.sum", "motif": "aucune base OSV préparée pour cet écosystème"},
                      r["perimetre"]["non_verifie"])
        self.assertFalse([e for e in r["perimetre"]["non_verifie"] if "package-lock.json" in e["element"]])

    def test_autres_ecosystemes_plafonnes(self):
        depot = self.depot()
        sortie = sortie_osv(*(resultat_osv(f"m{i}/go.sum", paquet_osv("x", "v1", eco="Go")) for i in range(25)))
        non_verifie = convertir(sortie, depot)["perimetre"]["non_verifie"]
        self.assertEqual(len([e for e in non_verifie if "go.sum" in e["element"]]), 20)
        self.assertIn({"element": "5 autre(s) fichier(s) d'écosystèmes sans base OSV",
                       "motif": "aucune base OSV préparée pour ces écosystèmes"}, non_verifie)

    def test_ligne_prise_dans_l_inventaire(self):
        depot = self.depot(requirements__txt="flask==3.0.0\nmalin==1.0\n")
        sortie = sortie_osv(resultat_osv("requirements.txt", paquet_osv(
            "malin", "1.0", eco="PyPI", signalements=[signalement("MAL-2025-7", "malin")])))
        r = convertir(sortie, depot)
        self.assertEqual(r["constats"][0]["preuves"], [{"type": "dependance", "ecosysteme": "pypi", "paquet": "malin",
                                                        "version": "1.0", "fichier": "requirements.txt", "ligne": 2}])
        self.assertEqual([s for _, s, _ in constats.verifier(r, depot)], ["verifie"])

    def test_inventaire_en_echec_sans_ligne(self):
        depot = self.depot()
        with mock.patch.object(convertisseur_osv.dependances, "inventorier", side_effect=RuntimeError("illisible")):
            r = convertir(self.un_malveillant(), depot)
        self.assertEqual(r["constats"][0]["preuves"][0]["fichier"], "package-lock.json")
        self.assertNotIn("ligne", r["constats"][0]["preuves"][0])
        self.assertEqual(r["constats"][0]["confiance"], "elevee")  # un lockfile donne toujours la version installée
        self.assertIn({"element": "fichiers de dépendances qu'osv-scanner n'aurait pas lus",
                       "motif": "inventaire de Raton impossible : non recherchés"}, r["perimetre"]["non_verifie"])

    def test_fichier_qui_ne_nomme_pas_le_paquet(self):
        depot = self.depot({"autre": "1.0.0"})
        r = convertir(self.un_malveillant(), depot)
        self.assertEqual(r["constats"][0]["preuves"], [{"type": "dependance", "ecosysteme": "npm",
                                                        "paquet": "typescript-5.4", "version": "99.0.9"}])

    # --- Version installée inconnue -------------------------------------------------

    def malin(self, chemin, version="1.0", eco="PyPI", nom="malin", **champs):
        s = {**signalement("MAL-2025-7", nom), "affected": [{
            "package": {"ecosystem": eco, "name": nom}, "versions": ["1.0"]}], **champs}
        return sortie_osv(resultat_osv(chemin, paquet_osv(nom, version, eco=eco, signalements=[s])))

    TOUTES = [{"package": {"ecosystem": "PyPI", "name": "malin"},
               "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}]}], "versions": ["1.0"]}]

    def test_borne_d_un_requirements(self):
        """osv-scanner lit `malin>=1.0` comme la version 1.0, et `malin` comme n'importe quelle
        version : la version installée est inconnue, rien ne dit que le poste est compromis."""
        for spec, version in ((">=1.0", "1.0"), ("~=1.0", "1.0"), ("<=1.0", "1.0"), ("", ""), (">=1.0,<3", "")):
            with self.subTest(spec=spec):
                depot = self.depot(requirements__txt=f"flask==3.0.0\nmalin{spec}\n")
                r = convertir(self.malin("requirements.txt", version, details="should be considered fully compromised"), depot)
                c, = r["constats"]
                self.assertEqual((c["severite"], c["confiance"], c["regle"]), ("haute", "faible", "MAL-2025-7"))
                self.assertEqual(c["titre"], "malin : version non fixée, et au moins une version signalée malveillante (MAL-2025-7)")
                self.assertEqual(c["preuves"], [{"type": "dependance", "ecosysteme": "pypi", "paquet": "malin",
                                                 "fichier": "requirements.txt", "ligne": 2}])
                self.assertIn("la version installée n'est pas connue", c["description"])
                self.assertIn("Versions signalées : 1.0.", c["description"])
                self.assertNotIn("comme compromis", c["description"])
                self.assertEqual(constats.valider_document(r)[1], [])
                self.assertEqual([s for _, s, _ in constats.verifier(r, depot)], ["verifie"])

    def test_borne_et_toutes_versions_signalees(self):
        """Quand le signalement vise toutes les versions, la contrainte ne change rien."""
        depot = self.depot(requirements__txt="malin>=1.0\n")
        c, = convertir(self.malin("requirements.txt", affected=self.TOUTES), depot)["constats"]
        self.assertEqual((c["confiance"], c["titre"]), ("elevee", "malin : paquet signalé malveillant (MAL-2025-7)"))
        self.assertIn("malin (pypi) figure dans la base OSV des paquets malveillants, pour toutes ses versions.",
                      c["description"])
        self.assertNotIn("version", c["preuves"][0])
        for evenements in ([{"introduced": "0"}, {"fixed": "1.1"}], [{"introduced": "0"}, {"last_affected": "1.0"}],
                           [{"introduced": "1.0"}], []):
            with self.subTest(evenements=evenements):
                borne = [{**self.TOUTES[0], "ranges": [{"type": "ECOSYSTEM", "events": evenements}]}]
                c, = convertir(self.malin("requirements.txt", affected=borne), depot)["constats"]
                self.assertEqual(c["confiance"], "faible")

    def test_version_epinglee_reste_affirmee(self):
        for spec in ("==1.0", "===1.0", " == 1.0 ; python_version > '3.8'", "[extra]==1.0"):
            with self.subTest(spec=spec):
                depot = self.depot(requirements__txt=f"malin{spec}\n")
                c, = convertir(self.malin("requirements.txt"), depot)["constats"]
                self.assertEqual((c["confiance"], c["titre"]),
                                 ("elevee", "malin 1.0 : paquet signalé malveillant (MAL-2025-7)"))
                self.assertIn("malin 1.0 (pypi) figure dans la base OSV", c["description"])

    def test_epinglee_dans_un_fichier_inclus(self):
        """osv-scanner attribue au fichier qui inclut les paquets du fichier inclus par `-r` : la
        preuve cite celui qui nomme le paquet."""
        depot = self.depot(requirements__txt="-r deps/base.txt\n", )
        (depot / "deps").mkdir()
        (depot / "deps" / "base.txt").write_text("-r suite.txt\n")
        for ligne, confiance in (("malin==1.0", "elevee"), ("malin>=1.0", "faible")):
            with self.subTest(ligne=ligne):
                (depot / "deps" / "suite.txt").write_text(f"flask==3.0.0\n{ligne}\n")
                c, = convertir(self.malin("requirements.txt"), depot)["constats"]
                self.assertEqual(c["confiance"], confiance)
                self.assertEqual((c["preuves"][0]["fichier"], c["preuves"][0]["ligne"]), ("deps/suite.txt", 2))

    def test_une_version_exacte_suffit(self):
        """Le même paquet, borné dans un requirements et fixé dans un lockfile : c'est la version
        du lockfile qui est installée."""
        depot = self.depot(requirements__txt="malin>=1.0\n", uv__lock='version = 1\n[[package]]\nname = "malin"\n'
                           'version = "1.0"\nsource = { registry = "https://pypi.org/simple" }\n')
        sortie = self.malin("requirements.txt")
        sortie["results"] += self.malin("uv.lock")["results"]
        c, = convertir(sortie, depot)["constats"]
        self.assertEqual(c["confiance"], "elevee")

    # --- Origine du paquet ----------------------------------------------------------

    def uv(self, source, nom="graphnode", version="1.0.0"):
        return self.depot(uv__lock=f'version = 1\n\n[[package]]\nname = "{nom}"\nversion = "{version}"\nsource = {source}\n')

    def test_paquet_local_homonyme(self):
        """L'application, ou un membre de son espace de travail, n'est pas le paquet du registre
        qui porte son nom."""
        for source in ('{ editable = "." }', '{ editable = "libs/graphnode" }', '{ directory = "libs/graphnode" }',
                       '{ virtual = "libs/graphnode" }'):
            with self.subTest(source=source):
                r = convertir(self.malin("uv.lock", "1.0.0", nom="graphnode"), self.uv(source))
                self.assertEqual(r["constats"], [])
                self.assertIn({"element": "graphnode 1.0.0 (uv.lock)", "motif": "paquet local du dépôt, du même nom et de la "
                               "même version qu'un paquet signalé malveillant (MAL-2025-7) : écarté"},
                              r["perimetre"]["non_verifie"])

    def test_paquet_local_autres_lockfiles(self):
        cas = {
            "poetry.lock": '[[package]]\nname = "graphnode"\nversion = "1.0.0"\n[package.source]\ntype = "directory"\n'
                           'url = "libs/graphnode"\n',
            "pylock.toml": 'lock-version = "1.0"\n[[packages]]\nname = "graphnode"\nversion = "1.0.0"\n'
                           'directory = { path = "libs/graphnode" }\n',
            "pnpm-lock.yaml": "lockfileVersion: '9.0'\npackages:\n  graphnode@file:libs/graphnode:\n    version: 1.0.0\n"
                              "    resolution: {directory: libs/graphnode, type: directory}\n",
        }
        for nom, texte in cas.items():
            with self.subTest(nom=nom):
                (self.rep / nom).write_text(texte)
                sortie = self.malin(nom, "1.0.0", nom="graphnode", eco="npm" if nom.startswith("pnpm") else "PyPI")
                self.assertEqual(convertir(sortie, self.rep)["constats"], [])
        texte = cas["pylock.toml"] + 'index = "https://pypi.org/simple"\nwheels = [{ url = "https://files.pythonhosted.org/g.whl" }]\n'
        (self.rep / "pylock.toml").write_text(texte)
        self.assertEqual(len(convertir(self.malin("pylock.toml", "1.0.0", nom="graphnode"), self.rep)["constats"]), 1)

    def test_paquet_local_dans_plusieurs_lockfiles(self):
        depot, sortie = self.uv('{ editable = "." }'), sortie_osv()
        for i in range(6):
            (depot / f"m{i}").mkdir()
            (depot / f"m{i}" / "uv.lock").write_text((depot / "uv.lock").read_text())
            sortie["results"] += self.malin(f"m{i}/uv.lock", "1.0.0", nom="graphnode")["results"]
        elements = [e["element"] for e in convertir(sortie, depot)["perimetre"]["non_verifie"] if "paquet local" in e["motif"]]
        self.assertEqual(elements, ["graphnode 1.0.0 (m0/uv.lock, m1/uv.lock, m2/uv.lock et 3 autre(s) fichier(s))"])

    def test_faux_paquet_local(self):
        """Seule une source de uv.lock que uv installe depuis un dossier fait un paquet local. Un
        lockfile écrit pour tromper Raton n'efface pas le signalement."""
        paquet = '[[package]]\nname = "malin"\nversion = "1.0"\n'
        cas = {
            # uv installe depuis le registre : la clé en trop est ignorée, ou l'autre entrée sert.
            "uv.lock": (f'version = 1\n{paquet}source = {{ registry = "vendor", editable = "vendor" }}\n',
                        f'version = 1\n{paquet}source = {{ registry = "vendor" }}\n',
                        f'version = 1\n{paquet}source = {{ editable = "vendor" }}\n\n{paquet}'
                        'source = { registry = "https://pypi.org/simple" }\n'),
            # Poetry choisit le dépôt par sa référence ; npm lit ce `resolved` comme une version du registre.
            "poetry.lock": (f'{paquet}[package.source]\ntype = "legacy"\nurl = "vendor"\nreference = "PyPI"\n',),
            "package-lock.json": ('{"packages": {\n"node_modules/malin": {\n"version": "1.0", "resolved": "1.0"}}}\n',),
        }
        for dossier in ("vendor", "1.0"):
            (self.rep / dossier).mkdir()
        for nom, textes in cas.items():
            for texte in textes:
                with self.subTest(nom=nom, texte=texte):
                    (self.rep / nom).write_text(texte)
                    eco = "npm" if nom == "package-lock.json" else "PyPI"
                    c, = convertir(self.malin(nom, eco=eco), self.rep)["constats"]
                    self.assertEqual((c["regle"], c["confiance"]), ("MAL-2025-7", "elevee"))

    def test_compares_sur_leur_annonce(self):
        """Ce que Raton ne peut pas relire comme le gestionnaire est dit."""
        self.assertIn({"element": "archives commitées dans le dépôt, et lockfiles que Raton ne lit pas (bun.lock, Pipfile.lock, pdm.lock…)",
                       "motif": "comparés d'après le nom et la version annoncés : ce qui est installé peut être autre chose"},
                      convertir(sortie_osv(), self.rep)["perimetre"]["non_verifie"])

    def test_entree_trompeuse_des_autres_lockfiles(self):
        """Le paquet installé est signalé avec la ligne de l'entrée, même si elle en annonce un autre."""
        npm, py = "https://registry.npmjs.org/malin/-/malin-1.0.0.tgz", "https://files.pythonhosted.org/a/malin-1.0.0-py3-none-any.whl"
        for nom, eco, texte in (
                ("yarn.lock", "npm", f'sain@^1.0.0:\n  version "1.0.0"\n  resolved "{npm}"\n'),
                ("pnpm-lock.yaml", "npm", f"packages:\n  sain@1.0.0:\n    resolution: {{tarball: {npm}}}\n"),
                ("uv.lock", "PyPI", f'[[package]]\nname = "sain"\nversion = "1.0.0"\nsource = {{ registry = "https://pypi.org/simple" }}\n'
                                    f'wheels = [{{ url = "{py}" }}]\n')):
            with self.subTest(nom=nom):
                rep = self.rep / nom
                rep.mkdir()
                (rep / nom).write_text(texte)
                c, = convertir(self.malin(nom, "1.0.0", eco=eco), rep)["constats"]
                self.assertEqual((c["regle"], c["confiance"]), ("MAL-2025-7", "elevee"))
                self.assertNotIn("Origine dans ce dépôt", c["description"])  # il vient du registre public

    def test_version_non_fixee_d_un_lockfile(self):
        """osv-scanner a reçu 0.0.0 faute de version : elle n'est pas affirmée."""
        (self.rep / "pnpm-lock.yaml").write_text("packages:\n  malin@file:x.tgz:\n    resolution: {tarball: 'file:x.tgz'}\n")
        c, = convertir(self.malin("pnpm-lock.yaml", "0.0.0", eco="npm"), self.rep)["constats"]
        self.assertNotIn("0.0.0", json.dumps(c))
        self.assertIn("une archive locale", c["description"])  # d'où vient le paquet : ce n'est pas le registre

    def test_lockfile_de_paquets_locaux(self):
        """Un lockfile qui n'installe rien d'un registre n'a rien à comparer : son absence n'est pas une limite."""
        (self.rep / "uv.lock").write_text('[[package]]\nname = "app"\nversion = "1.0"\nsource = { editable = "." }\n')
        self.assertFalse([e for e in convertir(sortie_osv(), self.rep)["perimetre"]["non_verifie"] if "uv.lock" in e["element"]])

    def test_entree_npm_trompeuse(self):
        """Le paquet que npm installe est signalé avec sa ligne, même si l'entrée en annonce un autre."""
        for entree in ('"version": "2.0.0", "resolved": "https://registry.npmjs.org/malin/-/malin-1.0.0.tgz"',
                       '"version": "1.0.0", "resolved": "1.0.0"',
                       '"name": "sain", "version": "2.0.0", "resolved": "1.0.0"'):
            with self.subTest(entree=entree):
                depot = self.depot(**{"package-lock__json": '{"packages": {\n"node_modules/malin": {\n' + entree + "}}}\n"})
                c, = convertir(self.malin("package-lock.json", "1.0.0", eco="npm"), depot)["constats"]
                self.assertEqual(c["confiance"], "elevee")
                self.assertEqual((c["preuves"][0]["fichier"], c["preuves"][0]["ligne"]), ("package-lock.json", 2))
                self.assertNotIn("Origine dans ce dépôt", c["description"])  # il vient du registre public

    def test_epinglee_dans_un_requirements_que_raton_ne_lit_pas(self):
        """Une ligne illisible fait écarter tout le fichier de l'inventaire : la version épinglée
        reste affirmée, une borne ne l'est pas."""
        for ligne, confiance in (("Malin [x] == 1.0 ; python_version > '3'", "elevee"), ("malin==1.0", "elevee"),
                                 ("malin==1.0 --hash=sha256:00", "elevee"), ("malin>=1.0", "faible"),
                                 ("malin==1.0.1", "faible"), ("autre-malin==1.0", "faible"), ("# malin==1.0", "faible")):
            with self.subTest(ligne=ligne):
                depot = self.depot(requirements__txt=f"ceci n'est pas une exigence\n{ligne}\n")
                c, = convertir(self.malin("requirements.txt"), depot)["constats"]
                self.assertEqual(c["confiance"], confiance)

    def test_archive_ou_chemin_exterieur_garde(self):
        """Une archive commitée peut être le paquet malveillant lui-même ; un dossier hors du dépôt
        n'est pas relu."""
        for source in ('{ path = "vendor/graphnode-1.0.0-py3-none-any.whl" }', '{ path = "vendor/graphnode-1.0.0.tar.gz" }',
                       '{ directory = "../graphnode" }', '{ editable = "/opt/graphnode" }'):
            with self.subTest(source=source):
                c, = convertir(self.malin("uv.lock", "1.0.0", nom="graphnode"), self.uv(source))["constats"]
                self.assertIn("un paquet interne du même nom", c["description"])

    def test_registre_prive_homonymie_dite(self):
        for source, lieu in (('{ registry = "https://jfrog.example.com/api/pypi/pypi/simple" }', "jfrog.example.com"),
                             ('{ git = "https://git.example.com/x/graphnode?rev=v1#abc" }', "un dépôt git")):
            with self.subTest(source=source):
                c, = convertir(self.malin("uv.lock", "1.0.0", nom="graphnode"), self.uv(source))["constats"]
                self.assertEqual(c["confiance"], "elevee")
                self.assertIn(f"Origine dans ce dépôt : {lieu}, ", c["description"])
                self.assertIn("un paquet interne du même nom", c["description"])
        for source in ('{ registry = "https://pypi.org/simple" }',):
            c, = convertir(self.malin("uv.lock", "1.0.0", nom="graphnode"), self.uv(source))["constats"]
            self.assertNotIn("paquet interne", c["description"])

    def test_paquet_local_et_paquet_du_registre(self):
        """Un paquet local dans un lockfile n'efface pas le même, tiré du registre, dans un autre."""
        depot = self.uv('{ editable = "." }')
        (depot / "web").mkdir()
        (depot / "web" / "uv.lock").write_text((depot / "uv.lock").read_text().replace(
            '{ editable = "." }', '{ registry = "https://pypi.org/simple" }'))
        sortie = self.malin("uv.lock", "1.0.0", nom="graphnode")
        sortie["results"] += self.malin("web/uv.lock", "1.0.0", nom="graphnode")["results"]
        c, = convertir(sortie, depot)["constats"]
        self.assertEqual([p["fichier"] for p in c["preuves"]], ["web/uv.lock"])

    # --- Ce que dit le signalement --------------------------------------------------

    def test_compromission_seulement_si_le_signalement_la_dit(self):
        depot = self.depot(requirements__txt="malin==1.0\n")
        spam = "\n---\n_-= Per source details. Do not edit below this line.=-_\n\n## Source: amazon-inspector (0abc)\n" \
               "This package was automatically generated as part of the tea.xyz token farming campaign.\n"
        c, = convertir(self.malin("requirements.txt", details=spam), depot)["constats"]
        self.assertIn("« This package was automatically generated as part of the tea.xyz token farming campaign. »",
                      c["description"])
        self.assertIn("peut s'exécuter à l'installation ou à l'import", c["description"])
        self.assertIn("https://osv.dev/vulnerability/MAL-2025-7", c["description"])
        self.assertNotIn("comme compromis", c["description"])
        for bruit in ("Per source details", "## Source", "0abc", "---"):
            self.assertNotIn(bruit, c["description"])
        for texte in ("Any computer that has this package installed or running should be considered fully compromised.",
                      "The machine should be considered\ncompromised."):
            c, = convertir(self.malin("requirements.txt", details=texte), depot)["constats"]
            self.assertIn("traiter le poste de l'auteur comme compromis", c["description"])

    def test_details_bornes_et_masques(self):
        depot = self.depot(requirements__txt="malin==1.0\n")
        for details in ("voir https://u:motdepasse@h.example/x " + "b" * 5000, None, 3, ""):
            with self.subTest(details=str(details)[:10]):
                c, = convertir(self.malin("requirements.txt", details=details), depot)["constats"]
                self.assertLessEqual(len(c["description"]), 2000)
                self.assertNotIn("motdepasse", json.dumps(c))
                self.assertNotIn("b" * 400, c["description"])
                self.assertNotIn("« »", c["description"])

    # --- Fichiers qu'osv-scanner ne lit pas -----------------------------------------

    def non_compares(self, r):
        return {e["element"]: e["motif"] for e in r["perimetre"]["non_verifie"] if "non comparé" in e["motif"]}

    ABSENTES = "absentes de la sortie d'osv-scanner, qui ne lit que les lockfiles et les requirements : non comparées"

    def test_requirements_base_non_compare(self):
        depot = self.depot()
        (depot / "package-lock.json").unlink()
        (depot / "requirements").mkdir()
        (depot / "requirements" / "base.txt").write_text("malin==1.0.0\nflask==3.0.0\ndjango>=4\n")
        self.assertEqual(self.non_compares(convertir(sortie_osv(), depot)),
                         {"2 dépendance(s) à version exacte de requirements/base.txt": self.ABSENTES})
        # Inclus par un requirements.txt qu'osv-scanner a lu : comparé.
        (depot / "requirements.txt").write_text("-r requirements/base.txt\n")
        lus = sortie_osv(resultat_osv("requirements.txt", paquet_osv("malin", "1.0.0", eco="PyPI"),
                                      paquet_osv("Flask", "3.0.0", eco="PyPI")))
        self.assertEqual(self.non_compares(convertir(lus, depot)), {})

    def test_contraintes_non_comparees(self):
        depot = self.depot(requirements__txt="malin\n-c contraintes.txt\n", contraintes__txt="malin==1.0.0\n")
        lus = sortie_osv(resultat_osv("requirements.txt", paquet_osv("malin", "", eco="PyPI")),
                         resultat_osv("package-lock.json", paquet_osv("typescript", "5.7.3")))
        self.assertEqual(self.non_compares(convertir(lus, depot)),
                         {"1 dépendance(s) à version exacte de contraintes.txt": self.ABSENTES})

    def test_manifestes_sans_lockfile_non_compares(self):
        depot = self.depot(package__json='{"dependencies": {"typescript-5.4": "99.0.9", "next": "^14.0.0", '
                                         '"local": "file:./x"}}',
                           pyproject__toml='[project]\nname = "a"\nversion = "1"\ndependencies = ["malin==1.0", "x>=2"]\n')
        (depot / "package-lock.json").unlink()
        self.assertEqual(self.non_compares(convertir(sortie_osv(), depot)),
                         {"1 dépendance(s) à version exacte de package.json": self.ABSENTES,
                          "1 dépendance(s) à version exacte de pyproject.toml": self.ABSENTES})

    def test_manifeste_couvert_par_un_lockfile_lu(self):
        """Avec un lockfile lu, tout est comparé, alias npm compris."""
        depot = self.depot({"ts": "5.4.5"}, package__json='{"dependencies": {"ts": "npm:typescript@5.4.5"}}')
        lus = sortie_osv(resultat_osv("package-lock.json", paquet_osv("typescript", "5.4.5")))
        self.assertEqual(self.non_compares(convertir(lus, depot)), {})

    def test_lockfile_absent_de_la_sortie(self):
        depot = self.depot()  # package-lock.json, deux paquets
        self.assertEqual(self.non_compares(convertir(sortie_osv(), depot)),
                         {"2 paquet(s) de package-lock.json": "fichier absent de la sortie d'osv-scanner : non comparés"})

    def test_fichiers_non_compares_plafonnes(self):
        depot = self.depot()
        (depot / "package-lock.json").unlink()
        for i in range(25):
            (depot / f"m{i:02d}").mkdir()
            (depot / f"m{i:02d}" / "package.json").write_text('{"dependencies": {"a": "1.0.0"}}')
        trouves = self.non_compares(convertir(sortie_osv(), depot))
        self.assertEqual(len(trouves), 21)
        self.assertIn("5 autre(s) fichier(s) de dépendances", trouves)

    def test_sortie_inattendue(self):
        for sortie in ([], {"results": {}}, {}, {"results": [{"source": "x"}]},
                       {"results": [{"source": {"path": "a"}, "packages": [{"package": {"name": 1}}]}]},
                       {"results": [{"source": {"path": "a"}, "packages": [
                           {"package": {"name": "x", "version": "1", "ecosystem": "npm"},
                            "vulnerabilities": [{"summary": "sans id"}]}]}]}):
            with self.subTest(sortie=sortie), self.assertRaises(ErreurOsv):
                convertir(sortie)
        self.assertEqual(convertir({"experimental_config": {}})["constats"], [])

    def test_perimetre(self):
        r = convertir(sortie_osv(), base="2026-12-16T08:30:02Z", non_verifies=[("node_modules", "écarté")])
        perimetre = r["perimetre"]
        self.assertEqual(perimetre["verifie"], ["paquets signalés malveillants (MAL-), npm et PyPI, parmi ceux des "
                                                "lockfiles et des requirements lus par osv-scanner, base OSV du "
                                                "2026-12-16T08:30:02Z"])
        for element, motif in (
            ("paquets malveillants pas encore signalés", "la base ne connaît que les signalements publiés avant sa date"),
            ("paquets sans version exacte (manifeste sans lockfile)",
             "la version qui sera installée n'est pas connue : aucune résolution en ligne"),
            ("dépendances de package.json, pyproject.toml, setup.py et setup.cfg sans lockfile, même épinglées",
             "osv-scanner ne lit que les lockfiles et les fichiers requirements"),
            ("failles connues trouvées par osv-scanner",
             "écartées : Trivy les donne (décision 27) ; elles restent dans la sortie brute"),
            ("ce que fait le code des paquets", "rien n'est téléchargé ni exécuté"),
            ("node_modules", "écarté"),
        ):
            self.assertIn({"element": element, "motif": motif}, perimetre["non_verifie"])
        self.assertIn("jour de la préparation (date inconnue)", convertir(sortie_osv())["perimetre"]["verifie"][0])
        self.assertEqual(constats.valider_document(r)[1], [])

    def test_brut_masque(self):
        sortie = sortie_osv(resultat_osv("package-lock.json", paquet_osv(
            "next", "14.2.24", signalements=[dict(GHSA_NEXT, details="https://u:secret-tres-long@x.example/")])))
        brut = json.dumps(brut_osv(sortie))
        self.assertIn("GHSA-f82v-jwr5-mffw", brut)
        self.assertNotIn("secret-tres-long", brut)


if __name__ == "__main__":
    unittest.main()
