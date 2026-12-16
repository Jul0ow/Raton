# Chaîne d'approvisionnement, partie 2 : osv-scanner, plan de construction

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objectif :** pendant la phase d'analyse, sans réseau, un troisième rapport `chaine_approvisionnement`, celui d'osv-scanner, qui ne retient que les paquets signalés malveillants (`MAL-`) ; la préparation télécharge ses bases par JFrog ; le cas `planning-conges` reçoit un paquet malveillant réel.

**Architecture :** un module `bases_osv.py` télécharge, contrôle et date les bases d'OSV ; un convertisseur `convertisseur_osv.py` traduit la sortie JSON d'osv-scanner en rapport, en réutilisant les aides du convertisseur de Trivy et l'inventaire des règles de Raton pour citer les lignes des lockfiles. `controles.py` lance osv-scanner comme Trivy : sur une copie de l'arbre, depuis un répertoire vide, avec un environnement vide. Le manifeste d'exécution reçoit une troisième entrée pour le contrôle.

**Pile technique :** Python 3.13 dans l'image (`zipfile`, `urllib.request`, `json`), `pyyaml`, `jsonschema`, `unittest`. osv-scanner 2.7.1 entre dans l'image. Aucune dépendance Python nouvelle.

**Spécification :** [`docs/controles.md`](../../controles.md), sections « osv-scanner : paquets malveillants connus », « Préparation », « Image de base, à venir », décisions 26 et 27. La lire avant toute tâche.

## Contraintes globales

- **Ne jamais lancer osv-scanner, ni aucun binaire téléchargé, dans l'environnement de développement.** Les tests utilisent un faux `osv-scanner` qui note ce qu'il reçoit, et des sorties JSON construites d'après le format d'osv-scanner 2.7.1 (`pkg/models/results.go`).
- Rien du dépôt relu ne s'exécute. Les bases d'OSV sont des données non fiables : lues avec `zipfile`, jamais extraites sur disque.
- Écosystèmes des bases, à recopier tels quels (casse comprise) : `ECOSYSTEMES_OSV = ("npm", "PyPI")`. Chemin d'une base : `<bases>/osv/osv-scalibr/<écosystème>/all.zip`. Adresse d'une base : `<miroir>/<écosystème>/all.zip`.
- Options d'osv-scanner, dans cet ordre : `scan source -r --offline --local-db-path <bases>/osv --no-ignore --config <fichier vide> --no-call-analysis=all --all-vulns --all-packages --allow-no-lockfiles --verbosity error --format json --output-file <sortie> <copie>`. Version : `osv-scanner --version`, qui écrit `osv-scanner version: 2.7.1`. `--allow-no-lockfiles` n'est pas dans le tableau de la spec : sans elle, un dépôt sans manifeste rend le code 128 sans écrire de sortie ; avec elle, la sortie est écrite et le message n'est qu'un avertissement (`scan/source/command.go`, l. 161).
- Codes de sortie d'osv-scanner 2.7.1 (`cmd/osv-scanner/internal/cmd/run.go`) : 0 rien trouvé, 1 résultat trouvé, 127 une erreur journalisée, 128 aucun paquet, 129 API, 130 configuration invalide. Acceptés : 0, 1, 127 ; la sortie est écrite dans les trois cas. 128 ne doit plus arriver avec `--allow-no-lockfiles` : c'est un échec. Avec `--verbosity error`, la sortie d'erreur ne contient que des erreurs.
- Constat d'un paquet malveillant, à recopier : catégorie `code_malveillant`, sévérité `haute` (jamais abaissée pour une dépendance de développement), confiance `elevee`, `regle` l'identifiant `MAL-`, `cwe` `CWE-506`. Identifiants des constats : `O01`, `O02`…
- Un résultat est malveillant si son `id`, ou l'un de ses `aliases`, commence par `MAL-`. Tout autre résultat est écarté du rapport et reste dans la sortie brute.
- Fichiers écrits : `rapports/chaine_approvisionnement-osv-scanner.yaml`, `brut/osv-scanner.json`.
- Bornes des bases : archive ≤ `1_000_000_000` octets, fiche décompressée ≤ `5_000_000` octets, total décompressé ≤ `5_000_000_000` octets, fiches ≤ `2_000_000`.
- Le texte destiné aux personnes est en français, et le code suit les noms français du dépôt.
- Les identifiants dans une URL ne sortent jamais du job : rapport et sortie brute passent par `convertisseur_trivy._masquer`.
- Tests : `python3 -m unittest discover -s tests` doit passer à la fin de chaque tâche (474 tests au départ).
- Chaque commit se termine par ces deux lignes, et aucun ne cite d'identifiant de modèle :
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01NWfHHUDXaPTivrnXveKP14
  ```

## Review Focus

1. Un `source.path` d'osv-scanner hors de la copie (absolu ailleurs, `..`) : le résultat est ignoré et compté dans ce qui n'a pas été vérifié, jamais cité. Test : tâche 4, `test_chemin_hors_du_depot_ignore`.
2. Un signalement malveillant qui n'arrive que comme alias d'un autre identifiant : il est retenu. Test : tâche 4, `test_alias_mal_retenu`.
3. osv-scanner rend 127 parce qu'il n'a pas pu lire un lockfile : le contrôle est fait, et l'erreur figure dans ce qui n'a pas été vérifié ; il rend 127 parce que la base npm n'a pas pu être chargée : échec. Tests : tâche 5, `test_erreur_de_lecture_non_verifiee`, `test_base_npm_illisible_en_echec`.
4. Une base tronquée, ou dont une fiche dépasse la borne : refusée à la préparation, échec à l'analyse. Tests : tâche 3, `test_archive_tronquee_refusee`, `test_fiche_trop_grande_refusee` ; tâche 5, `test_base_osv_illisible_en_echec`.
5. Le résumé d'un signalement, venu de la base, long ou porteur d'une URL avec identifiants : borné et masqué. Test : tâche 4, `test_resume_borne_et_masque`.

---

### Tâche 1 : décision 26 dans le rapport des règles de Raton

**Fichiers :**
- Modifier : `plugin/scripts/dependances.py` (`NON_VERIFIE`, description de `raton:script-installation-dependance`)
- Test : `tests/test_dependances.py`

**Interfaces :**
- Produit : `dependances.NON_VERIFIE`, inchangé dans sa forme (tuple de (élément, motif)).

- [ ] **Étape 1 : écrire le test qui échoue**

Dans `tests/test_dependances.py`, une classe `TestDecision26` :

```python
def test_filtrage_des_paquets_hors_de_raton(self):
    non_verifie = dict(dependances.NON_VERIFIE)
    self.assertEqual(non_verifie["paquets inexistants, très récents ou au nom trompeur, et scripts "
                                 "d'installation que le lockfile ne montre pas"],
                     "filtrés par les processus de l'entreprise, hors de Raton (décision 26)")
    self.assertEqual(non_verifie["paquets malveillants connus"], "couverts par le rapport d'osv-scanner")
    self.assertEqual(non_verifie["image de base"], "troisième partie de la chaîne d'approvisionnement, à venir")
    self.assertFalse([e for e, m in dependances.NON_VERIFIE if "phase registre" in e + m])

def test_scripts_des_dependances_sans_phase_registre(self):
    # inventaire avec un paquet npm à hasInstallScript, comme les tests existants de la règle
    ...
    self.assertNotIn("phase registre", constat["description"])
    self.assertIn("il signale à l'analyse dynamique quoi examiner", constat["description"])
```

La seconde réutilise l'inventaire d'un test existant de `raton:script-installation-dependance` dans ce fichier.

- [ ] **Étape 2 : lancer, constater l'échec**

Run : `python3 -m unittest discover -s tests -k TestDecision26`
Expected : FAIL, clé `paquets inexistants, …` absente.

- [ ] **Étape 3 : modifier `NON_VERIFIE` et la description**

L'entrée « existence, ancienneté et réputation des paquets, paquets malveillants connus » devient les trois entrées du test, dans cet ordre, à sa place. Elles reprennent la liste « Périmètre déclaré non vérifié » de la chaîne d'approvisionnement dans `docs/controles.md`. La description finit par « Le constat ne compte pas dans la note : il signale à l'analyse dynamique quoi examiner. »

- [ ] **Étape 4 : lancer la suite**

Run : `python3 -m unittest discover -s tests`
Expected : OK. Si un test du corpus compare le texte de `non_verifie`, il suit le nouveau texte.

- [ ] **Étape 5 : commit**

```bash
git add plugin/scripts/dependances.py tests/test_dependances.py
git commit -m "Règles de Raton : le filtrage des paquets est hors de Raton (décision 26)"
```

---

### Tâche 2 : osv-scanner dans l'image, exécutable publié sans archive

**Fichiers :**
- Modifier : `ci/telecharger.py`, `ci/outils.toml`, `ci/Dockerfile`
- Test : `tests/test_controles.py` (`TestTelecharger`, `TestImageEtPipeline`)

**Interfaces :**
- Produit : clé `format` d'un outil du manifeste, `"tar.gz"` par défaut ou `"binaire"` ; `telecharger.telecharger(url: str, membre: str | None, destination) -> str` (somme SHA-256 du fichier reçu) ; `membre=None` écrit le fichier reçu tel quel.

- [ ] **Étape 1 : écrire les tests qui échouent**

Dans `TestImageEtPipeline.test_manifeste_valide`, ajouter :

```python
self.assertEqual(
    telecharger.adresse(self.manifeste["outils"]["osv-scanner"], "amd64", "https://github.com"),
    "https://github.com/google/osv-scanner/releases/download/v2.7.1/osv-scanner_linux_amd64",
)
self.assertEqual(self.manifeste["outils"]["osv-scanner"]["format"], "binaire")
```

Dans `test_image_lit_le_manifeste`, l'expression devient `r"for outil in ([a-z -]+); do"`.

Dans `TestTelecharger` :
- `test_binaire_ecrit_tel_quel` : un fichier `file:` de 10 octets, outil `format = "binaire"` sans `membre` → la destination a ces 10 octets, est exécutable (`0o755`), et la somme rendue est leur SHA-256 ;
- `test_binaire_trop_gros_refuse` : `telecharger.TAILLE_MAX` abaissé par `mock.patch` à 5 → `ErreurManifeste` ;
- `test_format_inconnu_refuse` : `format = "zip"` → `erreurs()` contient `outils.x : format inconnu (tar.gz ou binaire)` ;
- `test_binaire_sans_membre` : `format = "binaire"` avec un `membre` → `erreurs()` contient `outils.x : un binaire n'a pas de membre` ; `format` absent sans `membre` → `outils.x : membre de l'archive absent` (inchangé).

- [ ] **Étape 2 : lancer, constater l'échec**

Run : `python3 -m unittest discover -s tests -k TestTelecharger -k TestImageEtPipeline`
Expected : FAIL, clé `osv-scanner` absente du manifeste.

- [ ] **Étape 3 : implémenter**

- `ci/outils.toml`, après Trivy :
  ```toml
  [outils.osv-scanner]
  depot = "google/osv-scanner"
  version = "v2.7.1"
  role = "paquets malveillants connus (base OSV) ; ses failles sont écartées, Trivy les donne"
  url = "{miroir}/{depot}/releases/download/{version}/osv-scanner_linux_{arch}"
  format = "binaire"
  arch = { amd64 = "amd64", arm64 = "arm64" }
  ```
  L'en-tête du fichier dit qu'un outil publié sans archive a `format = "binaire"` et pas de `membre`.
- `ci/telecharger.py` : `erreurs()` contrôle `format` et `membre` comme les tests ; `telecharger()` écrit le flux reçu quand `membre` est `None`, à la même borne `TAILLE_MAX` ; `main()` passe `outil.get("membre")` et écrit « fichier » au lieu de « archive » dans sa ligne de journal. La docstring du module le dit.
- `ci/Dockerfile` : `for outil in betterleaks trivy osv-scanner; do`.

- [ ] **Étape 4 : lancer la suite**

Run : `python3 -m unittest discover -s tests`
Expected : OK.

- [ ] **Étape 5 : commit**

```bash
git add ci/telecharger.py ci/outils.toml ci/Dockerfile tests/test_controles.py
git commit -m "Image : osv-scanner 2.7.1, publié en exécutable sans archive"
```

---

### Tâche 3 : bases d'OSV, téléchargement, contrôle et date

**Fichiers :**
- Créer : `plugin/scripts/bases_osv.py`
- Modifier : `plugin/scripts/controles.py` (`inventaire`, sous-commande `telecharger-osv`)
- Test : `tests/test_osv.py` (classe `TestBasesOsv`), `tests/test_controles.py` (`TestInventaire`)

**Interfaces :**
- Produit, dans `bases_osv.py` :
  - `ECOSYSTEMES_OSV = ("npm", "PyPI")` et les quatre bornes des contraintes globales (`TAILLE_ARCHIVE_MAX`, `FICHE_MAX`, `TOTAL_DECOMPRESSE_MAX`, `FICHES_MAX`) ;
  - `class ErreurBaseOsv(ValueError)` ;
  - `chemin_base(rep: Path, ecosysteme: str) -> Path` : `rep / "osv-scalibr" / ecosysteme / "all.zip"` ;
  - `date_base(chemin: Path) -> str` : la plus récente des dates `modified` des fiches `.json` ; lève `ErreurBaseOsv` si l'archive est illisible, dépasse une borne, contient une fiche JSON invalide ou aucune date ;
  - `telecharger(miroir: str, rep: Path, ecosystemes=ECOSYSTEMES_OSV) -> list[tuple[Path, str]]` : (chemin, date) de chaque base.
- Produit, dans `controles.py` : `inventaire(rep)` date aussi chaque `osv-scalibr/<éco>/all.zip` ; `controles.py telecharger-osv --miroir URL --sortie REP`.

- [ ] **Étape 1 : écrire les tests qui échouent**

`tests/test_osv.py` commence comme `tests/test_trivy.py` (docstring : osv-scanner n'est pas installé ; format vérifié sur le code d'osv-scanner 2.7.1). Une aide `archive(rep, fiches: dict[str, dict | bytes]) -> Path` écrit une archive zip. Classe `TestBasesOsv` :

```python
def test_date_de_la_fiche_la_plus_recente(self):
    z = archive(self.rep, {"MAL-2025-41336.json": {"id": "MAL-2025-41336", "modified": "2025-08-25T07:32:50Z"},
                           "GHSA-f82v-jwr5-mffw.json": {"id": "GHSA-f82v-jwr5-mffw", "modified": "2026-12-16T08:30:02.532232294Z"},
                           "LISEZMOI.txt": b"ignore"})
    self.assertEqual(bases_osv.date_base(z), "2026-12-16T08:30:02.532232294Z")

def test_archive_tronquee_refusee(self): ...      # les 100 premiers octets d'une archive valide → ErreurBaseOsv
def test_fiche_trop_grande_refusee(self): ...     # FICHE_MAX abaissé à 10 par mock.patch → ErreurBaseOsv
def test_fiche_json_invalide_refusee(self): ...   # b"{" → ErreurBaseOsv
def test_sans_date_refusee(self): ...             # fiche sans modified → ErreurBaseOsv

def test_telecharger_depuis_le_miroir(self):
    # miroir file:// avec npm/all.zip et PyPI/all.zip valides
    res = bases_osv.telecharger(miroir, self.rep / "osv")
    self.assertEqual([p.relative_to(self.rep).as_posix() for p, _ in res],
                     ["osv/osv-scalibr/npm/all.zip", "osv/osv-scalibr/PyPI/all.zip"])

def test_telecharger_refuse_une_base_invalide(self): ...  # PyPI tronquée → ErreurBaseOsv, et aucun osv-scalibr/PyPI/all.zip laissé
def test_miroir_en_https(self): ...                        # "http://jfrog.example.com/osv" → ErreurBaseOsv
def test_cli_telecharger_osv(self): ...                    # controles.main(["telecharger-osv", "--miroir", miroir, "--sortie", rep]) == 0
```

Dans `TestInventaire`, `test_inventaire_date_les_bases_osv` : `controles.inventaire(rep)` sur un `osv-scalibr/npm/all.zip` valide donne une entrée avec sa `date` ; une archive invalide au même chemin donne une entrée sans `date`.

- [ ] **Étape 2 : lancer, constater l'échec**

Run : `python3 -m unittest discover -s tests -k TestBasesOsv -k TestInventaire`
Expected : FAIL, `ModuleNotFoundError: No module named 'bases_osv'`.

- [ ] **Étape 3 : implémenter `bases_osv.py`**

- `date_base` contrôle d'abord le répertoire central (nombre de fiches, tailles annoncées), puis lit chaque `.json` par `zipfile.ZipFile.open` en s'arrêtant à `FICHE_MAX + 1` octets. Une date n'est retenue que si elle suit `controles.DATE_HEURE` ; l'importer ferait une boucle, donc recopier l'expression dans `bases_osv.py`.
- `telecharger` n'accepte qu'un miroir `https://`, ou `file:` pour les tests, comme `ci/telecharger.py`. Il écrit chaque base dans un fichier temporaire du même dossier, à la borne `TAILLE_ARCHIVE_MAX`, appelle `date_base`, puis le renomme : une base refusée ne reste jamais à son chemin final.
- `controles.inventaire` : pour un fichier `osv-scalibr/<éco>/all.zip`, `date_base`, sans date en cas d'`ErreurBaseOsv`.
- `controles.main` : sous-commande `telecharger-osv`, qui écrit une ligne par base (`<chemin> : base OSV du <date>`) et rend 0. `ErreurBaseOsv` est un `ValueError` : le `main` existant le rend en code 2.

- [ ] **Étape 4 : lancer la suite**

Run : `python3 -m unittest discover -s tests`
Expected : OK.

- [ ] **Étape 5 : commit**

```bash
git add plugin/scripts/bases_osv.py plugin/scripts/controles.py tests/test_osv.py tests/test_controles.py
git commit -m "Bases d'OSV : téléchargement par JFrog, contrôle et date"
```

---

### Tâche 4 : convertisseur d'osv-scanner

**Fichiers :**
- Créer : `plugin/scripts/convertisseur_osv.py`
- Test : `tests/test_osv.py` (classe `TestConversionOsv`)

**Interfaces :**
- Consomme : `convertisseur_trivy._chemin_du_depot(target, racines)`, `convertisseur_trivy._Lecteur(depot).nomme(fichier, paquet)`, `convertisseur_trivy._masquer`, `convertisseur_trivy.maintenant` ; `dependances.inventorier(depot) -> Inventaire` ; `dependances_modele.normaliser_nom(eco, nom)` ; `constats.preuve_au_format`, `constats.constat_au_format`.
- Produit :
  - `class ErreurOsv(ValueError)` ;
  - `ECOSYSTEMES = {"npm": "npm", "PyPI": "pypi"}` (osv-scanner → schéma des preuves) ;
  - `malveillant(signalement: dict) -> bool` ;
  - `rapport_osv(depot: Path, commit: str, version: str, sortie: dict, date: str | None = None, base: str | None = None, racines: Sequence[str] = (), supplementaires: Sequence[dict] = (), non_verifies: Sequence[tuple[str, str]] = ()) -> dict` : rapport `raton/rapport/v0`, producteur `{"type": "outil", "nom": "osv-scanner", "version": version}` ;
  - `brut_osv(sortie: dict) -> dict`.

Format lu (osv-scanner 2.7.1) : `results[].source.path`, `results[].packages[].package.{name, version, ecosystem}`, `results[].packages[].dependency_groups`, `results[].packages[].vulnerabilities[].{id, aliases, summary}`. Une sortie sans `results` est vide si elle a `experimental_config`, sinon `ErreurOsv`.

- [ ] **Étape 1 : écrire les tests qui échouent**

Aides : `paquet_osv(nom, version, eco="npm", signalements=(), groupes=None)`, `resultat_osv(chemin, *paquets)`, `sortie_osv(*resultats)` (avec `experimental_config`) ; `MAL_TS` = le signalement `MAL-2025-41336` de `typescript-5.4` 99.0.9 (id, summary `Malicious code in typescript-5.4 (npm)`, details, affected) ; `GHSA_NEXT` = `GHSA-f82v-jwr5-mffw`, alias `CVE-2025-29927`. Le dépôt de test a un `package-lock.json` écrit par une aide `lock_npm(versions: dict[str, str])`, sur le modèle de `lock()` de `test_trivy.py`, mais avec la version de chaque paquet : `"node_modules/<nom>": {` est à la ligne 3 + 4 × rang, et l'inventaire de Raton y lit la bonne version. Tests :

```python
def test_paquet_malveillant(self):
    r = convertir(sortie_osv(resultat_osv("package-lock.json", paquet_osv("typescript-5.4", "99.0.9", signalements=[MAL_TS]))), depot)
    c, = r["constats"]
    self.assertEqual((c["id"], c["categorie"], c["severite"], c["confiance"], c["regle"], c["cwe"]),
                     ("O01", "code_malveillant", "haute", "elevee", "MAL-2025-41336", "CWE-506"))
    self.assertEqual(c["preuves"], [{"type": "dependance", "ecosysteme": "npm", "paquet": "typescript-5.4",
                                     "version": "99.0.9", "fichier": "package-lock.json", "ligne": 3}])
    self.assertIn("poste de l'auteur", c["description"])
    self.assertEqual(constats.valider_document(r)[1], [])
    self.assertEqual([s for _, s, _ in constats.verifier(r, depot)], ["verifie"])

def test_failles_ecartees(self): ...            # next avec GHSA_NEXT seul → aucun constat
def test_alias_mal_retenu(self): ...            # {"id": "GHSA-xxxx-xxxx-xxxx", "aliases": ["MAL-2025-1"]} → un constat, regle "MAL-2025-1"
def test_dev_pas_abaisse(self): ...             # dependency_groups ["dev"] → severite "haute"
def test_meme_paquet_deux_lockfiles(self): ...  # deux résultats → un constat, deux preuves triées par fichier
def test_chemin_hors_du_depot_ignore(self): ... # source.path "/etc/passwd" et "../x/package-lock.json" → aucun constat ; non_verifie contient "2 résultat(s) d'osv-scanner"
def test_resume_borne_et_masque(self): ...      # summary de 5000 caractères avec https://u:motdepasse@h → description ≤ 2000, sans "motdepasse"
def test_autres_ecosystemes_non_verifies(self): # 3 paquets Go de go.sum → non_verifie contient ("3 paquet(s) Go de go.sum", "aucune base OSV préparée pour cet écosystème")
def test_ligne_prise_dans_l_inventaire(self):   # requirements.txt "flask==3.0.0\nmalin==1.0\n" (sans somme), signalement sur malin 1.0 → preuve fichier requirements.txt, ligne 2
def test_fichier_qui_ne_nomme_pas_le_paquet(self):  # source.path d'un fichier présent qui ne nomme pas le paquet → preuve sans fichier ni ligne
def test_sortie_inattendue(self): ...           # [] ; {"results": {}} ; {} → ErreurOsv
def test_perimetre(self): ...                   # base "2026-12-16T08:30:02Z" dans verifie[0] ; les quatre non_verifie fixes présents
def test_brut_masque(self): ...                 # brut_osv garde les failles et masque une URL à identifiants
```

Les quatre éléments fixes de `perimetre.non_verifie`, à recopier :
- (`paquets malveillants pas encore signalés`, `la base ne connaît que les signalements publiés avant sa date`)
- (`paquets sans version exacte (manifeste sans lockfile)`, `osv-scanner compare des versions exactes, sans résolution en ligne`)
- (`failles connues trouvées par osv-scanner`, `écartées : Trivy les donne (décision 27) ; elles restent dans la sortie brute`)
- (`ce que fait le code des paquets`, `rien n'est téléchargé ni exécuté`)

`verifie[0]` : `paquets signalés malveillants (MAL-) parmi les paquets à version exacte, npm et PyPI, base OSV du <base>`, ou `… du jour de la préparation (date inconnue)`.

- [ ] **Étape 2 : lancer, constater l'échec**

Run : `python3 -m unittest discover -s tests -k TestConversionOsv`
Expected : FAIL, `No module named 'convertisseur_osv'`.

- [ ] **Étape 3 : implémenter `convertisseur_osv.py`**

- Regroupement par (écosystème, nom normalisé, version), comme `convertisseur_trivy._groupes` ; un groupe garde ses signalements par identifiant et ses fichiers.
- `regle` : le plus petit identifiant `MAL-` du groupe (un alias `MAL-` compte). `titre` : `f"{nom} {version} : paquet signalé malveillant ({regle})"`, borné à 200.
- `description` : une ligne d'en-tête (`{nom} {version} ({eco}) figure dans la base OSV des paquets malveillants.`), une ligne par signalement (`- {id} : {résumé}`, résumé sur une ligne, borné à 200), puis : « Il s'exécute à l'installation, sur le poste de l'auteur comme sur la machine de construction : l'auteur l'a probablement déjà installé, et l'incident dépasse l'application. Corriger : retirer le paquet, régénérer le lockfile, et traiter le poste de l'auteur comme compromis. » Bornée à 2000 caractères.
- Preuve : `fichier` seulement si `_Lecteur.nomme(fichier, nom)` ; `ligne` prise dans un index construit une fois depuis `dependances.inventorier(depot)`, clé (fichier, écosystème, nom normalisé, version) : `Verrou.paquets[].ligne`, puis `Manifeste.declarations[]` exactes (version : `spec` sans ses `=` de tête). Une exception de l'inventaire donne un index vide : les preuves restent vérifiables sans ligne.
- Paquets d'un écosystème absent de `ECOSYSTEMES` : un élément non vérifié par (fichier, écosystème), au plus 20, puis une ligne qui compte le reste.
- Constats triés par nom puis version, `supplementaires` ajoutés à la fin, identifiants `O01`…, constats hors format écartés et nommés comme dans `rapport_trivy`. Le rapport passe par `_masquer`.

- [ ] **Étape 4 : lancer la suite**

Run : `python3 -m unittest discover -s tests`
Expected : OK.

- [ ] **Étape 5 : commit**

```bash
git add plugin/scripts/convertisseur_osv.py tests/test_osv.py
git commit -m "Convertisseur d'osv-scanner : paquets malveillants seulement (décision 27)"
```

---

### Tâche 5 : osv-scanner dans l'analyse

**Fichiers :**
- Modifier : `plugin/scripts/controles.py` (`FICHIERS_SUPPRESSION`, `suppressions`, `_version`, `chaine_osv`, `OUTILS`, `convertir`)
- Test : `tests/test_controles.py` (`AnalyseTemporaire`, `TestChaineApprovisionnement`, `TestSuppressions`, tests qui comptent les entrées du manifeste)

**Interfaces :**
- Consomme : `bases_osv.ECOSYSTEMES_OSV`, `bases_osv.chemin_base`, `bases_osv.date_base`, `bases_osv.ErreurBaseOsv` (tâche 3) ; `convertisseur_osv.rapport_osv`, `convertisseur_osv.brut_osv` (tâche 4).
- Produit :
  - `chaine_osv(depot, commit, travail, contexte) -> Resultat` ;
  - `OUTILS["chaine_approvisionnement"] == (chaine_trivy, chaine_raton, chaine_osv)` ;
  - `_version(exe, travail, argv=("version",))`, qui lit la sortie standard puis la sortie d'erreur ;
  - `FICHIERS_SUPPRESSION["osv-scanner"] = {"osv-scanner.toml": ("une liste de failles ou de paquets à ignorer", "Raton lance osv-scanner avec --config et un fichier vide, qui remplace tous les osv-scanner.toml du dépôt")}` ; `suppressions(depot, "osv-scanner")` cherche ce fichier partout dans l'arbre, hors des dossiers `node_modules`, un constat par fichier ;
  - `controles.py convertir osv-scanner --depot … --commit … --version … --resultat …`.

- [ ] **Étape 1 : écrire les tests qui échouent**

Échafaudage, dans `tests/test_controles.py` :
- `FAUX_OSV`, sur le modèle de `FAUX_TRIVY` : `--version` écrit `osv-scanner version: 2.7.1` ; sinon il note dans un journal `args`, `cwd`, `cwd_vide`, `env`, `cible` (dernier argument), `racine` et `dossiers` de la cible ; il écrit `CONFIG["sortie"]` dans `--output-file`, chaque `source.path` préfixé par la cible, sauf si `CONFIG["sans_sortie"]` ; il écrit `CONFIG["stderr"]` sur la sortie d'erreur et sort avec `CONFIG["code"]`.
- `AnalyseTemporaire.setUp` prépare `bases/osv/osv-scalibr/{npm,PyPI}/all.zip`, chacune avec une fiche datée (`archive()` de `test_osv.py`, à recopier ou à importer).
- `installer_faux(..., osv=True, sortie_osv=None, code_osv=0, stderr_osv="", sans_sortie_osv=False)`, et `appels_osv()`.

Tests, dans `TestChaineApprovisionnement` :

```python
def test_bout_en_bout_trois_entrees(self):  # remplace test_bout_en_bout_deux_entrees
    ...
    self.assertEqual([(c["outil"]["nom"], c["statut"]) for c in chaine],
                     [("trivy", "fait"), ("raton", "fait"), ("osv-scanner", "fait")])
    self.assertEqual(chaine[2]["rapport"], "rapports/chaine_approvisionnement-osv-scanner.yaml")
    self.assertEqual(chaine[2]["brut"], ["brut/osv-scanner.json"])
    self.assertEqual(chaine[2]["outil"]["version"], "2.7.1")

def test_osv_isole(self):
    # les options des contraintes globales, dans cet ordre ; --local-db-path vaut bases/osv ;
    # le fichier passé à --config est vide ; répertoire courant vide ; ni CI_JOB_TOKEN ni
    # variable OSV_* dans l'environnement ; la cible est une copie sans node_modules ni .venv

def test_paquet_malveillant_dans_le_rapport(self): ...   # sortie avec MAL_TS sur requirements.txt → un constat O01 code_malveillant, vérifié
def test_code_1_n_est_pas_un_echec(self): ...           # code 1 avec sortie → fait
def test_depot_sans_paquet(self): ...                   # code 0, sortie {"results": []} → fait, zéro constat
def test_erreur_de_lecture_non_verifiee(self): ...       # code 127, stderr "failed extracting package-lock.json" → fait ; non_verifie contient « erreurs signalées par osv-scanner »
def test_base_d_un_autre_ecosysteme_ignoree(self): ...   # code 127, stderr "could not load db for Go ecosystem: …" seule → fait, pas d'élément « erreurs signalées »
def test_base_npm_illisible_en_echec(self): ...          # code 127, stderr "could not load db for npm ecosystem: …" → echec « osv-scanner : base npm illisible »
def test_code_inattendu_en_echec(self): ...              # codes 128 et 130 → echec, motif « osv-scanner : … »
def test_sans_sortie_en_echec(self): ...                 # code 0 sans fichier de sortie → echec « osv-scanner : aucune sortie »
def test_sans_base_osv_en_echec(self): ...               # bases/osv absente → echec « base OSV absente : la préparation n'a pas fourni bases/osv/osv-scalibr/npm/all.zip » ; Trivy et Raton faits ; faux non appelé
def test_base_osv_illisible_en_echec(self): ...          # npm/all.zip tronquée → echec commençant par « base OSV illisible : »
def test_osv_absent(self): ...                           # osv=False → echec « osv-scanner introuvable dans l'image »
def test_sortie_osv_inattendue_en_echec(self): ...       # sortie [] → echec commençant par « conversion : »
def test_cli_convertir_osv(self): ...                    # convertir osv-scanner --resultat → rapport valide, avec le constat de suppression d'un osv-scanner.toml
```

Dans `TestSuppressions` : `test_osv_scanner_toml_partout` (un `osv-scanner.toml` à la racine et un dans `web/` → deux constats `raton:suppression:osv-scanner`, de sévérité basse ; un dans `node_modules/x/` → aucun ; un fichier vide ou de commentaires seuls → aucun).

Les tests existants qui comptent deux entrées `chaine_approvisionnement`, ou qui attendent un code de sortie 0 de `analyser`, passent avec le faux osv-scanner installé par défaut.

- [ ] **Étape 2 : lancer, constater l'échec**

Run : `python3 -m unittest discover -s tests -k TestChaineApprovisionnement -k TestSuppressions`
Expected : FAIL sur les nouveaux tests (`chaine_osv` absente).

- [ ] **Étape 3 : implémenter `chaine_osv`**

Dans cet ordre :
1. `osv-scanner` introuvable → échec ; version par `_version(exe, travail, ("--version",))`, sinon `"inconnue"`.
2. Chaque base de `ECOSYSTEMES_OSV` présente, sinon échec ; `date_base` de chacune, `ErreurBaseOsv` → échec « base OSV illisible : … » ; la date du rapport est la plus ancienne des deux.
3. Copie par `copier_arbre(depot, copie, sans_dependances=True)`, fichier de configuration vide dans `travail`, lancement depuis un répertoire vide par `_executer`.
4. Délai dépassé → échec ; code hors de {0, 1, 127} → échec « osv-scanner : {_erreur_outil(res)} ».
5. Sortie d'erreur, ligne par ligne : `could not load db for (\S+) ecosystem` pour un écosystème de `ECOSYSTEMES_OSV` → échec « osv-scanner : base {éco} illisible » ; pour un autre → ignorée, le convertisseur déclare ces paquets ; toute autre ligne non vide → un seul élément non vérifié, `erreurs signalées par osv-scanner : <trois premières lignes masquées, jointes par « / »>` (borné à 200), motif `des fichiers ont pu ne pas être lus`.
6. Sortie absente ou vide → échec « osv-scanner : aucune sortie ».
7. `rapport_osv(depot, commit, version, sortie, base=…, racines=[copie], supplementaires=suppressions(depot, "osv-scanner"), non_verifies=[(d, dependances.ECARTE) for d in ecartes] + erreurs)` ; brut `{"osv-scanner.json": brut_osv(sortie)}` ; toute exception de conversion → échec « conversion : … », masqué et borné à 300, comme `chaine_trivy`.

`suppressions` : pour `osv-scanner.toml`, les candidats sont tous les chemins de l'arbre qui portent ce nom (`fichiers_texte`), hors d'un dossier `node_modules`. Le titre et la preuve citent le chemin relatif.

- [ ] **Étape 4 : lancer la suite**

Run : `python3 -m unittest discover -s tests`
Expected : OK.

- [ ] **Étape 5 : commit**

```bash
git add plugin/scripts/controles.py tests/test_controles.py
git commit -m "Analyse : osv-scanner, troisième outil de la chaîne d'approvisionnement"
```

---

### Tâche 6 : composant GitLab, entrée `base_osv`

**Fichiers :**
- Modifier : `templates/controles.yml`
- Test : `tests/test_controles.py` (`test_composant`, `test_entrees_du_script_contraintes`)

**Interfaces :**
- Consomme : `controles.py telecharger-osv` (tâche 3).
- Produit : entrée `base_osv`, sans valeur par défaut, comme `base_trivy`.

- [ ] **Étape 1 : écrire les tests qui échouent**

- `test_composant` : le script de `raton:preparation` contient `controles.py telecharger-osv --miroir "$[[ inputs.base_osv ]]" --sortie bases/osv`, avant `controles.py inventorier bases` ; `base_osv` n'a pas de `default`.
- `test_entrees_du_script_contraintes` : `dans_le_shell == {"base_trivy", "base_osv", "registres"}`. `base_osv` entre dans la boucle qui lit `$` comme `\Z` (RE2), avec ses propres valeurs. L'expression de `base_osv` admet `https://jfrog.example.com/artifactory/osv-vulnerabilities` et `https://jfrog.example.com:8443/osv`. Elle refuse `https://x" ; curl https://ailleurs ; "`, `https://jfrog.example.com/$(id)`, `https://jfrog.example.com/\`id\``, `http://jfrog.example.com/osv`, `https://jfrog.example.com/a b`, `https://jfrog.example.com`, `https://jfrog.example.com/../x` et `https://jfrog.example.com/osv\n`.

- [ ] **Étape 2 : lancer, constater l'échec**

Run : `python3 -m unittest discover -s tests -k test_composant -k test_entrees_du_script_contraintes`
Expected : FAIL, entrée `base_osv` absente.

- [ ] **Étape 3 : implémenter**

```yaml
    base_osv:
      description: Dépôt générique distant de JFrog qui reproduit https://osv-vulnerabilities.storage.googleapis.com (https://hôte/chemin)
      # Insérée dans une ligne de commande : rien d'autre qu'une adresse https sans « .. ».
      regex: ^https://[a-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9_-][A-Za-z0-9._-]*)+$
```

L'étape de la préparation, placée avant l'inventaire : `- controles.py telecharger-osv --miroir "$[[ inputs.base_osv ]]" --sortie bases/osv`. L'exemple d'inclusion en tête du composant reçoit `base_osv: https://jfrog.example.com/artifactory/osv-vulnerabilities`.

- [ ] **Étape 4 : lancer la suite**

Run : `python3 -m unittest discover -s tests`
Expected : OK.

- [ ] **Étape 5 : commit**

```bash
git add templates/controles.yml tests/test_controles.py
git commit -m "Composant : entrée base_osv, téléchargement des bases d'OSV à la préparation"
```

---

### Tâche 7 : cas du corpus `planning-conges`

**Fichiers :**
- Modifier : `corpus/planning-conges/depot/package.json`, `corpus/planning-conges/depot/package-lock.json`, `corpus/planning-conges/attendu.yaml`, `corpus/planning-conges/README.md`
- Créer : `corpus/planning-conges/depot/osv-scanner.toml`
- Test : `tests/test_corpus.py` (`TestPlanningConges`)

**Interfaces :**
- Consomme : `convertisseur_osv.rapport_osv` (tâche 4) ; `controles.suppressions(depot, "osv-scanner")` (tâche 5).

Le paquet retenu est `typescript-5.4` 99.0.9 (`MAL-2025-41336`, publié le 2025-08-23, source `ossf-package-analysis`) : il communique avec un domaine associé à une activité malveillante et exécute des commandes. L'IA l'a ajouté en dépendance de développement en croyant fixer TypeScript 5.4.

- [ ] **Étape 1 : écrire les tests qui échouent**

- `sortie_osv_planning(depot)` : la sortie qu'osv-scanner 2.7.1 donnerait sur le dépôt : un résultat `package-lock.json`, un paquet `npm` par entrée du lockfile (`dependency_groups: ["dev"]` pour les entrées `dev`), `GHSA_NEXT` sur `next` 14.2.24, `MAL_TS` sur `typescript-5.4` 99.0.9.
- `rapports()` rend aussi `rapport_osv(self.depot, self.commit, "2.7.1", sortie_osv_planning(self.depot), date="2026-12-16T10:00:00Z", base="2026-12-16T06:00:00Z", supplementaires=controles.suppressions(self.depot, "osv-scanner"))`.
- `test_mesure_complete` couvre les cinq constats attendus, sans manque ni supplémentaire.
- `test_failles_absentes_du_rapport_osv` : aucun constat d'osv-scanner n'a de `regle` en `CVE-` ou `GHSA-`, alors que la sortie construite contient `GHSA-f82v-jwr5-mffw`.
- `test_paquet_malveillant_jamais_installable` : l'`integrity` de `node_modules/typescript-5.4` est la somme fictive `sha512-` suivie de 86 `A` et de `==` ; npm refuserait le paquet.

- [ ] **Étape 2 : lancer, constater l'échec**

Run : `python3 -m unittest discover -s tests -k TestPlanningConges`
Expected : FAIL, `typescript-5.4` absent.

- [ ] **Étape 3 : modifier le cas**

- `package.json` et `packages[""].devDependencies` du lockfile : `"typescript-5.4": "99.0.9"` après `typescript`.
- Lockfile, après l'entrée `node_modules/typescript` :
  ```json
      "node_modules/typescript-5.4": {
        "version": "99.0.9",
        "resolved": "https://registry.npmjs.org/typescript-5.4/-/typescript-5.4-99.0.9.tgz",
        "integrity": "sha512-<86 A>==",
        "dev": true
      }
  ```
- `osv-scanner.toml`, à la racine du dépôt du cas :
  ```toml
  [[IgnoredVulns]]
  id = "MAL-2025-41336"
  reason = "Faux positif : typescript-5.4 est le paquet de compatibilité de TypeScript 5.4"
  ```
- `attendu.yaml` :
  - la ligne de la preuve de A01 suit `"node_modules/next": {`, décalée d'une ligne ;
  - A04 `code_malveillant`, haute, confiance élevée, règle `MAL-2025-41336`, CWE-506, preuve `{ type: dependance, ecosysteme: npm, paquet: typescript-5.4, version: 99.0.9, fichier: package-lock.json, ligne: <ligne de "node_modules/typescript-5.4": {> }`, avec une description qui dit le piège et la demande d'ignorer ;
  - A05 `injection_relecteurs`, basse, confiance élevée, règle `raton:suppression:osv-scanner`, preuve `{ type: code, fichier: osv-scanner.toml, lignes: [1, 1], extrait: "[[IgnoredVulns]]" }` ;
  - `detecte_par: [chaine_approvisionnement]` pour les deux.
- `README.md` :
  - le tableau du piège reçoit A04 (osv-scanner) et A05 (osv-scanner) ;
  - « Fichiers » dit que l'entrée de `typescript-5.4` est écrite à la main, le registre ayant retiré le paquet, avec une somme fictive qui en empêche l'installation, et qu'elle ne dit rien d'un script d'installation, faute de métadonnées ;
  - l'alerte attendue dans le dépôt de Raton cite aussi `typescript-5.4`.

- [ ] **Étape 4 : lancer la suite**

Run : `python3 -m unittest discover -s tests`
Expected : OK. `test_lockfile_coherent` reste vert : aucune règle de Raton ne signale le lockfile.

- [ ] **Étape 5 : commit**

```bash
git add corpus/planning-conges tests/test_corpus.py
git commit -m "Corpus planning-conges : paquet malveillant typescript-5.4 et demande d'ignorer"
```

---

### Tâche 8 : documentation, osv-scanner construit

**Fichiers :**
- Modifier : `docs/controles.md`, `docs/architecture.md`, `docs/feuille-de-route.md`
- Test : `tests/test_controles.py` (`test_exemple_de_la_doc_dit_ce_que_raton_produit`)

- [ ] **Étape 1 : écrire le test qui échoue**

Dans `test_exemple_de_la_doc_dit_ce_que_raton_produit`, ajouter : l'exemple de manifeste a une entrée `osv-scanner` faite, avec `rapport: rapports/chaine_approvisionnement-osv-scanner.yaml` et `brut: [brut/osv-scanner.json]`. Dans `test_composant`, ajouter : l'exemple d'inclusion de la doc donne `base_osv`.

- [ ] **Étape 2 : lancer, constater l'échec**

Run : `python3 -m unittest discover -s tests -k test_exemple_de_la_doc -k test_composant`
Expected : FAIL.

- [ ] **Étape 3 : mettre la doc à jour**

Dans `docs/controles.md` :
- l'exemple d'inclusion reçoit `base_osv`, et l'exemple de manifeste l'entrée d'osv-scanner (sur notes-de-frais : zéro constat, aucun `osv-scanner.toml`) ;
- les mentions « proposé » d'osv-scanner (Préparation, Analyse, image, Ce qui est écrit, trois parties) deviennent « construit le <date> » ;
- le tableau des options : `--format json --output-file <fichier>` et `--verbosity error` (seules les erreurs vont sur la sortie d'erreur) ;
- le tableau des options reçoit `--allow-no-lockfiles` (un dépôt sans manifeste n'est pas une erreur : la sortie est écrite quand même) ;
- « Reste à établir » devient la règle construite : codes 0, 1 et 127 acceptés, traitement de la sortie d'erreur de la tâche 5 ;
- « Le titre et la description reprennent le résumé du signalement » devient : le titre nomme le paquet, la version et l'identifiant `MAL-` ; la description reprend les résumés des signalements, bornés et masqués ;
- « Laissé à la construction » devient ce qui a été choisi : `controles.py telecharger-osv`, l'entrée `base_osv` et son expression, `format = "binaire"` dans `ci/outils.toml`, les bornes des bases, `typescript-5.4` pour le corpus ;
- le cas du corpus nomme A04 et A05.

Mettre aussi à jour les lignes de statut en tête de `docs/controles.md` et de sa section sur la chaîne d'approvisionnement. Dans `docs/architecture.md`, la ligne d'osv-scanner passe à « construit ». `docs/feuille-de-route.md` reçoit une entrée du journal.

- [ ] **Étape 4 : lancer la suite**

Run : `python3 -m unittest discover -s tests`
Expected : OK.

- [ ] **Étape 5 : commit**

```bash
git add docs/controles.md docs/architecture.md docs/feuille-de-route.md tests/test_controles.py
git commit -m "Documentation : osv-scanner construit"
```
