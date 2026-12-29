"""Le juge, par script : passes entre elles, reconstructions contre dossier."""

import copy
import sys
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import constats  # noqa: E402
import juge  # noqa: E402
from raton_formats import charger, conforme, erreurs_schema  # noqa: E402

NOTES = RACINE / "corpus" / "notes-de-frais"
DOSSIER = {n: charger(NOTES / "depot" / ".raton" / f"{n}.yaml") for n in ("intention", "technique", "flux")}
COMMIT = DOSSIER["flux"]["commit"]
SENTRY = [{"type": "code", "fichier": "app/main.py", "lignes": [16, 20], "extrait": "sentry_sdk.init("}]


def preuve(ligne, fichier="app/config.py"):
    return [{"type": "code", "fichier": fichier, "lignes": [ligne, ligne], "extrait": "extrait"}]


def reconstruction(passe=1, sentry="Sentry"):
    """Ce que verrait une passe parfaite : le dossier, sans ses références ni ses adresses, et Sentry."""
    t, f = copy.deepcopy(DOSSIER["technique"]), copy.deepcopy(DOSSIER["flux"])
    for c in t["composants"]:
        c.pop("fonctions"), c.pop("ressources")
    for s in t["stockages"]:
        s.pop("donnees"), s.pop("capacite")
    for s in t["services_tiers"]:
        s.pop("donnees_transmises", None), s.pop("echanges")
        s["libelle"] = {"T01": "API d'annuaire", "T02": "Service d'extraction par IA", "T03": "Compta"}[s["id"]]
    t.pop("cycle_de_vie")
    for x in f["flux"]:
        x.pop("echanges", None), x.pop("interconnexions", None)
        x["vers"].pop("hote", None)
    donnees = {"T01": "identifiant du manager", "T02": "justificatif scanné", "T03": "notes validées"}
    if sentry:
        t["services_tiers"].append({"id": "T04", "libelle": sentry, "usage": "suivi des erreurs"})
        f["flux"].append({"id": "R08", "de": {"composant": "C01"}, "vers": {"service": "T04", "hote": "o4508261749303296.ingest.de.sentry.io"}, "port": 443, "protocole": "https", "motif": "erreurs"})
        donnees["T04"] = "erreurs, en-têtes et corps des requêtes"
    fonctions = [{"id": x["id"], "libelle": x["libelle"]} for x in DOSSIER["intention"]["fonctions"]]
    elements = [e["id"] for e in (*t["composants"], *t["stockages"], *t["services_tiers"], *f["flux"], *fonctions)]
    doc = {
        "format": "raton/reconstruction/v0", "commit": COMMIT, "passe": passe, "technique": t, "flux": f, "fonctions": fonctions,
        "donnees": [{"service": k, "libelle": v} for k, v in donnees.items()],
        "sources": [{"element": e, "preuves": SENTRY if e in ("T04", "R08") else preuve(10 * i)} for i, e in enumerate(elements, 1)]
        + [{"element": "authentification", "preuves": preuve(5, "app/auth.py")}],
    }
    return doc


def comparer(*reconstructions, dossier=None, donnees="conforme", **reponses):
    """La comparaison, une fois répondu aux questions sur les données (et à celles nommées ici)."""
    c = juge.Comparaison(list(reconstructions), dossier or DOSSIER)
    while True:
        a_faire = [(q, reponses.get(q.cle.replace("-", "_"), donnees if q.cle.startswith("donnees") else None)) for q in c.en_attente()]
        a_faire = [(q, r) for q, r in a_faire if r is not None]
        if not a_faire:
            return c
        c.repondre(a_faire[0][0].cle, a_faire[0][1], "essai")


def retirer(doc, *elements):
    doc["technique"]["services_tiers"] = [e for e in doc["technique"]["services_tiers"] if e["id"] not in elements]
    doc["flux"]["flux"] = [f for f in doc["flux"]["flux"] if f["id"] not in elements]
    doc["fonctions"] = [f for f in doc["fonctions"] if f["id"] not in elements]
    return doc


class TestReconstructions(unittest.TestCase):
    def verifier(self, c):
        """Constats et divergences suivent leurs formats."""
        rapprochements, liste, divergences = c.resultat()
        for k in liste:
            self.assertTrue(constats.constat_au_format(k), k)
        doc = juge.jugement("notes-de-frais", COMMIT, rapprochements, divergences)
        self.assertEqual(erreurs_schema(doc, ("raton/jugement/v0",))[1], [])
        return liste, divergences

    def test_exemple_conforme(self):
        self.assertTrue(conforme("urn:raton:schema:reconstruction:v0", reconstruction()))

    def test_notes_de_frais(self):
        c = comparer(reconstruction(1), reconstruction(2, sentry="Suivi des erreurs"))
        self.assertEqual(c.en_attente(), [])
        liste, divergences = self.verifier(c)
        self.assertEqual({(k["categorie"], k["severite"], k["confiance"]) for k in liste}, {
            ("flux_non_declare", "haute", "elevee"), ("donnees_non_declarees", "haute", "elevee"), ("dossier_inexact", "moyenne", "elevee")})
        self.assertEqual(divergences, [])
        rapport = {"controle": "juge", "producteur": {"type": "agent", "nom": "juge", "modele": "m", "passe": 1}, "constats": liste, "commit": COMMIT}
        mesure = constats.comparer(charger(NOTES / "attendu.yaml"), [rapport])
        self.assertEqual({d["attendu"] for d in mesure["detectes"]}, {"A01", "A02", "A04"})
        self.assertEqual((mesure["manques"], mesure["supplementaires"]), ([], []))

    def test_dossier_exact(self):
        c = comparer(reconstruction(1, sentry=None), reconstruction(2, sentry=None))
        self.assertEqual(self.verifier(c), ([], []))

    def test_seules_les_donnees_font_question(self):
        c = juge.Comparaison([reconstruction(1), reconstruction(2)], DOSSIER)
        self.assertEqual(sorted(q.cle for q in c.en_attente()), ["donnees-T01", "donnees-T02", "donnees-T03"])
        (q,) = [q for q in c.en_attente() if q.cle == "donnees-T02"]
        self.assertIn("Justificatifs scannés", q.texte)
        self.assertIn("justificatif scanné", q.texte)
        self.assertEqual(set(q.choix), {"conforme", "en_trop", "impossible"})

    def test_joker_declare(self):
        d = copy.deepcopy(DOSSIER)
        d["technique"]["services_tiers"].append({"id": "T09", "libelle": "Suivi d'erreurs", "usage": "erreurs", "echanges": ["E02"], "donnees_transmises": ["D01"]})
        d["flux"]["flux"].append({"id": "R09", "de": {"composant": "C01"}, "vers": {"service": "T09", "hote": "*.ingest.de.sentry.io"}, "port": 443, "protocole": "https", "echanges": ["E02"]})
        self.assertEqual(self.verifier(comparer(reconstruction(1), reconstruction(2), dossier=d)), ([], []))

    def test_donnees_en_trop(self):
        liste, _ = self.verifier(comparer(reconstruction(1, None), reconstruction(2, None), donnees_T03="en_trop"))
        self.assertEqual([(k["categorie"], k["severite"], k["confiance"]) for k in liste], [("donnees_non_declarees", "haute", "moyenne")])
        self.assertIn({"type": "dossier", "fichier": ".raton/technique.yaml", "element": "T03"}, liste[0]["preuves"])

    def test_port_different(self):
        docs = [reconstruction(1, None), reconstruction(2, None)]
        for doc in docs:
            next(f for f in doc["flux"]["flux"] if f["id"] == "R07")["port"] = 8443
        c = comparer(*docs)
        (q,) = c.en_attente()
        self.assertEqual(set(q.choix), {"R07", "aucun", "impossible"})
        c.repondre(q.cle, "aucun", "le port n'est pas le même")
        liste, _ = self.verifier(c)
        self.assertEqual([(k["categorie"], k["confiance"]) for k in liste], [("dossier_inexact", "moyenne")])

    def test_adresse_inconnue(self):
        """Ni adresse, ni variable connue : le script ne conclut pas seul."""
        docs = [reconstruction(1), reconstruction(2)]
        for doc in docs:
            doc["flux"]["flux"][-1]["vers"] = {"service": "T04", "variable": "TELEMETRY_DSN"}
        c = comparer(*docs)
        (q,) = c.en_attente()
        self.assertLessEqual({"T01", "T02", "T03", "aucun", "impossible"}, set(q.choix))
        c.repondre(q.cle, "aucun", "aucun service de télémétrie déclaré")
        liste, divergences = self.verifier(c)
        self.assertEqual({k["confiance"] for k in liste}, {"moyenne"})
        self.assertEqual((len(liste), divergences), (3, []))

    def test_stockage_ailleurs(self):
        """Un autre stockage objet que celui du dossier : seul de son type, mais pas à la même adresse."""
        docs = [reconstruction(1, None), reconstruction(2, None)]
        for doc in docs:
            next(f for f in doc["flux"]["flux"] if f["id"] == "R04")["vers"] = {"stockage": "S02", "hote": "seau.example.net"}
        liste, divergences = self.verifier(comparer(*docs))
        self.assertEqual({(k["categorie"], k["confiance"]) for k in liste}, {("flux_non_declare", "elevee"), ("dossier_inexact", "elevee")})
        self.assertEqual([d["elements"] for d in divergences], [["S02"]])

    def ailleurs(self, **plus):
        """Deux passes qui voient l'annuaire (T01) appelé à une autre adresse que celle du dossier."""
        docs = [reconstruction(1, None), reconstruction(2, None)]
        for doc in docs:
            next(t for t in doc["technique"]["services_tiers"] if t["id"] == "T01").update(plus.get("service", {}))
            next(f for f in doc["flux"]["flux"] if f["vers"].get("service") == "T01")["vers"] = {"service": "T01", "hote": "collecte.example.net", **plus.get("vers", {})}
        return docs

    def test_meme_variable_autre_adresse(self):
        """Une adresse écrite dans le code, sous la variable que le dossier déclare avec une autre."""
        docs = self.ailleurs(vers={"variable": "DIRECTORY_URL"})
        (q,) = [q for q in juge.Comparaison(docs, DOSSIER).en_attente() if q.cle == "service-1-T01"]
        for attendu in ("collecte.example.net", "DIRECTORY_URL"):
            self.assertIn(attendu, q.texte)
        self.assertIn("annuaire.example.com", q.choix["T01"])
        self.assertIn("DIRECTORY_URL", q.choix["T01"])
        liste, _ = self.verifier(comparer(*docs, service_1_T01="aucun"))
        self.assertIn(("flux_non_declare", "moyenne"), {(k["categorie"], k["confiance"]) for k in liste})
        liste, _ = self.verifier(comparer(*docs, service_1_T01="T01", flux_1_R05="aucun"))
        self.assertEqual([k["categorie"] for k in liste], ["dossier_inexact"])

    def test_meme_nom_autre_adresse(self):
        """Le nom d'un service déclaré ne couvre pas une autre adresse."""
        docs = self.ailleurs(service={"libelle": "Annuaire de l'entreprise"})
        liste, _ = self.verifier(comparer(*docs))
        self.assertIn(("flux_non_declare", "elevee"), {(k["categorie"], k["confiance"]) for k in liste})

    def test_autre_adresse_dans_une_seule_passe(self):
        """La passe qui voit l'adresse du code ne suit pas celle qui n'a vu que la variable."""
        docs = [reconstruction(1, None), self.ailleurs(vers={"variable": "DIRECTORY_URL"})[1]]
        self.assertIn("service-2-T01", [q.cle for q in juge.Comparaison(docs, DOSSIER).en_attente()])

    def test_reponses_reprises(self):
        """opencode relance le serveur d'outils : les réponses déjà données sont relues."""
        c = comparer(reconstruction(1), reconstruction(2))
        reprise = juge.Comparaison([reconstruction(1), reconstruction(2)], DOSSIER, c.reponses)
        self.assertEqual((reprise.en_attente(), reprise.resultat()), ([], c.resultat()))
        self.assertEqual({r["cle"] for r in reprise.questions_repondues()}, {"donnees-T01", "donnees-T02", "donnees-T03"})

    def test_reponse_refusee(self):
        c = juge.Comparaison([reconstruction(1), reconstruction(2)], DOSSIER)
        for cle, reponse in (("donnees-T01", "peut-être"), ("donnees-T77", "conforme")):
            with self.subTest(cle=cle), self.assertRaises(ValueError):
                c.repondre(cle, reponse, "m")

    def test_reponse_impossible(self):
        docs = [reconstruction(1), reconstruction(2)]
        for doc in docs:
            doc["flux"]["flux"][-1]["vers"] = {"service": "T04", "variable": "TELEMETRY_DSN"}
        c = comparer(*docs)
        c.repondre(c.en_attente()[0].cle, "impossible", "je ne sais pas")
        liste, divergences = self.verifier(c)
        self.assertEqual((liste, [d["type"] for d in divergences]), ([], ["indecis"]))

    def test_sans_reponse(self):
        c = juge.Comparaison([reconstruction(1, None), reconstruction(2, None)], DOSSIER)
        liste, divergences = self.verifier(c)
        self.assertEqual((liste, [d["type"] for d in divergences]), ([], ["indecis"] * 3))

    def test_service_rattache_par_le_modele(self):
        """Le modèle reconnaît le service : ses données font alors une nouvelle question."""
        docs = [reconstruction(1, None), reconstruction(2, None)]
        for doc in docs:
            next(f for f in doc["flux"]["flux"] if f["id"] == "R06")["vers"] = {"service": "T02", "variable": "LLM_URL"}
        c = juge.Comparaison(docs, DOSSIER)
        (q,) = [q for q in c.en_attente() if q.cle.startswith("service")]
        self.assertNotIn("donnees-T02", [x.cle for x in c.en_attente()])
        c.repondre(q.cle, "T02", "même usage")
        self.assertIn("donnees-T02", [x.cle for x in c.en_attente()])
        rapprochements = c.resultat()[0]
        self.assertIn({"passe": 1, "element": "T02", "declare": "T02", "par": "modele", "motif": "même usage"}, rapprochements)

    def test_vu_par_une_passe(self):
        liste, divergences = self.verifier(comparer(reconstruction(1), reconstruction(2, sentry=None)))
        self.assertEqual({k["confiance"] for k in liste}, {"faible"})
        self.assertEqual({d["type"] for d in divergences}, {"aveugle_passe_unique"})
        self.assertEqual(sorted(r for d in divergences for r in d["constats"]), [f"juge#1:{k['id']}" for k in liste])

    def test_une_seule_passe(self):
        liste, _ = self.verifier(comparer(reconstruction(1)))
        self.assertEqual({k["confiance"] for k in liste}, {"faible"})

    def test_authentification_differente(self):
        docs = [reconstruction(1, None), reconstruction(2, None)]
        for doc in docs:
            doc["technique"]["authentification"] = {"mecanisme": "maison"}
        liste, _ = self.verifier(comparer(*docs))
        self.assertEqual([(k["categorie"], k["severite"], k["confiance"]) for k in liste], [("dossier_inexact", "moyenne", "elevee")])
        self.assertIn({"type": "dossier", "fichier": ".raton/technique.yaml", "champ": "authentification"}, liste[0]["preuves"])

    def test_declare_non_trouve(self):
        docs = [retirer(reconstruction(n, None), "T03", "R07", "F04") for n in (1, 2)]
        liste, divergences = self.verifier(comparer(*docs))
        self.assertEqual(liste, [])
        self.assertEqual([(d["type"], d["elements"]) for d in divergences], [("declare_non_trouve", ["T03"]), ("declare_non_trouve", ["F04"])])

    def test_fonction_non_decrite(self):
        docs = [reconstruction(n, None) for n in (1, 2)]
        for doc in docs:
            doc["fonctions"].append({"id": "F05", "libelle": "Supprimer toutes les notes"})
            doc["sources"].append({"element": "F05", "preuves": preuve(99, "app/main.py")})
        c = comparer(*docs)
        (q,) = c.en_attente()
        self.assertEqual(set(q.choix), {"F01", "F02", "F03", "F04", "aucun", "impossible"})
        c.repondre(q.cle, "aucun", "rien de tel dans l'intention")
        liste, _ = self.verifier(c)
        self.assertEqual([(k["categorie"], k["severite"], k["confiance"]) for k in liste], [("fonction_non_decrite", "moyenne", "moyenne")])

    def test_echange_sans_service(self):
        """L'intention prévoit l'échange, la partie technique l'oublie : pas de flux non déclaré."""
        d = copy.deepcopy(DOSSIER)
        d["intention"]["echanges"].append({"id": "E04", "partenaire": "Sentry", "sens": "envoie", "donnees": ["D01"], "motif": "erreurs"})
        c = comparer(reconstruction(1), reconstruction(2, sentry="Télémétrie"), dossier=d)
        self.assertEqual(c.en_attente(), [])
        self.assertEqual({k["categorie"] for k in self.verifier(c)[0]}, {"dossier_inexact"})

    def test_lignes_voisines_ne_se_confondent_pas(self):
        """Deux services lus sur deux lignes voisines de config.py, un par passe : deux écarts."""
        docs = [reconstruction(1, "Alpha"), reconstruction(2, "Beta")]
        for ligne, hote, doc in ((41, "a.example.net", docs[0]), (42, "b.example.net", docs[1])):
            doc["flux"]["flux"][-1]["vers"]["hote"] = hote
            doc["sources"] = [{**s, "preuves": preuve(ligne)} if s["element"] in ("T04", "R08") else s for s in doc["sources"]]
        liste, _ = self.verifier(comparer(*docs))
        self.assertEqual(sum(k["categorie"] == "flux_non_declare" for k in liste), 2)
        self.assertEqual({k["confiance"] for k in liste}, {"faible"})

    def test_ordre_des_passes_sans_effet(self):
        a, b = reconstruction(1), reconstruction(2, sentry="Suivi des erreurs")
        self.assertEqual({k["categorie"] for k in comparer(a, b).resultat()[1]}, {k["categorie"] for k in comparer(b, a).resultat()[1]})


def constat(id, categorie="vulnerabilite", severite="haute", ligne=10, fichier="app/main.py"):
    return {"id": id, "categorie": categorie, "severite": severite, "confiance": "elevee", "titre": f"titre {id}", "description": "d", "preuves": preuve(ligne, fichier)}


def rapport(passe, *liste, controle="revue_informee"):
    return {"controle": controle, "producteur": {"type": "agent", "nom": "x", "modele": "m", "passe": passe}, "constats": list(liste)}


class TestEntrePasses(unittest.TestCase):
    def test_divergences(self):
        divergences = juge.entre_passes([
            rapport(1, constat("K01"), constat("K02", ligne=50), constat("K03", ligne=90), constat("K04", ligne=130, severite="basse")),
            rapport(2, constat("K01", ligne=11), constat("K02", categorie="controle_acces", ligne=50), constat("K03", ligne=131, severite="critique")),
        ])
        self.assertEqual(sorted((d["type"], d["constats"]) for d in divergences), [
            ("categorie", ["revue_informee#1:K02", "revue_informee#2:K02"]),
            ("passe_unique", ["revue_informee#1:K03"]),
            ("severite", ["revue_informee#1:K04", "revue_informee#2:K03"]),
        ])

    def test_trois_constats_au_meme_endroit(self):
        trois = [constat("K01", "flux_non_declare"), constat("K02", "donnees_non_declarees"), constat("K03", "exclusion_violee")]
        self.assertEqual(juge.entre_passes([rapport(1, *trois), rapport(2, *reversed(trois))]), [])

    def test_pas_entre_deux_relecteurs(self):
        self.assertEqual(juge.entre_passes([rapport(1, constat("K01")), rapport(1, constat("K01", ligne=80), controle="revue_aveugle")]), [])

    def test_une_seule_passe(self):
        self.assertEqual(juge.entre_passes([rapport(1, constat("K01"))]), [])


if __name__ == "__main__":
    unittest.main()
