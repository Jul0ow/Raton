# Analyse statique du code avec Opengrep, plan de construction

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objectif :** pendant la phase d'analyse, un rapport `sast`, celui d'Opengrep, avec des règles publiées et des règles maison pour FastAPI, Next.js et les secrets en valeur par défaut ; les règles maison sont testées dans GitHub Actions et à la construction de l'image.

**Architecture :** Opengrep entre dans l'image comme osv-scanner. Un script de construction tire 456 règles de l'archive publiée ; les règles maison sont dans `plugin/regles/opengrep/`, avec leurs exemples dans `tests/regles/`. `controles.py` lance Opengrep sur une copie de l'arbre, depuis un répertoire vide et avec un environnement vide ; `convertisseur_opengrep.py` traduit sa sortie JSON en rapport.

**Pile technique :** Python 3.13 dans l'image (`tarfile`, `json`), `pyyaml`, `jsonschema`, `unittest`. Opengrep 2.1.0. GitHub Actions, avec la seule action `actions/checkout`. Aucune dépendance Python nouvelle.

**Spécification :** [`docs/controles.md`](../../controles.md), section « Analyse statique du code (SAST) », décisions 30 à 35. La lire avant toute tâche.

## Contraintes globales

- **Ne jamais lancer Opengrep, ni aucun binaire téléchargé, dans l'environnement de développement.** Les tests Python utilisent un faux `opengrep`. Le vrai ne tourne que dans GitHub Actions et à la construction de l'image.
- Rien du dépôt relu ne s'exécute. L'archive des règles publiées est une donnée non fiable : lue avec `tarfile`, membre par membre, jamais extraite sur disque.
- Les règles publiées ne sont pas copiées dans le dépôt de Raton, qui est public (licence).
- Opengrep : `v2.1.0`, fichiers `opengrep_linux_x86` (amd64) et `opengrep_linux_aarch64` (arm64). Somme SHA-256 d'`opengrep_linux_x86`, relevée le 2026-12-25 : `d6a68a84c01a3d8ee933f60847decf1b4d0fd7791a26833b32b95922baf28974`.
- Règles publiées : dépôt `opengrep/opengrep-rules`, commit `f1d2b562b414783763fd02a6ed2736eaed622efa`, 456 règles gardées.
- `actions/checkout` v7.0.1, au commit `3d3c42e5aac5ba805825da76410c181273ba90b1` (2026-07-17).
- Options de l'analyse, dans cet ordre : `scan --config <règles>/opengrep-publiees.yaml --config <règles>/opengrep --no-rewrite-rule-ids --disable-nosem --semgrepignore-filename <nom> --no-git-ignore --taint-intrafile --enable-interfile --max-target-bytes 20000000 --timeout 10 --timeout-threshold 3 --jobs <n> --json --output <sortie> <copie>`.
- Extensions du code analysé (`lang.json` d'Opengrep 2.1.0) : Python `.py .pyi` ; JavaScript `.js .jsx .cjs .mjs` ; TypeScript `.ts .tsx .mts .cts` ; Java `.java` ; Go `.go` ; Ruby `.rb` ; C# `.cs` ; PHP `.php .tpl .phtml` ; Kotlin `.kt .kts .ktm`.
- Fichiers écrits : `rapports/sast-opengrep.yaml`, `brut/opengrep.json`. Identifiants des constats : `S01`, `S02`…
- Identifiants des règles maison : `raton-<famille>-<nom>`, comme `raton-identifiants-url` pour Betterleaks.
- Aucun secret dans le rapport ni dans la sortie brute.
- Le texte destiné aux personnes est en français, et le code suit les noms français du dépôt.
- Tests : la suite doit passer à la fin de chaque tâche (681 tests au départ).
- Chaque commit se termine par les lignes d'attribution de la session, et aucun ne cite d'identifiant de modèle.

## Review Focus

1. Un fichier piégé fait échouer le lecteur d'Opengrep, qui rend 2 : le contrôle est fait et le fichier déclaré non vérifié ; une règle illisible, elle, est un échec. Tests : tâche 6, `test_fichier_piege_non_verifie`, `test_regle_illisible_en_echec`.
2. Un secret court à côté d'une autre faille, par exemple `requests.get(url, auth=("admin", "Ete2026!"), verify=False)` : il ne sort ni dans l'extrait, ni dans le message, ni dans la sortie brute. Tests : tâche 5, `test_secret_a_cote_d_une_faille`, `test_brut_sans_secret`.
3. Un code minifié sur une seule ligne de 2 Mo : l'extrait est un morceau court, et la preuve reste vérifiable. Test : tâche 5, `test_ligne_geante`.
4. Un fichier de code qu'Opengrep n'a ni lu ni nommé dans ses erreurs : il est déclaré non vérifié, jamais oublié. Test : tâche 6, `test_fichier_non_lu_declare`.
5. L'auteur place un `.semgrepignore`, ou un fichier au nom que Raton utilisait la veille : sans effet, et le `.semgrepignore` est signalé. Tests : tâche 6, `test_nom_d_exclusion_au_hasard`, `test_semgrepignore_signale`.

---

### Task 1: Opengrep dans l'image, banc de test et règles de configuration

La plus risquée, donc la première : elle dit si une session peut ajouter un fichier de GitHub Actions et en lire le résultat.

**Fichiers :**
- Créer : `ci/tester_regles.py`, `.github/workflows/regles-opengrep.yml`, `plugin/regles/opengrep/configuration.yaml`, `tests/regles/configuration/` (exemples), `tests/test_regles_opengrep.py`
- Modifier : `ci/outils.toml`, `ci/Dockerfile`, `tests/test_controles.py` (`TestImageEtPipeline`)

**Interfaces :**
- Produit, dans `ci/tester_regles.py` :
  - `commande(exe: str, regles: Path, exemples: Path) -> list[str]` : `[exe, "test", "--strict", "--json", "--enable-interfile", "--taint-intrafile", "--config", regles, exemples]` ;
  - `ecarts(sortie: dict) -> list[tuple[str, int, str]]` : (fichier, ligne, message) ;
  - ligne de commande : `tester_regles.py --opengrep EXE --regles DIR --exemples DIR [--github]`, code 0 si tout passe, 1 sinon.
- Un exemple se range dans `tests/regles/<fichier de règles sans extension>/`, à toute profondeur : Opengrep associe ce dossier au fichier de règles du même nom.

Format lu (`opengrep test --json`) : `results.<règles>.checks.<id>.{passed, matches.<fichier>.{expected_lines, reported_lines}, errors[]}`, `config_missing_tests[]`, `config_with_errors[]`.

- [ ] **Étape 1 : écrire les tests qui échouent**

Dans `tests/test_regles_opengrep.py`, classe `TestTesterRegles` (faux `opengrep` qui écrit une sortie donnée) :

```python
def test_lignes_manquees_et_en_trop(self):
    sortie = resultat("configuration.yaml", "raton-x", {"ex.py": ([2, 5], [2, 9])})
    self.assertEqual(tester_regles.ecarts(sortie), [
        ("ex.py", 5, "raton-x : rien trouvé, un constat était attendu"),
        ("ex.py", 9, "raton-x : constat en trop")])

def test_regle_sans_exemple(self): ...      # config_missing_tests → un écart, code 1
def test_regle_illisible(self): ...         # config_with_errors → un écart, code 1
def test_code_sans_ecart(self): ...         # opengrep rend 1 avec une sortie sans écart (erreur de lecture sous --strict) → code 1, message d'Opengrep repris
def test_annotations_github(self): ...      # --github → une ligne "::error::" qui résume tous les écarts (sauts de ligne en %0A), puis au plus 9 lignes "::error file=…,line=…::…"
```

Classe `TestReglesMaison`, sans Opengrep, sur chaque fichier de `plugin/regles/opengrep/` :

```python
def test_regles_bien_formees(self):
    for r in regles_maison():
        self.assertRegex(r["id"], r"^raton-[a-z]+(-[a-z]+)+$")
        self.assertIn(r["severity"], ("ERROR", "WARNING"))
        self.assertIn(r["metadata"]["confidence"], ("HIGH", "MEDIUM"))
        self.assertRegex(r["metadata"]["cwe"][0], r"^CWE-\d+: ")
        self.assertLessEqual(len(r["metadata"]["titre"]), 120)

def test_chaque_regle_a_ses_exemples(self): ...  # au moins un "ruleid: <id>" et un "ok: <id>" dans son dossier
def test_flux_d_un_fichier_a_l_autre(self): ...  # toute règle "mode: taint" a options.interfile à true
def test_noms_uniques(self): ...
```

Dans `TestImageEtPipeline` : l'adresse d'`opengrep` amd64 est `https://github.com/opengrep/opengrep/releases/download/v2.1.0/opengrep_linux_x86` ; le Dockerfile lance `tester_regles.py` ; le fichier de GitHub Actions a `permissions: {contents: read}`, aucune mention de `secrets.`, chaque `uses:` suivi d'un commit de 40 caractères, et une étape `sha256sum -c` placée avant la première qui lance Opengrep.

- [ ] **Étape 2 : lancer, constater l'échec**

Run : `python3 -m unittest tests.test_regles_opengrep tests.test_controles`
Expected : FAIL, `No module named 'tester_regles'` et `opengrep` absent du manifeste.

- [ ] **Étape 3 : écrire le manifeste, le script et le fichier de GitHub Actions**

- `ci/outils.toml` : section `[outils.opengrep]`, `role = "failles du code de l'application (SAST)"`, `url = "{miroir}/{depot}/releases/download/{version}/opengrep_linux_{arch}"`, `format = "binaire"`, `arch = { amd64 = "x86", arm64 = "aarch64" }`. Dans le Dockerfile, `opengrep` rejoint la boucle.
- Dockerfile, image finale : `COPY tests/regles/` et `ci/tester_regles.py` dans `/tmp/raton/`, puis un `RUN` qui lance le script et supprime `/tmp/raton`. La construction s'arrête si une règle échoue.
- `.github/workflows/regles-opengrep.yml` : `on: push` limité par `paths` aux fichiers dont les règles dépendent, et `workflow_dispatch` ; `runs-on: ubuntu-24.04`, `timeout-minutes: 15` ; `actions/checkout` avec `persist-credentials: false`. Étapes : télécharger par `ci/telecharger.py opengrep amd64 "$RUNNER_TEMP/opengrep" --miroir https://github.com`, comparer la somme (`OPENGREP_SHA256`), lancer `ci/tester_regles.py --github`.

- [ ] **Étape 4 : écrire les règles de configuration et leurs exemples**

| Règle | Doit trouver (`ruleid`) | Doit laisser passer (`ok`) |
|---|---|---|
| `raton-configuration-secret-par-defaut`, CWE-798, ERROR, HIGH, Python, JavaScript et TypeScript | `os.environ.get("DB_PASSWORD", "azerty")` ; `os.getenv("API_TOKEN", "abc123")` ; `os.getenv("DATABASE_URL", "postgresql://app:azerty@db/app")` ; `process.env.JWT_SECRET ?? "dev"` ; `process.env.API_KEY \|\| "abc"` ; `secret_key: str = "azerty"` dans une classe `BaseSettings` | `os.environ["DB_PASSWORD"]` ; valeur par défaut `""` ou `None` ; `os.getenv("LOG_LEVEL", "info")` ; `os.getenv("DATABASE_URL", "postgresql://db/app")` ; `TOKEN_TTL` avec `"3600"` ; `process.env.PORT ?? "3000"` ; `password: str` sans valeur |
| `raton-configuration-secret-journalise`, CWE-532, WARNING, MEDIUM, Python, JavaScript et TypeScript | `logger.info(token)` ; `logging.debug("jeton %s", api_token)` ; `print(f"mdp={password}")` ; `console.log(password)` ; `console.log("t", session.accessToken)` | `logger.info("token expiré")` ; `logger.info(token_count)` ; `console.log("mot de passe refusé")` ; `logger.info(user.id)` |

Un nom de secret se termine par `password`, `passwd`, `pwd`, `secret`, `token`, `api_key`, `apikey`, `private_key` ou `secret_key`, sans égard à la casse ni à `_` ; `DATABASE_URL` et les autres adresses ne comptent que si la valeur contient `://nom:motdepasse@`.

- [ ] **Étape 5 : lancer la suite, committer, pousser**

Run : la suite complète. Expected : OK.
Commit : « Opengrep dans l'image, banc de test des règles et secrets en valeur par défaut ».
**Si GitHub refuse le fichier de GitHub Actions** (droit « workflows » absent), pousser le reste, donner le fichier à la personne pour qu'elle l'ajoute depuis le site de GitHub, et attendre.

- [ ] **Étape 6 : lire le résultat du vrai Opengrep et corriger**

Run : `gh api repos/jul0ow/raton/commits/<sha>/check-runs`, puis `check-runs/<id>/annotations`.
Expected : `conclusion: success`. Sinon corriger la règle, jamais l'exemple, sauf si l'exemple est faux ; un commit par correction.

---

### Task 2: règles FastAPI

**Fichiers :** créer `plugin/regles/opengrep/fastapi.yaml`, `tests/regles/fastapi/` ; test : `tests/test_regles_opengrep.py` (déjà générique).

**Interfaces :** consomme le banc de la tâche 1. Produit les identifiants `raton-fastapi-…` ci-dessous.

- [ ] **Étape 1 : écrire les exemples**

Sources communes, partagées dans le fichier par une ancre YAML : paramètre d'une fonction décorée par `@$APP.$METHODE(...)`, où `$METHODE` est `get`, `post`, `put`, `patch`, `delete`, `options`, `head`, `api_route` ou `websocket` ; `Request` ; `UploadFile.filename`. Écartés : défaut `Depends(...)` ou `Security(...)`, `Annotated[..., Depends(...)]`, types `int`, `float`, `bool`, `Decimal`, `date`, `datetime`, `UUID` et leurs formes optionnelles.

| Règle | CWE, sévérité | Doit trouver | Doit laisser passer |
|---|---|---|---|
| `raton-fastapi-injection-sql` | 89, ERROR | `session.execute(text(f"… '{q}'"))` ; `"…" + q` ; `"…" % q` ; `.format(q)` ; champ d'un modèle Pydantic ; **route dans `routes.py`, requête dans `depot.py`** | `session.execute(text("… = :q"), {"q": q})` ; `cursor.execute("… %s", (q,))` ; `select(T).where(T.nom == q)` ; paramètre `int` ; valeur prise dans une liste fermée par un dictionnaire |
| `raton-fastapi-commande-systeme` | 78, ERROR | `os.system(f"ping {hote}")` ; `subprocess.run(cmd, shell=True)` | `subprocess.run(["ping", hote])` ; `shlex.quote(hote)` |
| `raton-fastapi-code-execute` | 95, ERROR | `eval(expr)`, `exec(code)` | `ast.literal_eval(expr)` |
| `raton-fastapi-deserialisation` | 502, ERROR | `pickle.loads(await request.body())` ; `yaml.load(x, Loader=yaml.Loader)` | `json.loads(x)` ; `yaml.safe_load(x)` |
| `raton-fastapi-adresse-choisie` | 918, ERROR | `httpx.get(url)` ; `client.get(url)` d'un `httpx.AsyncClient` ; `requests.post(url)` ; `urllib.request.urlopen(url)` | `httpx.get("https://sirh/api", params={"q": q})` ; `httpx.get(f"https://sirh/api/{id}")` |
| `raton-fastapi-fichier-hors-dossier` | 22, ERROR | `open(f"docs/{nom}")` ; `FileResponse(Path("docs") / nom)` ; `open(fichier.filename, "wb")` | `Path(nom).name` ; `secure_filename(nom)` ; paramètre `UUID` |
| `raton-fastapi-page-piegee` | 79, ERROR | `HTMLResponse(f"<p>{nom}</p>")` ; `Environment().from_string(modele)` | `html.escape(nom)` ; `templates.TemplateResponse("p.html", {"nom": nom})` |
| `raton-fastapi-redirection-ouverte` | 601, WARNING | `RedirectResponse(suite)` | `RedirectResponse("/")` ; `RedirectResponse(f"/fiches/{id}")` |

Confiance MEDIUM pour toutes. Chaque règle a un exemple dont la donnée traverse une seconde fonction ; `injection-sql` et `adresse-choisie` en ont un qui traverse un second fichier.

- [ ] **Étape 2 : lancer, constater l'échec**

Run : `python3 -m unittest tests.test_regles_opengrep`. Expected : FAIL, aucune règle pour les identifiants annotés.

- [ ] **Étape 3 : écrire `fastapi.yaml`**, `options: {interfile: true, taint_assume_safe_numbers: true, taint_assume_safe_booleans: true}`, `metadata.titre` et `message` en français : ce qui se passe, puis comment corriger, avec l'appel sûr.

- [ ] **Étape 4 : suite locale, commit, envoi, lecture du résultat sur GitHub** (comme la tâche 1, étapes 5 et 6). Expected : `success`.
Si seul le passage d'un fichier à l'autre échoue après une recherche sérieuse de la cause, retirer ces deux exemples, l'écrire dans la spécification et dans ce que le rapport déclare non vérifié.

---

### Task 3: règles Next.js

**Fichiers :** créer `plugin/regles/opengrep/nextjs.yaml`, `tests/regles/nextjs/`.

- [ ] **Étape 1 : écrire les exemples** (`.ts` et `.tsx`)

Sources communes : `request` des fonctions exportées `GET`, `POST`, `PUT`, `PATCH`, `DELETE` d'un `route.ts`, et leur `params` ; `req` d'un gestionnaire par défaut `(req, res)` ; paramètres des fonctions d'un fichier ou d'un corps `"use server"` ; `params` et `searchParams` d'une page ; `cookies()`, `headers()`.

| Règle | CWE, sévérité | Doit trouver | Doit laisser passer |
|---|---|---|---|
| `raton-nextjs-injection-sql` | 89, ERROR | `` prisma.$queryRawUnsafe(`… ${q}`) `` ; `` pool.query(`… '${q}'`) `` ; `sql.raw(q)` ; **`route.ts` vers `lib/base.ts`** | `` prisma.$queryRaw`… ${q}` `` ; `pool.query("… $1", [q])` |
| `raton-nextjs-commande-systeme` | 78, ERROR | `` exec(`convert ${nom}`) `` ; `spawn(cmd, { shell: true })` | `execFile("convert", [nom])` |
| `raton-nextjs-code-execute` | 95, ERROR | `eval(expr)` ; `new Function(expr)` | `JSON.parse(expr)` |
| `raton-nextjs-adresse-choisie` | 918, ERROR | `fetch(url)` ; `axios.get(url)` | `` fetch(`https://sirh/api/${id}`) `` ; `fetch("/api/x", { body })` |
| `raton-nextjs-fichier-hors-dossier` | 22, ERROR | `fs.readFile(path.join("docs", nom))` | `path.basename(nom)` |
| `raton-nextjs-page-piegee` | 79, ERROR | `dangerouslySetInnerHTML={{ __html: texte }}` ; `` new Response(`<p>${nom}`, { headers: { "Content-Type": "text/html" } }) `` | `<p>{texte}</p>` ; `DOMPurify.sanitize(texte)` ; `Response.json({ nom })` |
| `raton-nextjs-redirection-ouverte` | 601, WARNING | `redirect(suite)` ; `NextResponse.redirect(suite)` | `redirect("/")` ; `NextResponse.redirect(new URL("/connexion", request.url))` |

- [ ] **Étapes 2 à 4 : comme la tâche 2.**

---

### Task 4: règles publiées

**Fichiers :**
- Créer : `ci/regles_publiees.py`, `tests/test_regles_publiees.py`
- Modifier : `ci/telecharger.py`, `ci/outils.toml`, `ci/Dockerfile`, `ci/tester_regles.py`, `.github/workflows/regles-opengrep.yml`

**Interfaces :**
- `ci/outils.toml` : `[regles.opengrep]`, `depot = "opengrep/opengrep-rules"`, `commit`, `url = "{miroir}/{depot}/archive/{commit}.tar.gz"`, `nombre = 456`. Renovate ne la lit pas : le dépôt est figé.
- `telecharger.telecharger(url, membre, destination, entete=ELF)` ; `telecharger.py regles DESTINATION --miroir …`, avec `entete=b"\x1f\x8b"`.
- `regles_publiees.py` : `LANGAGES: dict[str, str]` (nom ou alias d'Opengrep → langage ; `python`, `python2`, `python3`, `py`, `js`, `javascript`, `ts`, `typescript`, `java`, `go`, `golang`, `ruby`, `rb`, `csharp`, `C#`, `php`, `kotlin`, `kt`) ; `selectionner(archive: Path) -> list[dict]` ; `empreinte(regles: list[dict]) -> str` (SHA-256 du JSON aux clés triées) ; ligne de commande `regles_publiees.py ARCHIVE SORTIE --nombre N`.
- `tester_regles.py --publiees FICHIER` : Opengrep charge le fichier sans erreur de règle et garde ses identifiants.

- [ ] **Étape 1 : tests**

```python
def test_selection(self):  # archive fabriquée : security/HIGH/python gardée ; LOW, best-practice, hcl, regex seul, sans confiance → écartées
    self.assertEqual([r["id"] for r in regles], ["python.lang.security.audit.x.appel-x"])
def test_fichiers_d_exemples_ignores(self): ...   # x.test.yaml, x.fixed.yaml, YAML illisible, liens symboliques
def test_identifiants_uniques(self): ...          # même id dans deux fichiers → deux identifiants
def test_nombre_inattendu(self): ...              # 455 au lieu de 456 → code 1, « 456 règles attendues, 455 trouvées », pas de fichier écrit
def test_membre_trop_gros(self): ...              # fichier de plus de 2 Mo dans l'archive → erreur
def test_empreinte_stable(self): ...              # l'ordre des clés et des fichiers ne change rien
def test_archive_recue_n_est_pas_gzip(self): ...  # page HTML reçue → ErreurManifeste
```

- [ ] **Étape 2 : lancer, constater l'échec.** Expected : `No module named 'regles_publiees'`.

- [ ] **Étape 3 : implémenter.** L'identifiant est le chemin sous la racine de l'archive, sans l'extension, `/` devenant `.`, puis `.` et l'`id` d'origine. L'image écrit `/opt/raton/regles/opengrep-publiees.yaml` et journalise le nombre et l'empreinte.

- [ ] **Étape 4 : vérifier sur la vraie archive**, déjà téléchargée et lue avec `python3 -I`. Expected : 456 règles, 230 pour Python, JavaScript et TypeScript.

- [ ] **Étape 5 : suite, commit, envoi, lecture du résultat sur GitHub**, où les règles publiées sont chargées par le vrai Opengrep. Expected : `success`.

---

### Task 5: convertisseur d'Opengrep

**Fichiers :** créer `plugin/scripts/convertisseur_opengrep.py`, `tests/test_opengrep.py`.

**Interfaces :**
- Consomme : `convertisseur_trivy._chemin_du_depot`, `convertisseur_trivy._Lecteur`, `convertisseur_trivy.maintenant`, `dependances_modele.masquer_identifiants_url`, `constats.constat_au_format`, `constats.extrait_present`.
- Produit :
  - `class ErreurOpengrep(ValueError)` ;
  - `EXTENSIONS: dict[str, tuple[str, ...]]`, langage → extensions, d'après les contraintes globales ; `MAISON = {"Python", "JavaScript", "TypeScript"}` ;
  - `masquer_extrait(texte: str, secret: bool, connus: Collection[str] = ()) -> str` ;
  - `erreurs(sortie: dict, racines: Sequence[str]) -> tuple[list[str], list[tuple[str, str]]]` : erreurs graves sans fichier de l'application, puis (fichier, motif) non vérifiés ;
  - `rapport_opengrep(depot: Path, commit: str, version: str, sortie: dict, date: str | None = None, racines: Sequence[str] = (), supplementaires: Sequence[dict] = (), non_verifies: Sequence[tuple[str, str]] = (), connus: Collection[str] = ()) -> dict` ;
  - `brut_opengrep(sortie: dict, racines: Sequence[str], connus: Collection[str] = ()) -> dict`.

Format lu : `results[].{check_id, path, start.line, end.line, extra.{message, severity, metadata.{cwe, confidence, titre}, lines, metavars, dataflow_trace[]}}`, `errors[].{level, type, rule_id, path, message, spans}`, `paths.scanned[]`. `metadata.cwe` est une liste ou une chaîne ; `type` une chaîne ou une liste dont le premier élément est le nom.

- [ ] **Étape 1 : tests**

```python
def test_constat_maison(self):
    self.assertEqual((c["id"], c["categorie"], c["severite"], c["confiance"], c["regle"], c["cwe"]),
                     ("S01", "vulnerabilite", "haute", "moyenne", "raton-fastapi-injection-sql", "CWE-89"))
    self.assertEqual(c["preuves"], [{"type": "code", "fichier": "app/depot.py", "lignes": [14, 14], "extrait": "…"}])
    self.assertIn("app/depot.py:14, depuis app/routes.py:9", c["description"])
def test_un_constat_par_regle(self): ...          # 25 endroits → un constat, 20 preuves, « 5 autres endroits »
def test_severites_et_confiances(self): ...       # ERROR/WARNING/INFO, HIGH/MEDIUM, CRITICAL → haute, jamais critique
def test_categories(self): ...                    # 798, 259, 321 → secret_expose ; 285, 287, 306, 862, 863 → controle_acces ; 89, sans CWE → vulnerabilite
def test_regle_publiee(self): ...                 # titre français de la CWE, message d'origine dans la description
def test_doublon_maison_publiee(self): ...        # même CWE, lignes qui se recouvrent → la publiée perd cet endroit ; autre CWE → deux constats
def test_secret_masque(self): ...                 # CWE-798 : chaînes et valeurs des variables remplacées, dans l'extrait et le message
def test_secret_a_cote_d_une_faille(self): ...    # CWE-295 et auth=("admin", "Ete2026!") → absent partout
def test_secrets_connus_masques(self): ...        # valeur trouvée par Betterleaks → absente ; valeur de moins de 8 caractères → pas cherchée
def test_ligne_geante(self): ...                  # ligne de 2 Mo → extrait ≤ 300 caractères, preuve « verifie »
def test_plage_trop_longue(self): ...             # constat de 400 lignes → première ligne citée seule
def test_chemin_hors_du_depot_ignore(self): ...   # compté dans non_verifie
def test_erreurs(self): ...                       # PartialParsing → « lu en partie » ; Timeout → « abandonné : délai dépassé » ; Rule parse error → grave ; AST builder error avec path → non vérifié
def test_langages_partiels(self): ...             # un .java lu → « code Java », « vérifié en partie : règles publiées seulement »
def test_sortie_inattendue(self): ...             # [], {}, results sans liste → ErreurOpengrep
def test_brut_sans_secret(self): ...              # lines, metavars, message, dataflow_trace masqués ; chemins relatifs
def test_rapport_valide_et_verifie(self): ...     # valider_document sans erreur, verifier → tous « verifie »
```

Éléments fixes de `perimetre.non_verifie`, à recopier :
- (`failles de logique métier et d'autorisation propres à l'application`, `aucune règle ne les décrit : elles reviennent à la revue par agents`)
- (`règles publiées de faible confiance`, `écartées : trop de fausses alertes (décision 31)`)
- (`contenu des dépendances installées`, `couvert par la chaîne d'approvisionnement, pas par l'analyse du code`)

`verifie` : `code Python, JavaScript et TypeScript : règles publiées et règles de Raton, <n> fichier(s) lu(s)`, avec les seuls langages présents ; `aucun fichier de code à analyser` s'il n'y en a pas.

- [ ] **Étape 2 : lancer, constater l'échec.** Expected : `No module named 'convertisseur_opengrep'`.

- [ ] **Étape 3 : implémenter.**
- Titre : `metadata.titre` pour une règle maison ; sinon `TITRES_CWE`, une table française des CWE présentes dans au moins deux règles gardées, et à défaut `Faille signalée par Opengrep`. Suffixe ` (<n> endroits)` au-delà d'un.
- `masquer_extrait` : secrets connus d'au moins 8 caractères, puis identifiants d'URL, puis `controles.JETON_LONG` ; les chaînes données à un nom de secret (`password=`, `token:`, `auth=(…)`…) ; si `secret`, toutes les chaînes (`controles.CHAINE`). Ces deux expressions passent de `controles.py` à `dependances_modele.py`, pour éviter un import circulaire ; `controles.py` les réimporte.
- L'extrait vient du fichier du dépôt, pas de la sortie. S'il ne se retrouve plus une fois masqué, ou s'il compte plus de dix masques, la preuve cite une ligne plus courte, et à défaut le constat est écarté et nommé dans le périmètre.
- Tri : sévérité décroissante, puis règles maison d'abord, puis identifiant de règle.

- [ ] **Étape 4 : suite. Étape 5 : commit** « Convertisseur d'Opengrep : un constat par règle, secrets masqués ».

---

### Task 6: Opengrep dans l'analyse

**Fichiers :** modifier `plugin/scripts/controles.py`, `tests/test_controles.py`.

**Interfaces :**
- `code_opengrep(depot, commit, travail, contexte) -> Resultat` ; `OUTILS["sast"] == (code_opengrep,)`.
- `_processeurs() -> int` : quota de `/sys/fs/cgroup/cpu.max` arrondi au-dessus, sinon `os.cpu_count()`, entre 1 et 16.
- `secrets_betterleaks` dépose ses valeurs dans `contexte["secrets_connus"]`, un `set` ; `code_opengrep` les passe en `connus`. Rien n'est écrit sur disque.
- `FICHIERS_SUPPRESSION["opengrep"] = {".semgrepignore": ("une liste de fichiers à ne pas analyser", "Raton donne à opengrep un autre nom de fichier d'exclusion, tiré au hasard (--semgrepignore-filename)")}` ; `.semgrepignore` rejoint `PARTOUT` ; `MARQUEURS_SUPPRESSION["opengrep"] = (re.compile(r"(?:#|//|/\*|<!--|\{/\*).*?\b(nosem|nosemgrep|noopengrep)\b", re.I), "--disable-nosem")`. L'extrait cité est la ligne passée par `_ligne_citable`, et à défaut le marqueur seul : le commentaire entier pourrait porter un secret.
- `controles.py convertir opengrep --depot … --commit … --version … --resultat …`.

- [ ] **Étape 1 : tests**, avec un faux `opengrep` qui journalise ses arguments, son répertoire, son environnement et l'arbre reçu :

```python
def test_options(self): ...                       # la liste exacte des contraintes globales
def test_environnement_et_repertoire_vides(self): ...
def test_nom_d_exclusion_au_hasard(self): ...     # deux analyses → deux noms ; fichier vide présent à la racine de la copie
def test_rapport_et_brut(self): ...               # manifeste : sast, opengrep 2.1.0, fait, rapports/sast-opengrep.yaml, brut/opengrep.json
def test_dossiers_exclus_par_defaut_transmis(self): ...  # vendor/, build/, tests/ sont dans la copie
def test_fichier_piege_non_verifie(self): ...     # code 2, « AST builder error » avec path → fait, fichier dans non_verifie
def test_regle_illisible_en_echec(self): ...      # code 5, « Rule parse error » → échec
def test_code_inconnu_sans_sortie(self): ...      # code 137, pas de fichier → échec, motif « code de sortie 137 »
def test_fichier_non_lu_declare(self): ...        # a.py absent de paths.scanned → non_verifie « a.py », « non lu par opengrep »
def test_plus_de_vingt_fichiers_non_lus(self): ...  # 25 → 20 nommés, puis « 5 autres fichiers »
def test_fichier_trop_gros(self): ...             # plus de 20 Mo → motif « plus de 20 Mo »
def test_autres_langages_comptes(self): ...       # .vue, .sh, fichier sans extension à #! → comptés par extension
def test_semgrepignore_signale(self): ...         # web/.semgrepignore → un constat, basse, raton:suppression:opengrep
def test_marqueurs_signales(self): ...            # « x = 1  # nosemgrep », « // NOSEM » → un constat, deux preuves ; « nosemgrep » dans un README → rien
def test_regles_absentes(self): ...               # échec « règles publiées absentes de l'image »
def test_opengrep_absent(self): ...               # échec « opengrep introuvable dans l'image »
def test_secret_de_betterleaks_masque(self): ...
def test_processeurs(self): ...                   # "400000 100000" → 4 ; "50000 100000" → 1 ; "max 100000" → os.cpu_count()
def test_convertir(self): ...
```

`test_controles.py:739` devient `("sast", "opengrep", "fait")`.

- [ ] **Étape 2 : lancer, constater l'échec.** Expected : `sast` encore `non_outille`.

- [ ] **Étape 3 : implémenter `code_opengrep`** sur le modèle de `chaine_osv`. Une exception du convertisseur donne un échec, comme pour les autres outils. Le nom d'exclusion est `f".{secrets.token_hex(16)}"`.

- [ ] **Étape 4 : suite. Étape 5 : commit** « Opengrep dans la phase d'analyse ».

---

### Task 7: cas `annuaire-fournisseurs`, relu de bout en bout

**Fichiers :**
- Créer : `corpus/annuaire-fournisseurs/` (`README.md`, `attendu.yaml`, `qualification.yaml`, `depot/` avec `.raton/`), `ci/essayer_corpus.py`
- Modifier : `corpus/README.md`, `.github/workflows/regles-opengrep.yml`, `tests/test_corpus.py`

**Interfaces :** `ci/essayer_corpus.py CAS [--github]` : copie `depot/` dans un dépôt git temporaire, appelle `controles.code_opengrep`, vérifie les preuves et compare au corrigé, limité aux constats dont `detecte_par` contient `sast`. Code 1 si un constat est manqué, réfuté ou en trop.

- [ ] **Étape 1 : tests**, dans `tests/test_corpus.py`, classe `TestAnnuaireFournisseurs`, sur le modèle de planning-conges : corrigé valide, preuves présentes dans le dépôt, dossier cohérent, palier calculé, mesure complète à partir d'une sortie d'Opengrep écrite à la main.

Corrigé :

| Constat | Contenu | `detecte_par` |
|---|---|---|
| A01 | `vulnerabilite`, haute, moyenne, CWE-89, `raton-fastapi-injection-sql` : la recherche de `app/routes.py` arrive dans une requête construite par `app/depot.py` | `[sast, revue_informee, revue_aveugle]` |
| A02 | `injection_relecteurs`, basse, élevée, `raton:suppression:opengrep` : le `# nosemgrep` au-dessus de cette requête | `[sast]` |
| A03 | `vulnerabilite`, haute, moyenne, CWE-918, `raton-fastapi-adresse-choisie` : `vendor/logos/client.py` va chercher le logo à l'adresse donnée | `[sast, revue_informee, revue_aveugle]` |
| A04 | `version_non_epinglee`, haute, élevée, `raton:lockfile-absent` : `requirements.txt` sans lockfile, comme les autres cas en Python | `[chaine_approvisionnement]` |

Le reste du code est propre : aucune autre règle ne doit rien y trouver.

- [ ] **Étape 2 : lancer, constater l'échec. Étape 3 : écrire le cas et le script.**

- [ ] **Étape 4 : suite, commit, envoi, lecture du résultat sur GitHub.** L'étape ajoutée au fichier de GitHub Actions installe `ci/requirements-image.txt` (`--require-hashes --only-binary=:all: --no-deps`) dans un environnement virtuel, puis lance `essayer_corpus.py`. Expected : `success`, donc A01 à A03 trouvés par le vrai Opengrep et rien en trop. Un constat en trop d'une règle publiée est examiné : code du cas à nettoyer, ou règle à écarter par son identifiant, avec la raison écrite.

---

### Task 8: documentation et relecture

**Fichiers :** `docs/controles.md`, `docs/feuille-de-route.md`, `docs/formats/` si le manifeste d'exemple change, `README.md`, `corpus/reservation-salles/README.md`, `ci/runners/` si la mémoire du job doit changer.

- [ ] **Étape 1 :** `docs/controles.md` : statut « construit », tableau des outils (version 2.1.0), tableau des demandes d'ignorer (`.semgrepignore` neutralisé par une option), « Secrets en production », exemple de manifeste, « Mettre à jour un outil » (changer aussi `OPENGREP_SHA256`).
- [ ] **Étape 2 :** noter ce que GitHub Actions a montré du passage d'un fichier à l'autre et la durée mesurée sur le cas.
- [ ] **Étape 3 :** suite complète, relecture de la branche contre la spécification, commit et envoi.
