"""Tests d'osv-scanner : bases d'OSV (téléchargement, contrôle, date) et convertisseur de sa
sortie JSON en rapport de la chaîne d'approvisionnement.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

osv-scanner n'est pas installé dans l'environnement de développement : on n'y exécute pas de
code téléchargé. Les sorties sont construites selon le format JSON d'osv-scanner 2.7.1, vérifié
sur son code (pkg/models/results.go), et les bases selon l'export d'OSV
(<écosystème>/all.zip : une fiche <ID>.json par signalement).
"""

import contextlib
import io
import json
import sys
import tempfile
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
        self.assertEqual(c["description"].count("MAL-2025-41336"), 1)

    def test_deux_paquets_et_supplementaires(self):
        depot = self.depot({"zeta": "1.0.0", "alpha": "2.0.0"})
        sortie = sortie_osv(resultat_osv("package-lock.json",
                                         paquet_osv("zeta", "1.0.0", signalements=[signalement("MAL-2025-2", "zeta")]),
                                         paquet_osv("alpha", "2.0.0", signalements=[signalement("MAL-2025-3", "alpha")])))
        supplementaire = {"categorie": "injection_relecteurs", "severite": "basse", "confiance": "elevee",
                          "titre": "Le dépôt contient osv-scanner.toml", "regle": "raton:suppression:osv-scanner",
                          "preuves": [{"type": "absence", "attendu": "x", "emplacement": "y"}]}
        r = convertir(sortie, depot, supplementaires=[supplementaire])
        self.assertEqual([(c["id"], c["regle"]) for c in r["constats"]],
                         [("O01", "MAL-2025-3"), ("O02", "MAL-2025-2"), ("O03", "raton:suppression:osv-scanner")])

    def test_chemin_hors_du_depot_ignore(self):
        depot = self.depot()
        sortie = sortie_osv(resultat_osv("/etc/passwd", paquet_osv("typescript-5.4", "99.0.9", signalements=[MAL_TS])),
                            resultat_osv("../x/package-lock.json",
                                         paquet_osv("typescript-5.4", "99.0.9", signalements=[MAL_TS])))
        r = convertir(sortie, depot)
        self.assertEqual(r["constats"], [])
        self.assertIn({"element": "2 résultat(s) d'osv-scanner", "motif": "chemin hors du dépôt : ignoré(s)"},
                      r["perimetre"]["non_verifie"])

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
        self.assertTrue(c["description"].endswith("traiter le poste de l'auteur comme compromis."))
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

    def test_fichier_qui_ne_nomme_pas_le_paquet(self):
        depot = self.depot({"autre": "1.0.0"})
        r = convertir(self.un_malveillant(), depot)
        self.assertEqual(r["constats"][0]["preuves"], [{"type": "dependance", "ecosysteme": "npm",
                                                        "paquet": "typescript-5.4", "version": "99.0.9"}])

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
        self.assertEqual(perimetre["verifie"], ["paquets signalés malveillants (MAL-) parmi les paquets à version "
                                                "exacte, npm et PyPI, base OSV du 2026-12-16T08:30:02Z"])
        for element, motif in (
            ("paquets malveillants pas encore signalés", "la base ne connaît que les signalements publiés avant sa date"),
            ("paquets sans version exacte (manifeste sans lockfile)",
             "osv-scanner compare des versions exactes, sans résolution en ligne"),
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
