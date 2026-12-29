"""Tests de la notation de l'application (note.py).

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests
"""

import contextlib
import copy
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import note  # noqa: E402
import raton_formats  # noqa: E402

NOTES = RACINE / "corpus" / "notes-de-frais"
DOC_NOTE = RACINE / "docs" / "formats" / "note.md"
DOC_CONSTATS = RACINE / "docs" / "formats" / "constats.md"
SHA = "4e3d3e49bc553b5ff0d6f7203f4791cf783997fb"


def fiche():
    return raton_formats.charger(NOTES / "qualification.yaml")


def rapport_de_la_doc():
    """Le rapport de revue informée donné en exemple dans le format des constats."""
    blocs = re.findall(r"```yaml\n(.*?)```", DOC_CONSTATS.read_text(encoding="utf-8"), re.S)
    return raton_formats.dates_en_texte(yaml.safe_load(next(b for b in blocs if "raton/rapport/v0" in b)))


def rapport(controle, constats, passe=None, commit=SHA):
    producteur = {"type": "agent", "nom": controle, "modele": "exemple", "passe": passe or 1}
    return {
        "format": "raton/rapport/v0",
        "controle": controle,
        "producteur": producteur,
        "commit": commit,
        "date": "2026-11-17T10:00:00Z",
        "perimetre": {"verifie": ["code"], "non_verifie": [{"element": "exécution", "motif": "statique"}]},
        "constats": constats,
    }


def constat(id_, categorie="vulnerabilite", severite="haute", confiance="elevee", fichier="app/main.py", lignes=(10, 12)):
    return {
        "id": id_,
        "categorie": categorie,
        "severite": severite,
        "confiance": confiance,
        "titre": f"Constat {id_}",
        "description": "description",
        "preuves": [{"type": "code", "fichier": fichier, "lignes": list(lignes), "extrait": "extrait probant"}],
    }


def execution(*entrees, commit=SHA, application="notes-de-frais"):
    """Manifeste d'une exécution, avec (contrôle, outil, statut) pour chaque outil lancé."""
    controles = []
    for controle, outil, statut in entrees:
        e = {"controle": controle, "outil": {"nom": outil, "version": "1.0.0"}, "statut": statut}
        if statut == "fait":
            e |= {"rapport": f"rapports/{controle}-{outil}.yaml", "constats": 0,
                  "verification": {"verifies": 0, "refutes": 0, "non_verifiables": 0}}
        else:
            e["motif"] = "chart illisible"
        controles.append(e)
    return {"format": "raton/execution/v0", "application": application, "commit": commit, "date": "2026-12-27T10:00:00Z",
            "fiche": {"empreinte": "sha256:" + "0" * 64, "palier": 3}, "controles": controles}


def rapports_du_corrige():
    """Ce que produiraient les contrôles s'ils trouvaient tout le corrigé du cas."""
    attendu = raton_formats.charger(NOTES / "attendu.yaml")
    par_controle = {}
    for c in attendu["constats"]:
        for ctl in c["detecte_par"]:
            c2 = {k: v for k, v in c.items() if k != "detecte_par"}
            par_controle.setdefault(ctl, []).append(c2)
    return [rapport(ctl, cs) for ctl, cs in par_controle.items()]


class TestBareme(unittest.TestCase):
    def test_sans_constat(self):
        points, total, lettre, plafond = note.bareme([])
        self.assertEqual((total, lettre, plafond), (100, "A", None))
        self.assertEqual(set(points.values()), {20})

    def test_chaque_categorie_a_un_axe(self):
        enum = json.loads((raton_formats.SCHEMAS / "constat.schema.json").read_text(encoding="utf-8"))["$defs"]["categorie"]["enum"]
        self.assertEqual(sorted(note.AXE_DE), sorted(enum))

    def test_cout_par_severite_et_plancher(self):
        comptes = [{"categorie": "licence", "severite": s} for s in ("moyenne", "basse")]
        points, total, lettre, _ = note.bareme(comptes)
        self.assertEqual(points["dependances"], 13)
        self.assertEqual((total, lettre), (93, "A"))
        comptes = [{"categorie": "licence", "severite": "moyenne"}] * 6
        points, total, _, _ = note.bareme(comptes)
        self.assertEqual(points["dependances"], 0)
        self.assertEqual(total, 80)

    def test_seuils(self):
        for total, lettre in ((100, "A"), (90, "A"), (89, "B"), (75, "B"), (74, "C"), (60, "C"), (59, "D"), (40, "D"), (39, "E"), (0, "E")):
            with self.subTest(total=total):
                self.assertEqual(note.lettre_du_total(total), lettre)

    def test_plafonds(self):
        _, total, lettre, plafond = note.bareme([{"categorie": "licence", "severite": "haute"}])
        self.assertEqual((total, lettre, plafond), (90, "C", {"lettre": "C", "severite": "haute"}))
        _, total, lettre, plafond = note.bareme([{"categorie": "secret_expose", "severite": "critique"}])
        self.assertEqual((total, lettre, plafond), (80, "E", {"lettre": "E", "severite": "critique"}))

    def test_plafond_sans_effet_si_la_note_est_deja_basse(self):
        comptes = [{"categorie": c, "severite": "critique"} for c in ("licence", "deploiement", "dossier_inexact", "vulnerabilite")]
        comptes.append({"categorie": "flux_non_declare", "severite": "haute"})
        _, total, lettre, _ = note.bareme(comptes)
        self.assertEqual((total, lettre), (10, "E"))


class TestRegroupement(unittest.TestCase):
    def test_meme_probleme_dans_deux_rapports(self):
        rapports = [
            rapport("revue_informee", [constat("R01", severite="moyenne")]),
            rapport("juge", [constat("J07", severite="haute", lignes=(11, 11))]),
        ]
        groupes = note.regrouper(rapports)
        self.assertEqual(len(groupes), 1)
        self.assertEqual(groupes[0]["ref"], "juge#1:J07")
        self.assertEqual(groupes[0]["severite"], "haute")
        self.assertEqual(groupes[0]["aussi"], ["revue_informee#1:R01"])

    def test_deux_constats_d_un_meme_rapport_restent_distincts(self):
        groupes = note.regrouper([rapport("secrets", [constat("S1", "secret_expose"), constat("S2", "secret_expose", lignes=(11, 11))])])
        self.assertEqual([g["ref"] for g in groupes], ["secrets#1:S1", "secrets#1:S2"])

    def test_deux_constats_reunis_par_un_autre_rapport(self):
        """Un constat d'Opengrep, qui regroupe les endroits d'une règle, touche les deux secrets de
        Betterleaks : ils restent deux secrets."""
        large = constat("S01", "secret_expose")
        large["preuves"] += constat("S01", "secret_expose", fichier="app/autre.py")["preuves"]
        secrets = rapport("secrets", [constat("R01", "secret_expose"), constat("R02", "secret_expose", fichier="app/autre.py")])
        for rapports in ([secrets, rapport("sast", [large])], [rapport("sast", [large]), secrets]):
            groupes = note.regrouper(rapports)
            self.assertEqual(sorted(len(g["aussi"]) for g in groupes), [0, 1])
            self.assertEqual(sum(g["ref"].startswith("secrets") or any(a.startswith("secrets") for a in g["aussi"]) for g in groupes), 2)

    def test_autre_categorie_ou_autre_endroit_distincts(self):
        rapports = [
            rapport("revue_informee", [constat("R01")], passe=1),
            rapport("revue_informee", [constat("R01", "controle_acces"), constat("R02", fichier="app/auth.py")], passe=2),
        ]
        self.assertEqual([g["ref"] for g in note.regrouper(rapports)], ["revue_informee#1:R01", "revue_informee#2:R01", "revue_informee#2:R02"])

    def test_rapports_homonymes(self):
        r = rapport("sast", [constat("X1")])
        r["producteur"] = {"type": "outil", "nom": "opengrep", "version": "1"}
        self.assertEqual(note.prefixes([r, copy.deepcopy(r)]), ["sast", "sast~2"])

    def test_confiance_la_plus_haute_du_groupe(self):
        rapports = [rapport("revue_informee", [constat("R01", confiance="faible")]), rapport("juge", [constat("J01", confiance="moyenne")])]
        self.assertEqual(note.regrouper(rapports)[0]["confiance"], "moyenne")


class TestNoter(unittest.TestCase):
    def test_exemple_de_la_doc(self):
        n = note.noter(fiche(), [rapport_de_la_doc()])
        self.assertEqual((n["total"], n["lettre"], n["provisoire"]), (80, "C", True))
        self.assertEqual(len(n["controles_manquants"]), 11)
        self.assertEqual(n["prochaine_lettre"], {"lettre": "A", "total": 100, "corriger": ["revue_informee#1:R01", "revue_informee#1:R02"]})
        self.assertEqual([c["ref"] for c in n["non_comptes"]], ["revue_informee#1:R03"])

    def test_corrige_complet(self):
        n = note.noter(fiche(), rapports_du_corrige())
        self.assertEqual([c["ref"] for c in n["constats"]], ["revue_informee#1:A01", "revue_informee#1:A02", "revue_informee#1:A03",
                                                            "juge#1:A04", "chaine_approvisionnement#1:A05",
                                                            "palier_kubernetes#1:A06", "palier_kubernetes#1:A07"])
        self.assertEqual(n["constats"][0]["aussi"], ["juge#1:A01", "analyse_dynamique#1:A01"])
        points = {a["axe"]: a["points"] for a in n["axes"]}
        self.assertEqual((points["intention"], points["dossier"], points["dependances"], points["production"]), (0, 15, 10, 0))
        self.assertEqual((n["total"], n["lettre"]), (45, "D"))
        self.assertEqual(n["prochaine_lettre"], {"lettre": "C", "total": 65, "corriger": [f"revue_informee#1:A0{i}" for i in (1, 2, 3)]})

    def test_soupcon_non_compte(self):
        n = note.noter(fiche(), [rapport("revue_informee", [constat("R01", confiance="faible")])])
        self.assertEqual((n["total"], n["lettre"], n["constats"]), (100, "A", []))
        self.assertIn("confiance faible", n["non_comptes"][0]["motif"])
        self.assertIsNone(n["prochaine_lettre"])

    def test_note_complete_quand_tous_les_controles_ont_tourne(self):
        rapports = [rapport(c, []) for c in fiche()["exigences"]["controles"]]
        n = note.noter(fiche(), rapports)
        self.assertEqual((n["provisoire"], n["controles_manquants"]), (False, []))

    def test_un_outil_en_echec_rend_la_note_provisoire(self):
        """Le rapport d'hadolint ne cache pas l'échec de Trivy sur le même contrôle."""
        rapports = [rapport(c, []) for c in fiche()["exigences"]["controles"]]
        for statut in ("echec", "non_outille"):
            with self.subTest(statut=statut):
                n = note.noter(fiche(), rapports, [execution(("palier_kubernetes", "hadolint", "fait"), ("palier_kubernetes", "trivy", statut))])
                self.assertEqual((n["provisoire"], n["controles_manquants"]), (True, ["palier_kubernetes"]))
                self.assertEqual((n["total"], n["lettre"]), (100, "A"))  # un échec ne fait pas perdre de points
                self.assertEqual(raton_formats.erreurs_schema(n, (note.FORMAT,)), (note.FORMAT, []))
        n = note.noter(fiche(), rapports, [execution(("palier_kubernetes", "hadolint", "fait"), ("palier_kubernetes", "trivy", "fait"))])
        self.assertEqual((n["provisoire"], n["controles_manquants"]), (False, []))

    def test_echec_d_un_controle_non_exige(self):
        f = fiche()
        f["exigences"]["controles"].remove("palier_kubernetes")
        n = note.noter(f, [rapport(c, []) for c in f["exigences"]["controles"]], [execution(("palier_kubernetes", "trivy", "echec"))])
        self.assertFalse(n["provisoire"])

    def test_execution_d_une_autre_revue_refusee(self):
        for autre, message in ((execution(commit="0" * 40), "autre commit"), (execution(application="autre-application"), "autre application")):
            with self.subTest(message=message), self.assertRaisesRegex(raton_formats.ErreurFormat, message):
                note.noter(fiche(), [rapport("sast", [])], [execution(), autre])

    def test_deux_manifestes(self):
        """Celui des contrôles et celui de la revue par agents : l'échec d'une passe compte."""
        rapports = [rapport(c, []) for c in fiche()["exigences"]["controles"]]
        agents = execution()
        agents["controles"] = [{"controle": "revue_informee", "agent": {"nom": "relecteur-informe", "modele": "m", "passe": 2}, "statut": "echec", "motif": "délai dépassé"}]
        self.assertEqual(raton_formats.erreurs_schema(agents, (note.EXECUTION,))[1], [])
        n = note.noter(fiche(), rapports, [execution(("sast", "opengrep", "echec")), agents])
        self.assertEqual(n["controles_manquants"], ["sast", "revue_informee"])

    def test_un_seul_commit(self):
        with self.assertRaisesRegex(raton_formats.ErreurFormat, "plusieurs commits"):
            note.noter(fiche(), [rapport("sast", []), rapport("secrets", [], commit="0" * 40)])
        with self.assertRaisesRegex(raton_formats.ErreurFormat, "aucun rapport"):
            note.noter(fiche(), [])

    def test_conforme_au_schema(self):
        for rapports in ([rapport_de_la_doc()], rapports_du_corrige(), [rapport("sast", [])]):
            n = note.noter(fiche(), rapports)
            self.assertEqual(raton_formats.erreurs_schema(n, (note.FORMAT,)), (note.FORMAT, []))


class TestRendu(unittest.TestCase):
    def test_rendu_dans_la_doc(self):
        """Le rendu montré dans docs/formats/note.md est celui du script."""
        md = note.rendre(note.noter(fiche(), [rapport_de_la_doc()]), "Notes de frais")
        doc = DOC_NOTE.read_text(encoding="utf-8")
        bloc = re.search(r"```markdown\n(.*?)```", doc, re.S).group(1)
        self.assertEqual(bloc, md)

    def test_rendu_neutralise_les_titres(self):
        r = rapport("revue_informee", [dict(constat("R01"), titre="[cliquer](https://exemple.invalid) <b>")])
        md = note.rendre(note.noter(fiche(), [r]))
        self.assertIn("\\[cliquer\\](https://exemple.invalid) \\<b\\>", md)

    def test_rendu_note_maximale(self):
        md = note.rendre(note.noter(fiche(), [rapport(c, []) for c in fiche()["exigences"]["controles"]]))
        self.assertIn("# Note A\n", md)
        self.assertIn("La note est au maximum", md)
        self.assertNotIn("Provisoire", md)


class TestLigneDeCommande(unittest.TestCase):
    def lancer(self, *args):
        sortie, erreur = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(erreur):
            code = note.main(list(args))
        return code, sortie.getvalue(), erreur.getvalue()

    def ecrire(self, rep, nom, doc):
        chemin = Path(rep) / nom
        chemin.write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
        return str(chemin)

    def test_noter(self):
        with tempfile.TemporaryDirectory() as rep:
            r = self.ecrire(rep, "r.yaml", rapport_de_la_doc())
            code, sortie, _ = self.lancer("noter", str(NOTES / "qualification.yaml"), r)
            self.assertEqual(code, 0)
            self.assertIn("note C (provisoire)", sortie)
            code, sortie, _ = self.lancer("noter", str(NOTES / "qualification.yaml"), r, "--json")
            self.assertEqual(json.loads(sortie)["lettre"], "C")

    def test_avec_l_execution(self):
        with tempfile.TemporaryDirectory() as rep:
            r = self.ecrire(rep, "r.yaml", rapport("sast", []))
            e = self.ecrire(rep, "execution.yaml", execution(("sast", "opengrep", "fait"), ("sast", "autre", "echec")))
            code, sortie, erreur = self.lancer("noter", str(NOTES / "qualification.yaml"), r, "--execution", e, "--json")
            self.assertEqual(code, 0, erreur)
            self.assertIn("sast", json.loads(sortie)["controles_manquants"])
            invalide = self.ecrire(rep, "e.yaml", {"format": "raton/execution/v0"})
            code, _, erreur = self.lancer("noter", str(NOTES / "qualification.yaml"), r, "--execution", invalide)
            self.assertEqual(code, 2)
            self.assertIn("e.yaml", erreur)

    def test_fiche_brouillon_refusee(self):
        brouillon = fiche()
        del brouillon["validation"]
        with tempfile.TemporaryDirectory() as rep:
            code, _, erreur = self.lancer("noter", self.ecrire(rep, "f.yaml", brouillon), self.ecrire(rep, "r.yaml", rapport_de_la_doc()))
        self.assertEqual(code, 2)
        self.assertIn("non validée", erreur)

    def test_rapport_invalide_refuse(self):
        r = rapport_de_la_doc()
        r["constats"][0]["severite"] = "enorme"
        with tempfile.TemporaryDirectory() as rep:
            code, _, _ = self.lancer("noter", str(NOTES / "qualification.yaml"), self.ecrire(rep, "r.yaml", r))
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
