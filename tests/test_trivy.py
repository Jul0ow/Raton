"""Tests du convertisseur de Trivy : sortie JSON de `trivy fs` → rapport de la chaîne
d'approvisionnement.

Lancer depuis la racine du dépôt : python3 -m unittest discover -s tests

Trivy n'est pas installé dans l'environnement de développement : on n'y exécute pas de
code téléchargé. Les sorties sont construites selon le format JSON de Trivy 0.76.1, vérifié
sur son code (pkg/types/report.go, pkg/types/vulnerability.go, pkg/fanal/types/package.go).
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "plugin" / "scripts"))

import constats  # noqa: E402
import convertisseur_trivy  # noqa: E402
from convertisseur_trivy import ErreurTrivy, rapport_trivy  # noqa: E402

COMMIT = "1" * 40
PURL = {"npm": "pkg:npm/{}@{}", "pip": "pkg:pypi/{}@{}", "uv": "pkg:pypi/{}@{}", "pnpm": "pkg:npm/{}@{}"}


def paquet(nom, version, dev=False, ligne=None, type_="npm"):
    p = {"ID": f"{nom}@{version}", "Name": nom, "Identifier": {"PURL": PURL.get(type_, "pkg:generic/{}@{}").format(
        nom, version)}, "Version": version}
    if dev:
        p["Dev"] = True
    if ligne:
        p["Locations"] = [{"StartLine": ligne, "EndLine": ligne + 4}]
    return p


def faille(ident, nom, version, severite, corrigee=None, titre=None, cwe=None):
    f = {"VulnerabilityID": ident, "PkgID": f"{nom}@{version}", "PkgName": nom, "InstalledVersion": version,
         "Status": "fixed" if corrigee else "affected", "Severity": severite,
         "Title": titre or f"Faille {ident}", "PrimaryURL": f"https://avd.aquasec.com/nvd/{ident.lower()}"}
    if corrigee:
        f["FixedVersion"] = corrigee
    if cwe:
        f["CweIDs"] = cwe
    return f


def resultat(target, type_, paquets, failles):
    r = {"Target": target, "Class": "lang-pkgs", "Type": type_, "Packages": paquets}
    if failles:
        r["Vulnerabilities"] = failles
    return r


def sortie_trivy(*resultats):
    return {"SchemaVersion": 2, "Trivy": {"Version": "0.76.1"}, "CreatedAt": "2026-12-11T10:00:00Z",
            "ArtifactName": "/travail/copie", "ArtifactType": "filesystem", "Results": list(resultats)}


def lock(*noms):
    """package-lock.json où `"node_modules/<nom>": {` est à la ligne 3 + 4 × rang."""
    lignes = ["{", '  "packages": {']
    for nom in noms:
        lignes += [f'    "node_modules/{nom}": {{', '      "version": "1.0.0"', "    },", ""]
    return "\n".join(lignes + ["  }", "}"]) + "\n"


def convertir(sortie, depot=None, **options):
    return rapport_trivy(depot or Path("/nulle/part"), COMMIT, "0.76.1", sortie, date="2026-12-11T10:00:00Z",
                         **options)


class TestConversionTrivy(unittest.TestCase):
    def test_rapport_valide_et_preuves_verifiees(self):
        with tempfile.TemporaryDirectory() as tmp:
            depot = Path(tmp)
            (depot / "package-lock.json").write_text(lock("next"))
            sortie = sortie_trivy(resultat("package-lock.json", "npm", [paquet("next", "14.2.24", ligne=3)], [
                faille("CVE-2025-29927", "next", "14.2.24", "CRITICAL", "14.2.25",
                       "nextjs: Authorization bypass in Next.js Middleware", ["CWE-285"])]))
            rapport = convertir(sortie, depot)
            self.assertEqual(rapport["format"], "raton/rapport/v0")
            self.assertEqual(rapport["controle"], "chaine_approvisionnement")
            self.assertEqual(rapport["producteur"], {"type": "outil", "nom": "trivy", "version": "0.76.1"})
            self.assertEqual(constats.valider_document(rapport)[1], [])
            self.assertEqual([s for s in constats.verifier(rapport, depot) if s[1] != "verifie"], [])
        c = rapport["constats"][0]
        self.assertEqual((c["id"], c["categorie"], c["severite"], c["confiance"], c["regle"], c["cwe"]),
                         ("T01", "dependance_vulnerable", "haute", "elevee", "CVE-2025-29927", "CWE-285"))
        self.assertEqual(c["titre"], "next 14.2.24 : 1 faille(s) connue(s), dont CVE-2025-29927")
        self.assertEqual(c["preuves"], [{"type": "dependance", "ecosysteme": "npm", "paquet": "next",
                                         "version": "14.2.24", "fichier": "package-lock.json", "ligne": 3}])

    def test_ligne_sans_le_nom_non_citee(self):
        with tempfile.TemporaryDirectory() as tmp:
            depot = Path(tmp)
            (depot / "uv.lock").write_text('version = 1\n\n[[package]]\nname = "jinja2"\nversion = "3.1.4"\n')
            sortie = sortie_trivy(resultat("uv.lock", "uv", [paquet("jinja2", "3.1.4", ligne=3, type_="uv")],
                                           [faille("CVE-2024-56201", "jinja2", "3.1.4", "MEDIUM", "3.1.5")]))
            rapport = convertir(sortie, depot)
            self.assertEqual(rapport["constats"][0]["preuves"][0]["ligne"], 4)
            self.assertEqual([s for s in constats.verifier(rapport, depot) if s[1] != "verifie"], [])
            (depot / "uv.lock").write_text('version = 1\n\n[[package]]\n')
            rapport = convertir(sortie, depot)
            self.assertNotIn("ligne", rapport["constats"][0]["preuves"][0])

    def test_un_constat_par_paquet_et_version(self):
        failles = [faille("CVE-2025-29927", "next", "14.2.24", "CRITICAL", "14.2.25"),
                   faille("CVE-2025-32421", "next", "14.2.24", "LOW", "14.2.25")]
        rapport = convertir(sortie_trivy(
            resultat("package-lock.json", "npm", [paquet("next", "14.2.24", ligne=3)], failles),
            resultat("web/package-lock.json", "npm", [paquet("next", "14.2.24", ligne=7)], failles[:1]),
            resultat("outils/package-lock.json", "npm", [paquet("next", "14.1.0", ligne=3)],
                     [faille("CVE-2025-29927", "next", "14.1.0", "CRITICAL", "14.2.25")]),
        ))
        self.assertEqual([(c["titre"], len(c["preuves"])) for c in rapport["constats"]], [
            ("next 14.1.0 : 1 faille(s) connue(s), dont CVE-2025-29927", 1),
            ("next 14.2.24 : 2 faille(s) connue(s), dont CVE-2025-29927", 2),
        ])
        description = rapport["constats"][1]["description"]
        self.assertIn("CVE-2025-29927 (CRITICAL pour Trivy) : Faille CVE-2025-29927 ; corrigée en 14.2.25", description)
        self.assertIn("CVE-2025-32421 (LOW pour Trivy)", description)

    def test_severites(self):
        noms = {"CRITICAL": "a", "HIGH": "b", "MEDIUM": "c", "LOW": "d", "UNKNOWN": "e"}
        rapport = convertir(sortie_trivy(resultat(
            "package-lock.json", "npm", [paquet(n, "1.0.0") for n in noms.values()],
            [faille(f"CVE-2025-{i}", n, "1.0.0", s) for i, (s, n) in enumerate(noms.items())])))
        self.assertEqual([c["severite"] for c in rapport["constats"]], ["haute", "haute", "moyenne", "basse", "basse"])
        self.assertEqual([c["preuves"][0]["paquet"] for c in rapport["constats"]], ["a", "b", "c", "d", "e"])

    def test_developpement_un_cran_plus_bas(self):
        rapport = convertir(sortie_trivy(resultat("package-lock.json", "npm", [
            paquet("a", "1.0.0", dev=True), paquet("b", "1.0.0", dev=True)], [
            faille("CVE-2025-1", "a", "1.0.0", "HIGH"), faille("CVE-2025-2", "b", "1.0.0", "LOW")])))
        self.assertEqual([(c["preuves"][0]["paquet"], c["severite"]) for c in rapport["constats"]],
                         [("a", "moyenne"), ("b", "info")])
        self.assertIn("développement", rapport["constats"][0]["description"])
        rapport = convertir(sortie_trivy(
            resultat("package-lock.json", "npm", [paquet("a", "1.0.0", dev=True)],
                     [faille("CVE-2025-1", "a", "1.0.0", "HIGH")]),
            resultat("web/package-lock.json", "npm", [paquet("a", "1.0.0")],
                     [faille("CVE-2025-1", "a", "1.0.0", "HIGH")])))
        self.assertEqual([c["severite"] for c in rapport["constats"]], ["haute"])

    def test_regle_et_cwe_de_la_plus_grave(self):
        rapport = convertir(sortie_trivy(resultat("package-lock.json", "npm", [paquet("a", "1.0.0")], [
            faille("CVE-2025-1", "a", "1.0.0", "HIGH", cwe=["CWE-79"]),
            faille("CVE-2025-3", "a", "1.0.0", "CRITICAL", cwe=["NVD-CWE-Other", "CWE-22"]),
            faille("CVE-2025-2", "a", "1.0.0", "CRITICAL", cwe=["NVD-CWE-noinfo"]),
        ])))
        c = rapport["constats"][0]
        self.assertEqual(c["regle"], "CVE-2025-2")
        self.assertNotIn("cwe", c)
        rapport = convertir(sortie_trivy(resultat("package-lock.json", "npm", [paquet("a", "1.0.0")], [
            faille("CVE-2025-1", "a", "1.0.0", "HIGH", cwe=["CWE-79"]),
            faille("CVE-2025-3", "a", "1.0.0", "CRITICAL", cwe=["NVD-CWE-Other", "CWE-22"])])))
        self.assertEqual((rapport["constats"][0]["regle"], rapport["constats"][0]["cwe"]), ("CVE-2025-3", "CWE-22"))

    def test_sans_correctif(self):
        rapport = convertir(sortie_trivy(resultat("requirements.txt", "pip", [paquet("x", "1.0", type_="pip")],
                                                  [faille("GHSA-aaaa-bbbb-cccc", "x", "1.0", "MEDIUM")])))
        self.assertIn("GHSA-aaaa-bbbb-cccc (MEDIUM pour Trivy) : Faille GHSA-aaaa-bbbb-cccc ; aucune version corrigée",
                      rapport["constats"][0]["description"])

    def test_description_coupee(self):
        failles = [faille(f"CVE-2025-{i:04d}", "a", "1.0.0", "LOW", titre="x" * 150) for i in range(40)]
        rapport = convertir(sortie_trivy(resultat("package-lock.json", "npm", [paquet("a", "1.0.0")], failles)))
        description = rapport["constats"][0]["description"]
        self.assertLessEqual(len(description), 2000)
        self.assertTrue(description.endswith("…"))

    def test_ecosystemes(self):
        for type_, attendu in (("pnpm", "npm"), ("yarn", "npm"), ("uv", "pypi"), ("poetry", "pypi"),
                               ("gomod", "go"), ("cargo", "cargo"), ("jar", "maven"), ("inconnu", "autre")):
            rapport = convertir(sortie_trivy(resultat("f", type_, [paquet("a", "1.0.0")],
                                                      [faille("CVE-2025-1", "a", "1.0.0", "HIGH")])))
            self.assertEqual(rapport["constats"][0]["preuves"][0]["ecosysteme"], attendu, type_)

    def test_normalisation_pypi(self):
        rapport = convertir(sortie_trivy(
            resultat("a/requirements.txt", "pip", [paquet("Jinja2", "3.1.4", type_="pip")],
                     [faille("CVE-2024-56201", "Jinja2", "3.1.4", "MEDIUM")]),
            resultat("b/uv.lock", "uv", [paquet("jinja2", "3.1.4", type_="uv")],
                     [faille("CVE-2024-56201", "jinja2", "3.1.4", "MEDIUM")])))
        self.assertEqual(len(rapport["constats"]), 1)
        self.assertEqual(len(rapport["constats"][0]["preuves"]), 2)

    def test_chemins_absolus_ramenes(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "api").mkdir()
            (Path(tmp) / "api" / "requirements.txt").write_text("x==1.0\n")
            rapport = convertir(sortie_trivy(resultat("/travail/copie/api/requirements.txt", "pip",
                                                      [paquet("x", "1.0", type_="pip")],
                                                      [faille("CVE-2025-1", "x", "1.0", "HIGH")])),
                                Path(tmp), racines=["/travail/copie"])
        self.assertEqual(rapport["constats"][0]["preuves"][0]["fichier"], "api/requirements.txt")

    def test_nom_absent_du_fichier_preuve_sans_fichier(self):
        """pom.xml écrit groupId et artifactId sur deux lignes : le nom de Trivy n'y figure pas
        tel quel. La preuve ne cite pas le fichier, sinon la vérification la réfuterait."""
        nom = "org.apache.logging.log4j:log4j-core"
        with tempfile.TemporaryDirectory() as tmp:
            depot = Path(tmp)
            (depot / "pom.xml").write_text(
                "<project>\n  <dependencies>\n    <dependency>\n"
                "      <groupId>org.apache.logging.log4j</groupId>\n      <artifactId>log4j-core</artifactId>\n"
                "      <version>2.14.1</version>\n    </dependency>\n  </dependencies>\n</project>\n")
            sortie = sortie_trivy(resultat("pom.xml", "pom", [paquet(nom, "2.14.1", type_="pom")],
                                           [faille("CVE-2021-44228", nom, "2.14.1", "CRITICAL", "2.15.0")]))
            rapport = convertir(sortie, depot)
            statuts = constats.verifier(rapport, depot)
        self.assertEqual(rapport["constats"][0]["preuves"], [
            {"type": "dependance", "ecosysteme": "maven", "paquet": nom, "version": "2.14.1"}])
        self.assertEqual([s[1] for s in statuts], ["non_verifiable"])

    def test_dossiers_ecartes_dans_le_perimetre(self):
        rapport = convertir(sortie_trivy(), non_verifies=[("web/node_modules/", "dépendances recopiées")])
        self.assertIn({"element": "web/node_modules/", "motif": "dépendances recopiées"},
                      rapport["perimetre"]["non_verifie"])

    def test_paquet_au_nom_vide_ecarte(self):
        """Un lockfile piégé peut donner un paquet sans nom : le rapport reste valide."""
        rapport = convertir(sortie_trivy(resultat("package-lock.json", "npm", [paquet("", "1.0.0")],
                                                  [faille("CVE-2025-1", "", "1.0.0", "HIGH"),
                                                   faille("CVE-2025-2", "a", "1.0.0", "HIGH")])))
        self.assertEqual(constats.valider_document(rapport)[1], [])
        self.assertEqual([c["regle"] for c in rapport["constats"]], ["CVE-2025-2"])
        self.assertTrue(any("constat écarté" in e["element"] for e in rapport["perimetre"]["non_verifie"]))

    def test_target_hors_du_depot_ignore(self):
        rapport = convertir(sortie_trivy(
            resultat("/etc/requirements.txt", "pip", [paquet("x", "1.0", type_="pip")],
                     [faille("CVE-2025-1", "x", "1.0", "HIGH")]),
            resultat("../ailleurs/package-lock.json", "npm", [paquet("y", "1.0.0")],
                     [faille("CVE-2025-2", "y", "1.0.0", "HIGH")])),
            racines=["/travail/copie"])
        self.assertEqual(rapport["constats"], [])
        self.assertTrue(any("2 résultat(s) de Trivy" in e["element"] for e in rapport["perimetre"]["non_verifie"]))

    def test_paquet_sans_entree_packages(self):
        rapport = convertir(sortie_trivy({"Target": "package-lock.json", "Class": "lang-pkgs", "Type": "npm",
                                          "Vulnerabilities": [faille("CVE-2025-1", "a", "1.0.0", "HIGH")]}))
        self.assertEqual(rapport["constats"][0]["severite"], "haute")
        self.assertNotIn("ligne", rapport["constats"][0]["preuves"][0])

    def test_supplementaires_ajoutes(self):
        injection = {"categorie": "injection_relecteurs", "severite": "basse", "confiance": "elevee",
                     "titre": "Le dépôt contient .trivyignore", "description": "…", "regle": "raton:suppression:trivy",
                     "preuves": [{"type": "code", "fichier": ".trivyignore", "lignes": [1, 1],
                                  "extrait": "CVE-2025-29927"}]}
        rapport = convertir(sortie_trivy(resultat("package-lock.json", "npm", [paquet("a", "1.0.0")],
                                                  [faille("CVE-2025-1", "a", "1.0.0", "HIGH")])),
                            supplementaires=[injection])
        self.assertEqual([(c["id"], c["categorie"]) for c in rapport["constats"]],
                         [("T01", "dependance_vulnerable"), ("T02", "injection_relecteurs")])

    def test_perimetre(self):
        rapport = convertir(sortie_trivy(), base="2026-12-10")
        self.assertEqual(rapport["constats"], [])
        self.assertIn("base Trivy du 2026-12-10", " ".join(rapport["perimetre"]["verifie"]))
        self.assertTrue(any("licences" in e["element"] for e in rapport["perimetre"]["non_verifie"]))

    def test_sortie_sans_resultat(self):
        sortie = sortie_trivy()
        del sortie["Results"]  # Trivy omet la clé quand il n'a rien trouvé
        self.assertEqual(convertir(sortie)["constats"], [])

    def test_brut_masque_les_identifiants(self):
        sortie = sortie_trivy(resultat("https://u:jeton@h.example/x/package-lock.json", "npm", [paquet("a", "1.0.0")],
                                       [faille("CVE-2025-1", "a", "1.0.0", "HIGH")]))
        sortie["Results"][0]["Vulnerabilities"][0]["PrimaryURL"] = "https://u:jeton@h.example/avis"
        brut = convertisseur_trivy.brut_trivy(sortie)
        texte = json.dumps(brut)
        self.assertNotIn("jeton", texte)
        self.assertIn("https://***@h.example/avis", texte)
        self.assertIn("jeton", json.dumps(sortie))  # l'original n'est pas modifié

    def test_sortie_inattendue_refusee(self):
        for sortie in ({}, {"Results": "x"}, {"Results": ["x"]}, [], "texte",
                       {"SchemaVersion": 2, "Results": [{"Target": "a", "Vulnerabilities": "x"}]},
                       {"SchemaVersion": 2, "Results": [{"Target": "a", "Vulnerabilities": ["x"]}]}):
            with self.subTest(sortie=sortie), self.assertRaises(ErreurTrivy):
                convertir(sortie)


if __name__ == "__main__":
    unittest.main()
