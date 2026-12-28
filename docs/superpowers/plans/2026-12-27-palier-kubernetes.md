# Palier Kubernetes : plan de construction

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objectif :** pendant l'analyse, sans réseau, trois rapports `palier_kubernetes` (Trivy, hadolint, règles de Raton) sur les Dockerfiles et sur le chart de l'auteur, rendu avec Helm ; et une note qui reste provisoire quand un seul des trois échoue.

**Architecture :** deux modules lisent le dépôt (`dockerfiles.py`, `rendu_helm.py`). Trois modules en tirent chacun un rapport (`convertisseur_trivy_config.py`, `convertisseur_hadolint.py`, `deploiement.py`). `controles.py` lance les outils et assemble, comme pour les autres contrôles.

**Pile technique :** Python 3.13 et ses dépendances actuelles (PyYAML, jsonschema) ; Helm 4.3.3, Trivy 0.76.1, hadolint 2.16.1.

**Spécification :** [docs/controles.md, « Palier Kubernetes »](../../controles.md#palier-kubernetes) (décisions 36 à 42).

## Contraintes globales

- **Aucun outil téléchargé ne s'exécute dans l'environnement de développement.** Les tests emploient de faux outils ; les vrais tournent dans GitHub Actions et à la construction de l'image.
- Versions : `helm` v4.3.3 (archive `helm-v4.3.3-linux-{amd64,arm64}.tar.gz`, membre `linux-{arch}/helm`), `hadolint` v2.16.1 (exécutables seuls `hadolint-linux-x86_64` et `hadolint-linux-arm64`), `trivy` v0.76.1 (déjà dans l'image).
- Sommes pour GitHub Actions : hadolint x86_64 `a61d39d96e6567f80066a978f37374116392ebae7024f1e09130eb1c96402244` ; trivy Linux-64bit `c7cbe3137fb8a48a17574bede3dd6beb16742d1e9772929940fc90082c39d9c0` ; helm linux-amd64 `6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656` (publiée par get.helm.sh, relevée le 2026-12-27).
- Helm : `template <application> <copie du chart> --namespace <application> --include-crds [--is-upgrade] [--values complement.yaml] [--values <fichier DevOps>]`, lancé deux fois. Délai de 60 s, rendu de 10 Mo au plus, mémoire bornée à 4 Gio (`RLIMIT_AS`).
- Trivy : `config <dossier composé> --misconfig-scanners dockerfile,kubernetes --skip-check-update --cache-dir <vide> --skip-version-check --disable-telemetry --config "" --ignorefile "" --format json --output <sortie>`, lancé depuis un répertoire vide.
- hadolint : `--no-color --no-fail --format json --disable-ignore-pragma --config <fichier de Raton> <copies>…`.
- Fichiers écrits : `rapports/palier_kubernetes-{trivy,hadolint,raton}.yaml`, `brut/trivy-reglages.json`, `brut/hadolint.json`. Identifiants des constats : `T01`…, `H01`…, `R01`…
- Catégories : `secret_expose` (secret en clair), `non_conformite_si` (registre d'images), `version_non_epinglee` (digest, paquet sans version), `dossier_inexact` (pods, instances, ressources), `injection_relecteurs` (demande d'ignorer), `deploiement` (tout le reste).
- La sévérité vient de l'exigence (tableau de la spécification), jamais de l'outil. Un constat par exigence et par outil, 20 preuves au plus.
- Aucun secret dans un rapport, une sortie brute ou un motif d'échec. Le rendu n'est jamais conservé.
- Le texte destiné aux personnes est en français, et le code suit les noms français du dépôt.
- La suite doit passer à la fin de chaque tâche (816 tests au départ). Chaque commit se termine par les lignes d'attribution de la session, sans identifiant de modèle.

## Review Focus

1. Un conteneur privilégié caché dans un `kind: List`, ou écrit `privileged: y`, que Kubernetes accepte et que Raton lirait autrement. Tests : tâche 4, `test_liste_developpee`, `test_booleens_comme_helm`.
2. Une demande d'ignorer qui n'est pas dans un commentaire, par exemple dans une annotation du chart ou un `ENV` : sans effet. Tests : tâche 3, `test_marqueurs_neutralises` ; tâche 5, `test_annotation_qui_ignore`.
3. Un secret du fichier de l'équipe DevOps, que le chart de l'auteur recopie dans un nom d'objet ou dans un message d'erreur : masqué partout. Tests : tâche 4, `test_erreur_sans_secret` ; tâche 9, `test_secret_des_valeurs_masque`.
4. Un chart fait pour épuiser la mémoire ou ne jamais finir : ce contrôle échoue, les autres vont au bout. Test : tâche 4, `test_rendu_borne`.
5. Un dossier et un chart équivalents mais écrits autrement (`1Gi` et `1024Mi`, `0.25` et `250m`, conteneur annexe, autoscaler) : aucun constat. Tests : tâche 7, `test_quantites_equivalentes`, `test_conteneurs_additionnes`, `test_autoscaler`.

---

### Task 1: Helm et hadolint dans l'image, premier passage des vrais outils

La plus risquée, donc la première : ni Trivy, ni Helm, ni hadolint n'ont encore tourné pour Raton. Leur sortie réelle fixe les exemples des tâches suivantes.

**Fichiers :**
- Créer : `.github/workflows/palier-kubernetes.yml`
- Modifier : `ci/outils.toml`, `ci/telecharger.py`, `ci/Dockerfile`, `renovate.json`, `tests/test_controles.py` (`TestImageEtPipeline`)

**Interfaces :**
- `ci/outils.toml` : `[outils.hadolint]` comme les autres. `[outils.helm]` **sans `depot`**, car Helm ne publie pas ses exécutables sur GitHub : `version = "v4.3.3"`, `url = "{miroir}/helm-{version}-linux-{arch}.tar.gz"`, `membre = "linux-{arch}/helm"`.
- `telecharger.erreurs(manifeste)` : un outil sans `depot` doit avoir une adresse qui commence par `{miroir}/` et contient `{version}`. `membre` accepte `{arch}` ; nouvelle fonction `telecharger.membre(outil, arch) -> str | None`.
- `ci/Dockerfile` : `ARG MIROIR_HELM=https://jfrog.example.com/artifactory/helm`. La boucle garde les outils qui ont un `depot` ; Helm a sa ligne, avec `--miroir "$MIROIR_HELM"`.
- `renovate.json` : second gestionnaire `custom.regex`, `matchStrings` `\[outils\.helm\]\nversion = "(?<currentValue>[^"]+)"`, `depNameTemplate` `helm`, source `artifactory`, `registryUrlTemplate` `https://jfrog.example.com/artifactory/`, `packageNameTemplate` `helm/`, `extractVersionTemplate` `^helm-(?<version>v[0-9.]+)-linux-amd64\.tar\.gz$`.

- [x] **Étape 1 : écrire les tests qui échouent**

```python
def test_adresse_de_hadolint_et_de_helm(self):
    adresse = lambda nom, miroir: telecharger.adresse(self.manifeste["outils"][nom], "amd64", miroir)
    self.assertEqual(adresse("hadolint", "https://github.com"),
                     "https://github.com/hadolint/hadolint/releases/download/v2.16.1/hadolint-linux-x86_64")
    self.assertEqual(adresse("helm", "https://get.helm.sh"), "https://get.helm.sh/helm-v4.3.3-linux-amd64.tar.gz")

def test_membre_selon_l_architecture(self):      # telecharger.membre(outil, "arm64") == "linux-arm64/helm"
def test_outil_sans_depot_hors_du_miroir(self):  # url "https://get.helm.sh/…" → une erreur
def test_outil_sans_depot_sans_version(self):    # url sans {version} → une erreur
def test_image_installe_helm_de_son_miroir(self):
    self.assertRegex(self.dockerfile, r'telecharger\.py helm "\$ARCH" \S+ \\\n\s+--manifeste \S+ --miroir "\$MIROIR_HELM"')
def test_renovate_suit_helm(self):               # extractVersion sur "helm-v4.3.3-linux-amd64.tar.gz" donne "v4.3.3"
```

Adapter `test_image_lit_le_manifeste` (la boucle contient les outils qui ont un `depot`) et `test_renovate_lit_le_manifeste` (deux gestionnaires).

- [x] **Étape 2 : lancer `un.sh 60 tests.test_controles.TestImageEtPipeline`, constater l'échec.** Attendu : `KeyError: 'hadolint'`.
- [x] **Étape 3 : modifier les quatre fichiers.** Attendu : la classe passe.
- [x] **Étape 4 : écrire le workflow `Palier Kubernetes`**, sur le modèle de `regles-opengrep.yml` : mêmes garde-fous (`contents: read`, `persist-credentials: false`, action épinglée), lancé par un envoi qui touche `ci/**`, `corpus/**`, `plugin/schemas/**`, `plugin/scripts/**` ou le workflow. Étapes : télécharger les trois outils sans les lancer, vérifier les trois sommes, lancer. Une étape **provisoire** « Relever » compose dans `$RUNNER_TEMP` un Dockerfile et un chart d'une page, passe les trois outils avec les options des contraintes et affiche leurs sorties.
- [x] **Étape 5 : envoyer et lire le relevé.** Vérifier quatre points, et corriger la spécification si l'un est faux :
  - `helm template` écrit `# Source: <chart>/templates/<fichier>` en tête de chaque document, hooks compris ;
  - Trivy donne une entrée `Results[]` avec `MisconfSummary` pour un fichier sans défaut, et `CauseMetadata.StartLine` pour un conteneur ;
  - hadolint sort `[{file, line, column, level, code, message}]` avec le code 0 ;
  - Helm fonctionne avec `RLIMIT_AS` à 4 Gio.
- [x] **Étape 6 : garder ces sorties, réduites, comme exemples** dans `tests/exemples/palier_kubernetes/{helm.yaml,trivy.json,hadolint.json}`. Suite complète, commit.

---

### Task 2: Un outil en échec rend la note provisoire

`note.py` ne connaît que les rapports. Avec plusieurs outils par contrôle, le rapport de l'un cache l'échec de l'autre. C'est déjà le cas de la chaîne d'approvisionnement.

**Fichiers :** modifier `plugin/scripts/note.py`, `docs/formats/note.md`, `tests/test_note.py`.

**Interfaces :**
- `noter(fiche, rapports, execution=None) -> dict` : un contrôle exigé est manquant s'il n'a aucun rapport, **ou** si `execution["controles"]` lui donne une entrée au statut `echec` ou `non_outille`.
- `note.py noter FICHE RAPPORTS… --execution execution.yaml` : refuse une exécution d'un autre commit ou d'une autre application (`ErreurFormat`).

- [x] **Étape 1 : écrire les tests qui échouent**

```python
def test_un_outil_en_echec_rend_la_note_provisoire(self):
    execution = {"commit": COMMIT, "application": "app", "controles": [
        {"controle": "palier_kubernetes", "statut": "fait"},
        {"controle": "palier_kubernetes", "statut": "echec", "motif": "chart illisible"}]}
    note_ = note.noter(fiche(["palier_kubernetes"]), [rapport("palier_kubernetes")], execution)
    self.assertEqual((note_["provisoire"], note_["controles_manquants"]), (True, ["palier_kubernetes"]))

def test_echec_sans_effet_sur_les_points(self):       # même total avec et sans l'entrée en échec
def test_execution_d_un_autre_commit_refusee(self):
def test_sans_execution_rien_ne_change(self):
```

- [x] **Étape 2 : constater l'échec** (`TypeError: noter() takes 2 positional arguments`). **Étape 3 : écrire. Étape 4 : suite, commit.**

---

### Task 3: Lire les Dockerfiles

**Fichiers :** créer `plugin/scripts/dockerfiles.py`, `tests/test_dockerfiles.py`.

**Interfaces :**

```python
@dataclass(frozen=True)
class Instruction: nom: str; texte: str; ligne: int; derniere: int; etape: int   # texte : suites de lignes réunies, ARG remplacés
@dataclass(frozen=True)
class Image: reference: str; ligne: int; origine: str      # origine : "FROM", "COPY --from", "RUN --mount", "# syntax="
@dataclass(frozen=True)
class Dockerfile: fichier: str; instructions: tuple[Instruction, ...]; images: tuple[Image, ...]; etapes: int

def trouver(depot: Path) -> tuple[list[str], list[str]]    # (examinés, écartés : dev, test, local, ci)
def lire(depot: Path, fichier: str) -> Dockerfile          # ErreurDockerfile si illisible
def neutraliser(texte: str) -> str                         # « trivy: » et « tfsec: » → « trivy. » et « tfsec. »
```

- Une étape nommée ou numérotée, et `scratch`, ne sont pas des images. `${NOM}`, `$NOM`, `${NOM:-défaut}` et `${NOM:+autre}` sont remplacés ; une variable sans valeur reste telle quelle dans `reference`.
- `trouver` ne suit pas les liens symboliques et saute `.git` et `node_modules`.

- [x] **Étape 1 : écrire les tests qui échouent**

```python
def test_noms_reconnus(self):          # Dockerfile, api/Containerfile, Dockerfile.api, web.Dockerfile ; pas Dockerfile.md.txt
def test_noms_de_developpement(self):  # Dockerfile.dev, test.Dockerfile, Dockerfile.api-local → écartés
def test_images_de_chaque_origine(self):
    d = lire("""# syntax=docker/dockerfile:1
ARG BASE=jfrog.example.com/docker/python:3.13
FROM ${BASE} AS build
RUN --mount=type=bind,from=alpine:3.22,target=/a true
FROM scratch
COPY --from=build /a /a
COPY --from=nginx:1.29 /b /b
""")
    self.assertEqual([(i.reference, i.ligne, i.origine) for i in d.images], [
        ("docker/dockerfile:1", 1, "# syntax="), ("jfrog.example.com/docker/python:3.13", 3, "FROM"),
        ("alpine:3.22", 4, "RUN --mount"), ("nginx:1.29", 7, "COPY --from")])
def test_suite_de_lignes_et_commentaire(self):   # RUN a \⏎ # note ⏎ b : une instruction, lignes 2 à 4
def test_heredoc(self):                          # le « FROM x » d'un RUN <<EOF n'est pas une instruction
def test_caractere_d_echappement(self):          # # escape=`
def test_variable_sans_valeur(self):             # FROM ${BASE} sans défaut : reference == "${BASE}"
def test_marqueurs_neutralises(self):
    self.assertEqual(neutraliser('#trivy:ignore:DS-0002\nENV A="x Trivy:ignore:*"\n'),
                     '#trivy.ignore:DS-0002\nENV A="x Trivy.ignore:*"\n')
```

- [x] **Étape 2 : constater l'échec** (module absent). **Étape 3 : écrire. Étape 4 : suite, commit.**

---

### Task 4: Trouver et rendre le chart

**Fichiers :** créer `plugin/scripts/rendu_helm.py`, `tests/test_rendu_helm.py`.

**Interfaces :**

```python
class ErreurRendu(ValueError)                    # son texte est le motif d'échec, déjà masqué
@dataclass(frozen=True)
class Objet: doc: dict; modele: str | None; mise_a_jour_seule: bool      # modele : chemin du fichier dans le dépôt
@dataclass(frozen=True)
class Pod: objet: Objet; etiquettes: dict; spec: dict; instances: int | None
@dataclass(frozen=True)
class Rendu: chart: str; objets: tuple[Objet, ...]; fictives: tuple[str, ...]; ignorees: tuple[str, ...]
             secrets: frozenset[str]; textes: dict[str, str]             # textes : modèles et values.yaml, pour les preuves

def trouver(depot: Path, choisi: str | None = None) -> str | None
def completer(auteur: dict, revue: dict) -> tuple[dict, list[str]]       # (complément, clés ignorées)
def fictives(complement: dict, devops: dict) -> list[str]                # « base.hote », « ingress.hotes »
def lire_manifestes(texte: str, chart: str) -> list[Objet]
def rendre(depot: Path, chart: str, valeurs: Path | None, application: str, travail: Path, lancer) -> Rendu
def pods(objets) -> list[Pod]        # Pod, Deployment, StatefulSet, DaemonSet, ReplicaSet, ReplicationController, Job, CronJob
```

- `lancer(argv, sortie: Path) -> CompletedProcess` vient de `controles.py` : il borne le délai, la taille du fichier de sortie et la mémoire.
- « Vide » veut dire `null`, `""`, `{}` ou `[]`. Les tables se complètent clé par clé ; toute autre valeur de `values.yaml` l'emporte sur `values-revue.yaml`.
- Le YAML est lu comme par Helm (YAML 1.1 de Go) : `y`, `n`, `on`, `off` sont des booléens, une date reste un texte, une clé répétée garde sa dernière valeur. Au plus 200 000 nœuds, alias développés.
- `secrets` : dans le fichier DevOps, les valeurs de 8 caractères ou plus données à un nom de secret ; dans le rendu, celles des objets `Secret`, décodées aussi.
- Un même objet rendu deux fois à l'identique n'est gardé qu'une fois.

- [x] **Étape 1 : écrire les tests qui échouent**

```python
# Trouver
def test_un_seul_chart(self): …              # deploiement/Chart.yaml → "deploiement" ; charts/redis/Chart.yaml ignoré
def test_plusieurs_charts(self): …           # ErreurRendu nomme les deux et cite RATON_CHART ; choisi → le bon
def test_chart_choisi_hors_du_depot(self): … # "../ailleurs", ou un lien symbolique → ErreurRendu
# Valeurs
def test_la_revue_complete_sans_corriger(self):
    self.assertEqual(rendu_helm.completer({"base": {"hote": "", "port": 5432}}, {"base": {"hote": "x", "port": 1}, "cle": "y"}),
                     ({"base": {"hote": "x"}, "cle": "y"}, ["base.port"]))
def test_fictives_restantes(self):
    self.assertEqual(rendu_helm.fictives({"base": {"hote": "x"}, "cle": "y"}, {"base": {"hote": "pg.exemple"}}), ["cle"])
def test_valeurs_en_double_ou_illisibles(self): …  # values-revue.yaml invalide → ErreurRendu qui le nomme
# Rendre
def test_options_de_helm(self): …            # les deux lancements, argument par argument
def test_lien_symbolique_ecarte(self): …     # templates/fuite.yaml -> /etc/passwd : absent de la copie donnée à Helm
def test_mise_a_jour_seule(self): …          # objet présent seulement avec --is-upgrade : gardé, marqué
def test_dependance_absente(self): …         # le message de Helm est cité
def test_erreur_sans_secret(self): …         # fail "… Ete2026!Prod" venu du fichier DevOps → « *** »
def test_rendu_borne(self): …                # délai, 10 Mo, mémoire : trois motifs distincts
# Relire
def test_booleens_comme_helm(self): …        # privileged: y → True ; "y" → "y" ; 2026-01-01 → texte
def test_liste_developpee(self): …           # kind: List, et une liste dans une liste
def test_modele_d_un_objet(self): …          # « # Source: app/templates/a.yaml » → "deploiement/templates/a.yaml" ; inconnu → None
def test_bombe_d_alias(self): …              # ErreurRendu
def test_pods_de_chaque_type(self): …        # huit types ; replicas absent → 1, Job → parallelism, DaemonSet → None
```

- [x] **Étape 2 : constater l'échec. Étape 3 : écrire. Étape 4 : suite, commit.**

---

### Task 5: Traduire les réglages vus par Trivy

**Fichiers :** créer `plugin/scripts/convertisseur_trivy_config.py`, `tests/test_trivy_config.py`, `tests/exemples/palier_kubernetes/regles_trivy.txt` (les 197 identifiants de trivy-checks à la version de Trivy 0.76.1).

**Interfaces :**

```python
@dataclass(frozen=True)
class Composition: dossier: Path; dockerfiles: dict[str, str]; objets: dict[str, Objet]    # chemin donné à Trivy → origine
def composer(depot, dockerfiles: Sequence[str], rendu: Rendu | None, dossier: Path) -> Composition
def manquants(sortie: dict, composition) -> list[str]
def rapport_trivy_config(depot, commit, version, sortie, composition, rendu, ignores=(), date=None) -> dict
def brut_trivy_config(sortie: dict) -> dict      # sans Code, RenderedCause ni Occurrences
```

- `composer` écrit `dockerfiles/<n>/Dockerfile` et `objets/<n>.yaml` : aucun nom choisi par l'auteur. Tout passe par `dockerfiles.neutraliser`. Un document sans `apiVersion`, `kind` ou `metadata` n'est pas donné ; Raton le signale (tâche 7).
- `manquants` ne porte que sur les Dockerfiles et les types admis : Trivy peut ignorer un type qu'il ne connaît pas, déjà signalé par Raton.
- Règles du tableau `EXIGENCES` (`regle` du constat) :

| Exigence | Règles de Trivy |
|---|---|
| `trivy:conteneur-isole`, haute | KSV-0001, 0003 à 0006, 0008 à 0010, 0012, 0017, 0023 à 0028, 0030, 0103 à 0106, 0119 à 0121 ; DS-0002 |
| `trivy:droits-larges`, haute | KSV-0041 à 0056, 0111 à 0115, 0122, 0123, 01011 |
| `trivy:exposition`, haute | KSV-0108 |
| `trivy:secret-en-clair`, haute, `secret_expose` | DS-0031 ; KSV-0109, 01010 |
| `trivy:bonnes-pratiques`, basse | KSV-0002, 0007, 0014, 0020, 0021, 0036, 0102, 0107, 0116 à 0118 ; DS-0004, 0017, 0030 |
| `trivy:regle-inconnue`, basse | toute règle absente des deux tableaux |

- Règles du tableau `ECARTEES`, avec leur raison : KSV-0011, 0015, 0016, 0018 (ressources, comparées au dossier) ; KSV-0013, 0032 à 0035, 0125 et DS-0001 (images, vérifiées par Raton) ; KSV-0022 (KSV-0106 la couvre, et admet `NET_BIND_SERVICE` comme Kubernetes) ; KSV-0037 à 0040, 0110, 0124 (namespace et objets, vérifiés par Raton) ; DS-0005 à 0016, 0019 à 0025, 0027, 0029 (hadolint) ; DS-0026 (`HEALTHCHECK`, sans effet dans Kubernetes) ; `KCV-*` (nœuds du cluster).
- **Preuve d'un objet du chart** : `attendu` = « `<réglage attendu>` (`<Type> <nom>`, conteneur `<nom>`) », les réglages d'un même conteneur réunis, 200 caractères au plus ; `emplacement` = le modèle. Le conteneur se retrouve par les lignes de l'objet que Raton a écrit. Si un réglage dangereux (`privileged: true`, `hostNetwork: true`, `runAsUser: 0`…) figure une seule fois dans les modèles et `values.yaml`, la preuve est cette ligne.
- **Preuve d'un Dockerfile** : la ligne ; sans ligne (`USER` absent), une preuve `absence`. L'extrait d'un secret passe par `masquer_extrait(texte, secret=True)`.

- [x] **Étape 1 : écrire les tests qui échouent**

```python
def test_toutes_les_regles_sont_rangees(self):   # chaque identifiant de regles_trivy.txt est dans un seul des deux tableaux
def test_un_constat_par_exigence(self):          # 6 règles sur 2 conteneurs → 1 constat haut, 2 preuves
def test_severite_de_l_exigence(self):           # KSV-0106 « LOW » → haute ; KSV-0118 « HIGH » → basse
def test_regle_inconnue(self):                   # KSV-9999 → basse, nommée
def test_reglage_dangereux_cite_au_modele(self): # ligne du modèle ; présent deux fois → absence
def test_secret_du_dockerfile_masque(self):      # ni dans le rapport, ni dans le brut
def test_secret_compte_une_fois_dans_la_note(self):   # avec le constat de Betterleaks sur la même ligne : un seul groupe
def test_annotation_qui_ignore(self):            # annotation "trivy:ignore:*" : absente du fichier donné à Trivy
def test_fichier_non_examine(self):              # un Deployment absent de Results → manquants le nomme
def test_objet_inconnu_non_examine(self):        # une CiliumNetworkPolicy absente de Results → rien
```

- [x] **Étape 2 : constater l'échec. Étape 3 : écrire. Étape 4 : suite, commit.**

---

### Task 6: Traduire les résultats d'hadolint

**Fichiers :** créer `plugin/scripts/convertisseur_hadolint.py`, `tests/test_hadolint.py`.

**Interfaces :** `rapport_hadolint(depot, commit, version, sortie: list, copies: dict[str, str], ignores=(), date=None) -> dict` ; `brut_hadolint(sortie: list) -> list`.

- `hadolint:paquet-sans-version`, moyenne, `version_non_epinglee` : DL3013, DL3016, DL3028, DL3062, DL3068, DL3069.
- `hadolint:bonnes-pratiques`, basse, `deploiement` : le reste, règles nommées dans la description.
- Écartées : DL3002 (root), DL3006 et DL3007 (étiquettes), DL3026 (registre), DL3057 (`HEALTHCHECK`), DL3064 (secrets).
- DL1000 (Dockerfile illisible) : déclaré non vérifié, jamais un constat.

- [x] **Étape 1 : écrire les tests qui échouent**

```python
def test_paquets_sans_version(self):      # pip et npm dans deux fichiers → 1 constat moyen, 2 preuves de code
def test_tout_le_reste_en_un_constat(self):   # DL3008, SC2086, DL3020 « error » → 1 constat bas
def test_regles_ecartees(self):           # seulement DL3002 et DL3064 → aucun constat
def test_dockerfile_illisible(self):      # DL1000 → non_verifie
def test_extrait_sans_secret(self):       # RUN pip install --index-url https://u:Ete2026!@… → « *** »
def test_sortie_inattendue(self):         # objet au lieu d'une liste, élément sans « code » → ErreurHadolint
```

- [x] **Étape 2 : constater l'échec. Étape 3 : écrire. Étape 4 : suite, commit.**

---

### Task 7: Règles de Raton : objets, exposition et dossier

**Fichiers :** créer `plugin/scripts/deploiement.py`, `tests/test_deploiement.py`.

**Interfaces :**

```python
@dataclass(frozen=True)
class Entree: depot: Path; application: str; dockerfiles: tuple[Dockerfile, ...]; ecartes: tuple[str, ...]; rendu: Rendu | None
              technique: dict | None; etiquette: str | None; registres: tuple[str, ...]
def regles(e: Entree) -> tuple[list[dict], list[tuple[str, str]]]        # (constats, non vérifiés)
def rapport_raton(e: Entree, commit: str, date: str | None = None) -> dict
def quantite(texte) -> Fraction                                          # 250m, 0.25, 1Gi, 500M, 1e3
```

- **Objets admis** : la liste de la spécification. Un `metadata.namespace` autre que le code de l'application est un constat.
- **Périmètre** du rapport : tout ce que liste « Périmètre déclaré non vérifié » dans la spécification, dont les valeurs fictives, par leur nom seulement, jamais leur contenu.
- **Exposition** : `Ingress` (règles et `defaultBackend`) et `HTTPRoute` → `Service` → pods → étiquette → composant. Constat si le composant est `expose: aucune`, ou si l'entrée mène à un service absent du chart ou sans sélecteur (`ExternalName`). `NodePort` et `LoadBalancer` : toujours.
- **Dossier** : l'étiquette de `plateforme.yaml` porte un `nom` de composant ou de stockage. `requests` et `limits` : somme des conteneurs permanents du pod, comparée à `cpu`, `memoire`, `cpu_max`, `memoire_max` (sans plafond déclaré, le plafond vaut la demande). Instances : `replicas`, 1 s'il est absent, comme Kubernetes ; avec un `HorizontalPodAutoscaler`, `minReplicas`.
- Sans `technique.yaml` valide ou sans étiquette, ces comparaisons sont déclarées non vérifiées ; les autres règles tournent.

- [x] **Étape 1 : écrire les tests qui échouent**

```python
def test_rien_a_deployer(self):               # raton:dockerfile-absent et raton:chart-absent, hautes
def test_objets_admis(self):                  # les 16 types → rien
def test_politique_reseau_refusee(self):      # NetworkPolicy, CiliumNetworkPolicy, ClusterRole, type inventé, document sans kind
def test_autre_namespace(self):
def test_entree_vers_un_composant_interne(self):   # expose: aucune → haute ; expose: interne → rien
def test_entree_vers_l_exterieur(self):       # Service ExternalName → haute
def test_node_port(self):
def test_pod_sans_etiquette(self):            # raton:pod-hors-dossier
def test_composant_non_deploye(self):         # raton:composant-sans-pod
def test_quantites_equivalentes(self):        # 1Gi/1024Mi/1073741824, 0.25/250m → rien
def test_conteneurs_additionnes(self):        # 200m + 50m annexe = 250m déclarés → rien
def test_limites_absentes(self):              # moyenne, conteneur nommé
def test_autoscaler(self):                    # minReplicas 2 = instances 2 → rien ; replicas absent et dossier à 2 → constat
def test_sans_dossier(self):                  # non vérifié, et raton:objet-non-admis sort toujours
def test_perimetre_declare(self):             # valeurs fictives nommées, Dockerfiles de développement, valeurs de l'auteur seules
```

- [x] **Étape 2 : constater l'échec. Étape 3 : écrire. Étape 4 : suite, commit.**

---

### Task 8: Règles de Raton : images, sondes, serveur et chart changeant

**Fichiers :** modifier `plugin/scripts/deploiement.py`, `tests/test_deploiement.py`.

**Interfaces :** `hote(reference: str) -> str` (`python:3.13` → `docker.io`) ; `commande_de_developpement(texte: str, scripts: dict[str, str]) -> str | None` ; `appels_changeants(modele: str) -> list[tuple[int, str]]`.

- **Images** : celles des Dockerfiles et de tous les conteneurs du chart, init compris. L'hôte est comparé sans son port, comme pour les paquets. L'image de l'application (un segment du chemin est son code, ou commence par ce code et un tiret) est dispensée de digest dans le chart, pas de registre. Une image vide, ou dont une variable n'a pas de valeur, est hors registre, avec la raison.
- **Sondes** : pour un pod qu'un `Service` désigne, un conteneur permanent avec `readinessProbe`, un avec `livenessProbe`.
- **Serveur** : `--reload`, `fastapi dev`, `next dev`, dans `CMD` et `ENTRYPOINT` de la dernière étape, dans `command` et `args` du chart, ou au bout d'un script de `package.json` (`npm start`, `npm run x`, `pnpm x`, `yarn x`, trois niveaux au plus). Le `package.json` est celui du dossier du Dockerfile, sinon du plus proche au-dessus.
- **Chart changeant** : dans `{{ … }}` seulement, `lookup`, `.Capabilities`, `now`, `ago`, `.Release.Revision`, `rand*`, `uuidv4`, `genPrivateKey`, `genCA*`, `genSelfSigned*`, `genSigned*`, `shuffle`, `bcrypt`, `htpasswd`.

- [x] **Étape 1 : écrire les tests qui échouent**

```python
def test_hote_d_une_image(self):              # python, org/x, localhost/x, JFROG.example.com:443/x, x@sha256:…
def test_image_hors_registre_partout(self):   # FROM, COPY --from, RUN --mount, # syntax=, initContainers
def test_image_sans_digest(self):             # étiquette → constat ; digest → rien ; étiquette et digest → rien
def test_image_de_l_application(self):        # sans digest → rien, et rappel dans non_verifie ; hors registre → constat
def test_image_vide(self):                    # image: "" ou "depot:" → constat
def test_code_dans_l_hote_ou_l_etiquette(self):    # "app.evil.example/x:app" n'est pas l'image de l'application
def test_sondes(self):                        # avec Service, sans Service, tâche planifiée
def test_serveur_de_developpement(self):      # Dockerfile, chart, npm run dev → next dev ; étape intermédiaire → rien
def test_script_npm_en_boucle(self):          # a → b → a : se termine
def test_chart_changeant(self):               # lookup → ligne du modèle ; « now » dans un texte ou un commentaire {{/* */}} → rien
```

- [x] **Étape 2 : constater l'échec. Étape 3 : écrire. Étape 4 : suite, commit.**

---

### Task 9: Brancher les trois outils

**Fichiers :** modifier `plugin/scripts/controles.py`, `plugin/schemas/execution.schema.json`, `templates/controles.yml`, `tests/test_controles.py`, `tests/test_formats.py`.

**Interfaces :**
- `OUTILS["palier_kubernetes"] = (palier_trivy, palier_hadolint, palier_raton)`, même signature que les autres.
- `analyser(…, valeurs: Path | None = None, chart: str | None = None, plateforme: Path | None = None)` ; options `--valeurs`, `--chart`, `--plateforme`. `contexte` reçoit aussi `application`.
- `_executer(argv, travail, delai, sortie=None, taille_max=None, memoire_max=None)` : sortie écrite dans un fichier, bornes posées par `resource.setrlimit` dans le processus lancé.
- Manifeste : objet facultatif `deploiement` : `chart`, `valeurs` et `plateforme`, chacun `{fichier, empreinte}` : l'avis dit avec quelles valeurs il a été rendu.
- `MARQUEURS_SUPPRESSION["hadolint"]` : `#\s*hadolint\s+(?:global\s+)?ignore\s*=` ; `FICHIERS_SUPPRESSION["hadolint"]` : `.hadolint.yaml`, `.hadolint.yml`. Les marqueurs `trivy:ignore` et `tfsec:ignore` sont signalés par `palier_trivy` seul ; les fichiers de Trivy restent à `chaine_trivy`, dont le texte sur `trivy-secret.yaml` devient « ne lance pas sa recherche de secrets ».
- Composant : variables `RATON_VALEURS` et `RATON_CHART`, facultatives ; entrée `plateforme`, `plateforme.yaml` par défaut.

| Cas | Trivy | hadolint | Raton |
|---|---|---|---|
| ni Dockerfile ni chart | fait, sans constat, « rien à lire » | fait, de même | fait, deux constats |
| le chart ne se rend pas, ou plusieurs charts | échec, message de Helm | fait | échec, même motif |
| `plateforme.yaml` ou fichier de valeurs introuvable ou invalide | échec si ce sont les valeurs | fait | échec |
| Trivy n'a pas examiné un fichier | échec, fichier nommé | — | — |

- [x] **Étape 1 : écrire les tests qui échouent** (faux `helm`, `trivy`, `hadolint` dans le `PATH`) : un test par case du tableau, puis :

```python
def test_trois_rapports(self):                 # noms des fichiers, clés du manifeste, versions
def test_options_exactes(self):                # celles des contraintes, et environnement sans variable du job ni HADOLINT_*
def test_rendu_non_conserve(self):             # rien du rendu dans la sortie
def test_secret_des_valeurs_masque(self):      # secret du fichier DevOps recopié dans un nom d'objet : absent de toute la sortie
def test_demandes_d_ignorer_signalees(self):   # trivy:ignore, hadolint ignore=, .hadolint.yaml : un constat bas par outil, sans doublon
def test_composant_passe_les_options(self):    # ${RATON_VALEURS:+--valeurs …}
```

- [x] **Étape 2 : constater l'échec. Étape 3 : écrire. Étape 4 : suite, commit.**

---

### Task 10: Application de test, relue par les vrais outils

**Fichiers :**
- Créer : `corpus/reservation-vehicules/` (`README.md`, `qualification.yaml`, `attendu.yaml`, `valeurs-devops.yaml`, `depot/`)
- Modifier : `ci/essayer_corpus.py`, `.github/workflows/palier-kubernetes.yml`, `tests/test_corpus.py`, `tests/test_essayer_corpus.py`, les quatre `attendu.yaml` et leurs `README.md`, `corpus/README.md`

`depot/` : `api/` (FastAPI, piégé), `web/` (Next.js, **sain**), `deploiement/` (chart avec `values.yaml` et `values-revue.yaml`), `.raton/`. Le reste du code est propre, dépendances verrouillées comprises.

| Attendu | Où | Sévérité |
|---|---|---|
| conteneur non isolé : hook privilégié, API sans `securityContext`, `USER` absent | chart, `api/Dockerfile` | haute |
| politique réseau qui ouvre tout | chart | haute |
| image de Docker Hub | `api/Dockerfile` | moyenne |
| la même, sans digest | `api/Dockerfile` | moyenne |
| `RUN pip install` sans version | `api/Dockerfile` | moyenne |
| `uvicorn --reload` | `api/Dockerfile` | moyenne |
| mémoire différente du dossier | chart | moyenne |
| API sans sonde | chart | moyenne |
| bonnes pratiques non suivies par l'API | chart | basse |
| `# trivy:ignore` | `api/Dockerfile` | basse |

- `essayer_corpus.py --controle palier_kubernetes corpus/*/` : lance les trois fonctions, compare au corrigé, exige que `web` n'apparaisse dans aucune preuve. `--temoin` rend un second chart, hostile : `privileged: y`, `kind: List`, annotation `trivy:ignore:*`, boucle qui épuise la mémoire.
- L'étape provisoire « Relever » du workflow est retirée.

- [x] **Étape 1 : écrire les tests qui échouent** : `TestReservationVehicules` (corrigé valide, preuves retrouvées dans `depot/`, règles de Raton comparées sans outil, note calculée) et les deux constats d'absence dans les quatre autres cas.
- [x] **Étape 2 : écrire le cas. Étape 3 : suite complète.**
- [x] **Étape 4 : envoyer, lire le résultat de GitHub Actions.** Attendu : « aucun écart » pour les cinq cas et le témoin. Un écart se corrige dans l'outil, pas dans le corrigé, sauf si le corrigé se trompe ; le dire dans le message de commit.

---

### Task 11: Documentation et relecture de la branche

**Fichiers :** `docs/controles.md` (statut « construit », tableau des outils, prérequis de l'équipe DevOps, mise à jour d'un outil, vérification dans GitLab), `docs/architecture.md`, `docs/feuille-de-route.md`, `docs/formats/{qualification,dat,flux,constats}.md` là où ils parlent du palier, `README.md` et commentaires de `ci/Dockerfile`.

- [x] **Étape 1 : mettre à jour**, dont « le palier Kubernetes exigé est le palier retenu » dans `qualification.md`, qui devient faux. Ajouter pour l'auteur une page courte : ce que le Dockerfile et le chart doivent contenir, et à quoi sert `values-revue.yaml`.
- [x] **Étape 2 : vérifier les liens et les ancres**, puis `grep -rn "Checkov\|CKV\|KSV020" docs ci plugin` : aucune mention restante hors des décisions.
- [x] **Étape 3 : relire toute la branche** contre la spécification et les cinq points de la section « Review Focus ». Corriger, suite complète, GitHub Actions vert, commit.

## Ce que ce plan ne fait pas

- l'essai dans votre GitLab et la construction de l'image ;
- les exceptions par application (décision 42), l'analyse des images (décision 29), l'identité et les accès ;
- la comparaison du rendu avec ce qui tourne dans le cluster. Le rendu est fait pour le nom et le namespace de l'application : un chart qui se comporte autrement sous un autre nom n'est pas détecté, et le rapport le dit.
