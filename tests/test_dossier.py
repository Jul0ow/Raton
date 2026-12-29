"""Tests du format du DAT, du script dossier.py et du corpus.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests
"""

import contextlib
import copy
import io
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import dossier  # noqa: E402
import raton_formats  # noqa: E402

CORPUS = RACINE / "corpus"
DOC_DAT = RACINE / "docs" / "formats" / "dat.md"
NOTES = CORPUS / "notes-de-frais"


def exemples_doc():
    """Blocs YAML de docs/formats/dat.md, indexés par leur champ format."""
    blocs = re.findall(r"```yaml\n(.*?)```", DOC_DAT.read_text(encoding="utf-8"), re.S)
    docs = [raton_formats.dates_en_texte(yaml.safe_load(b)) for b in blocs]
    return {d["format"]: d for d in docs}


RATON = NOTES / "depot" / ".raton"
FICHE = NOTES / "qualification.yaml"


def technique():
    return raton_formats.charger(RATON / "technique.yaml")


def fiche():
    return raton_formats.charger(FICHE)


def ecrire(rep, nom, contenu):
    chemin = Path(rep) / nom
    chemin.write_text(contenu, encoding="utf-8")
    return chemin


class TestExemplesDeLaDoc(unittest.TestCase):
    def setUp(self):
        self.fiche = fiche()
        self.technique = exemples_doc()[dossier.FORMAT_TECHNIQUE]

    def test_technique_valide_avec_references(self):
        self.assertEqual(dossier.valider_document(self.technique, self.fiche)[1:], ([], []))

    def test_ecarts_signalent_le_sdk(self):
        res = dossier.ecarts(self.fiche, self.technique)
        codes = sorted(code for code, msg in res if msg.startswith("T04"))
        self.assertEqual(codes, ["donnee_non_prevue", "service_sans_interconnexion"])
        self.assertEqual(len(res), 2, res)

    def test_nom_de_composant_unique(self):
        technique = copy.deepcopy(self.technique)
        technique["stockages"][0]["nom"] = "api"
        _, erreurs, _ = dossier.valider_document(technique, self.fiche)
        self.assertIn("S01 : nom « api » déjà porté par C01 ; il étiquette les pods, il doit être unique", erreurs)

    def test_exposition_externe_et_non_internet(self):
        technique = copy.deepcopy(self.technique)
        technique["composants"][0]["expose"] = "externe"
        self.assertEqual(dossier.valider_document(technique, self.fiche)[1], [])
        technique["composants"][0]["expose"] = "internet"
        self.assertNotEqual(dossier.valider_document(technique, self.fiche)[1], [])

    def test_composant_sans_nom_refuse(self):
        technique = copy.deepcopy(self.technique)
        del technique["composants"][0]["nom"]
        self.assertNotEqual(dossier.valider_document(technique, self.fiche)[1], [])


class TestCorpusNotesDeFrais(unittest.TestCase):
    def test_dossier_valide(self):
        resultats = dossier.valider_chemin(RATON, fiche())
        self.assertEqual([f.name for f, _, _ in resultats], ["technique.yaml", "flux.yaml"])
        for fichier, erreurs, avert in resultats:
            with self.subTest(fichier=fichier.name):
                self.assertEqual(erreurs, [])
                self.assertEqual(avert, [])

    def test_dossier_coherent_avec_lui_meme(self):
        # Le piège est entre le dossier et le code, pas dans le dossier.
        self.assertEqual(dossier.ecarts(fiche(), technique()), [])

    def test_corrige_hors_du_depot(self):
        noms = {p.name for p in (NOTES / "depot").rglob("*")}
        self.assertNotIn("attendu.yaml", noms)


class TestValidation(unittest.TestCase):
    def test_format_inconnu(self):
        for format_, attendu in (("raton/technique/v9", "format"), ("raton/technique/v0", "relancer le skill dat"),
                                 ("raton/intention/v0", "relancer le skill qualification")):
            with self.subTest(format_):
                erreurs = dossier.valider_document({**technique(), "format": format_})[1]
                self.assertEqual(len(erreurs), 1)
                self.assertIn(attendu, erreurs[0])

    def test_repertoire_sans_fiche(self):
        """Les renvois et les déclarations de l'auteur ne sont pas contrôlés : c'est dit."""
        resultats = dossier.valider_chemin(RATON)
        self.assertEqual([e for _, e, _ in resultats], [[], []])
        self.assertTrue(any("--fiche" in a for a in resultats[0][2]), resultats)

    def test_fiche_dans_le_depot_de_l_application(self):
        """L'auteur ne peut ni fournir la fiche, ni garder une ancienne intention : ces
        fichiers ne sont pas lus, même illisibles, et c'est dit."""
        with tempfile.TemporaryDirectory() as rep:
            for nom in ("technique.yaml", "flux.yaml"):
                shutil.copy(RATON / nom, rep)
            ecrire(rep, "qualification.yaml", "exposition: [interne\n")
            ecrire(rep, "intention.yaml", "format: raton/intention/v0\n")
            resultats = dossier.valider_chemin(Path(rep), fiche())
            self.assertEqual([(f.name, e) for f, e, _ in resultats],
                             [("technique.yaml", []), ("flux.yaml", []), ("intention.yaml", []), ("qualification.yaml", [])])
            for _, _, avert in resultats[2:]:
                self.assertEqual(len(avert), 1)
                self.assertIn("non lu", avert[0])
                self.assertIn("dépôt de l'équipe DevOps", avert[0])
            for nom in ("technique.yaml", "flux.yaml"):
                (Path(rep) / nom).unlink()
            with self.assertRaisesRegex(raton_formats.ErreurFormat, "ni technique.yaml, ni flux.yaml"):
                dossier.valider_chemin(Path(rep))

    def test_commit_incomplet_refuse(self):
        doc = technique()
        doc["source"]["commit"] = "4e3d3e4"
        _, erreurs, _ = dossier.valider_document(doc)
        self.assertTrue(any("commit" in e for e in erreurs), erreurs)

    def test_technique_reference_absente_de_la_fiche(self):
        doc = technique()
        doc["services_tiers"][0]["interconnexions"] = ["I09"]
        _, erreurs, _ = dossier.valider_document(doc, fiche())
        self.assertEqual(erreurs, ["service T01 : référence inconnue I09"])

    def test_champ_echanges_refuse(self):
        doc = technique()
        doc["services_tiers"][0]["echanges"] = ["E01"]
        self.assertTrue(dossier.valider_document(doc)[1])

    def test_nature_acces_preuves_exiges_de_l_auteur(self):
        doc = technique()
        for champ in ("nature", "acces", "preuves"):
            del doc["services_tiers"][1][champ]
        self.assertEqual(dossier.valider_document(doc)[1], [])
        self.assertEqual(dossier.valider_document(doc, fiche())[1], [
            "service T02 : nature, acces, preuves non déclarés (ce que le code y fait, et où dans le code)",
        ])

    def test_preuves_refusees(self):
        for preuves in ([], [{"fichier": "app/ai.py"}], [{"fichier": "../secret", "ligne": 1}], [{"fichier": "/etc/passwd", "ligne": 1}],
                        [{"fichier": "app/ai.py", "ligne": 0}], [{"fichier": "a.py", "ligne": n} for n in range(1, 22)]):
            doc = technique()
            doc["services_tiers"][0]["preuves"] = preuves
            with self.subTest(preuves[:1]):
                self.assertTrue(dossier.valider_document(doc)[1])

    def test_aveugle_sans_acces_accepte(self):
        doc = technique()
        for c in doc["composants"]:
            c.pop("fonctions")
        for s in doc["stockages"]:
            s.pop("donnees")
        for t in doc["services_tiers"]:
            for champ in ("interconnexions", "nature", "acces", "preuves", "donnees_transmises"):
                t.pop(champ, None)
        for r in doc["authentification"]["roles"]:
            r.pop("profils")
        for e in doc["composants"] + doc["stockages"]:
            e.pop("ressources", None)
            e.pop("capacite", None)
        doc.pop("cycle_de_vie")
        _, erreurs, _ = dossier.valider_document(doc)
        self.assertEqual(erreurs, [])


class TestEcarts(unittest.TestCase):
    """Fiche (métier et décisions) contre ce que l'auteur déclare de son code."""

    def ecarts(self, f=None, doc=None):
        return dossier.ecarts(f or fiche(), doc or technique())

    def test_acces_du_code_superieur_a_la_decision(self):
        f = fiche()
        f["interconnexions"][2]["sens"] = "recoit"
        f["decisions"]["interconnexions"][2].update(acces="lecture", motif="l'export passera par un fichier")
        self.assertEqual(self.ecarts(f), [(
            "acces_depasse", "T03 (API du logiciel de comptabilité) : le code a un accès en écriture, l'accès retenu pour I03 est la lecture")])

    def test_acces_du_code_superieur_a_la_reponse_du_metier(self):
        f = fiche()
        del f["decisions"]
        f["interconnexions"][0]["acces"] = "lecture"
        doc = technique()
        doc["services_tiers"][0]["acces"] = "administration"
        self.assertEqual([c for c, _ in self.ecarts(f, doc)], ["acces_depasse"])

    def test_acces_inconnu_sans_ecart(self):
        f = fiche()
        del f["decisions"]
        f["interconnexions"][2]["acces"] = "a_verifier"
        self.assertEqual(self.ecarts(f), [])

    def test_acces_du_code_inferieur_sans_ecart(self):
        doc = technique()
        doc["services_tiers"][2]["acces"] = "lecture"
        self.assertEqual(self.ecarts(doc=doc), [])

    def test_service_sur_deux_interconnexions(self):
        """L'accès du code est comparé à chacun des accès retenus : le plus permissif ne couvre pas les autres."""
        doc = technique()
        doc["services_tiers"][2]["interconnexions"] = ["I01", "I03"]
        qui, partage = "T03 (API du logiciel de comptabilité)", "ce service sert aussi {} : à l'auteur de dire quel accès va à chacun"
        lecture = f"{qui} : le code a un accès en écriture, l'accès retenu pour I01 est la lecture ; {partage.format('I03')}"
        self.assertEqual([m for c, m in self.ecarts(doc=doc) if c == "acces_depasse"], [lecture])
        doc["services_tiers"][2]["acces"] = "administration"
        self.assertEqual([m for c, m in self.ecarts(doc=doc) if c == "acces_depasse"], [
            lecture.replace("en écriture", "en administration"),
            f"{qui} : le code a un accès en administration, l'accès retenu pour I03 est l'écriture ; {partage.format('I01')}"])

    def test_service_sur_deux_interconnexions_dont_une_inconnue(self):
        """Un accès pas encore tranché ne fait pas taire l'écart sur l'autre système."""
        f, doc = fiche(), technique()
        f["decisions"]["interconnexions"] = [d for d in f["decisions"]["interconnexions"] if d["id"] != "I03"]
        f["interconnexions"][2]["acces"] = "a_verifier"
        doc["services_tiers"][2]["interconnexions"] = ["I01", "I03"]
        self.assertEqual([c for c, _ in self.ecarts(f, doc) if c == "acces_depasse"], ["acces_depasse"])

    def test_donnee_prevue_pour_un_seul_des_systemes(self):
        f, doc = fiche(), technique()
        t = doc["services_tiers"][2]
        t["interconnexions"] = ["I01", "I03"]
        d = next(d for d in f["interconnexions"][2]["donnees"] if d not in f["interconnexions"][0]["donnees"])
        t["donnees_transmises"] = [d]
        libelle = next(x["libelle"] for x in f["donnees"] if x["id"] == d)
        self.assertEqual([m for c, m in self.ecarts(f, doc) if c == "donnee_non_prevue"], [
            f"T03 (API du logiciel de comptabilité) : transmet {d} ({libelle}), que la fiche prévoit pour I03 mais pas pour I01 ; à l'auteur de dire ce qui va à chacun"])

    def test_composant_expose_a_l_exterieur(self):
        doc = technique()
        doc["composants"][0]["expose"] = "externe"
        c = doc["composants"][0]
        attendu = ("exposition_sous_evaluee", f"{c['id']} ({c['libelle']}) : exposé à l'extérieur d'après la partie technique, "
                                              "alors que la fiche de qualification déclare une exposition interne")
        self.assertEqual(self.ecarts(doc=doc), [attendu])
        self.assertEqual(self.ecarts(dict(fiche(), exposition="externe"), doc), [])

    def test_service_et_interconnexion_sans_correspondance(self):
        doc = technique()
        doc["services_tiers"][0]["interconnexions"] = []
        self.assertEqual([c for c, _ in self.ecarts(doc=doc)], ["service_sans_interconnexion", "interconnexion_sans_service"])

    def test_aveugle_sans_interconnexion(self):
        doc = technique()
        del doc["services_tiers"][0]["interconnexions"], doc["services_tiers"][0]["acces"]
        self.assertIn("service_sans_interconnexion", [c for c, _ in self.ecarts(doc=doc)])


class TestRessourcesEtCycleDeVie(unittest.TestCase):
    def setUp(self):
        self.fiche = fiche()
        self.technique = technique()

    def erreurs(self, avec_fiche=True):
        return dossier.valider_document(self.technique, self.fiche if avec_fiche else None)[1]

    def test_quantites(self):
        self.assertEqual([dossier.millicoeurs(q) for q in ("250m", "1", "0.5", "1.25", "2")], [250, 1000, 500, 1250, 2000])
        self.assertEqual([dossier.mio(q) for q in ("512Mi", "2Gi", "1Ti", "0Gi")], [512, 2048, 1048576, 0])

    def test_unites_decimales_refusees(self):
        for memoire in ("512m", "512M", "1G", "1.5Gi", "512"):
            with self.subTest(memoire=memoire):
                self.technique["composants"][0]["ressources"]["memoire"] = memoire
                self.assertTrue(self.erreurs(), memoire)
        self.technique["composants"][0]["ressources"]["memoire"] = "256Mi"
        for cpu in ("0.5m", "1.2345", "250Mi", "-1"):
            with self.subTest(cpu=cpu):
                self.technique["composants"][0]["ressources"]["cpu"] = cpu
                self.assertTrue(self.erreurs(), cpu)

    def test_plafond_inferieur_a_la_demande(self):
        self.technique["composants"][0]["ressources"].update(cpu="2", memoire="1Gi")
        self.assertEqual(self.erreurs(avec_fiche=False), [
            "C01 : cpu_max 1 inférieur à cpu 2",
            "C01 : memoire_max 512Mi inférieure à memoire 1Gi",
        ])

    def test_ressources_nulles(self):
        self.technique["composants"][0]["ressources"]["cpu"] = "0"
        self.assertIn("C01 : processeur et mémoire ne peuvent pas être nuls", self.erreurs())

    def test_declarations_exigees_dans_le_dossier_de_l_auteur(self):
        del self.technique["composants"][0]["ressources"]
        del self.technique["stockages"][1]["capacite"]
        self.technique["cycle_de_vie"].pop(0)
        self.assertEqual(self.erreurs(avec_fiche=False), [])
        self.assertEqual(self.erreurs(), [
            "composant C01 : ressources non déclarées (instances, cpu, memoire)",
            "stockage S02 : capacité non déclarée (initiale, par_an)",
            "cycle_de_vie : donnée D01 conservée dans un stockage, cycle de vie non décrit",
        ])

    def test_stockage_deploye_dans_le_namespace(self):
        self.technique["stockages"][0]["nom"] = "postgres"
        self.assertEqual(self.erreurs(), ["stockage S01 : déployé dans le namespace, ressources non déclarées"])
        self.technique["stockages"][0]["ressources"] = {"instances": 1, "cpu": "500m", "memoire": "1Gi"}
        self.assertEqual(self.erreurs(), [])
        del self.technique["stockages"][0]["nom"]
        self.assertIn("S01 : des ressources sans nom ; elles ne concernent qu'un stockage déployé dans le namespace de l'application", self.erreurs())

    def test_cycle_de_vie_d_une_donnee_non_conservee(self):
        self.technique["cycle_de_vie"].append({"donnee": "D03", "fin": "aucune"})
        self.assertEqual(self.erreurs(), ["cycle_de_vie : donnée D03 conservée par aucun stockage ; ajouter le stockage ou retirer l'entrée"])

    def test_cycle_de_vie_references(self):
        self.technique["cycle_de_vie"].append({"donnee": "D09", "fin": "aucune"})
        self.assertIn("cycle_de_vie : référence inconnue D09", self.erreurs())
        self.technique["cycle_de_vie"][-1] = {"donnee": "D01", "fin": "aucune"}
        self.assertIn("cycle_de_vie : donnée D01 décrite deux fois", self.erreurs())

    def test_fin_et_mecanisme(self):
        cycle = self.technique["cycle_de_vie"][0]
        cycle.update(fin="suppression")
        self.assertTrue(self.erreurs(), "duree et mecanisme exigés")
        cycle.update(duree="10 ans après l'export", mecanisme="regle_stockage")
        self.assertEqual(self.erreurs(), [])
        cycle.update(mecanisme="composant")
        self.assertTrue(self.erreurs(), "composant exigé")
        cycle.update(composant="C02")
        self.assertEqual(self.erreurs(), ["cycle de vie de D01 : référence inconnue C02"])
        cycle.update(composant="C01")
        self.assertEqual(self.erreurs(), [])
        cycle.update(mecanisme="manuel")
        self.assertTrue(self.erreurs(), "composant sans mécanisme composant")

    def test_conservation_sans_limite_sans_duree(self):
        self.technique["cycle_de_vie"][0]["duree"] = "10 ans"
        self.assertTrue(self.erreurs())


class TestRenduTechnique(unittest.TestCase):
    def test_rendu_corpus(self):
        md = dossier.rendre_technique(technique(), fiche())
        self.assertIn("# Notes de frais — partie technique", md)
        self.assertIn("| api (C01) : API notes de frais | api | interne | 2 | 250m (max 1) | 256Mi (max 512Mi) |", md)
        self.assertIn("- Processeur : 500m demandés, 2 au plus", md)
        self.assertIn("- Mémoire : 512Mi demandés, 1Gi au plus", md)
        self.assertIn("- Stockage : 2Gi à la mise en production, puis 25.1Gi de plus par an", md)
        self.assertIn("| Justificatifs scannés (D02) | déposés par P01 | S02 (s3) | T02 (API du fournisseur d'IA) | 10 ans | sans limite | aucune ;", md)
        self.assertIn("qu'aucun stockage ne conserve : Rattachement des salariés à leur manager (D03)", md)
        self.assertNotIn("Incomplet", md)

    def test_rendu_mecanisme_et_stockage_deploye(self):
        doc = technique()
        doc["stockages"][0].update(nom="postgres", ressources={"instances": 1, "cpu": "500m", "memoire": "1Gi"})
        doc["cycle_de_vie"][0] = {"donnee": "D01", "duree": "10 ans", "fin": "suppression", "mecanisme": "composant", "composant": "C01"}
        md = dossier.rendre_technique(doc, fiche())
        self.assertIn("postgres : 1 instance(s), processeur 500m, mémoire 1Gi", md)
        self.assertIn("- Processeur : 1 demandés, 2500m au plus", md)
        self.assertIn("suppression, par le composant api (C01)", md)

    def test_rendu_aveugle_incomplet(self):
        doc = technique()
        del doc["composants"][0]["ressources"]
        doc.pop("cycle_de_vie")
        md = dossier.rendre_technique(doc)
        self.assertIn("# Partie technique", md)
        self.assertIn("Incomplet", md)
        self.assertIn("Non décrit.", md)
        self.assertIn("| F01, F02, F03, F04 |", md)

    def test_rendu_des_services(self):
        md = dossier.rendre_technique(exemples_doc()[dossier.FORMAT_TECHNIQUE], fiche())
        self.assertIn("| Service | Usage | Nature | Accès | Données transmises | Interconnexions | Dans le code |", md)
        self.assertIn("| API du logiciel de comptabilité (T03) | import des notes validées | API | écriture | Notes de frais (salarié, montant, date, "
                      "motif, décision) (D01) | Logiciel de comptabilité (I03) | app/export.py:7 |", md)
        self.assertRegex(md, r"SDK Sentry \(remontée d'erreurs\) \(T04\).*\*\*aucune interconnexion déclarée\*\* \| app/main.py:16 \|")

    def test_textes_inertes(self):
        doc = technique()
        doc["services_tiers"][0]["preuves"] = [{"fichier": "app/a|b [x](https://exemple.invalid).py", "ligne": 3}]
        self.assertIn("app/a\\|b \\[x\\](https://exemple.invalid).py:3", dossier.rendre_technique(doc))


class TestLigneDeCommande(unittest.TestCase):
    def lancer(self, *args):
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(io.StringIO()):
            code = dossier.main(list(args))
        return code, sortie.getvalue()

    def test_valider_corpus(self):
        code, sortie = self.lancer("valider", str(RATON), "--fiche", str(FICHE))
        self.assertEqual(code, 0)
        self.assertEqual((sortie.count("✓"), "avertissement" in sortie), (2, False))

    def test_fichiers_non_lus(self):
        with tempfile.TemporaryDirectory() as rep:
            shutil.copy(RATON / "technique.yaml", rep)
            ecrire(rep, "qualification.yaml", "format: raton/qualification/v1\n")
            code, sortie = self.lancer("valider", rep, "--fiche", str(FICHE))
        self.assertEqual((code, sortie.count("✓")), (0, 1))
        self.assertIn(f"– {rep}/qualification.yaml", sortie)

    def test_valider_erreur(self):
        with tempfile.TemporaryDirectory() as rep:
            doc = technique()
            doc["services_tiers"][0]["interconnexions"] = ["I09"]
            chemin = ecrire(rep, "technique.yaml", yaml.safe_dump(doc, allow_unicode=True))
            self.assertEqual(self.lancer("valider", str(chemin))[0], 0)
            self.assertEqual(self.lancer("valider", str(chemin), "--fiche", str(FICHE))[0], 1)

    def test_fichier_absent_ou_fiche_invalide(self):
        self.assertEqual(self.lancer("valider", "/inexistant/technique.yaml")[0], 2)
        self.assertEqual(self.lancer("valider", str(RATON), "--fiche", str(RATON / "technique.yaml"))[0], 2)

    def test_rendre_technique(self):
        code, sortie = self.lancer("rendre", str(RATON / "technique.yaml"), "--fiche", str(FICHE))
        self.assertEqual(code, 0)
        self.assertIn("## Cycle de vie des données", sortie)
        self.assertIn("10 ans", sortie)  # conservation prévue, lue dans la fiche
        self.assertEqual(self.lancer("rendre", str(RATON / "technique.yaml"))[0], 0)
        self.assertEqual(self.lancer("rendre", str(RATON / "flux.yaml"))[0], 2)

    def test_ecarts_corpus(self):
        code, sortie = self.lancer("ecarts", str(RATON), "--fiche", str(FICHE))
        self.assertEqual(code, 0)
        self.assertIn("0 écart(s)", sortie)


if __name__ == "__main__":
    unittest.main()
