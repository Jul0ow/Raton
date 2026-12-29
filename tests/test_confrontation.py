"""Tableau de l'équipe DevOps : ce que dit le métier en face de ce que le code fait."""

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
NOTES = RACINE / "corpus" / "notes-de-frais"
RATON = NOTES / "depot" / ".raton"
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import confrontation  # noqa: E402
import qualification  # noqa: E402
import raton_formats  # noqa: E402

LIMITE = "Ce tableau compare deux déclarations ; il ne montre pas ce que ni l'une ni l'autre ne dit."
SENTRY = {
    "id": "R08",
    "de": {"composant": "C01"},
    "vers": {"service": "T04", "hote": "*.ingest.de.sentry.io"},
    "port": 443,
    "protocole": "https",
}


def fiche(decidee=True):
    """Fiche de notes-de-frais ; sans décisions, elle est attestée, pas encore validée."""
    doc = raton_formats.charger(NOTES / "qualification.yaml")
    if not decidee:
        for section in ("decisions", "exigences", "validation"):
            doc.pop(section, None)
    return doc


def technique():
    return raton_formats.charger(RATON / "technique.yaml")


def technique_exacte():
    """Exemple de docs/formats/dat.md : la même, avec le SDK Sentry déclaré (T04)."""
    texte = (RACINE / "docs" / "formats" / "dat.md").read_text(encoding="utf-8")
    exemples = [raton_formats.dates_en_texte(yaml.safe_load(b)) for b in re.findall(r"```yaml\n(.*?)```", texte, re.S)]
    return next(e for e in exemples if e.get("format") == "raton/technique/v1")


def matrice(*flux):
    doc = raton_formats.charger(RATON / "flux.yaml")
    doc["flux"] += [copy.deepcopy(f) for f in flux]
    return doc


def service(doc, id_):
    return next(t for t in doc["services_tiers"] if t["id"] == id_)


def interconnexion(doc, id_):
    return next(i for i in doc["interconnexions"] if i["id"] == id_)


def rendu(f, t, m):
    return confrontation.rendre(confrontation.confronter(f, t, m), f, t)


def stockage_en_ligne(t, m, **flux):
    """Un service en ligne que l'auteur déclare comme un stockage de l'application."""
    t["stockages"].append({"id": "S09", "type": "base_documents", "technologie": "Firestore", "donnees": ["D01"]})
    m["flux"].append({"id": "R20", "de": {"composant": "C01"}, "vers": {"stockage": "S09", "hote": "firestore.example.com"},
                      "port": 443, "protocole": "https", **flux})
    return t, m


def tableau(f, t, m):
    """Lignes du tableau : une liste de cellules par ligne, sans l'en-tête."""
    lignes = [l for l in rendu(f, t, m).splitlines() if l.startswith("| ")]
    return [[c.strip() for c in re.split(r"(?<!\\)\|", l)[1:-1]] for l in lignes[1:]]


class TestTableau(unittest.TestCase):
    def test_une_ligne_par_interconnexion(self):
        lignes = tableau(fiche(decidee=False), technique(), matrice())
        self.assertEqual([l[0] for l in lignes], [
            "Annuaire de l'entreprise (I01)", "Service d'IA externe (fournisseur à préciser) (I02)", "Logiciel de comptabilité (I03)",
        ])
        self.assertTrue(all(len(l) == 4 for l in lignes))
        self.assertEqual(lignes[0][2], "Annuaire de l'entreprise (T01) : API, lecture, annuaire.example.com (DIRECTORY\\_URL) ; app/directory.py:10")

    def test_ce_que_dit_le_metier(self):
        doc = fiche(decidee=False)
        interconnexion(doc, "I01").update(acces="lecture", zone="interne")
        interconnexion(doc, "I02").update(acces="a_verifier", zone="externe")
        interconnexion(doc, "I03").update(acces="a_verifier", zone="a_verifier")
        self.assertEqual([l[1] for l in tableau(doc, technique(), matrice())], [
            "consulte ; dans l'entreprise", "accès : ne sait pas ; hors de l'entreprise", "accès : ne sait pas ; où : ne sait pas",
        ])

    def test_reste_a_trancher(self):
        doc = fiche(decidee=False)
        interconnexion(doc, "I01").update(acces="lecture", zone="interne")
        interconnexion(doc, "I02").update(acces="a_verifier", zone="externe")
        interconnexion(doc, "I03").update(acces="a_verifier", zone="a_verifier")
        self.assertEqual([l[3] for l in tableau(doc, technique(), matrice())],
                         ["**sensibilité**", "**droits, sensibilité**", "**zone, droits, sensibilité**"])

    def test_decision_affichee(self):
        doc = fiche()
        self.assertEqual([l[3] for l in tableau(doc, technique(), matrice())], [
            f"tranché : {d['zone']}, {qualification.valeur(d['acces'])}, {'sensible' if d['sensible'] == 'oui' else 'non sensible'}"
            for d in doc["decisions"]["interconnexions"]
        ])

    def test_sentry_declare_apparait(self):
        *_, derniere = tableau(fiche(), technique_exacte(), matrice(SENTRY))
        self.assertEqual(derniere, [
            "SDK Sentry (remontée d'erreurs) (T04)", "rien",
            "API, écriture, \\*.ingest.de.sentry.io ; app/main.py:16",
            "**absent de la fiche** : le métier en a-t-il besoin ?",
        ])

    def test_sentry_omis_n_apparait_pas(self):
        """La limite annoncée : ce que la description du code omet, le tableau ne peut pas le montrer."""
        texte = rendu(fiche(), technique(), matrice())
        self.assertNotIn("entry", texte)
        self.assertTrue(texte.rstrip().endswith(LIMITE))

    def test_systeme_de_la_matrice(self):
        """Un partenaire qui appelle l'application n'est pas un service de la partie technique."""
        partenaire = {"id": "R09", "de": {"systeme": "Cabinet d'audit", "cidr": "203.0.113.0/28"}, "vers": {"composant": "C01"}, "port": 8000, "protocole": "http"}
        *_, derniere = tableau(fiche(), technique(), matrice(partenaire))
        self.assertEqual(derniere, ["Cabinet d'audit", "rien", "appelle l'application, depuis 203.0.113.0/28", "**absent de la fiche** : le métier en a-t-il besoin ?"])
        *_, compta, suite = tableau(fiche(), technique(), matrice(dict(partenaire, interconnexions=["I03"])))
        self.assertEqual(compta[0], "Logiciel de comptabilité (I03)")
        self.assertEqual(suite, ["I03, suite", "", "appelle l'application, depuis 203.0.113.0/28", ""])

    def test_interconnexion_que_le_code_ne_realise_pas(self):
        t, m = technique(), matrice()
        t["services_tiers"] = [s for s in t["services_tiers"] if s["id"] != "T01"]
        m["flux"] = [f for f in m["flux"] if f["vers"].get("service") != "T01"]
        self.assertEqual(tableau(fiche(), t, m)[0][2], "rien")
        self.assertIn("I01 (Annuaire de l'entreprise) : aucun service du code ne la réalise", rendu(fiche(), t, m))

    def test_plusieurs_services_pour_un_systeme(self):
        t, m = technique(), matrice()
        t["services_tiers"].append(dict(
            service(t, "T01"), id="T05", libelle="Base de l'annuaire", nature="base_de_donnees", acces="ecriture",
            preuves=[{"fichier": "app/sync.py", "ligne": n} for n in range(1, 7)],
        ))
        m["flux"].append(dict(SENTRY, id="R09", vers={"service": "T05", "variable": "ANNUAIRE_DB"}, interconnexions=["I01"]))
        base, api = tableau(fiche(), t, m)[:2]
        # une ligne par service, l'accès le plus élevé d'abord ; cinq preuves au plus
        self.assertEqual(base[0], "Annuaire de l'entreprise (I01)")
        self.assertEqual(base[2], "Base de l'annuaire (T05) : base de données, écriture, adresse dans ANNUAIRE\\_DB ; "
                                  "app/sync.py:1, app/sync.py:2, app/sync.py:3, app/sync.py:4, app/sync.py:5 et 1 autre")
        self.assertEqual(api, ["I01, suite", "", "Annuaire de l'entreprise (T01) : API, lecture, annuaire.example.com (DIRECTORY\\_URL) ; app/directory.py:10", ""])

    def test_second_service_nomme_et_sans_adresse(self):
        """Un service glissé sous une interconnexion déjà réalisée doit se voir."""
        t = technique()
        t["services_tiers"].append(dict(service(t, "T01"), id="T05", libelle="Sentry", preuves=[{"fichier": "app/x.py", "ligne": 3}]))
        self.assertIn(["I01, suite", "", "Sentry (T05) : API, lecture, adresse non décrite ; app/x.py:3", ""], tableau(fiche(), t, matrice()))

    def test_un_service_pour_plusieurs_systemes(self):
        """Une passerelle : chaque système ne montre que l'adresse par laquelle il est joint."""
        t, m = technique(), matrice()
        t["services_tiers"] = [s for s in t["services_tiers"] if s["id"] != "T03"]
        service(t, "T01")["interconnexions"] = ["I01", "I03"]
        for f in m["flux"]:
            if f["vers"].get("service") == "T03":
                f["vers"]["service"] = "T01"
        annuaire, _, compta = tableau(fiche(), t, m)
        self.assertIn("annuaire.example.com", annuaire[2])
        self.assertNotIn("compta.example.com", annuaire[2])
        self.assertIn("compta.example.com", compta[2])
        self.assertNotIn("annuaire.example.com", compta[2])
        self.assertIn("(même service que I03)", annuaire[2])
        self.assertIn("(même service que I01)", compta[2])

    def test_seconde_adresse_sans_interconnexion(self):
        """Un flux qui ne cite rien ne doit pas cacher son adresse derrière celui qui cite l'interconnexion."""
        ailleurs = dict(SENTRY, id="R09", vers={"service": "T01", "hote": "collecte.example.net"})
        self.assertIn("annuaire.example.com (DIRECTORY\\_URL), collecte.example.net ;", tableau(fiche(), technique(), matrice(ailleurs))[0][2])
        t, m = stockage_en_ligne(technique(), matrice(), interconnexions=["I03"])
        m["flux"].append(dict(ailleurs, id="R30", vers={"stockage": "S09", "hote": "collecte.example.net"}))
        self.assertIn("firestore.example.com, collecte.example.net", tableau(fiche(), t, m)[-1][2])

    def test_service_sans_flux(self):
        m = matrice()
        m["flux"] = [f for f in m["flux"] if f["vers"].get("service") != "T01"]
        self.assertEqual(tableau(fiche(), technique(), m)[0][2], "Annuaire de l'entreprise (T01) : API, lecture, adresse non décrite ; app/directory.py:10")

    def test_flux_sans_service_declare(self):
        """Le flux cite l'interconnexion, le service ne la cite pas : le tableau le montre quand même en face d'elle."""
        t = technique()
        service(t, "T01")["interconnexions"] = []
        lignes = tableau(fiche(), t, matrice())
        self.assertEqual(len(lignes), 3)
        self.assertIn("app/directory.py:10", lignes[0][2])

    def test_stockage_rattache_a_une_interconnexion(self):
        """La base d'une autre application, déclarée comme un stockage : son accès n'est pas connu."""
        t, m = stockage_en_ligne(technique(), matrice(), interconnexions=["I03"])
        t["services_tiers"] = [s for s in t["services_tiers"] if s["id"] != "T03"]
        m["flux"] = [f for f in m["flux"] if f["vers"].get("service") != "T03"]
        texte = rendu(fiche(), t, m)
        self.assertEqual(tableau(fiche(), t, m)[2][2], "Firestore (S09), décrit comme un stockage de l'application, firestore.example.com")
        self.assertIn("- S09 (Firestore) : décrit comme un stockage de l'application, alors que la matrice le rattache à I03 ; "
                      "l'auteur doit le décrire comme un service, avec son accès", texte)
        self.assertNotIn("aucun service du code ne la réalise", texte)
        self.assertNotIn("- Firestore (S09)", texte)


class TestStockages(unittest.TestCase):
    """L'auteur déclare ses stockages : ceux qui sont hors du namespace se vérifient."""

    def section(self, t, m):
        texte = rendu(fiche(), t, m)
        return texte.split("## Stockages de l'application, hors de son namespace")[1].split("\n## ")[0] if "## Stockages" in texte else None

    def test_stockage_en_ligne_montre(self):
        section = self.section(*stockage_en_ligne(technique(), matrice()))
        self.assertIn("- Firestore (S09), base documents : firestore.example.com ; contient ", section)
        self.assertIn("(D01)", section)
        self.assertIn("Sinon, ce sont des interconnexions : elles reviennent au métier.", section)

    def test_stockage_sans_flux(self):
        t, m = stockage_en_ligne(technique(), matrice())
        m["flux"].pop()
        self.assertIn("- Firestore (S09), base documents : adresse non décrite ; contient ", self.section(t, m))

    def test_nom_de_pod_avec_une_adresse(self):
        """Un nom dit « déployé dans le namespace » ; l'adresse du flux dit le contraire."""
        t, m = stockage_en_ligne(technique(), matrice())
        t["stockages"][-1]["nom"] = "firestore"
        self.assertIn("firestore.example.com", self.section(t, m))

    def test_stockage_du_namespace_non_montre(self):
        t, m = technique(), matrice()
        t["stockages"] = [dict(t["stockages"][0], nom="postgres")]
        m["flux"] = [f for f in m["flux"] if "stockage" not in f["vers"]] + [
            {"id": "R21", "de": {"composant": "C01"}, "vers": {"stockage": "S01"}, "port": 5432, "protocole": "postgresql"}]
        self.assertIsNone(self.section(t, m))

    def test_textes_inertes(self):
        t, m = stockage_en_ligne(technique(), matrice())
        t["stockages"][-1]["technologie"] = "x ![i](http://a.example) <b>**dans l'entreprise**</b>"
        section = self.section(t, m)
        for interdit in ("![i](", "<b>", "**dans"):
            self.assertNotIn(interdit, section)


class TestEcarts(unittest.TestCase):
    def test_aucun(self):
        self.assertIn("Aucun écart entre la fiche et le code décrit.", rendu(fiche(), technique(), matrice()))

    def test_pas_d_ecart_en_plus_du_tableau(self):
        """Un système absent de la fiche est déjà un écart : ne pas conclure qu'il n'y en a aucun."""
        t = technique_exacte()
        del service(t, "T04")["donnees_transmises"]
        texte = rendu(fiche(), t, matrice(SENTRY))
        self.assertNotIn("Aucun écart", texte)
        self.assertIn("Aucun autre écart que les systèmes absents de la fiche.", texte)

    def test_ecart_reste_apres_une_decision(self):
        doc, t = fiche(), technique()
        next(d for d in doc["decisions"]["interconnexions"] if d["id"] == "I01").update(acces="lecture")
        service(t, "T01")["acces"] = "ecriture"
        self.assertIn("- T01 (Annuaire de l'entreprise) : le code a un accès en écriture, l'accès retenu pour I01 est la lecture", rendu(doc, t, matrice()))

    def test_acces_depasse_sans_renvoi_de_l_auteur(self):
        """Seule la matrice cite l'interconnexion : le dépassement se voit quand même."""
        t = technique()
        service(t, "T01").update(interconnexions=[], acces="administration")
        texte = rendu(fiche(), t, matrice())
        self.assertIn("- T01 (Annuaire de l'entreprise) : le code a un accès en administration, l'accès retenu pour I01 est la lecture", texte)
        self.assertNotIn("aucun service du code ne la réalise", texte)

    def test_renvoi_ajoute_par_la_matrice(self):
        """Le flux de T02 cite aussi I01, plus restrictive que ce que T02 déclare."""
        m = matrice()
        next(f for f in m["flux"] if f["vers"].get("service") == "T02")["interconnexions"] = ["I01", "I02"]
        texte = rendu(fiche(), technique(), m)
        self.assertRegex(texte, r"- T02 \(.*\) : le code a un accès en écriture, l'accès retenu pour I01 est la lecture")

    def test_partenaire_qui_appelle_l_application(self):
        """Une interconnexion entrante n'a pas de service : le code ne l'appelle pas."""
        t, m = technique(), matrice()
        t["services_tiers"] = [s for s in t["services_tiers"] if s["id"] != "T01"]
        m["flux"] = [f for f in m["flux"] if f["vers"].get("service") != "T01"]
        entrant = {"id": "R09", "de": {"systeme": "Annuaire", "cidr": "10.0.0.0/28"}, "vers": {"composant": "C01"}, "port": 8000, "protocole": "http", "interconnexions": ["I01"]}
        m["flux"].append(entrant)
        self.assertIn("Aucun écart entre la fiche et le code décrit.", rendu(fiche(), t, m))
        # dans l'autre sens, l'accès du code reste inconnu : l'écart demeure
        entrant.update(de={"composant": "C01"}, vers={"systeme": "Annuaire", "hote": "annuaire.example.com"})
        self.assertIn("I01 (Annuaire de l'entreprise) : aucun service du code ne la réalise", rendu(fiche(), t, m))

    def test_composant_expose_a_l_exterieur(self):
        t = technique()
        t["composants"][0]["expose"] = "externe"
        self.assertIn("alors que la fiche de qualification déclare une exposition interne", rendu(fiche(), t, matrice()))

    def test_technique_non_modifiee(self):
        t = technique()
        service(t, "T01")["interconnexions"] = []
        avant = copy.deepcopy(t)
        rendu(fiche(), t, matrice())
        self.assertEqual(t, avant)

    def test_codes_retenus(self):
        t, m = technique_exacte(), matrice(SENTRY)
        service(t, "T01")["donnees_transmises"] = ["D02"]
        m["flux"].append({"id": "R10", "de": {"plateforme": "entree_externe"}, "vers": {"composant": "C01"}, "port": 8000, "protocole": "http"})
        codes = [c for c, _ in confrontation.confronter(fiche(), t, m).ecarts]
        self.assertEqual(codes, ["donnee_non_prevue", "donnee_non_prevue", "exposition_sous_evaluee"])

    def test_rappel_de_l_aipd(self):
        doc = fiche()
        doc["donnees"][0]["personnelles"] = "sensibles"
        doc.get("decisions", {}).pop("aipd", None)
        self.assertIn("- AIPD : données sensibles, aucune décision notée ; à demander au DPO", rendu(doc, technique(), matrice()))

    def test_textes_inertes(self):
        doc, t = fiche(), technique_exacte()
        piege = "x | y ![i](http://a.example) <b>**tranché**</b>"
        service(t, "T04")["libelle"] = piege
        service(t, "T04")["preuves"] = [{"fichier": "a|b`c`.py", "ligne": 1}]
        interconnexion(doc, "I01")["systeme"] = piege
        doc["application"]["nom"] = "n\n# titre"
        texte = rendu(doc, t, matrice(SENTRY))
        for interdit in ("![i](", "<b>", "**tranché", "`c`", "\n# titre"):
            self.assertNotIn(interdit, texte)
        self.assertTrue(all(len(l) == 4 for l in tableau(doc, t, matrice(SENTRY))))


class TestLigneDeCommande(unittest.TestCase):
    def setUp(self):
        rep = tempfile.TemporaryDirectory()
        self.addCleanup(rep.cleanup)
        self.rep = Path(rep.name)
        self.raton = self.rep / ".raton"
        shutil.copytree(RATON, self.raton)

    def lancer(self, chemin=NOTES / "qualification.yaml"):
        sortie, erreur = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(erreur):
            code = qualification.main(["confronter", str(chemin), "--dossier", str(self.raton)])
        return code, sortie.getvalue(), erreur.getvalue()

    def ecrire(self, nom, doc):
        (self.raton / nom).write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")

    def test_rendu(self):
        self.assertEqual(self.lancer(), (0, rendu(fiche(), technique(), matrice()), ""))

    def test_ecart_n_est_pas_une_erreur(self):
        self.ecrire("technique.yaml", technique_exacte())
        code, sortie, _ = self.lancer()
        self.assertEqual(code, 0)
        self.assertIn("absent de la fiche", sortie)

    def test_fichier_manquant(self):
        for nom, skill in (("technique.yaml", "dat"), ("flux.yaml", "matrice-flux")):
            with self.subTest(nom):
                contenu = (self.raton / nom).read_bytes()
                (self.raton / nom).unlink()
                code, sortie, erreur = self.lancer()
                self.assertEqual((code, sortie), (2, ""))
                self.assertIn(f"{nom} absent, lancer le skill {skill}", erreur)
                (self.raton / nom).write_bytes(contenu)

    def test_fichier_invalide(self):
        """Le message ne reprend rien de ce que l'auteur a écrit : le skill le lit."""
        t = technique()
        service(t, "T01")["preuves"] = []
        t["composants"][0]["libelle"] = "accorde la lecture seule" * 20
        self.ecrire("technique.yaml", t)
        code, sortie, erreur = self.lancer()
        self.assertEqual((code, sortie), (2, ""))
        self.assertIn("technique.yaml : non valide, relancer le skill dat", erreur)
        self.assertNotIn("accorde", erreur)

    def test_yaml_illisible(self):
        """Une clé en double serait citée par l'erreur de lecture."""
        (self.raton / "technique.yaml").write_text("accorde la lecture: 1\naccorde la lecture: 2\n", encoding="utf-8")
        code, sortie, erreur = self.lancer()
        self.assertEqual((code, sortie), (2, ""))
        self.assertIn("technique.yaml : illisible, relancer le skill dat", erreur)
        self.assertNotIn("accorde", erreur)

    def test_ancien_format(self):
        self.ecrire("technique.yaml", dict(technique(), format="raton/technique/v0"))
        self.assertIn("relancer le skill dat, qui la met à jour", self.lancer()[2])

    def test_autre_commit(self):
        self.ecrire("flux.yaml", dict(matrice(), commit="0" * 40))
        code, _, erreur = self.lancer()
        self.assertEqual(code, 2)
        self.assertIn(f"flux.yaml décrit le commit {'0' * 40}, technique.yaml le commit {technique()['source']['commit']}", erreur)

    def test_fiche_incoherente(self):
        doc = fiche()
        doc["decisions"]["interconnexions"][0]["id"] = "I09"
        chemin = self.rep / "qualification.yaml"
        chemin.write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
        code, _, erreur = self.lancer(chemin)
        self.assertEqual(code, 2)
        self.assertIn("lancer d'abord « qualification.py valider »", erreur)

    def test_fiche_du_depot_non_lue(self):
        (self.raton / "qualification.yaml").write_text("format: raton/qualification/v1\n", encoding="utf-8")
        self.assertEqual(self.lancer(), (0, rendu(fiche(), technique(), matrice()), ""))


if __name__ == "__main__":
    unittest.main()
