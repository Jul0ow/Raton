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
import controles  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
