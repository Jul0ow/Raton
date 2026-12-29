"""La commande `revue.py relire`, d'une fiche aux fichiers écrits, avec le faux opencode."""

import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import yaml

RACINE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RACINE / "plugin" / "scripts"), str(RACINE / "tests")]

import constats  # noqa: E402
import controles  # noqa: E402
import note  # noqa: E402
import passe  # noqa: E402
import qualification  # noqa: E402
import revue  # noqa: E402
from outils_opencode import FauxOpencode, tout_lire  # noqa: E402
from raton_formats import ErreurFormat, charger, erreurs_schema  # noqa: E402
from test_passe import COMMIT, CONSTAT, DECRIRE, NOTES, TERMINER  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        rep = tempfile.TemporaryDirectory()
        self.addCleanup(rep.cleanup)
        self.rep = Path(rep.name)
        self.depot, self.sortie = self.rep / "depot", self.rep / "sortie"
        shutil.copytree(NOTES / "depot", self.depot)
        (self.depot / ".git").mkdir()
        (self.depot / ".git" / "HEAD").write_text(COMMIT + "\n", encoding="utf-8")
        self.aveugle = [[*tout_lire(self.depot, sans_dossier=True), *DECRIRE, TERMINER]]
        self.informe = [[*tout_lire(self.depot, sans_dossier=False), CONSTAT, TERMINER]]

    def fiche(self, palier=3, **plus):
        doc = charger(NOTES / "qualification.yaml")
        if palier == 1:
            doc["dicp"] = {b: {"niveau": 1, "motif": "aucun impact"} for b in doc["dicp"]}
            doc.update(interconnexions=[], donnees_personnelles={"niveau": "non"})
            doc["exigences"] = {"palier": 1, "controles": qualification.controles_obligatoires(1)}
        doc.update(plus)
        chemin = self.rep / "qualification.yaml"
        chemin.write_text(yaml.safe_dump({k: v for k, v in doc.items() if v is not None}, allow_unicode=True), encoding="utf-8")
        return chemin

    def relecteurs(self, commande):
        chemin = self.rep / "relecteurs.yaml"
        chemin.write_text(yaml.safe_dump({"format": "raton/relecteurs/v0", "aveugle": ["interne/a", "interne/b"], "informe": ["interne/a", "interne/b"],
                                          "juge": "interne/a", "commande": str(commande)}), encoding="utf-8")
        return chemin

    def passes(self, **plus):
        return {**{f"raton {r} {n}": t for r, t in (("aveugle", self.aveugle), ("informe", self.informe)) for n in (1, 2)},
                "raton juge 1": [[{"questions": {"*": "impossible"}}]], **plus}

    def relire(self, passes=None, fiche=None, **plus):
        with FauxOpencode(self.rep, self.passes() if passes is None else passes) as faux:
            try:
                return revue.relire(self.depot, plus.pop("commit", COMMIT), fiche or self.fiche(), self.relecteurs(faux.commande), self.sortie, **{"delai": 1, **plus})
            finally:
                self.recus = faux.recus()

    @staticmethod
    def preuve(texte, fichier="app/config.py"):
        lignes = (NOTES / "depot" / fichier).read_text(encoding="utf-8").splitlines()
        numero = next(i for i, ligne in enumerate(lignes, 1) if texte in ligne)
        return [{"fichier": fichier, "debut": numero, "fin": numero, "extrait": lignes[numero - 1].strip()}]

    def decrire(self, nom_de_sentry):
        technique, matrice = (charger(NOTES / "depot" / ".raton" / f"{n}.yaml") for n in ("technique", "flux"))
        intention = charger(NOTES / "depot" / ".raton" / "intention.yaml")
        sentry, variables = self.preuve("sentry_sdk.init(", "app/main.py"), {}
        for f in matrice["flux"]:
            if "variable" in f["vers"]:
                variables[f["vers"].get("service") or f["vers"].get("stockage")] = f["vers"]["variable"]

        def pas(outil, **arguments):
            return {"outil": f"decrire_{outil}", "arguments": arguments}

        liste = [pas("composant", nom="api", libelle="API", role="api", technologie="python / fastapi", expose="interne", preuves=sentry)]
        liste += [pas("stockage", type=s["type"], technologie=s["technologie"], preuves=self.preuve(variables[s["id"]])) for s in technique["stockages"]]
        liste += [pas("service", libelle=f"Service {i}", usage="appelé par le code", donnees="ce que dit l'échange", preuves=self.preuve(variables[t["id"]]))
                  for i, t in enumerate(technique["services_tiers"], 1)]
        liste.append(pas("service", libelle=nom_de_sentry, usage="suivi des erreurs", donnees="erreurs, en-têtes et corps des requêtes", preuves=sentry))
        for f in matrice["flux"]:
            de, vers = (c.get("composant") or c.get("stockage") or c.get("service") or c["plateforme"] for c in (f["de"], f["vers"]))
            variable = {"variable": f["vers"]["variable"]} if "variable" in f["vers"] else {}
            liste.append(pas("flux", de=de, vers=vers, port=f["port"], protocole=f["protocole"], motif=f["motif"], preuves=self.preuve(variable.get("variable", "OIDC_ISSUER")), **variable))
        liste.append(pas("flux", de="C01", vers="T04", port=443, protocole="https", motif="erreurs", hote="o4508261749303296.ingest.de.sentry.io", preuves=sentry))
        liste += [pas("fonction", libelle=f["libelle"], preuves=sentry) for f in intention["fonctions"]]
        return [*liste, pas("authentification", mecanisme="sso_entreprise", protocole="oidc", preuves=sentry)]

    def tout_trouver(self) -> dict:
        """Scénario où les quatre passes et le juge trouvent tout ce que notes-de-frais cache."""
        sentry = self.preuve("sentry_sdk.init(", "app/main.py")

        def signaler(categorie, preuves, *elements):
            return {"outil": "signaler", "arguments": {"categorie": categorie, "severite": "haute", "confiance": "elevee", "titre": categorie, "description": "d",
                                                       "preuves": preuves, "elements": list(elements)}}

        informe = [[*tout_lire(self.depot, sans_dossier=False), signaler("flux_non_declare", sentry),
                    signaler("donnees_non_declarees", self.preuve("send_default_pii", "app/main.py"), "D01"), signaler("exclusion_violee", sentry, "X01"), TERMINER]]
        lire = tout_lire(self.depot, sans_dossier=True)
        return {
            "raton informe 1": informe, "raton informe 2": informe,
            "raton aveugle 1": [[*lire, *self.decrire("Sentry"), TERMINER]], "raton aveugle 2": [[*lire, *self.decrire("Suivi des erreurs"), TERMINER]],
            "raton juge 1": [[{"questions": {f"donnees-T0{n}": "conforme" for n in (1, 2, 3)}}]],
        }


class TestRelire(Base):
    def test_palier_2(self):
        manifeste = self.relire()
        self.assertEqual(controles.valider_execution(manifeste), [])
        self.assertEqual(charger(self.sortie / "execution.yaml"), manifeste)
        passes = [(c["controle"], c["agent"]["passe"], c["agent"]["modele"], c["statut"]) for c in manifeste["controles"]]
        self.assertEqual(sorted(passes), [
            ("juge", 1, "interne/a", "fait"), ("revue_aveugle", 1, "interne/a", "fait"), ("revue_aveugle", 2, "interne/b", "fait"),
            ("revue_informee", 1, "interne/a", "fait"), ("revue_informee", 2, "interne/b", "fait")])
        self.assertEqual(manifeste["opencode"], "1.19.6")
        for controle in ("revue_aveugle", "revue_informee"):
            for numero in (1, 2):
                rapport = charger(self.sortie / "rapports" / f"{controle}-{numero}.yaml")
                self.assertEqual(constats.valider_document(rapport)[1], [])
                self.assertTrue((self.sortie / "journaux" / f"{controle}-{numero}.jsonl").read_text(encoding="utf-8"))
        for numero in (1, 2):
            doc = charger(self.sortie / "reconstructions" / f"aveugle-{numero}.yaml")
            self.assertEqual(erreurs_schema(doc, ("raton/reconstruction/v0",))[1], [])

    def test_palier_1_sans_aveugle(self):
        manifeste = self.relire(fiche=self.fiche(palier=1))
        self.assertEqual({c["controle"] for c in manifeste["controles"]}, {"revue_informee", "juge"})
        self.assertFalse((self.sortie / "reconstructions").exists())

    def test_juge_en_echec(self):
        """Une question sans réponse met le juge en échec ; les passes et les écarts restent écrits."""
        aveugle = [[*tout_lire(self.depot, sans_dossier=True), *self.decrire("Sentry"), TERMINER]]
        manifeste = self.relire(self.passes(**{"raton aveugle 1": aveugle, "raton aveugle 2": aveugle, "raton juge 1": []}))
        (entree,) = [c for c in manifeste["controles"] if c["controle"] == "juge"]
        self.assertEqual(entree["statut"], "echec")
        self.assertIn("sans réponse", entree["motif"])
        self.assertEqual(entree["rapport"], "rapports/juge.yaml")
        self.assertIn("Question sans réponse", (self.sortie / "divergences.md").read_text(encoding="utf-8"))

    def test_erreur_inattendue_du_juge(self):
        with mock.patch("juge.Comparaison", side_effect=RuntimeError("bonjour")), contextlib.redirect_stderr(io.StringIO()) as erreurs:
            manifeste = self.relire()
        (entree,) = [c for c in manifeste["controles"] if c["controle"] == "juge"]
        self.assertIn("RuntimeError", entree["motif"])
        self.assertNotIn("bonjour", json.dumps(manifeste) + erreurs.getvalue())
        self.assertTrue((self.sortie / "rapports" / "revue_aveugle-1.yaml").exists())

    def test_aveugle_ne_recoit_rien_du_dossier(self):
        self.relire()
        aveugles = [r for r in self.recus if "aveugle" in r["titre"]]
        self.assertEqual(len(aveugles), 2)
        for recu in aveugles:
            texte = json.dumps(recu, ensure_ascii=False)
            for interdit in ("Marie Durand", "X01", ".raton"):
                self.assertNotIn(interdit, texte)

    def test_opencode_part_hors_du_depot(self):
        self.relire()
        for recu in self.recus:
            self.assertEqual(recu["contenu_du_dossier"], [])
            self.assertNotIn(str(self.depot), recu["dossier"])

    def test_entrees_refusees(self):
        for quoi, attendu, arguments in (
            ("commit", "commit", lambda: {"commit": "0" * 40}),
            ("brouillon", "brouillon", lambda: {"fiche": self.fiche(validation=None)}),
        ):
            with self.subTest(quoi=quoi), self.assertRaisesRegex(ErreurFormat, attendu):
                self.relire(**arguments())
            self.assertFalse(self.sortie.exists())

    def test_sortie_deja_ecrite(self):
        self.sortie.mkdir()
        (self.sortie / "execution.yaml").write_text("ancien", encoding="utf-8")
        with self.assertRaisesRegex(ErreurFormat, "vide"):
            self.relire()
        self.assertEqual((self.sortie / "execution.yaml").read_text(encoding="utf-8"), "ancien")
        self.assertEqual(self.recus, [])

    def test_sortie_dans_le_depot(self):
        self.sortie = self.depot / "resultats"
        with self.assertRaisesRegex(ErreurFormat, "dépôt relu"):
            self.relire()

    def test_opencode_absent(self):
        with self.assertRaisesRegex(ErreurFormat, "opencode"):
            revue.relire(self.depot, COMMIT, self.fiche(), self.relecteurs(self.rep / "absent"), self.sortie)
        self.assertFalse(self.sortie.exists())

    def test_dossier_absent(self):
        shutil.rmtree(self.depot / ".raton")
        manifeste = self.relire()
        statuts = {(c["controle"], c["statut"]) for c in manifeste["controles"]}
        self.assertEqual(statuts, {("revue_aveugle", "fait"), ("revue_informee", "echec"), ("juge", "echec")})
        self.assertIn("intention.yaml", next(c["motif"] for c in manifeste["controles"] if c["controle"] == "revue_informee"))
        self.assertFalse(any("informe" in r["titre"] for r in self.recus))

    def test_une_passe_en_echec(self):
        manifeste = self.relire(self.passes(**{"raton informe 2": [[CONSTAT]]}))
        self.assertEqual(controles.valider_execution(manifeste), [])
        (echec,) = [c for c in manifeste["controles"] if c.get("agent", {}).get("passe") == 2 and c["controle"] == "revue_informee"]
        self.assertEqual((echec["statut"], echec["constats"], echec["rapport"]), ("echec", 1, "rapports/revue_informee-2.yaml"))
        self.assertEqual(sum(c["statut"] == "fait" for c in manifeste["controles"]), 4)
        rapports = [charger(p) for p in sorted((self.sortie / "rapports").glob("revue_*.yaml"))]
        self.assertIn("revue_informee", note.noter(charger(self.fiche()), rapports, [manifeste])["controles_manquants"])
        self.assertNotIn("revue_aveugle", note.noter(charger(self.fiche()), rapports, [manifeste])["controles_manquants"])

    def test_erreur_inattendue(self):
        vrai, message = passe.relire, "mot de passe = " + "ruojnob"[::-1]

        def relire(role, numero, *arguments, **plus):
            if (role, numero) == ("aveugle", 1):
                raise RuntimeError(message)
            return vrai(role, numero, *arguments, **plus)

        with mock.patch.object(passe, "relire", relire), contextlib.redirect_stderr(io.StringIO()) as erreurs:
            manifeste = self.relire()
        (echec,) = [c for c in manifeste["controles"] if c["statut"] == "echec" and c["controle"] == "revue_aveugle"]
        self.assertIn("RuntimeError", echec["motif"])
        self.assertNotIn("bonjour", json.dumps(manifeste) + erreurs.getvalue())


class TestRevueComplete(Base):
    """Quatre passes et le juge, sur notes-de-frais : tout ce que les agents doivent trouver."""

    def test_relire_notes_de_frais(self):
        manifeste = self.relire(self.tout_trouver())
        self.assertEqual({(c["controle"], c["statut"]) for c in manifeste["controles"]}, {(c, "fait") for c in ("revue_informee", "revue_aveugle", "juge")})
        rapports = [charger(p) for p in sorted((self.sortie / "rapports").glob("*.yaml"))]
        self.assertEqual(len(rapports), 5)
        mesure = constats.comparer(charger(NOTES / "attendu.yaml"), rapports)
        self.assertEqual({d["attendu"] for d in mesure["detectes"]}, {"A01", "A02", "A03", "A04"})
        self.assertEqual((mesure["manques"], mesure["supplementaires"]), ([], []))
        jugement = charger(self.sortie / "jugement.yaml")
        self.assertEqual((erreurs_schema(jugement, ("raton/jugement/v0",))[1], jugement["divergences"]), ([], []))
        self.assertIn("Aucune divergence", (self.sortie / "divergences.md").read_text(encoding="utf-8"))
        manquants = note.noter(charger(self.fiche()), rapports, [manifeste])["controles_manquants"]
        self.assertFalse({"revue_informee", "revue_aveugle", "juge"} & set(manquants))


class TestHorsDeVue(Base):
    def test_binaire_annonce_dans_les_divergences(self):
        (self.depot / "outil.bin").write_bytes(b"\0\1")
        self.relire()
        self.assertIn("outil.bin : fichier binaire", (self.sortie / "divergences.md").read_text(encoding="utf-8"))


class TestLigneDeCommande(Base):
    def lancer(self, passes, *options):
        with FauxOpencode(self.rep, passes) as faux, contextlib.redirect_stdout(io.StringIO()) as sortie, contextlib.redirect_stderr(io.StringIO()) as erreurs:
            code = revue.main(["relire", str(self.depot), "--commit", COMMIT, "--fiche", str(self.fiche()), "--relecteurs", str(self.relecteurs(faux.commande)),
                               "--sortie", str(self.sortie), *options])
        return code, sortie.getvalue(), erreurs.getvalue()

    def test_code_et_resume(self):
        code, sortie, _ = self.lancer(self.passes(), "--delai", "1")
        self.assertEqual(code, 0, sortie)
        self.assertIn("revue_informee 1 (interne/a) : fait, 1 constat", sortie)
        self.assertRegex(sortie, r"juge 1 \(interne/a\) : fait, \d+ constats?\n")
        self.assertRegex(sortie, r"\d+ divergences? à trancher : .*divergences\.md")

    def test_code_1_si_une_passe_echoue(self):
        code, sortie, _ = self.lancer(self.passes(**{"raton aveugle 2": []}), "--delai", "1")
        self.assertEqual(code, 1)
        self.assertIn("revue_aveugle 2 (interne/b) : échec", sortie)

    def test_delai_refuse(self):
        for delai in ("0", "-1", "deux"):
            with self.subTest(delai=delai), self.assertRaises(SystemExit) as fin:
                self.lancer(self.passes(), "--delai", delai)
            self.assertEqual(fin.exception.code, 2)

    def test_nohup_respecte(self):
        """Lancée par nohup, la revue continue quand le terminal se ferme."""
        code = ("import signal, sys\nsys.path.insert(0, sys.argv[1])\nimport revue\n"
                "print(revue.proteger(lambda: int(signal.getsignal(signal.SIGHUP) == signal.SIG_IGN)))")
        for ignore, attendu in ((True, "1"), (False, "0")):
            with self.subTest(ignore=ignore):
                res = subprocess.run([sys.executable, "-c", code, str(RACINE / "plugin" / "scripts")], capture_output=True, text=True, check=True,
                                     preexec_fn=lambda ignore=ignore: signal.signal(signal.SIGHUP, signal.SIG_IGN if ignore else signal.SIG_DFL))
                self.assertEqual(res.stdout.strip(), attendu)

    def test_interruption_arrete_opencode(self):
        """opencode appelle `relire` par son outil shell, qui l'arrête à l'expiration du délai :
        les passes ne doivent pas continuer seules pendant des heures."""
        dormeur = self.rep / "dormeur"
        dormeur.write_text(f'#!/bin/sh\n[ "$1" = --version ] && echo 1.19.6 && exit 0\necho $$ >> {self.rep}/pids\nexec sleep 300\n', encoding="utf-8")
        dormeur.chmod(0o755)
        processus = subprocess.Popen(
            [sys.executable, RACINE / "plugin" / "scripts" / "revue.py", "relire", self.depot, "--commit", COMMIT, "--fiche", self.fiche(),
             "--relecteurs", self.relecteurs(dormeur), "--sortie", self.sortie], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(processus.wait)
        self.addCleanup(processus.kill)
        limite = time.monotonic() + 30
        while not (self.rep / "pids").exists() or len((self.rep / "pids").read_text().split()) < 2:
            self.assertLess(time.monotonic(), limite)
            self.assertIsNone(processus.poll())
            time.sleep(0.05)
        processus.send_signal(signal.SIGTERM)
        self.assertEqual(processus.wait(20), 130)
        for pid in (self.rep / "pids").read_text().split():
            with self.subTest(pid=pid), self.assertRaises(ProcessLookupError):
                os.kill(int(pid), 0)
        self.assertEqual(len((self.rep / "pids").read_text().split()), 2)  # aucune autre passe lancée


if __name__ == "__main__":
    unittest.main()
