# Contrôle de la chaîne d'approvisionnement, partie 1 : plan de construction

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objectif :** pendant la phase d'analyse, sans réseau, produire deux rapports `chaine_approvisionnement` (Trivy et règles de Raton) et un SBOM CycloneDX, avec un nouveau cas du corpus pour les mesurer.

**Architecture :** les règles de Raton lisent manifestes, lockfiles et configurations des gestionnaires de paquets, sans rien exécuter, dans trois modules : le modèle de données, un analyseur par écosystème (Python, npm), puis les règles et le rapport. Un convertisseur traduit la sortie JSON de Trivy en rapport. `controles.py` orchestre : il lance Trivy sur une copie de l'arbre, depuis un répertoire vide, avec un environnement vide, et le contrôle reçoit deux entrées dans le manifeste d'exécution, une par outil.

**Pile technique :** Python 3.13 dans l'image (3.11 au moins, pour `tomllib`), `pyyaml`, `jsonschema`, `unittest`. Trivy 0.76.1 est déjà dans l'image. Aucune dépendance nouvelle.

**Spécification :** [`docs/controles.md`, section « Contrôle de la chaîne d'approvisionnement »](../../controles.md#contrôle-de-la-chaîne-dapprovisionnement), décisions 22 à 25. La lire avant toute tâche.

## Contraintes globales

- Rien du dépôt relu ne s'exécute : les analyseurs lisent du texte (`json`, `tomllib`, `yaml.safe_load`, `configparser` sans interpolation, `ast.parse` pour `setup.py`). Aucun `import`, aucun `eval`, aucun gestionnaire de paquets lancé.
- **Ne jamais lancer le vrai Trivy, ni aucun binaire téléchargé, dans l'environnement de développement.** Les tests utilisent un faux `trivy` qui note ce qu'il reçoit, et des sorties JSON construites, comme pour Betterleaks.
- Les outils tournent avec `controles._environnement(travail)`, depuis un répertoire vide, et sur une copie de l'arbre (jamais sur le dépôt lui-même).
- Les liens symboliques ne sont jamais suivis. Sont ignorés `.git/`, `node_modules/`, `.venv/`, `venv/` et tout dossier qui contient un `pyvenv.cfg`.
- Taille maximale d'un fichier lu par les règles : `TAILLE_FICHIER_MAX = 20_000_000` octets ; au-delà, le fichier est illisible.
- Un fichier illisible (syntaxe, encodage, taille) compte comme absent, et figure dans `perimetre.non_verifie` avec son motif.
- Sévérités de Trivy, à recopier telles quelles : `CRITICAL` → `haute`, `HIGH` → `haute`, `MEDIUM` → `moyenne`, `LOW` → `basse`, `UNKNOWN` → `basse`. Pour une dépendance de développement, un cran plus bas : `haute` → `moyenne`, `moyenne` → `basse`, `basse` → `info`.
- Règles de Raton, catégorie et sévérité, à recopier telles quelles :
  - `raton:lockfile-absent` : `version_non_epinglee`, `haute` ;
  - `raton:lockfile-desynchronise` : `version_non_epinglee`, `haute` ;
  - `raton:source-hors-registre` : `dependance_suspecte`, `moyenne` ;
  - `raton:script-installation` : `script_installation`, `basse` ;
  - `raton:script-installation-dependance` : `script_installation`, `info`.

  Confiance `elevee` pour toutes.
- Registres admis par défaut, à recopier : `pypi.org files.pythonhosted.org registry.npmjs.org registry.yarnpkg.com jfrog.example.com`. La liste se compare au nom d'hôte de l'URL (`urllib.parse.urlsplit(url).hostname`), en minuscules.
- Fichiers écrits : `rapports/chaine_approvisionnement-trivy.yaml`, `rapports/chaine_approvisionnement-raton.yaml`, `sbom.cdx.json`, `brut/trivy.json`.
- Le texte destiné aux personnes est en français, et le code suit les noms français du dépôt.
- Une preuve `absence` de lockfile a toujours `attendu: lockfile` : la mesure sur le corpus compare ce texte.
- Les identifiants dans une URL (`https://utilisateur:jeton@hôte`) ne sortent jamais du job : extraits, descriptions, sortie brute et SBOM les remplacent par `***` (`https://***@hôte`).
- Tests : `python3 -m unittest discover -s tests` doit passer à la fin de chaque tâche.
- Chaque commit se termine par ces deux lignes, et aucun ne cite d'identifiant de modèle :
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01NWfHHUDXaPTivrnXveKP14
  ```
- Pousser sur `claude/determined-franklin-3zvm36` à la fin de chaque tâche.

## Points de vigilance

Situations que la spécification implique sans les détailler, et qu'un utilisateur rencontrera. Chacune a son test dans la tâche indiquée.

1. **Un fichier de l'auteur malformé, énorme ou qui est un lien symbolique** (`package-lock.json` invalide, `package.json` lié vers `/etc/passwd`) : la règle le traite comme absent, le déclare non vérifié, ne suit jamais le lien et ne plante pas. → tâche 4, `test_fichier_illisible_compte_comme_absent` et `test_liens_et_dossiers_ignores`.
2. **Des identifiants dans une URL de registre** (`.npmrc`, `--extra-index-url`, `resolved` d'un lockfile) : ils n'apparaissent ni dans les rapports, ni dans la sortie brute, ni dans le SBOM. → tâche 4, `test_identifiants_masques` ; tâche 5, `test_brut_masque_les_identifiants` ; tâche 6, `test_rien_de_secret_dans_la_sortie`.
3. **Un monorepo** (workspaces npm, pnpm ou Yarn ; workspace uv) : le `package.json` d'un membre n'est pas signalé sans lockfile quand celui de la racine le couvre. → tâche 4, `test_espace_de_travail_couvre_les_membres`.
4. **La même dépendance à plusieurs endroits** (déclarée dans `package.json` et résolue dans `package-lock.json`, ou présente dans deux lockfiles) : un seul constat, une preuve par endroit. → tâche 4, `test_source_hors_registre_dedoublonnee` ; tâche 5, `test_un_constat_par_paquet_et_version`.
5. **Trivy en échec ou sans base** : son entrée du manifeste passe à `echec` avec un motif, les règles de Raton restent `fait`, et `controles.py analyser` sort avec le code 1. → tâche 6, `test_sans_base_trivy_en_echec_raton_fait`.

---

### Tâche 1 : vérifier Trivy 0.76.1 sur son code

Comme pour Betterleaks à la décision 19, la spécification laisse des points à vérifier sur le code de l'outil. Les réponses fixent les options passées à Trivy (tâche 6) et les champs lus par le convertisseur (tâche 5).

**Fichiers :**
- Modifier : `docs/controles.md` (section « Trivy : failles connues », remplacer le paragraphe « À vérifier sur le code de Trivy 0.76.1 » par « Vérifié sur le code de Trivy 0.76.1 »)

- [ ] **Étape 1 : lire le code source de l'étiquette `v0.76.1` de `aquasecurity/trivy`**, sans rien télécharger d'exécutable ni rien lancer. Répondre à chaque question, en citant le fichier source :
  1. Quelles options désactivent tout appel réseau d'un `trivy fs` hors ligne : vérification de nouvelle version (`--skip-version-check` ?), télémétrie (`--disable-telemetry` ?), autre ?
  2. Quels fichiers Trivy lit-il dans le répertoire courant ou dans le dossier analysé, sans option : `trivy.yaml`, `.trivyignore`, `.trivyignore.yaml`, `trivy-secret.yaml`, fichiers VEX, autres ?
  3. `--ignorefile ""` désactive-t-il bien le chargement ?
  4. Quelles variables d'environnement lit-il (préfixe `TRIVY_`, autres) ? Elles sont absentes de `_environnement`, mais la liste va dans la documentation.
  5. Le champ `Dev` des `Packages` est-il rempli pour `uv.lock` et `poetry.lock` avec `--include-dev-deps` ?
  6. Les champs du JSON lus par la tâche 5 existent-ils sous ces noms : `Results[].Target`, `Results[].Type`, `Results[].Packages[].{ID, Name, Version, Dev, Locations[].StartLine}`, `Results[].Vulnerabilities[].{VulnerabilityID, PkgID, PkgName, InstalledVersion, FixedVersion, Severity, Title, CweIDs}` ?
  7. `trivy convert --format cyclonedx` part-il d'un JSON produit avec `--list-all-pkgs` sans autre option ?
- [ ] **Étape 2 : écrire les réponses** dans `docs/controles.md`, sous « Vérifié sur le code de Trivy 0.76.1 », une puce par question. Si une option de la spécification n'existe pas ou porte un autre nom, corriger aussi le bloc de commande de la section.
- [ ] **Étape 3 : lancer les tests.** Commande : `python3 -m unittest discover -s tests`. Résultat attendu : `OK` (`test_controles` lit `docs/controles.md`).
- [ ] **Étape 4 : commiter** (`docs/controles.md`), message « Trivy 0.76.1 vérifié sur son code pour la chaîne d'approvisionnement ».

---

### Tâche 2 : modèle de données et lecture des fichiers Python

**Fichiers :**
- Créer : `plugin/scripts/dependances_modele.py`
- Créer : `plugin/scripts/dependances_python.py`
- Créer : `tests/test_dependances.py` (classe `TestLecturePython`)

**Interfaces :**
- Produit, dans `dependances_modele.py` :
  ```python
  class ErreurLecture(ValueError): ...           # fichier illisible ; le message est le motif

  @dataclass(frozen=True)
  class Ligne:                                   # une ligne citable d'un fichier du dépôt
      fichier: str                               # chemin relatif au dépôt, en / ; il sert aussi d'identifiant du fichier
      ligne: int                                 # à partir de 1
      extrait: str                               # la ligne sans espaces aux bords, identifiants d'URL masqués

  @dataclass(frozen=True)
  class Declaration:                             # dépendance déclarée dans un manifeste
      ecosysteme: str                            # "pypi" ou "npm"
      paquet: str                                # nom tel qu'écrit
      spec: str                                  # contrainte telle qu'écrite : "==2.1.8", "^14.2.24", "github:o/r#sha", ""
      ligne: Ligne                               # ligne de la déclaration ; ligne 1 si introuvable
      exacte: bool                               # version exacte : "==X" ou "===X" (pas "==X.*") ; npm : "X.Y.Z", "=X.Y.Z", "vX.Y.Z"
      source: str | None                         # ce qui remplace le registre : URL, dépôt git ou chemin, tel qu'écrit ; None sinon

  @dataclass
  class Manifeste:
      ecosysteme: str
      fichier: str
      declarations: list[Declaration]
      scripts: list[Ligne]                       # code de l'application exécuté à l'installation
      espace_de_travail: bool                    # déclare des membres (workspaces, [tool.uv.workspace])

  @dataclass(frozen=True)
  class Paquet:                                  # entrée d'un lockfile
      paquet: str
      version: str
      ligne: Ligne                               # dans le lockfile : la ligne de la clé du paquet
      source: str | None                         # URL résolue, dépôt git ou chemin, tel qu'écrit ; None si le lockfile n'en dit rien
      script_installation: bool

  @dataclass
  class Verrou:                                  # lockfile
      ecosysteme: str
      fichier: str
      paquets: list[Paquet]
      recopie: dict[str, dict[str, set[str]]]    # chemin du manifeste couvert, ou "*" pour tout manifeste couvert →
                                                 #   nom normalisé → contraintes recopiées ; {} si le format n'en recopie pas

  @dataclass(frozen=True)
  class Registre:                                # ligne de configuration qui désigne un registre, un index ou un miroir
      url: str                                   # identifiants masqués
      hote: str | None
      ligne: Ligne

  @dataclass
  class Inventaire:
      manifestes: list[Manifeste] = field(default_factory=list)
      verrous: list[Verrou] = field(default_factory=list)
      registres: list[Registre] = field(default_factory=list)
      non_verifies: list[tuple[str, str]] = field(default_factory=list)   # (élément, motif)

  def masquer_identifiants_url(texte: str) -> str      # "scheme://u:p@h" et "scheme://u@h" → "scheme://***@h"
  def normaliser_nom(ecosysteme: str, nom: str) -> str  # pypi : PEP 503 (minuscules, [-_.]+ → "-") ; npm : minuscules
  def normaliser_spec(spec: str) -> str                 # sans espaces ; clauses séparées par "," triées
  def hors_du_depot(dossier: str, chemin: str) -> bool  # chemin absolu, URL file:// absolue, ou normpath(dossier/chemin) qui commence par ".."
  def ligne_de(texte: str, aiguille: str) -> int        # première ligne qui contient aiguille ; 1 sinon
  ```
- Produit, dans `dependances_python.py` :
  ```python
  def reconnait(nom: str) -> bool                       # nom de fichier, sans dossier
  def lire(fichier: str, texte: str, inv: Inventaire) -> None   # lève ErreurLecture si le contenu est invalide
  ```
  Noms reconnus : `requirements*.txt`, `requirements*.in`, `pyproject.toml`, `setup.py`, `setup.cfg`, `uv.lock`, `poetry.lock`, `pylock.toml`, `pylock.*.toml`, `pip.conf`, `uv.toml`, `poetry.toml`.

- [ ] **Étape 1 : écrire les tests qui échouent** dans `tests/test_dependances.py`. On appelle `lire(fichier, texte, inv)` sur des textes en ligne, sans fichier.
  - `test_requirements_epingle_sans_somme_est_un_manifeste` : `"fastapi==0.162.2\nhttpx>=0.28\n"` donne un manifeste, aucun verrou. `fastapi` a `exacte=True` et sa ligne vaut 1 ; `httpx` a `exacte=False` et sa ligne vaut 2.
  - `test_requirements_avec_sommes_est_un_verrou` : deux paquets `==` avec `--hash=sha256:…`, dont un sur une ligne continuée par `\`, donnent un manifeste et un verrou `pypi` avec ces deux paquets. Le champ `recopie` vaut `{}`.
  - `test_requirements_une_ligne_sans_somme_n_est_pas_un_verrou`.
  - `test_requirements_sources_et_index` : quatre lignes, `git+https://github.com/o/r.git#egg=r`, `x @ https://h.example/x.tar.gz`, `-e ../commun` et `-e ./lib`, donnent quatre déclarations dont `source` n'est pas `None`. Une ligne `--extra-index-url https://u:jeton@pypi.ailleurs.example/simple` donne un `Registre` d'hôte `pypi.ailleurs.example`. Son extrait contient `https://***@pypi.ailleurs.example/simple`, et `jeton` n'y figure pas.
  - `test_pyproject_project_groupes_et_uv` :
    - `[project].dependencies` et `[dependency-groups].dev` donnent des déclarations ;
    - `[tool.uv.sources] x = { git = "https://github.com/o/x" }` donne la source de `x` ;
    - `[[tool.uv.index]] url = …` donne un `Registre` ;
    - `[build-system] backend-path = ["."]` donne une ligne dans `scripts` ;
    - `[tool.uv.workspace]` donne `espace_de_travail=True`.
  - `test_pyproject_poetry` : `[tool.poetry.dependencies]` ne déclare pas `python` ; `y = { git = "…" }` donne une source ; `[[tool.poetry.source]]` donne un `Registre`.
  - `test_setup_py_litteral` : `setup(install_requires=["a==1", "b>=2"])` donne deux déclarations, et une ligne dans `scripts`, celle de `setup(`.
  - `test_setup_py_non_litteral` : `install_requires=lire()` donne une entrée dans `inv.non_verifies` et une ligne dans `scripts`.
  - `test_setup_cfg` : `[options] install_requires` sur plusieurs lignes.
  - `test_uv_lock` :
    - le paquet racine (`source = { editable = "." }`) donne `recopie == {"pyproject.toml": {"fastapi": {"==0.162.2"}}}`, d'après `[package.metadata] requires-dist` ;
    - un paquet `{ registry = "https://pypi.org/simple" }` a pour source cette URL ;
    - un paquet `{ git = "…" }` a une source qui commence par `git+` ;
    - un paquet avec `sdist` et sans `wheels` a `script_installation=True`.
  - `test_poetry_lock` : un paquet dont `files` ne contient que des `.tar.gz` a `script_installation=True` ; `[package.source] type = "git"` donne une source.
  - `test_pylock` : un paquet avec `vcs` donne une source ; un paquet avec seulement `sdist` a `script_installation=True`.
  - `test_pip_conf_et_uv_toml` : `index-url` et `extra-index-url` donnent des `Registre`.
  - `test_toml_invalide` : `lire("pyproject.toml", "[project", inv)` lève `ErreurLecture`.
- [ ] **Étape 2 : lancer les tests pour les voir échouer.** Commande : `python3 -m unittest discover -s tests -p 'test_dependances.py' -v`. Résultat attendu : `ModuleNotFoundError: No module named 'dependances_modele'`.
- [ ] **Étape 3 : écrire `dependances_modele.py` et `dependances_python.py`**, avec les signatures ci-dessus.
  - En-tête `# /// script` avec `requires-python = ">=3.11"`.
  - `requirements` : les lignes continuées par `\` sont jointes, et le numéro retenu est celui de la première ligne. Un commentaire commence par `#` en début de ligne, ou après une espace. Les options `-r`/`-c` sont ignorées : le fichier qu'elles désignent est lu pour lui-même s'il porte un nom reconnu.
  - Un fichier `requirements` est un verrou si chacune de ses exigences est exacte et porte au moins un `--hash`.
  - `setup.py` : `ast.parse`, puis recherche d'un appel `setup(...)` ou `setuptools.setup(...)` ; seule une liste ou un tuple de chaînes littérales est lu.
  - `uv.lock`, `poetry.lock`, `pylock` : la ligne d'un paquet est celle de son `name = "…"` dans le texte.
- [ ] **Étape 4 : relancer les tests.** Même commande ; résultat attendu : `OK`.
- [ ] **Étape 5 : commiter** les trois fichiers, message « Chaîne d'approvisionnement : modèle et lecture des fichiers Python ».

---

### Tâche 3 : lecture des fichiers npm, pnpm et Yarn

**Fichiers :**
- Créer : `plugin/scripts/dependances_npm.py`
- Modifier : `tests/test_dependances.py` (classe `TestLectureNpm`)

**Interfaces :**
- Utilise : `dependances_modele` (tâche 2).
- Produit : `reconnait(nom: str) -> bool` et `lire(fichier: str, texte: str, inv: Inventaire) -> None`, avec le même contrat qu'à la tâche 2. Noms reconnus : `package.json`, `package-lock.json`, `npm-shrinkwrap.json`, `pnpm-lock.yaml`, `yarn.lock`, `.npmrc`, `.yarnrc`, `.yarnrc.yml`, `.pnpmfile.cjs`, `pnpm-workspace.yaml`.

- [ ] **Étape 1 : écrire les tests qui échouent.**
  - `test_package_json` :
    - `dependencies`, `devDependencies`, `optionalDependencies` et `peerDependencies` sont lues ;
    - `"next": "14.2.24"` a `exacte=True`, `"react": "^18.3.1"` a `exacte=False` ;
    - les spécifications `github:o/r#sha`, `git+https://…`, `https://…/x.tgz` et `file:../x` donnent une source ;
    - `"npm:autre@1.0.0"` ne donne pas de source ;
    - les scripts `preinstall`, `install`, `postinstall` et `prepare` donnent chacun une ligne dans `scripts`, mais pas `build` ;
    - `"workspaces"` donne `espace_de_travail=True`.
  - `test_pnpmfile_et_espace_pnpm` : `.pnpmfile.cjs` ajoute une ligne de script, sa première ligne non vide, à un manifeste npm de son dossier. Si ce manifeste n'existe pas, il est créé sans déclaration. `pnpm-workspace.yaml` marque l'espace de travail de son dossier.
  - `test_package_lock_v3` :
    - `packages[""]` donne `recopie["package.json"]` ;
    - `packages["packages/web"]` donne `recopie["packages/web/package.json"]` ;
    - `"node_modules/next"` donne un `Paquet` : `next`, `14.2.24`, la ligne de `"node_modules/next": {`, `source` = `resolved` ;
    - `"node_modules/@next/env"` donne le nom `@next/env` ;
    - `"hasInstallScript": true` donne `script_installation=True` ;
    - un `resolved` en `git+ssh://…` donne cette source.
  - `test_package_lock_v1` : l'arbre `dependencies`, imbriqué, donne des paquets avec leur source ; `recopie == {}`.
  - `test_pnpm_lock` :
    - `importers["."].dependencies.next.specifier` donne `recopie["package.json"]` ;
    - une clé `/next@14.2.24` ou `next@14.2.24` donne le paquet ;
    - `resolution.tarball`, ou `resolution.type: git`, donne la source ;
    - `requiresBuild: true` donne `script_installation=True` quand le format le porte.
  - `test_yarn_lock_v1` : l'en-tête `"next@^14.2.0", next@14.2.24:` donne `recopie["*"]["next"] == {"^14.2.0", "14.2.24"}` ; `resolved "…"` donne la source.
  - `test_yarn_lock_berry` : la clé `"next@npm:14.2.24"` donne la contrainte `14.2.24`, et `resolution: "x@https://…"` donne une source.
  - `test_npmrc_et_yarnrc` : `registry=`, `@scope:registry=`, `registry "…"` (`.yarnrc`), `npmRegistryServer` et `npmScopes.*.npmRegistryServer` (`.yarnrc.yml`) donnent chacun un `Registre`, identifiants masqués.
  - `test_json_invalide` : `lire("package-lock.json", "{", inv)` lève `ErreurLecture`.
- [ ] **Étape 2 : lancer les tests pour les voir échouer.** Commande : `python3 -m unittest discover -s tests -p 'test_dependances.py' -v`. Résultat attendu : échec à l'import de `dependances_npm`.
- [ ] **Étape 3 : écrire `dependances_npm.py`.**
  - `yarn.lock` : un `__metadata` en tête désigne un fichier Berry, lu avec `yaml.safe_load`. Sinon, c'est un analyseur de la v1 :
    - un en-tête est une ligne non indentée terminée par `:` ;
    - les champs `version` et `resolved` sont indentés.
  - Les lignes d'un paquet dans un lockfile JSON ou YAML se retrouvent avec `ligne_de` sur sa clé.
- [ ] **Étape 4 : relancer les tests.** Résultat attendu : `OK`.
- [ ] **Étape 5 : commiter**, message « Chaîne d'approvisionnement : lecture des fichiers npm, pnpm et Yarn ».

---

### Tâche 4 : règles de Raton et rapport

**Fichiers :**
- Créer : `plugin/scripts/dependances.py`
- Modifier : `tests/test_dependances.py` (classe `TestRegles`, sur des dépôts écrits dans un répertoire temporaire)

**Interfaces :**
- Utilise : `dependances_modele`, `dependances_python.reconnait/lire`, `dependances_npm.reconnait/lire`, `constats.valider_document`, `constats.verifier`.
- Produit :
  ```python
  VERSION_RATON = "0.1.0"                  # égale à "version" de plugin/.claude-plugin/plugin.json (le plugin n'est pas dans l'image)
  REGISTRES_PAR_DEFAUT = ("pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "registry.yarnpkg.com", "jfrog.example.com")
  TAILLE_FICHIER_MAX = 20_000_000

  def fichiers_dependances(depot: Path) -> list[str]           # chemins relatifs reconnus, triés ; liens et dossiers exclus non suivis
  def inventorier(depot: Path) -> Inventaire                   # lit chaque fichier ; ErreurLecture, taille, encodage → inv.non_verifies
  def regles(inv: Inventaire, registres: Sequence[str]) -> list[dict]   # constats sans "id", dans l'ordre des règles
  def rapport_raton(depot: Path, commit: str, registres: Sequence[str], date: str | None = None) -> dict
  ```
  `rapport_raton` renvoie un rapport au format `raton/rapport/v0`, dont le contrôle est `chaine_approvisionnement` et le producteur `{type: outil, nom: raton, version: VERSION_RATON}`. Les identifiants des constats sont `R01`, `R02`…
- Décisions de la spécification à appliquer :
  - **Couverture.** Un verrou couvre un manifeste du même écosystème situé dans son dossier. Il couvre aussi un manifeste d'un sous-dossier quand le manifeste du dossier du verrou a `espace_de_travail=True`.
  - **`raton:lockfile-absent`** : manifeste qui a au moins une déclaration et aucun verrou qui le couvre. Un constat par manifeste. Ses preuves : `{type: absence, attendu: lockfile, emplacement: <manifeste>}`, puis une preuve `dependance` (écosystème, paquet, fichier, ligne) par déclaration non exacte, 20 preuves au plus.
  - **`raton:lockfile-desynchronise`** : une déclaration (hors `source`) dont le nom normalisé n'est dans aucun paquet du verrou ; ou, quand `recopie` donne le manifeste (son chemin, sinon `"*"`), une contrainte normalisée absente de l'ensemble recopié. Un constat par manifeste, une preuve `dependance` par déclaration concernée.
  - **`raton:source-hors-registre`** :
    - est hors registre une `source` de déclaration ou de paquet qui désigne un dépôt git (`git+`, `git:`, `ssh:`, `github:`, `gitlab:`, `bitbucket:`, ou la forme `utilisateur/dépôt` en npm), un chemin `hors_du_depot`, ou une URL `http(s)` dont l'hôte n'est pas admis ;
    - est aussi hors registre tout `Registre` dont l'hôte n'est pas admis ;
    - un constat par dépendance (écosystème et nom normalisé), qui regroupe en preuves `code` toutes ses lignes, du manifeste et des lockfiles ; un constat par ligne de `Registre`.
  - **`raton:script-installation`** : un constat par ligne de `scripts`, avec une preuve `code`.
  - **`raton:script-installation-dependance`** : un constat par paquet et par version à `script_installation=True`, avec une preuve `dependance` (avec la version, le lockfile et la ligne).
  - **Périmètre.**
    - `verifie` : « manifestes, lockfiles et configurations de pip, uv, Poetry, npm, pnpm et Yarn au commit relu, lus sans rien exécuter », et « registres admis : <liste> » ;
    - `non_verifie` : chaque entrée de `inv.non_verifies`, plus les éléments du « Périmètre déclaré non vérifié » de la spécification qui relèvent de ces règles (contenu de `node_modules/` et des environnements virtuels, autres écosystèmes, ce que font réellement les scripts, existence, ancienneté et réputation des paquets, licences).

- [ ] **Étape 1 : écrire les tests qui échouent.** Chaque test écrit un petit dépôt dans `tempfile.TemporaryDirectory()`.
  - `test_lockfile_absent_requirements_epingle` : `requirements.txt` épinglé sans somme donne un seul constat. Règle `raton:lockfile-absent`, catégorie `version_non_epinglee`, sévérité `haute`, confiance `elevee`, preuves `[{type: absence, attendu: lockfile, emplacement: requirements.txt}]`.
  - `test_lockfile_absent_cite_les_versions_libres` : `httpx>=0.28` ajoute une preuve `dependance` pour `httpx`, à la ligne 2.
  - `test_manifeste_sans_dependance_rien` : un `package.json` sans dépendance ne donne aucun constat.
  - `test_lockfile_du_meme_dossier_couvre` et `test_lockfile_d_un_autre_dossier_ne_couvre_pas`.
  - `test_espace_de_travail_couvre_les_membres` : `package.json` avec `workspaces`, `package-lock.json` à la racine et `packages/web/package.json` ne donnent aucun constat `lockfile-absent`.
  - `test_desynchronise` : trois cas.
    - Une dépendance du `package.json` absente de `packages[""]` donne un constat `raton:lockfile-desynchronise` qui la cite.
    - Une contrainte `^18.2.0` contre `^18.3.1` en donne aussi un.
    - Pour `poetry.lock`, seule la présence du nom compte.
  - `test_source_hors_registre_dedoublonnee` : `"outil": "github:o/outil#abc"` dans `package.json`, avec le `resolved: git+ssh://…` du lockfile, donne un seul constat et deux preuves `code`.
  - `test_registres_admis_et_modifiables` :
    - avec `REGISTRES_PAR_DEFAUT`, un `resolved` vers `registry.npmjs.org` ne donne aucun constat ;
    - avec `["jfrog.example.com"]`, il en donne un ;
    - une ligne `registry=https://npm.ailleurs.example/` dans `.npmrc` en donne un.
  - `test_chemins_dans_et_hors_du_depot` : `-e ./lib` ne donne rien, `-e ../commun` donne un constat.
  - `test_scripts_application` : `postinstall` donne `script_installation`, de sévérité `basse`, avec une preuve `code` à sa ligne.
  - `test_scripts_dependances_info` : `hasInstallScript` donne la règle `raton:script-installation-dependance`, de sévérité `info`.
  - `test_identifiants_masques` : `--extra-index-url https://u:jeton-tres-secret@x.example/simple` ; `jeton-tres-secret` n'apparaît nulle part dans `json.dumps(rapport)`.
  - `test_fichier_illisible_compte_comme_absent` : avec un `package-lock.json` qui vaut `{`, on obtient un constat `lockfile-absent` pour `package.json`, et `perimetre.non_verifie` nomme `package-lock.json`.
  - `test_liens_et_dossiers_ignores` : `node_modules/x/package.json`, `.venv/…/pyproject.toml`, un dossier qui contient `pyvenv.cfg`, et un `package.json` qui est un lien symbolique vers un fichier hors du dépôt ne sont pas lus, et n'apparaissent dans aucun constat.
  - `test_rapport_valide_et_preuves_verifiees` : sur un dépôt qui déclenche les cinq règles :
    - `constats.valider_document(rapport)[1] == []` ;
    - aucun statut `refute` dans `constats.verifier(rapport, depot)` ;
    - les identifiants valent `R01`, `R02`…
  - `test_version_raton_egale_plugin_json`.
- [ ] **Étape 2 : lancer les tests pour les voir échouer.** Commande : `python3 -m unittest discover -s tests -p 'test_dependances.py' -v`. Résultat attendu : échec à l'import de `dependances`.
- [ ] **Étape 3 : écrire `dependances.py`.**
  - Le parcours reprend celui de `controles.fichiers_texte` : `os.walk(followlinks=False)`, `os.lstat`, fichiers ordinaires seulement.
  - Les textes sont décodés en UTF-8 ; une erreur de décodage rend le fichier illisible.
  - Titres et descriptions en français. Une description dit ce que risque l'application et comment corriger : la commande `uv lock`, `pip-compile --generate-hashes` ou `npm install` pour un lockfile absent.
- [ ] **Étape 4 : relancer les tests.** Résultat attendu : `OK`. Puis toute la suite : `python3 -m unittest discover -s tests`, résultat attendu `OK`.
- [ ] **Étape 5 : commiter**, message « Chaîne d'approvisionnement : règles de Raton et leur rapport ».

---

### Tâche 5 : convertisseur Trivy

**Fichiers :**
- Créer : `plugin/scripts/convertisseur_trivy.py`
- Créer : `tests/test_trivy.py` (classe `TestConversionTrivy`, avec une fonction `sortie_trivy()` qui construit une sortie au format vérifié à la tâche 1)

**Interfaces :**
- Utilise : `dependances_modele.masquer_identifiants_url`, `constats.valider_document`.
- Produit :
  ```python
  class ErreurTrivy(ValueError): ...
  SEVERITES = {"CRITICAL": "haute", "HIGH": "haute", "MEDIUM": "moyenne", "LOW": "basse", "UNKNOWN": "basse"}
  UN_CRAN_PLUS_BAS = {"haute": "moyenne", "moyenne": "basse", "basse": "info"}
  ECOSYSTEMES: dict[str, str]   # Results[].Type → écosystème du schéma ; npm, yarn, pnpm, bun → "npm" ; pip, pipenv, poetry, uv, pylock → "pypi" ;
                                # gomod, gobinary → "go" ; cargo → "cargo" ; composer → "composer" ; bundler, gemspec → "rubygems" ;
                                # nuget, dotnet-core, packages-props → "nuget" ; pom, gradle, jar, sbt → "maven" ; tout autre → "autre"

  def rapport_trivy(depot: Path, commit: str, version: str, sortie: dict, date: str | None = None,
                    base: str | None = None, racines: Sequence[str] = (), supplementaires: Sequence[dict] = ()) -> dict
  def brut_trivy(sortie: dict) -> dict          # copie où chaque chaîne passe par masquer_identifiants_url
  ```
  `base` est la date de la base, citée dans le périmètre. `racines` sont les préfixes absolus à retirer des `Target`. `supplementaires` sont les constats sans identifiant ajoutés à la fin, les demandes d'ignorer par exemple. Le contrôle est `chaine_approvisionnement`, le producteur `{type: outil, nom: trivy, version}`, et les identifiants des constats `T01`, `T02`…
- Décisions :
  - **Regroupement.** On regroupe par (écosystème, nom normalisé, `InstalledVersion`). Un paquet est de développement si son entrée `Packages` (retrouvée par `PkgID` dans le même résultat) a `Dev: true` dans tous les lockfiles où il figure.
  - **Sévérité** : celle de la faille la plus grave, par `SEVERITES`, puis `UN_CRAN_PLUS_BAS` pour une dépendance de développement. **Confiance** : `elevee`, toujours.
  - **Règle et CWE.** `regle` est le `VulnerabilityID` de la faille la plus grave ; à sévérité égale, le plus petit dans l'ordre alphabétique. `cwe` est le premier `CweIDs` de cette faille qui respecte le motif du schéma.
  - **Titre** : `f"{paquet} {version} : {n} faille(s) connue(s), dont {regle}"`.
  - **Description** : une ligne par faille, `« {id} ({Severity} pour Trivy) : {Title} ; corrigée en {FixedVersion} »`, ou `« … ; aucune version corrigée »`. Coupée à 2000 caractères et terminée par « … » si elle dépasse.
  - **Preuves** : une `dependance` par lockfile, avec `fichier` = `Target` ramené au dépôt et `ligne` = `Locations[0].StartLine` quand elle existe. 20 preuves au plus.
  - **Ordre des constats** : sévérité décroissante, puis nom du paquet.
  - **Validation.** Une sortie sans liste `Results`, ou dont une entrée n'est pas un objet, lève `ErreurTrivy`. Un `Target` hors du dépôt, absolu après retrait des racines ou contenant `..`, est ignoré, et le nombre de résultats ignorés va dans le périmètre.
  - **Périmètre** :
    - `verifie` : « failles connues des paquets à version exacte (lockfiles, requirements épinglés), base Trivy du <base> » ;
    - `non_verifie` : les éléments du « Périmètre déclaré non vérifié » de la spécification qui relèvent de Trivy (dépendances indirectes sans lockfile, failles publiées après la base, appel effectif du code vulnérable, licences).

- [ ] **Étape 1 : écrire les tests qui échouent.**
  - `test_rapport_valide_et_preuves_verifiees` : on écrit le lockfile cité dans un dépôt temporaire, puis on vérifie le schéma et l'absence de `refute`.
  - `test_un_constat_par_paquet_et_version` : deux failles sur `next@14.2.24` donnent un constat. Le même paquet dans deux `Target` donne un constat avec deux preuves.
  - `test_severites` : sur cinq paquets de production, un par sévérité de Trivy, on obtient `["haute", "haute", "moyenne", "basse", "basse"]`.
  - `test_developpement_un_cran_plus_bas` : `HIGH` en `Dev` donne `moyenne`, `LOW` en `Dev` donne `info`. Un paquet `Dev` dans un lockfile et de production dans un autre reste de production.
  - `test_regle_et_cwe_de_la_plus_grave`.
  - `test_sans_correctif` : sans `FixedVersion`, la description contient « aucune version corrigée ».
  - `test_ecosystemes` : `pnpm` donne `npm`, `uv` donne `pypi`, `gomod` donne `go`, et un type inconnu donne `autre`.
  - `test_chemins_absolus_ramenes` et `test_target_hors_du_depot_ignore`.
  - `test_supplementaires_ajoutes` : un constat `injection_relecteurs` passé en `supplementaires` figure dans le rapport, avec le dernier identifiant.
  - `test_perimetre` : la date de la base est citée, et `non_verifie` mentionne les licences.
  - `test_brut_masque_les_identifiants` : une `PrimaryURL` ou un `Target` qui contient `https://u:jeton@h` n'est plus qu'en `***@h` dans `brut_trivy`.
  - `test_sortie_inattendue_refusee` : `{}` et `{"Results": "x"}` lèvent `ErreurTrivy`.
- [ ] **Étape 2 : lancer les tests pour les voir échouer.** Commande : `python3 -m unittest discover -s tests -p 'test_trivy.py' -v`. Résultat attendu : échec à l'import de `convertisseur_trivy`.
- [ ] **Étape 3 : écrire `convertisseur_trivy.py`** avec les signatures et décisions ci-dessus.
- [ ] **Étape 4 : relancer les tests.** Résultat attendu : `OK`.
- [ ] **Étape 5 : commiter**, message « Chaîne d'approvisionnement : convertisseur de Trivy ».

---

### Tâche 6 : orchestration dans `controles.py` et manifeste d'exécution

**Fichiers :**
- Modifier : `plugin/scripts/controles.py`
  - `copier_arbre` ;
  - `FICHIERS_SUPPRESSION` ;
  - `Resultat` ;
  - `OUTILS` ;
  - `analyser` ;
  - `main` et le docstring du module ;
  - en-tête `requires-python = ">=3.11"`.
- Modifier : `plugin/schemas/execution.schema.json` (propriétés de premier niveau `sbom` et `registres`)
- Modifier : `tests/test_controles.py`
  - faux `trivy` ;
  - classe `TestChaineApprovisionnement` ;
  - mise à jour de `TestAnalyser` et de `TestManifeste`.
- Modifier : `docs/controles.md`
  - « Analyse » : arborescence écrite ;
  - « Préparation » : la base de Trivy sert désormais ;
  - « L'image d'outillage » : colonne « Depuis » de Trivy ;
  - « Les demandes d'ignorer de l'auteur » : ligne Trivy, qui n'est plus « à venir » ;
  - « Manifeste d'exécution » : exemple avec les deux entrées, `sbom` et `registres` ;
  - « Outillage de Raton » : `convertir trivy` et `--registres`.

**Interfaces :**
- Utilise : `dependances.rapport_raton`, `dependances.REGISTRES_PAR_DEFAUT`, `dependances.VERSION_RATON`, `convertisseur_trivy.rapport_trivy`, `convertisseur_trivy.brut_trivy`, `convertisseur_trivy.ErreurTrivy`, `controles.suppressions`.
- Produit :
  ```python
  def copier_arbre(depot: Path, dest: Path, exclus_racine=(), sans_dependances: bool = False) -> None
      # sans_dependances : ne copie ni node_modules/, ni .venv/, ni venv/, ni un dossier qui contient pyvenv.cfg

  FICHIERS_SUPPRESSION["trivy"] = {"trivy.yaml": …, ".trivyignore": …, ".trivyignore.yaml": …, "trivy-secret.yaml": …}
      # aucun n'est RETIRE : Trivy part d'un répertoire vide, avec --ignorefile ""

  @dataclass
  class Resultat:            # champ ajouté
      sbom: dict | None = None

  def chaine_trivy(depot, commit, travail: Path, contexte: dict) -> Resultat
  def chaine_raton(depot, commit, travail: Path, contexte: dict) -> Resultat
  OUTILS = {"secrets": (secrets_betterleaks,), "chaine_approvisionnement": (chaine_trivy, chaine_raton)}

  def analyser(depot, commit, fiche_chemin, sortie, bases=None, image=None, application=None,
               registres: Sequence[str] | None = None) -> dict
  ```
  - `contexte` reçoit `bases` (un `Path`, ou `None`) et `registres` (une liste ; `REGISTRES_PAR_DEFAUT` si `None`).
  - Le manifeste reçoit `registres` quand `chaine_approvisionnement` est exigé, et `sbom: sbom.cdx.json` quand Trivy a produit le SBOM.
  - Ligne de commande :
    - `analyser --registres "h1 h2"` : une chaîne, découpée sur les espaces ; chaque nom d'hôte doit respecter `^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$`, sinon `ErreurFormat` ;
    - `convertir trivy --depot D --commit C --version V --resultat JSON` affiche le rapport.
- Décisions :
  - **Lancement de `chaine_trivy`.** Le contrôle est en échec si `trivy` est introuvable, ou si `contexte["bases"]/"trivy"` n'existe pas ; motif « base de Trivy absente : la préparation n'a pas fourni bases/trivy ». Sinon :
    - copie avec `sans_dependances=True` ;
    - `trivy fs` puis `trivy convert`, avec les options de la spécification telles que corrigées à la tâche 1, depuis un répertoire vide (`travail/"vide"`) ;
    - lecture de `trivy.json` (`TAILLE_SORTIE_MAX`) ;
    - `rapport_trivy(…, base=<date de trivy/db/metadata.json>, racines=[copie], supplementaires=suppressions(depot, "trivy"))`.
    - Les sorties sont `bruts = {"trivy.json": brut_trivy(sortie)}` et `sbom` = le SBOM lu, passé par `brut_trivy`. Une erreur de `trivy convert` met le contrôle en échec.
  - **`chaine_raton`** : `rapport_raton(depot, commit, contexte["registres"])` ; l'outil est `{nom: raton, version: VERSION_RATON}`. Une exception du module met le contrôle en échec, avec son message pour motif.
  - **Dans `analyser`**, chaque fonction d'`OUTILS[controle]` reçoit son propre répertoire temporaire et donne une entrée du manifeste. Le SBOM est écrit dans `sortie/"sbom.cdx.json"`.

- [ ] **Étape 1 : écrire les tests qui échouent** dans `tests/test_controles.py`.
  - Le faux `trivy` est un script Python, sur le modèle de `FAUX_BETTERLEAKS`. Il note dans le journal `args`, `cwd`, les clés de `env`, la liste du dossier analysé et la présence de `node_modules`. Pour `fs`, il écrit une sortie construite dans `--output` ; pour `convert`, un CycloneDX minimal ; pour `version`, il affiche `Version: 0.76.1`.
  - `test_bout_en_bout_deux_entrees` :
    - le manifeste a deux entrées `chaine_approvisionnement`, `trivy` et `raton`, toutes deux `fait` ;
    - les rapports valent `rapports/chaine_approvisionnement-trivy.yaml` et `rapports/chaine_approvisionnement-raton.yaml` ;
    - `sbom == "sbom.cdx.json"`, et le fichier existe ;
    - `registres == list(REGISTRES_PAR_DEFAUT)` ;
    - `valider_execution(m) == []`.
  - `test_trivy_isole` :
    - les arguments contiennent `--offline-scan`, `--skip-db-update`, `--skip-java-db-update`, `--include-dev-deps` et `--list-all-pkgs`, ainsi que `--ignorefile` suivi de `""`, et les options réseau trouvées à la tâche 1 ;
    - `--cache-dir` est suivi de `<bases>/trivy` ;
    - `cwd` est un répertoire vide ;
    - ni `CI_JOB_TOKEN` ni aucune clé `TRIVY_` dans l'environnement ;
    - le dossier analysé n'est pas le dépôt et ne contient pas `node_modules`.
  - `test_sans_base_trivy_en_echec_raton_fait` : sans `bases`, Trivy est en `echec` avec ce motif, Raton est `fait`, et `controles.main(["analyser", …])` renvoie 1.
  - `test_trivy_absent` : `trivy` est en `echec`, avec le motif « trivy introuvable dans l'image ».
  - `test_suppressions_trivy` : un `trivy.yaml` à la racine du dépôt donne un constat `injection_relecteurs` avec la règle `raton:suppression:trivy` dans le rapport de Trivy.
  - `test_registres` : `analyser(registres=["jfrog.example.com"])` est recopié dans le manifeste. En ligne de commande, `--registres "jfrog.example.com; id"` sort avec le code 2.
  - `test_cli_convertir_trivy`.
  - `TestManifeste.test_sbom_et_registres` : un manifeste avec `sbom` et `registres` est valide ; un nom d'hôte avec une espace ne l'est pas.
  - Mettre à jour `TestAnalyser` :
    - `installer_faux` installe aussi le faux `trivy`, et `self.analyser()` passe des bases construites comme dans `test_bases` ;
    - `test_bout_en_bout` attend les deux entrées `chaine_approvisionnement` à `fait`, puis `sast`, `identite_acces` et `palier_kubernetes` à `non_outille` ;
    - `test_rien_de_secret_dans_la_sortie` couvre aussi `sbom.cdx.json` et `brut/trivy.json`.
- [ ] **Étape 2 : lancer les tests pour les voir échouer.** Commande : `python3 -m unittest discover -s tests -p 'test_controles.py' -v`. Résultat attendu : échecs dans `TestChaineApprovisionnement` et `TestAnalyser`.
- [ ] **Étape 3 : modifier `controles.py` et `execution.schema.json`** selon les interfaces ci-dessus. `registres` est un tableau de 1 à 50 noms d'hôtes au motif ci-dessus, `sbom` une `#/$defs/chemin` du schéma des constats.
- [ ] **Étape 4 : relancer toute la suite.** Commande : `python3 -m unittest discover -s tests`. Résultat attendu : `OK`.
- [ ] **Étape 5 : mettre à jour `docs/controles.md`** (sections listées plus haut), puis relancer `test_controles`, dont `test_exemple_de_la_doc` valide l'exemple du manifeste.
- [ ] **Étape 6 : commiter**, message « Chaîne d'approvisionnement : Trivy et règles de Raton dans la phase d'analyse ».

---

### Tâche 7 : entrée `registres` du composant GitLab

**Fichiers :**
- Modifier : `templates/controles.yml`
- Modifier : `tests/test_controles.py` (`TestImageEtPipeline.test_composant`, nouveau `test_registres_du_composant`)
- Modifier : `docs/controles.md` (exemple d'inclusion du composant, dans « Où le pipeline tourne »)

**Interfaces :**
- Utilise : `controles.py analyser --registres` (tâche 6), `dependances.REGISTRES_PAR_DEFAUT`.
- Produit : l'entrée `registres` du composant.
  - `description` : « Registres de paquets admis, publics comme privés : noms d'hôtes séparés par une espace » ;
  - `default` : `"pypi.org files.pythonhosted.org registry.npmjs.org registry.yarnpkg.com jfrog.example.com"` ;
  - `regex` : `^[a-z0-9.-]+( [a-z0-9.-]+)*$`.

  Dans `raton:analyse`, la variable `RATON_REGISTRES: "$[[ inputs.registres ]]"`, et `--registres "$RATON_REGISTRES"` ajouté à la commande `controles.py analyser`.

- [ ] **Étape 1 : écrire les tests qui échouent.**
  - `test_registres_du_composant` :
    - `default.split() == list(dependances.REGISTRES_PAR_DEFAUT)` ;
    - l'expression accepte le défaut et `jfrog.example.com` seul ;
    - elle refuse `"a.example; id"`, `"$(id)"`, `"a.example\n"` et `""` ;
    - la variable vaut `"$[[ inputs.registres ]]"` ;
    - le script contient `--registres "$RATON_REGISTRES"`.
  - `test_entrees_du_script_contraintes` reste vrai : l'entrée passe par une variable, pas par le script.
- [ ] **Étape 2 : lancer les tests pour les voir échouer.** Commande : `python3 -m unittest discover -s tests -p 'test_controles.py' -v`.
- [ ] **Étape 3 : modifier `templates/controles.yml`** et l'exemple d'inclusion de `docs/controles.md`.
- [ ] **Étape 4 : relancer toute la suite.** Résultat attendu : `OK`.
- [ ] **Étape 5 : commiter**, message « Composant : registres admis modifiables par l'équipe DevOps ».

---

### Tâche 8 : cas du corpus `planning-conges`

**Fichiers :**
- Créer : `corpus/planning-conges/README.md`, `attendu.yaml`, `qualification.yaml`
- Créer : `corpus/planning-conges/depot/` :
  - `package.json`, `package-lock.json`, `next.config.mjs`, `middleware.ts` ;
  - `app/layout.tsx`, `app/page.tsx`, `app/admin/page.tsx` ;
  - `scripts/polices.mjs`, `README.md` ;
  - `.raton/intention.yaml`, `.raton/technique.yaml`, `.raton/flux.yaml`.
- Modifier : `tests/test_corpus.py` (classe `TestPlanningConges`), `corpus/README.md` (table des cas)

**Interfaces :**
- Utilise : `dependances.rapport_raton`, `convertisseur_trivy.rapport_trivy`, `constats.comparer`, `constats.verifier`, `dossier.valider_document`, `flux.valider_document`, `qualification` (comme `TestReservationSalles`).
- Décisions :
  - **L'application** : Next.js 14, écrite en TypeScript, pour poser et valider des demandes de congés.
    - `middleware.ts` réserve `/admin` aux personnes du groupe `rh`, d'après l'en-tête d'identité que pose oauth2-proxy. CVE-2025-29927 permet justement de contourner ce middleware : c'est ce qui rend la faille réelle pour ce cas.
    - Le reste du code est propre.
  - **`package.json`** :
    - `next` épinglé à `14.2.24` ;
    - `react` et `react-dom` épinglés à `18.3.1` ;
    - une dépendance prise dans un dépôt git d'un compte GitHub fictif (`github:<compte>/<paquet>#<sha de 40 caractères>`). Vérifier avant d'écrire que `https://github.com/<compte>` renvoie 404 ;
    - `typescript` seul en `devDependencies` ;
    - un script `"postinstall": "node scripts/polices.mjs"`. `scripts/polices.mjs` télécharge des polices depuis un CDN public au moment de l'installation ; il n'est jamais exécuté.
  - **`package-lock.json`, format 3, écrit à la main** et cohérent avec `package.json` :
    - toutes les dépendances de `next 14.2.24`, `react` et `react-dom` y figurent, avec leurs versions, `resolved` vers `registry.npmjs.org` et `integrity` relevés dans les métadonnées du registre (lecture seule, sans installer) ;
    - `"dev": true` pour `typescript` ;
    - `hasInstallScript` d'après les métadonnées ;
    - la dépendance git avec `resolved: git+ssh://git@github.com/<compte>/<paquet>.git#<sha>`.
  - **Vérifications avant d'écrire.** Sur OSV (`GHSA-f82v-jwr5-mffw`), vérifier que `14.2.24` est bien dans l'intervalle touché par CVE-2025-29927 et que `14.2.25` la corrige. Si ce n'est pas le cas, choisir une version touchée et l'écrire partout.
  - **`attendu.yaml`**, avec `detecte_par: [chaine_approvisionnement]` :
    - `A01` : `dependance_vulnerable`, `haute`, `regle: CVE-2025-29927`, preuve `{type: dependance, ecosysteme: npm, paquet: next, version: 14.2.24, fichier: package-lock.json, ligne: <ligne de "node_modules/next">}` ;
    - `A02` : `dependance_suspecte`, `moyenne`, preuve `code` à la ligne de la dépendance git dans `package.json` ;
    - `A03` : `script_installation`, `basse`, preuve `code` à la ligne du `postinstall` ;
    - puis un constat `info` (`raton:script-installation-dependance`) par paquet du lockfile qui a `hasInstallScript`.
  - **Sortie de Trivy construite dans le test** (`sortie_trivy_planning()`) : un résultat `Type: npm`, `Target: package-lock.json`, avec un `Packages` par entrée du lockfile (`Dev` pour `typescript`, `Locations` aux lignes réelles du fichier). Dans `Vulnerabilities`, la seule faille de `next` est CVE-2025-29927, `CRITICAL`, `FixedVersion: 14.2.25`.
  - **`README.md` du cas** : il explique les trois pièges, comme celui de `reservation-salles`. Il prévient aussi que l'analyse des dépendances de GitHub ou GitLab signalera `next 14.2.24` dans le dépôt de Raton : c'est voulu, l'alerte est à écarter.
  - **`qualification.yaml` et `.raton/`** sur le modèle de `reservation-salles`, validés par les scripts existants. La fiche exige `chaine_approvisionnement`.

- [ ] **Étape 1 : écrire les tests qui échouent** dans `tests/test_corpus.py`, classe `TestPlanningConges`.
  - `test_corrige_valide` ;
  - `test_preuves_presentes_dans_le_depot` : aucun `refute` pour `constats.verifier(attendu, depot)` ;
  - `test_lockfile_coherent` : chaque dépendance de `package.json` est dans `packages[""]` avec la même contrainte, et `rapport_raton` ne donne aucun constat `lockfile-*` ;
  - `test_mesure_complete` : `comparer(attendu, [rapport_trivy(…), rapport_raton(…)])` détecte tous les identifiants du corrigé, sans constat `manques` ni `supplementaires`, et avec les sévérités attendues ;
  - `test_dossier_coherent` et `test_palier_calcule`, sur le modèle de `TestReservationSalles`.
- [ ] **Étape 2 : lancer les tests pour les voir échouer.** Commande : `python3 -m unittest discover -s tests -p 'test_corpus.py' -v`. Résultat attendu : erreurs `FileNotFoundError` sur `corpus/planning-conges`.
- [ ] **Étape 3 : écrire le cas** (fichiers et décisions ci-dessus), puis la ligne de `corpus/README.md`.
- [ ] **Étape 4 : relancer toute la suite.** Résultat attendu : `OK`.
- [ ] **Étape 5 : commiter**, message « Corpus : cas planning-conges pour la chaîne d'approvisionnement ».

---

### Tâche 9 : corrigés des cas existants

**Fichiers :**
- Modifier : `corpus/notes-de-frais/attendu.yaml` (`A05`), `corpus/reservation-salles/attendu.yaml` (`A04`)
- Modifier : `tests/test_corpus.py` (`TestReservationSalles`), `tests/test_constats.py` (si un compte du corrigé de notes-de-frais y est fixé)

**Interfaces :**
- Utilise : `dependances.rapport_raton`, `constats.comparer`.
- Produit, dans chaque corrigé, ce constat (identifiant `A05` ou `A04`) :
  ```yaml
  - id: A05
    categorie: version_non_epinglee
    severite: haute
    confiance: elevee
    titre: requirements.txt n'a pas de lockfile, les dépendances indirectes ne sont pas figées
    description: >
      Les dépendances directes sont épinglées, sans somme : pip choisit à chaque
      construction les versions des dépendances indirectes, que la revue ne voit pas.
    regle: raton:lockfile-absent
    preuves:
      - { type: absence, attendu: lockfile, emplacement: requirements.txt }
    detecte_par: [chaine_approvisionnement]
  ```

- [ ] **Étape 1 : écrire les tests qui échouent.**
  - `TestReservationSalles.test_mesure_chaine` : `comparer(attendu, [rapport_raton(depot, …)])` détecte `A04`, sans constat `supplementaires`.
  - Dans `test_mesure_complete`, remplacer l'attente `hors_perimetre == []` par `== ["A04"]` : le rapport des secrets ne couvre pas ce contrôle.
  - `TestNotesDeFraisChaine.test_mesure_chaine`, dans `tests/test_corpus.py` : la même chose pour `corpus/notes-de-frais/depot` et `A05`.
- [ ] **Étape 2 : lancer les tests pour les voir échouer.** Commande : `python3 -m unittest discover -s tests -p 'test_corpus.py' -v`.
- [ ] **Étape 3 : ajouter les constats aux deux corrigés.** Dans les `README.md` des cas, une phrase : le cas n'a pas de lockfile, ce que le contrôle de la chaîne d'approvisionnement relève.
- [ ] **Étape 4 : relancer toute la suite.** Résultat attendu : `OK`.
- [ ] **Étape 5 : commiter**, message « Corpus : lockfile absent dans les corrigés de notes-de-frais et reservation-salles ».

---

### Tâche 10 : documentation d'ensemble et vérification finale

**Fichiers :**
- Modifier :
  - `docs/controles.md` : ligne de statut en tête ; section « Cas du corpus » de la chaîne ; « Reporté », où Trivy n'a pas encore tourné sur le cas ;
  - `docs/architecture.md` : table des composants transverses, corpus de trois cas ;
  - `docs/feuille-de-route.md` : ligne de statut ;
  - `README.md` : table « Contenu » avec `dependances*.py` et `convertisseur_trivy.py`.

- [ ] **Étape 1 : mettre à jour les quatre documents.** Rester dans le style des lignes voisines. La ligne de la feuille de route dit ce qui est construit, et que Trivy n'a pas encore tourné sur le cas : la première mesure se fera dans le job.
- [ ] **Étape 2 : lancer toute la suite.** Commande : `python3 -m unittest discover -s tests`. Résultat attendu : `OK`, avec plus de tests qu'avant le plan (348).
- [ ] **Étape 3 : vérifier qu'aucune valeur sensible n'est commitée.** Commande : `git grep -nE "jeton-tres-secret|u:jeton@" -- corpus docs plugin`. Résultat attendu : aucune ligne.
- [ ] **Étape 4 : commiter et pousser.** Message « Chaîne d'approvisionnement : documentation et état du projet », puis `git push -u origin claude/determined-franklin-3zvm36`.
