# Contrôles déterministes et outillage

Statut : **proposé** le 2026-11-13. Décisions 1 à 7, 9 et 10 validées le 2026-12-01, la 3 avec un délai de carence réglable ; décisions 8 et 11 à 16 validées le 2026-12-03, les 17 et 18 (Renovate pour les mises à jour de l'outillage, limité à JFrog) le 2026-12-04, la 19 (ne pas refaire ce qu'un outil fait déjà) la 20 (une extension pour ce que l'outil ne couvre pas) et la 21 (la préparation joint aussi GitLab) le 2026-12-05. Contrôle de la chaîne d'approvisionnement proposé le 2026-12-07 : décisions 22 et 23 tranchées, 24 et 25 à valider ; sa première partie, l'analyse sans réseau, est construite le 2026-12-11. Décisions 26 (pas de phase registre) et 27 (osv-scanner limité aux paquets malveillants) tranchées le 2026-12-16 ; osv-scanner, sa deuxième partie, est construit le même jour. Décision 28 (âge maximal de la base d'OSV) validée le 2026-12-24. Analyse statique du code : décisions 29 et 30 tranchées le 2026-12-25, 31 à 35 le 2026-12-26 ; construite le même jour. Palier Kubernetes : décisions 36 à 42 tranchées le 2026-12-27 ; construit le même jour.

Les contrôles déterministes sont confiés à des outils : secrets, chaîne d'approvisionnement, analyse statique du code (SAST), identité et accès, palier Kubernetes. Lancés deux fois sur le même commit, ils donnent les mêmes constats. Ils produisent les preuves auditables de la revue ; les agents relecteurs viennent ensuite et couvrent ce que les outils ne voient pas (voir les [principes](feuille-de-route.md#principes-directeurs)).

Ce document décrit l'outillage commun : où le pipeline tourne, l'image, le réseau, la conversion des sorties d'outils en rapports. Il décrit aussi les contrôles outillés : celui des **secrets**, les deux premières parties de celui de la **chaîne d'approvisionnement**, l'**analyse statique du code** et le **palier Kubernetes**. Reste celui de l'**identité et des accès**.

Il s'appuie sur les réponses de l'équipe DevOps du 2026-11-13 :

1. un runner GitLab dédié, dans Kubernetes ;
2. GitLab Premium et JFrog Enterprise, mais pas d'outil de sécurité : Raton apporte les siens, Trivy au moins ;
3. JFrog sert de miroir pour les paquets, les images et les téléchargements ;
4. une phase de préparation télécharge les bases des outils, puis l'analyse tourne sans réseau ;
5. des applications en Python (FastAPI) et en JavaScript ou TypeScript (Next.js) ;
6. Keycloak en OIDC, avec un proxy d'authentification (oauth2-proxy) devant l'application ;
7. des secrets fournis par variables d'environnement, à défaut par fichiers ;
8. l'auteur arrive avec son Dockerfile et son chart Helm ;
9. des rapports d'outils jamais retouchés ;
10. des rapports rangés dans le dépôt de l'équipe DevOps, à côté de la fiche.

## Vocabulaire

- **Convertisseur** : la partie de `controles.py` propre à un outil. Elle lit la sortie de l'outil et la traduit en rapport Raton : catégorie, sévérité et confiance de chaque constat, preuves masquées et vérifiables, périmètre couvert. Les documents antérieurs disaient « adaptateur ».
- **Neutraliser** un fichier ou un marqueur qui demande à un outil d'ignorer un résultat, c'est faire que l'outil n'en tienne pas compte. Raton passe l'option de l'outil qui le fait, quand elle existe. Sinon, il retire le fichier de la copie du dépôt que l'outil analyse. Le dépôt de l'auteur n'est jamais modifié : la revue n'écrit rien dans ce qu'elle relit.

## Ce que l'outillage doit garantir

- **Reproductible.** L'image est épinglée par digest : les outils qu'elle contient ne changent plus. Chaque outil y entre à une version épinglée. Les bases de vulnérabilités sont datées, et leur empreinte figure dans le manifeste de l'exécution.
- **Rien du dépôt ne s'exécute.** Les outils lisent les fichiers ; ils ne construisent pas l'application et n'installent pas ses dépendances. Pendant l'analyse, le job ne joint que GitLab.
- **L'auteur ne règle pas les outils.** Ils ne lisent jamais la configuration du dépôt, et Raton neutralise les fichiers et les marqueurs par lesquels le dépôt leur demanderait d'ignorer un résultat. Leur présence est elle-même un constat.
- **Raton ne refait pas ce qu'un outil fait déjà.** Il passe l'option de l'outil plutôt que de réécrire la fonction, et n'ajoute de règle que pour ce que les règles de l'outil ne couvrent pas (décisions 19 et 20).
- **Un échec ne passe jamais pour une absence de constat.** Chaque contrôle a un statut dans le manifeste : fait, en échec ou pas encore outillé.
- **Aucun secret ne sort du job.** Rapports et sorties conservées masquent les valeurs.
- **Les rapports restent bruts.** Ni un LLM ni un humain ne les retouche : ce sont des preuves. Écarter un faux positif est une décision de l'équipe DevOps, enregistrée à part. C'est le registre des décisions reporté avec le [format des constats](formats/constats.md#reporté).

## Vue d'ensemble

```mermaid
flowchart LR
  E(("DevOps"))
  INFRA[("Dépôt de l'équipe DevOps<br/>fiche de qualification")]
  APP[("Dépôt de l'application<br/>au commit SHA")]
  JF[("JFrog<br/>miroir")]

  subgraph PREP ["Runner raton-preparation · réseau : JFrog, GitLab pour l'artefact"]
    P["Préparation<br/>bases de vulnérabilités"]
  end
  subgraph ANA ["Runner raton-analyse · réseau : GitLab seulement"]
    A["Analyse<br/>controles.py analyser"]
  end

  BASES[/"bases/<br/>inventaire et empreintes"/]
  REV[/"revue/application/commit/<br/>execution.yaml, rapports/, brut/"/]

  E -->|"lance : application, projet, commit, fiche"| INFRA
  INFRA -->|"pipeline"| P
  JF --> P
  P --> BASES
  BASES --> A
  INFRA -->|"fiche"| A
  APP -->|"clone, historique compris"| A
  A --> REV
  REV -->|"demande de fusion, à côté de la fiche"| INFRA

  classDef humain fill:#d0ebff,stroke:#1971c2,color:#000
  class E humain
```

## Où le pipeline tourne

**Dans le dépôt de l'équipe DevOps, jamais dans celui de l'application.** Le pipeline d'un dépôt se définit dans ce dépôt : l'auteur pourrait modifier la revue de son propre code.

**Un composant GitLab CI/CD.** Raton fournit le pipeline sous forme de composant, [`templates/controles.yml`](../templates/controles.yml), publiable au catalogue CI/CD de votre GitLab. Composants et catalogue sont disponibles dans tous les tiers, Premium compris. Par rapport à un simple fichier inclus, le composant apporte :

- **des versions** : chaque publication porte une étiquette sémantique ;
- **des entrées typées** : une entrée obligatoire manquante, ou une image qui n'est pas désignée par un digest, arrête le pipeline avant tout job ;
- **un catalogue** où l'équipe DevOps retrouve le composant et ses versions.

Le dépôt de l'équipe DevOps l'inclut **épinglé sur un commit**, comme le recommande GitLab, plutôt que sur une étiquette ou sur `~latest` :

```yaml
stages: [preparation, analyse]
include:
  - component: $CI_SERVER_FQDN/<groupe>/raton/controles@<SHA du commit de Raton retenu>
    inputs:
      image: jfrog.example.com/raton/outillage@sha256:…
      base_trivy: jfrog.example.com/ghcr/aquasecurity/trivy-db:2
      base_osv: https://jfrog.example.com/artifactory/osv-vulnerabilities
      registres: pypi.org files.pythonhosted.org registry.npmjs.org registry.yarnpkg.com jfrog.example.com
```

`base_osv` est l'adresse du dépôt générique distant de JFrog qui reproduit `https://osv-vulnerabilities.storage.googleapis.com` (voir [osv-scanner](#osv-scanner--paquets-malveillants-connus)). Elle n'a pas de valeur par défaut : une adresse `https://` sans identifiants, insérée dans la commande du job, que son expression limite à un hôte et à des segments de chemin sans `..`.

`age_base_osv` est l'âge, en jours, au-delà duquel la recherche de paquets malveillants échoue : 7 par défaut, de 1 à 365 (voir [Fraîcheur de la base](#osv-scanner--paquets-malveillants-connus)).

`registres` est la liste des registres de paquets admis, publics comme privés : des noms d'hôtes en minuscules, séparés par une espace. Une dépendance prise ailleurs est un constat (voir [Règles de Raton](#règles-de-raton--ce-que-trivy-ne-vérifie-pas)). L'entrée est facultative : par défaut, PyPI, npm, Yarn et `jfrog.example.com`, à remplacer par l'hôte JFrog de l'entreprise. Son expression ne laisse passer que des noms d'hôtes, et `controles.py` les vérifie encore un par un. Elle est écrite dans la commande du job, pas dans une variable : une variable passée au lancement du pipeline remplacerait celle du job, et avec elle la liste de l'équipe DevOps.

Si le dépôt `base_osv` n'est pas lisible anonymement, l'équipe DevOps range un jeton de JFrog, en lecture seule sur ce dépôt, dans la variable **masquée et protégée** `RATON_JETON_JFROG` du projet de revue. Seul `controles.py telecharger-osv` la lit ; les outils de l'analyse ne reçoivent aucune variable du job.

On lance ensuite une revue avec quatre variables : le code de l'application, le chemin de son dépôt dans GitLab, le commit soumis et le chemin de la fiche validée.

Pour publier le composant :

1. importer Raton dans votre GitLab ;
2. marquer le projet comme projet du catalogue (Paramètres > Général) ;
3. ajouter un job de publication avec le mot-clé `release`, déclenché par une étiquette de version.

Le composant doit rester à la racine, dans `templates/`.

**Deux runners dédiés dans Kubernetes**, un par phase, chacun avec son namespace de jobs :

| Runner | Voit | Réseau des jobs | Pourquoi |
|---|---|---|---|
| `raton-preparation` | aucun dépôt cloné | JFrog ; GitLab pour déposer l'artefact | télécharger les bases des outils, sans cloner le code |
| `raton-analyse` | le dépôt de l'application, la fiche | GitLab seulement | cloner le dépôt et déposer les artefacts |

Un outil compromis dans la phase d'analyse ne peut donc rien envoyer ailleurs que dans GitLab. Le code des applications métier peut être confidentiel ; c'est la raison de cette séparation. La préparation joint aussi GitLab, pour y déposer ses bases : c'est un risque accepté (décision 21).

**Une installation du chart Helm `gitlab-runner` par runner.** C'est la pratique habituelle de l'équipe DevOps, et c'est la bonne : le chart enregistre un runner par installation, avec un jeton et un gabarit `[[runners]]`.

- Deux installations font deux runners, chacun avec son jeton, son namespace de jobs, ses droits et son réseau. L'un ne peut pas servir à l'autre, et une erreur de configuration sur l'un ne touche pas l'autre.
- Les gestionnaires des deux runners tournent dans `raton-runners` ; les jobs, dans `raton-preparation` et `raton-analyse`. Le chart crée le Role du gestionnaire dans le namespace des jobs, et nulle part ailleurs. Ce Role est restreint par `rbac.rules` aux droits que l'exécuteur Kubernetes utilise, d'après la documentation du chart. Sans elles, le chart donnerait tous les droits du groupe d'API principal : lire et modifier tout Secret et tout ConfigMap du namespace. À revoir à chaque mise à jour du runner.
- Les étiquettes, le verrouillage sur le projet de revue et la restriction aux branches protégées se règlent dans GitLab, à la création du runner. Le jeton (`glrt-…`) va ensuite dans un secret.

Fichiers :

- [`ci/runners/preparation.values.yaml`](../ci/runners/preparation.values.yaml) et [`ci/runners/analyse.values.yaml`](../ci/runners/analyse.values.yaml) : les valeurs du chart. Seule l'image d'outillage, désignée par son digest, est autorisée. Aucun conteneur n'est privilégié ni ne peut élever ses privilèges, et toutes les capacités Linux sont retirées. Les jobs tournent sous l'utilisateur 10001.
- [`ci/runners/namespaces.yaml`](../ci/runners/namespaces.yaml) : les trois namespaces, et le compte de service des jobs, sans droit sur l'API Kubernetes et sans jeton monté.
- [`ci/runners/politiques-reseau.yaml`](../ci/runners/politiques-reseau.yaml) : tout est refusé, puis chaque namespace reçoit le DNS du cluster et ses seules destinations, filtrées par leur nom avec Cilium.
  - Les gestionnaires joignent GitLab et l'API Kubernetes.
  - Les jobs de préparation joignent JFrog, et GitLab : le conteneur d'aide y dépose les bases en artefact (décision 21).
  - Les jobs d'analyse joignent GitLab : le conteneur d'aide du runner y clone le dépôt et y dépose les artefacts, et il partage le réseau du pod du job.

### Créer un runner ou réutiliser un runner existant

Un runner exécute tout job qu'on lui confie, avec son réseau, ses droits et ce qu'il garde d'un job à l'autre. La question à se poser : **un job malveillant sur ce runner pourrait-il nuire aux autres jobs qu'il sert ?** La documentation de sécurité de GitLab le rappelle : toute personne qui a le rôle Developer sur un projet peut compromettre l'environnement des runners de ce projet.

Créer un runner séparé quand les jobs diffèrent par :

- **la confiance** : un job qui manipule du code non fiable ne partage pas son runner avec des jobs de déploiement ou porteurs de secrets. GitLab conseille des runners dédiés aux jobs sensibles, restreints aux branches protégées ;
- **le réseau** : avec Kubernetes, un runner a un namespace de jobs, donc une politique réseau. Deux besoins de sortie différents font deux runners : c'est le cas de la préparation (JFrog) et de l'analyse (GitLab) ;
- **les privilèges** : un job qui demande le mode privilégié, pour construire des images avec Docker-in-Docker par exemple, a son propre runner, et seulement sur des branches protégées ;
- **l'environnement** : une autre architecture, un GPU, des nœuds dédiés ;
- **l'équipe qui en répond**, quand l'exploitation, le budget ou les quotas diffèrent.

Réutiliser un runner existant quand seuls changent :

- **l'image** : elle se choisit par job, pas par runner, dans la limite de `allowed_images` ;
- **les ressources** : avec l'exécuteur Kubernetes, un job ajuste son processeur et sa mémoire par des variables (`KUBERNETES_CPU_REQUEST`, `KUBERNETES_MEMORY_LIMIT`…), sans dépasser les plafonds `*_overwrite_max_allowed` fixés par l'équipe DevOps. Sans plafond, ces variables sont ignorées ;
- **les projets**, s'ils ont le même niveau de confiance : un runner de groupe les sert tous, plutôt qu'un runner par projet à entretenir.

Pour tout runner :

- des étiquettes, et « Run untagged jobs » décoché : un job n'y arrive que s'il le demande ;
- la portée la plus étroite : projet, verrouillé, plutôt que groupe ; groupe plutôt qu'instance ;
- une durée maximale de job ;
- pas de cache partagé entre des projets de confiance différente. L'exécuteur Kubernetes crée un pod par job : rien d'autre ne passe d'un job au suivant.

Pour Raton, les deux runners ne servent que le projet de revue, verrouillés sur lui ; ils ne servent à aucun autre pipeline, et aucun autre runner ne sert la revue.

### Accès au dépôt de l'application : `CI_JOB_TOKEN`

Le job d'analyse clone le dépôt de l'application avec son jeton de job :

- **Durée de vie.** GitLab le crée au démarrage du job, sous le nom `CI_JOB_TOKEN`, et le révoque à la fin du job. Au format JWT, il expire de lui-même à la fin du délai maximal du job, plus cinq minutes. Rien n'est à stocker, rien n'est à faire tourner.
- **Droits.** Il a les droits de la personne qui a lancé le pipeline : le membre de l'équipe DevOps qui lance la revue, ou le propriétaire d'un pipeline planifié. Ces droits sont restreints à une partie de GitLab : le clone, et certaines API (paquets, artefacts…). Si cette personne ne peut pas lire le dépôt de l'application, le clone échoue.
- **Liste d'autorisation.** C'est le projet visé qui décide quels projets peuvent utiliser leur jeton de job chez lui. Par défaut, un projet n'autorise que lui-même. Chaque projet d'application doit donc ajouter le projet de revue à sa liste (Paramètres > CI/CD > Autorisations du jeton de job), ce qui demande le rôle Maintainer. On peut ajouter un groupe entier plutôt qu'un projet. L'API permet de le faire au moment où l'application est soumise.
- **Usage.** `https://gitlab-ci-token:${CI_JOB_TOKEN}@gitlab.example.com/<groupe>/<projet>.git`, que le composant retire de la configuration du clone aussitôt après.

L'autre solution serait un jeton de déploiement de groupe en lecture seule. Il évite de toucher chaque projet, mais c'est un secret durable, rangé dans les variables du projet de revue et présent dans chaque job. Le jeton de job reste préférable.

## Les phases

### Préparation

Le job ne clone aucun dépôt (`GIT_STRATEGY: none`). Il télécharge les bases des outils par JFrog : la base de vulnérabilités de Trivy, et celles d'OSV pour osv-scanner, avec `controles.py telecharger-osv` (voir [osv-scanner](#osv-scanner--paquets-malveillants-connus)). Il en dresse ensuite l'inventaire, avec une empreinte par fichier et la date de mise à jour de la base. L'analyse reçoit ces bases comme artefact.

**Taille de l'artefact.** Les bases d'OSV pesaient 263 Mo le 2026-12-16 (npm 225 Mo, PyPI 39 Mo), des archives zip qui ne se compressent plus ; la base de Trivy s'y ajoute. La taille maximale des artefacts de l'instance GitLab (100 Mo par défaut sur une instance autogérée) doit être relevée pour le projet de revue.

**Dépôt de l'artefact.** Avec l'exécuteur Kubernetes, c'est le conteneur d'aide, dans le pod du job, qui téléverse l'artefact vers GitLab : le réseau de `raton-preparation` comprend donc GitLab (décision 21). Le job ne clone rien, mais son jeton de job a les droits de celui de l'analyse : un outil compromis pendant la préparation pourrait lire le dépôt de l'application et le faire sortir par JFrog. La préparation n'exécute que les outils de l'image, sur des bases venues de JFrog ; ce risque est accepté.

La base de Trivy sert au contrôle de la chaîne d'approvisionnement : l'analyse la passe à Trivy (`--cache-dir <bases>/trivy`), qui ne la met pas à jour. Sans elle, Trivy est en échec, et le job aussi. Comment la base arrive dans JFrog : voir [Bases de Trivy dans JFrog](#bases-de-trivy-dans-jfrog).

### Analyse

Le job clone le dépôt de l'application, avec tout son historique, sans hook ni sous-module, puis se place sur le commit soumis. Le jeton qui a servi au clone est aussitôt retiré de la configuration du dépôt. Puis `controles.py analyser` :

1. vérifie que le dépôt est bien au commit soumis, en lisant `.git` ;
2. lit la fiche : elle doit être validée, et c'est elle qui donne les contrôles à exécuter ;
3. lance les outils de chaque contrôle, convertit leurs sorties en rapports, valide les rapports et vérifie leurs preuves contre le dépôt ;
4. écrit le résultat :

```
revue/<application>/<commit>/
  execution.yaml                                manifeste : fiche, image, bases, registres admis, statut de chaque contrôle
  sbom.cdx.json                                 SBOM CycloneDX des dépendances, tiré de la sortie de Trivy
  rapports/secrets-betterleaks.yaml             un rapport par contrôle et par outil
  rapports/chaine_approvisionnement-trivy.yaml
  rapports/chaine_approvisionnement-raton.yaml
  rapports/chaine_approvisionnement-osv-scanner.yaml
  rapports/sast-opengrep.yaml
  rapports/palier_kubernetes-trivy.yaml
  rapports/palier_kubernetes-hadolint.yaml
  rapports/palier_kubernetes-raton.yaml
  brut/betterleaks-arbre.json                   sorties des outils, valeurs secrètes masquées
  brut/betterleaks-historique.json
  brut/trivy.json
  brut/osv-scanner.json
  brut/opengrep.json
  brut/trivy-reglages.json
  brut/hadolint.json
```

Le job échoue si un contrôle n'a pas pu tourner, ou si une preuve d'un rapport est réfutée : ce serait un défaut de Raton. Il n'échoue pas parce qu'il y a des constats : c'est la synthèse qui en tire un avis. Les artefacts sont conservés dans tous les cas.

**Archivage.** L'équipe DevOps verse ce répertoire dans son dépôt, à côté de la fiche, par une demande de fusion. L'automatisation de cette étape est reportée : elle demande un jeton en écriture, à tenir hors du job d'analyse.

### Image de base, mise de côté

Les failles de l'image de base (le `FROM` du Dockerfile de l'application) ne se voient qu'en la téléchargeant, ce que l'analyse, sans réseau, ne peut pas faire. Cette étape est mise de côté le 2026-12-25, sans choix d'approche (décision 29). D'ici là, le rapport des règles de Raton déclare l'image de base non vérifiée.

L'idée de départ était un troisième job, après l'analyse, qui ne recevrait que les références des images, jamais le code. Elle ne tient pas telle quelle : `needs:artifacts` transmet tous les artefacts d'un job ou aucun, et ce job, relié à JFrog, recevrait donc aussi les rapports, qui citent des extraits du code. Deux approches restent possibles :

- **Une liste d'images admises, tenue par l'équipe DevOps**, comme celle des registres. La préparation analyse ces images avant de voir l'application ; l'analyse lit le `FROM` et reprend le résultat de l'image ; une image hors de la liste est un constat. Aucun job de plus, et rien de l'application ne va vers JFrog, mais la liste est à tenir à jour et une image hors liste n'est pas analysée.
- **N'importe quelle image de l'auteur.** Un job à part lit les `FROM` et ne dépose que les références, contraintes par un schéma ; un autre tire les images de JFrog et les analyse. Pas de liste à tenir, mais deux jobs de plus, et l'auteur choisit ce que télécharge un job relié à JFrog et à GitLab (la question de la décision 21). Une image piégée mais sans faille connue passerait sans alerte.

La décision 2 prévoyait aussi d'interroger JFrog sur les paquets : existent-ils, depuis quand, sont-ils populaires ? Ce filtrage est fait par les processus de l'entreprise, hors de Raton (décision 26).

## L'image d'outillage

| Outil | Version | Sert à | Depuis |
|---|---|---|---|
| Betterleaks | 1.10.1 | secrets dans l'arbre et l'historique git | ce contrôle |
| Trivy | 0.76.1 | base de vulnérabilités, failles connues des dépendances et SBOM ; réglages du Dockerfile et du chart | la préparation ; chaîne d'approvisionnement ; palier Kubernetes |
| osv-scanner | 2.7.1 | paquets malveillants connus (base OSV, signalements de l'OpenSSF) ; ses failles sont écartées, Trivy les donne déjà (décision 27) | chaîne d'approvisionnement, partie 2 |
| Opengrep | 2.1.0 | failles du code de l'application et secrets en valeur par défaut, avec des règles publiées et celles de Raton ; plus tard, identité et accès | SAST |
| Helm | 4.3.3 | rendu du chart, sans réseau ni cluster | palier Kubernetes |
| hadolint | 2.16.1 | instructions du Dockerfile, commandes `RUN` comprises | palier Kubernetes |
| Python 3.13, git | image de base épinglée | scripts et règles de Raton, clone et historique | ce contrôle |

**Un outil n'entre dans l'image qu'avec son convertisseur, ses tests et un cas du corpus.** Trivy y était entré avant, pour la seule phase de préparation ; il a désormais les siens.

**Le manifeste des outils**, [`ci/outils.toml`](../ci/outils.toml), est la seule source des versions des outils. Pour chaque outil, il donne :

- le dépôt GitHub où l'outil publie ses versions ;
- l'étiquette exacte de la version, « v » compris ;
- l'adresse de téléchargement, par architecture.

Helm fait exception : il ne publie pas ses exécutables sur GitHub, mais sur `https://get.helm.sh`. Le manifeste ne lui donne pas de dépôt GitHub, et il arrive par un second dépôt de JFrog.

Il ne donne pas de somme : l'équipe DevOps fait confiance à JFrog, d'où viennent les archives (décision 18).

**Construction** ([`ci/Dockerfile`](../ci/Dockerfile)) :

- [`ci/telecharger.py`](../ci/telecharger.py) lit le manifeste, télécharge l'archive par JFrog et n'en extrait que l'exécutable, s'il s'agit d'un fichier ordinaire. Un outil publié en exécutable seul, sans archive (osv-scanner), est écrit tel quel, à la même taille maximale, s'il commence bien comme un exécutable Linux (en-tête ELF) : une page de connexion servie à sa place est refusée. Un téléchargement plus court que la taille annoncée (`Content-Length`) l'est aussi. La somme du fichier reçu est écrite dans le journal de construction. Faute de somme, l'adresse est le garde-fou : elle doit commencer par le miroir de JFrog, passé explicitement, puis par le dossier de l'outil que Renovate suit (`{miroir}/{depot}/`), ou, pour Helm, porter la version dans le nom de l'archive.
- Les dépendances Python sont installées avec leurs sommes, en roues seulement, sans aucun paquet source à construire. Elles sont épinglées dans [`ci/requirements-image.in`](../ci/requirements-image.in), et pip-compile en tire [`ci/requirements-image.txt`](../ci/requirements-image.txt), avec les sommes de chaque fichier.
- Tout passe par JFrog : l'image de base, les archives des outils, les paquets Python et Debian. Les adresses par défaut du Dockerfile sont celles de JFrog.
- Les règles publiées d'Opengrep sont prises et triées dans une étape à part, dont seul le fichier trié passe dans l'image. Puis Opengrep teste les règles de Raton sur leurs exemples et charge les règles publiées : la construction s'arrête au premier écart.
- Les scripts, les schémas et les règles de Raton appartiennent à root, en lecture seule pour l'utilisateur des jobs.
- **Les jobs tournent sous l'UID 10001**, réglable à la construction (`UID_RATON`).
  - Sans espace de noms utilisateur, l'UID d'un conteneur est aussi celui du nœud, et les UID bas comme 1001 y désignent souvent de vrais comptes ou d'autres images.
  - Trivy (KSV-0020) signale tout UID jusqu'à 10000 : le palier Kubernetes de Raton le reprocherait à sa propre image.
  - Le changer impose de changer aussi `run_as_user` dans les valeurs des runners ; un test vérifie que les deux concordent.

### Mettre à jour un outil

Un outil de sécurité est une dépendance comme une autre. En mars 2026, la chaîne de publication de Trivy a été compromise : un binaire 0.69.4 piégé est resté disponible environ trois heures, des images 0.69.5 et 0.69.6 ont été publiées sur Docker Hub, et les tags de l'action GitHub `trivy-action` ont été réécrits ([CVE-2026-33634](https://osv.dev/vulnerability/GHSA-69fq-xp46-6x23)). D'où cette procédure :

**Renovate tient les versions à jour**, avec la configuration [`renovate.json`](../renovate.json). Il ne lit que `ci/` : le corpus contient des applications d'exemple, qui ne doivent pas être mises à jour. Il ne joint que GitLab et JFrog : tout ce qu'il propose doit d'abord être arrivé dans JFrog.

| Fichier | Ce que Renovate met à jour | Où il lit les versions | Date retenue pour le délai |
|---|---|---|---|
| `ci/outils.toml` | la version de chaque outil | les dossiers de versions du dépôt générique de JFrog qui reprend les chemins de GitHub ; pour Helm, les archives du dépôt qui reprend `get.helm.sh` | l'arrivée de la version dans JFrog |
| `ci/requirements-image.in`, puis `.txt` | les versions, puis les sommes avec pip-compile | le dépôt PyPI de JFrog | la publication sur PyPI (`upload-time`) |
| `ci/Dockerfile` | l'étiquette et le digest de l'image de base | le dépôt Docker de JFrog | aucune : accord humain |

1. **Le délai de carence** est de 14 jours (`minimumReleaseAge`). Avant, Renovate n'ouvre aucune demande de fusion (`internalChecksFilter: strict`). Une version dont il ne connaît pas la date n'est pas proposée (`minimumReleaseAgeBehaviour: timestamp-required`). Pour changer le délai, on change cette valeur ; une règle `packageRules` peut aussi le régler pour une seule dépendance. Ce délai laisse le temps de découvrir une publication piégée : Trivy 0.76.1 a ainsi été préféré à 0.76.2, publié le 2026-11-05.
   - **Outils** : le délai court depuis la date du dossier de la version dans JFrog, c'est-à-dire son arrivée. Elle est postérieure à la publication : le délai réel est au moins de 14 jours.
   - **Python** : il court depuis la publication sur PyPI, que JFrog transmet si la génération des métadonnées `upload-time` est activée sur le dépôt.
   - **Image de base** : par JFrog, Renovate ne connaît pas la date de publication, qu'il ne lit que sur Docker Hub. La mise à jour n'est ouverte qu'après un accord dans le tableau de bord de Renovate : vérifier d'abord que la version a passé le délai.
2. **Ce qui accompagne la version** change dans la même demande de fusion :
   - pour Python, Renovate relance pip-compile avec la commande inscrite en tête de `requirements-image.txt`. pip-compile relève les sommes dans l'index de JFrog ; c'est un gestionnaire intégré à Renovate, pas une commande du dépôt. Un paquet nouveau tiré par une mise à jour apparaît dans `requirements-image.txt` sans être passé par le délai : l'épingler dans `requirements-image.in` ;
   - pour l'image de base, le digest suit l'étiquette ;
   - pour un outil, rien d'autre que la version : pas de somme à recalculer. Exception, les quatre outils que GitHub Actions lance : changer aussi leur somme, que Renovate ne lit pas. Tant que ce n'est pas fait, le test échoue sur GitHub ;
     - `OPENGREP_SHA256` dans [`regles-opengrep.yml`](../.github/workflows/regles-opengrep.yml) ;
     - `HELM_SHA256`, `TRIVY_SHA256` et `HADOLINT_SHA256` dans [`palier-kubernetes.yml`](../.github/workflows/palier-kubernetes.yml) ;
   - pour Trivy, ses règles changent avec sa version. Une règle nouvelle sort en constat bas, `trivy:regle-inconnue`, tant qu'elle n'est pas rangée sous une exigence dans [`convertisseur_trivy_config.py`](../plugin/scripts/convertisseur_trivy_config.py).
3. **Une version majeure attend un accord** dans le tableau de bord de Renovate : elle change souvent les options, les règles ou la sortie de l'outil, et le convertisseur est à revoir avant. C'est le cas de Betterleaks 2.
4. **L'équipe DevOps relit la demande de fusion** :
   - lancer les tests et repasser le corpus avec la nouvelle image : un changement de version d'outil ne doit pas faire perdre de détection (voir la [boucle de mesure](architecture.md#1-un-même-pipeline-deux-usages)).
5. **Publier l'image** dans JFrog, puis changer son digest dans l'entrée `image` du composant, dans le dépôt de l'équipe DevOps.

Ce que Renovate demande à l'équipe DevOps :

- **un Renovate auto-hébergé** sur votre GitLab, par exemple dans un pipeline planifié, avec **l'image `-full`** tirée par JFrog. L'image par défaut installe ses outils (Python, pip-tools…) à l'exécution, depuis Internet ; l'image `-full` les contient déjà ;
- **les identifiants de JFrog** dans sa configuration globale (`hostRules`), si les dépôts ne sont pas lisibles anonymement ;
- **dans JFrog** :
  - un dépôt générique où chaque version d'outil arrive sous les chemins de GitHub : `<dépôt GitHub>/releases/download/<étiquette>/<archive>`, avec les archives des deux architectures. Renovate liste le dossier `releases/download/` de chaque outil : une version n'existe pour lui qu'une fois son dossier créé dans JFrog. Avec un dépôt distant vers github.com, ce dossier n'apparaît qu'une fois l'archive téléchargée une première fois. Puisque la construction fait confiance à JFrog, c'est à cette arrivée que l'éditeur se vérifie, si le processus le permet : fichier de sommes publié et sa signature (cosign, pour Trivy) ;
  - un second dépôt générique, distant, vers `https://get.helm.sh`, pour Helm ;
  - un dépôt PyPI distant avec la génération des métadonnées `upload-time` activée ;
  - un dépôt Docker distant vers Docker Hub, qui liste les étiquettes ;
- **remplacer `jfrog.example.com`** et les noms de dépôts dans `renovate.json`, `ci/Dockerfile` et `ci/requirements-image.in`.

Une version que Renovate ne trouve pas dans JFrog, ou dont il ne connaît pas la date, n'est pas proposée : rien ne contourne le délai. Le risque est inverse : un outil qui vieillit sans que personne le voie. Le tableau de bord de Renovate montre les dépendances en attente et les recherches en échec ; il faut le consulter.

Renovate sait aussi mettre à jour l'inclusion du composant dans le dépôt de l'équipe DevOps, mais seulement si elle désigne une version (`@1.2.0`) et non un commit. Garder le SHA (décision 11), ou passer à une étiquette de version protégée pour que Renovate la suive, reste au choix de l'équipe DevOps.

Le premier `requirements-image.txt` a été écrit à la main au format de pip-compile, avec les sommes relevées sur PyPI le 2026-11-13 ; la première exécution de pip-compile le complétera.

### Mettre à jour les règles publiées

Le dépôt des règles d'Opengrep ne publie pas de version : Raton l'épingle à un commit, dans `[regles.opengrep]` de `ci/outils.toml`, et Renovate ne le suit pas. Il n'a pas changé depuis le 2025-01-26. S'il reprend :

1. lire les différences entre les deux commits sur GitHub, et choisir un commit qui a passé le délai de carence ;
2. changer `commit`, puis `nombre`, le nombre de règles gardées. Le tri refuse un autre nombre et affiche celui qu'il trouve : une archive tronquée ou un changement de format ne passe donc pas sans bruit ;
3. envoyer : GitHub Actions trie les règles, les fait charger par Opengrep et relit le corpus. Un constat en trop s'examine avant de construire l'image ;
4. vérifier que l'archive arrive par JFrog, sous `<dépôt GitHub>/archive/<commit>.tar.gz`.

### Betterleaks plutôt que gitleaks

Betterleaks est le successeur de gitleaks, par son auteur, sous licence MIT. gitleaks ne reçoit plus que des correctifs de sécurité.

- **Version 1.10.1**, publiée le 2026-11-12, stable, au-delà du délai de carence. Elle garde les options, le format de règles et la sortie JSON de gitleaks : le convertisseur n'a presque pas changé.
- **Plus sûre par défaut que gitleaks** : elle ne lit la configuration du dépôt analysé qu'avec l'option `--unsafe-auto-load-config`, et ne valide pas les secrets auprès des fournisseurs sans l'option `--validation`. Raton ne passe ni l'une ni l'autre. Il lui passe par `--config` son extension, qui garde la configuration par défaut et y ajoute une règle (décision 20).
- **Elle lit davantage de fichiers d'exceptions** : `.betterleaksignore`, ou à défaut `.gitleaksignore`, ainsi que les marqueurs `betterleaks:allow` et `gitleaks:allow`. Raton retire les fichiers de la copie analysée ; l'option `--ignore-gitleaks-allow` fait ignorer les deux marqueurs.
- **La version 2 est en préparation** (versions candidates en novembre 2026), avec des changements cassants :
  - une nouvelle sortie JSON ;
  - un format de règles où les listes d'exceptions deviennent des expressions et `secretGroup` devient `valueGroup` ;
  - des options renommées ;
  - plus aucun fichier de configuration chargé automatiquement.

  Passer en version 2 demandera de réécrire le convertisseur et l'extension. Renovate proposera la 2.0.0 une fois le délai de carence passé ; comme toute version majeure, elle attendra un accord, puis la mesure sur le corpus.

## Les demandes d'ignorer de l'auteur

Chaque outil sait lire, dans le dépôt qu'il analyse, des fichiers ou des marqueurs qui lui demandent d'ignorer des résultats. Une IA qui fait taire un outil plutôt que de corriger le problème, ou un auteur qui cache un secret, s'en servent. Raton les neutralise : l'outil n'en tient pas compte, par une de ses options quand elle existe, sinon parce que le fichier est retiré de la copie analysée.

| Outil | Ce que le dépôt peut contenir | Ce que fait Raton |
|---|---|---|
| Betterleaks | `.betterleaksignore`, ou à défaut `.gitleaksignore`, à la racine, chargé quelles que soient les options passées | les retire de la copie analysée ; l'historique est analysé sur un miroir, sans arbre de travail |
| Betterleaks | `.betterleaks.toml`, `.gitleaks.toml` à la racine | rien à retirer : Betterleaks ne les charge qu'avec l'option `--unsafe-auto-load-config`, que Raton ne passe pas |
| Betterleaks | marqueurs `betterleaks:allow`, `gitleaks:allow` | l'option `--ignore-gitleaks-allow`, dans l'arbre comme dans l'historique |
| Trivy | `trivy.yaml`, `.trivyignore`, `.trivyignore.yaml`, `trivy-secret.yaml` | Trivy les cherche dans son répertoire courant, pas dans le dossier analysé : Raton le lance depuis un répertoire vide, avec `--config ""` et `--ignorefile ""` ; `trivy-secret.yaml` ne sert qu'à l'analyse de secrets, que Raton ne lance pas |
| Trivy | marqueurs `trivy:ignore`, `tfsec:ignore` dans un Dockerfile ou dans le chart, même hors d'un commentaire | aucune option ne les désactive : Raton les défait dans la copie qu'il donne à Trivy |
| hadolint | `.hadolint.yaml`, `.hadolint.yml` | Raton passe sa propre configuration par `--config`, qui remplace celle du dépôt |
| hadolint | marqueurs `hadolint ignore=`, `hadolint global ignore=` dans un Dockerfile | l'option `--disable-ignore-pragma` |
| osv-scanner | `osv-scanner.toml`, dans chaque dossier analysé | Raton passe `--config` avec un fichier vide, qui remplace tous ceux du dépôt |
| Opengrep | `.semgrepignore`, dans chaque dossier | Raton donne un autre nom à ce fichier, tiré au hasard, par `--semgrepignore-filename` |
| Opengrep | marqueurs `nosem`, `nosemgrep`, `noopengrep` dans le code | l'option `--disable-nosem` |

Ces listes ont été vérifiées sur le code de Trivy 0.76.1, d'osv-scanner 2.7.1, d'Opengrep 2.1.0 et d'hadolint 2.16.1 (voir [Trivy : failles connues](#trivy--failles-connues), [osv-scanner](#osv-scanner--paquets-malveillants-connus), [Analyse statique du code](#analyse-statique-du-code-sast) et [Palier Kubernetes](#palier-kubernetes)).

Les outils tournent aussi avec un environnement vide : aucune variable du job ne leur parvient. Ni un jeton comme `CI_JOB_TOKEN`, ni une variable de configuration comme `BETTERLEAKS_CONFIG` ou `TRIVY_IGNOREFILE`.

Chaque demande trouvée devient un constat `injection_relecteurs`, de sévérité basse, avec la règle `raton:suppression:<outil>`. Ce qu'elle aurait caché figure dans le même rapport ; pour osv-scanner, seulement les paquets malveillants : une faille que son fichier demande d'ignorer se cherche dans le rapport de Trivy (décision 27). Un fichier vide ou réduit à des commentaires n'est pas un constat. Au-delà de vingt fichiers du même nom, le dernier constat dit combien d'autres contiennent des entrées. L'extrait cité masque le contenu des chaînes et les longues valeurs, car une liste d'exceptions peut contenir le secret qu'elle veut cacher ; rien d'une valeur masquée n'est cité. Une entrée de Betterleaks 1.x est une empreinte de gitleaks, `fichier:règle:ligne` ou `commit:fichier:règle:ligne`. Une ligne d'une autre forme n'a aucun effet, et n'est pas citée : réduite à une longue valeur, c'est peut-être le secret lui-même. Un marqueur d'Opengrep n'est cherché que dans les commentaires du code qu'il lit, et la citation s'arrête au marqueur. Un `.semgrepignore` trop court pour être cité, comme `*`, est signalé quand même, avec une preuve d'absence.

## Des sorties d'outils aux rapports

- **Un rapport par contrôle et par outil**, au [format des constats](formats/constats.md) : `rapports/<contrôle>-<outil>.yaml`. Si deux outils couvrent un même contrôle, la synthèse rapproche leurs constats.
- **Le convertisseur lit la sortie la plus complète de son outil.** Il lit SARIF quand ce format porte tout, et le JSON de l'outil sinon.
  - Pour Betterleaks, le JSON donne la valeur du secret, qu'il faut pour la masquer précisément, alors que SARIF range le commit dans des empreintes partielles.
  - Pour Trivy, il donne le paquet, sa version et la version corrigée ; pour osv-scanner, le paquet, sa version et les identifiants des signalements.
- **Les sévérités suivent une table publique**, écrite dans le convertisseur. Un outil ne donne jamais seul la sévérité `critique` : elle suppose une compromission avérée, qu'un humain constate. La confiance dépend de la précision de la règle, ou vient de l'outil quand il la donne pour chaque résultat.
- **Le périmètre est rempli par le convertisseur** : ce que l'outil a couvert, et ce qu'il ne sait pas voir.
- **Chaque rapport est validé, et ses preuves sont vérifiées** contre le dépôt avant d'être écrites (`constats.py`). Le manifeste compte les constats vérifiés, réfutés et non vérifiables.
- **Les sorties brutes sont conservées**, valeurs masquées, sans l'identité ni les messages des auteurs de commits : le commit suffit à les retrouver.

### Manifeste d'exécution

`execution.yaml` dit avec quoi la revue a été faite. Le schéma fait foi : [`execution.schema.json`](../plugin/schemas/execution.schema.json).

| Champ | Contenu |
|---|---|
| `application`, `commit`, `date` | ce qui a été relu, et quand |
| `fiche` | empreinte du fichier de la fiche et palier : un avis vaut pour une version de la fiche |
| `image` | image d'outillage, nom et digest |
| `historique` | historique complet ou clone superficiel, nombre de commits |
| `bases` | fichiers préparés, avec leur empreinte et, pour une base de vulnérabilités, sa date |
| `registres` | registres admis pour les paquets et les images, quand la fiche exige la chaîne d'approvisionnement ou le palier Kubernetes |
| `deploiement` | avec quoi le chart a été rendu : son dossier, la version de Helm, nom et empreinte du fichier de valeurs de l'équipe DevOps et de `plateforme.yaml`. Le chart n'a pas d'empreinte : le commit le fixe déjà |
| `sbom` | SBOM CycloneDX des dépendances, quand Trivy l'a produit |
| `controles` | pour chaque contrôle exigé par la fiche, une entrée par outil : outil et version, statut, rapport, sorties brutes, nombre de constats et résultat de leur vérification ; un motif s'il n'a pas été fait |

Statuts : `fait` (l'outil a tourné, son rapport est valide), `echec` (l'outil n'a pas tourné jusqu'au bout, ou son rapport est invalide), `non_outille` (la fiche exige le contrôle, aucun outil ne le réalise encore).

Exemple pour le cas [`notes-de-frais`](../corpus/notes-de-frais/). L'empreinte de la fiche est celle du corpus ; l'image, les bases et le nombre de commits sont des valeurs d'illustration :

```yaml
format: raton/execution/v0
application: notes-de-frais
commit: 4e3d3e49bc553b5ff0d6f7203f4791cf783997fb
date: 2026-12-01T10:00:00Z
fiche:
  empreinte: sha256:469759aae60912dedfc486951e64d9ebcecf10de00fddcc2fb3531351abe2c53
  palier: 3
image: jfrog.example.com/raton/outillage@sha256:2f9c4e1a7b3d5f8e0c6a9b2d4f7e1c3a5b8d0f2e4c6a8b1d3f5e7c9a2b4d6f8e
historique: { complet: true, commits: 12 }
bases:
  - { fichier: osv/osv-scalibr/PyPI/all.zip, empreinte: "sha256:3b7f1d5a9c3e7b1f5d9a3c7e1b5f9d3a7c1e5b9f3d7a1c5e9b3f7d1a5c9e3b7f", date: 2026-12-01T05:41:09Z }
  - { fichier: osv/osv-scalibr/npm/all.zip, empreinte: "sha256:6e0a4c8f2b6d0a4e8c2f6b0d4a8e2c6f0b4d8a2e6c0f4b8d2a6e0c4f8b2d6a0e", date: 2026-12-01T05:58:27Z }
  - { fichier: trivy/db/metadata.json, empreinte: "sha256:8d2e6f0a4c8b2e6f0a4c8b2e6f0a4c8b2e6f0a4c8b2e6f0a4c8b2e6f0a4c8b2e", date: 2026-12-01T06:12:34Z }
  - { fichier: trivy/db/trivy.db, empreinte: "sha256:1c5a9e3b7d1f5a9e3b7d1f5a9e3b7d1f5a9e3b7d1f5a9e3b7d1f5a9e3b7d1f5a" }
registres: [pypi.org, files.pythonhosted.org, registry.npmjs.org, registry.yarnpkg.com, jfrog.example.com]
deploiement:
  plateforme: { fichier: plateforme.yaml, empreinte: "sha256:e47b37d8a7a8d4b645bec63a7605e82b7369d5b297f822b4788cbc52b61cd578" }
sbom: sbom.cdx.json
controles:
  - controle: secrets
    outil: { nom: betterleaks, version: 1.10.1 }
    statut: fait
    rapport: rapports/secrets-betterleaks.yaml
    brut: [brut/betterleaks-arbre.json, brut/betterleaks-historique.json]
    constats: 0
    verification: { verifies: 0, refutes: 0, non_verifiables: 0 }
  - controle: chaine_approvisionnement
    outil: { nom: trivy, version: 0.76.1 }
    statut: fait
    rapport: rapports/chaine_approvisionnement-trivy.yaml
    brut: [brut/trivy.json]
    constats: 0
    verification: { verifies: 0, refutes: 0, non_verifiables: 0 }
  - controle: chaine_approvisionnement
    outil: { nom: raton, version: 0.1.0 }
    statut: fait
    rapport: rapports/chaine_approvisionnement-raton.yaml
    constats: 1
    verification: { verifies: 0, refutes: 0, non_verifiables: 1 }
  - controle: chaine_approvisionnement
    outil: { nom: osv-scanner, version: 2.7.1 }
    statut: fait
    rapport: rapports/chaine_approvisionnement-osv-scanner.yaml
    brut: [brut/osv-scanner.json]
    constats: 0
    verification: { verifies: 0, refutes: 0, non_verifiables: 0 }
  - controle: sast
    outil: { nom: opengrep, version: 2.1.0 }
    statut: fait
    rapport: rapports/sast-opengrep.yaml
    brut: [brut/opengrep.json]
    constats: 0
    verification: { verifies: 0, refutes: 0, non_verifiables: 0 }
  - { controle: identite_acces, statut: non_outille, motif: aucun outil ne réalise encore ce contrôle }
  - controle: palier_kubernetes
    outil: { nom: trivy, version: 0.76.1 }
    statut: fait
    rapport: rapports/palier_kubernetes-trivy.yaml
    constats: 0
    verification: { verifies: 0, refutes: 0, non_verifiables: 0 }
  - controle: palier_kubernetes
    outil: { nom: hadolint, version: 2.16.1 }
    statut: fait
    rapport: rapports/palier_kubernetes-hadolint.yaml
    constats: 0
    verification: { verifies: 0, refutes: 0, non_verifiables: 0 }
  - controle: palier_kubernetes
    outil: { nom: raton, version: 0.1.0 }
    statut: fait
    rapport: rapports/palier_kubernetes-raton.yaml
    constats: 2
    verification: { verifies: 0, refutes: 0, non_verifiables: 2 }
```

Les constats des règles de Raton, « lockfile absent », « aucun Dockerfile » et « aucun chart Helm », comptent comme non vérifiables : leur preuve est une absence, qui ne se relit dans aucun fichier.

## Contrôle des secrets

### Ce qui est analysé

- **L'arbre au commit relu.** Betterleaks analyse une copie du dépôt :
  - sans `.git`, sans liens symboliques ni fichiers spéciaux ;
  - sans `.betterleaksignore` ni `.gitleaksignore`, que Betterleaks lirait quelles que soient ses options.

  Les marqueurs `gitleaks:allow` et `betterleaks:allow` restent dans la copie : l'option `--ignore-gitleaks-allow` les fait ignorer.

  Un lien symbolique pourrait désigner un fichier du job ; il n'est jamais suivi.
- **L'historique jusqu'au commit relu**, sur un miroir du clone : un secret retiré du code reste lisible par toute personne qui a accès au dépôt.
- **Les règles :** celles de Betterleaks par défaut, plus une, `raton-identifiants-url`, dans l'extension [`plugin/regles/betterleaks.toml`](../plugin/regles/betterleaks.toml) que Raton passe par `--config`. Betterleaks ne charge pas la configuration du dépôt analysé. Aucune exception ne vient de l'auteur.

  `raton-identifiants-url` trouve un mot de passe dans une URL de connexion dont le schéma échappe à `generic-credential-uri` : `postgresql+asyncpg://`, `mysql+pymysql://`, `mssql://`, `oracle://`, `sftp://`, `mqtt://`… C'est la règle de Betterleaks recopiée à l'identique, filtre compris, sauf deux points. Elle accepte tout schéma. Et sa spécificité est juste en dessous : sur un schéma que Betterleaks reconnaît, il garde son propre résultat et écarte celui de Raton.

  Raton n'écrit pas de règle pour ce que Betterleaks couvre déjà. Les identifiants dans une URL (`postgresql://utilisateur:motdepasse@hôte`), fréquents dans le code produit par une IA, relèvent de sa règle `generic-credential-uri`. Elle couvre les schémas courants (web, bases, files de messages, annuaires, SSH, FTP, SMTP), et elle écarte les hôtes de documentation (`example.com`) et les valeurs d'exemple évidentes.
- **Les contenus encodés** (base64, par exemple) et **les archives** (zip, tar…), sur deux niveaux chacun. Les fichiers de plus de 10 Mo sont ignorés.

### Constats

Un secret fait un constat, quel que soit le nombre d'endroits où il figure : au commit relu d'abord, puis dans les commits de l'historique, dans la limite de 20 preuves.

| Situation | Catégorie | Sévérité | Confiance | Preuve |
|---|---|---|---|---|
| Secret au commit relu | `secret_expose` | haute | celle que Betterleaks donne au résultat : élevée pour la plupart des règles propres à un fournisseur, moyenne pour des identifiants dans une URL, faible pour les règles génériques, et abaissée par le filtre de la règle pour un fichier de test ou de documentation, ou une valeur d'exemple | `code` : lignes et extrait masqué, vérifiés contre le dépôt |
| Secret retiré du code, présent dans l'historique | `secret_expose` | haute | idem | `historique` : commit, fichier, lignes, extrait masqué |

Betterleaks 1.10 écrit cette confiance dans le champ `Attributes.confidence` de chaque résultat (`low`, `medium`, `high`). Raton la reprend telle quelle, et ne se sert d'une table des règles que si elle manque. Quand plusieurs règles trouvent le même secret, le constat prend la confiance la plus haute et nomme la règle qui la donne.
| Demande d'ignorer adressée à Betterleaks | `injection_relecteurs` | basse | élevée | `code` |

**Haute, jamais critique.** L'outil ne sait pas si le secret est celui de la production, ni s'il est encore valide : il ne l'essaie pas. L'équipe DevOps relève la sévérité si c'est le cas. Un secret de l'historique est compromis tant qu'il n'a pas été changé ; le retirer de l'historique ne suffit pas.

**Masquage.**

- La valeur est remplacée par `***` dans l'extrait. Pour une clé PEM, les lignes `BEGIN` et `END` restent lisibles : elles ne sont pas secrètes et rendent l'extrait probant.
- Quand la valeur n'apparaît pas telle quelle dans le fichier, par exemple un secret encodé en base64, Raton masque toutes les chaînes et les longues valeurs de la ligne.
- Les autres secrets trouvés sur les mêmes lignes sont masqués aussi.
- S'il ne reste rien de probant, la preuve devient une preuve d'historique au commit relu, sans extrait.
- Dernier filet : la conversion est refusée si un secret de 8 caractères ou plus figure encore dans le rapport.

**Pourquoi Betterleaks tourne sans `--redact`** (décision 8, en attente). Avec `--redact`, l'outil remplace chaque secret par `REDACTED` dans sa sortie, si bien que Raton n'en connaît plus la valeur. Or Raton en a besoin pour quatre raisons :

1. **Citer une preuve vérifiable.** La preuve d'un constat est une copie des lignes du dépôt, vérifiée contre le fichier. Raton recopie donc la ligne, qui contient le secret, et doit savoir exactement quels caractères masquer. Sans la valeur, il ne peut que deviner :
   - masquer toutes les chaînes et les longues valeurs, ce qui laisse passer un mot de passe court hors guillemets (`PASSWORD=admin123` dans un `.env`) ;
   - ou ne rien citer, ce qui rend la preuve invérifiable.
2. **Masquer les autres secrets de la ligne**, trouvés par d'autres règles.
3. **Le dernier filet.** Pour refuser un rapport où un secret subsisterait, il faut savoir ce qu'on cherche.
4. **Un constat par secret.** Reconnaître le même secret dans trois fichiers et deux commits demande de comparer les valeurs.

Ce choix n'expose rien de plus.

- Les valeurs sont déjà dans le job, puisqu'elles sont dans le clone du dépôt.
- La sortie non masquée reste dans le répertoire temporaire du job et disparaît avec lui. Seules des copies masquées sont conservées.
- Le journal du job n'affiche aucun résultat : Betterleaks n'écrit que dans son fichier de sortie.

**Périmètre déclaré non vérifié :**

- les secrets sans motif reconnaissable (mot de passe court, valeur sans préfixe) ;
- les archives imbriquées au-delà de deux niveaux ;
- la validité des secrets ;
- les secrets des dépendances et de l'image construite ;
- les branches qui ne mènent pas au commit relu ;
- l'historique antérieur au clone, si le clone est superficiel.

### Cas du corpus

Le cas [`reservation-salles`](../corpus/reservation-salles/) mesure ce contrôle. Son dépôt a un vrai historique git, que le script [`construire.py`](../corpus/reservation-salles/construire.py) reconstruit à l'identique : dates, auteur et messages fixés, git lancé sans la configuration de la machine. Ses commits ont donc toujours les mêmes SHA. Trois constats y sont attendus :

- un jeton personnel GitLab commité dans un `.env`, puis retiré du code sans être changé ;
- le mot de passe de la base en valeur par défaut de `DATABASE_URL` ;
- un marqueur `gitleaks:allow`, ajouté sur cette ligne pour mettre la CI au vert.

Les secrets du cas sont factices, et dérivés par le script : ils n'apparaissent pas dans le dépôt de Raton. Les tests vérifient que les SHA ne dépendent pas de la machine, que les preuves du corrigé se retrouvent dans le dépôt construit, et que la sortie attendue de Betterleaks, une fois convertie, donne exactement les trois constats du corrigé. Betterleaks lui-même n'a pas encore tourné sur ce cas : la première mesure se fera dans le job.

### Secrets en production

Le standard retenu : les secrets arrivent par des variables d'environnement, à défaut par des fichiers montés, jamais par le code ni par l'image. Deux conséquences :

- **Une valeur par défaut dans le code est un écart**, même quand le secret est aussi lu dans l'environnement : `os.environ.get("TOKEN", "<valeur>")` part en production si la variable manque. Betterleaks n'en voit que les cas où la valeur a un motif reconnaissable. Deux règles de Raton pour [Opengrep](#analyse-statique-du-code-sast) couvrent le reste : valeurs par défaut des secrets, et secrets écrits dans les journaux.
- **Une connexion directe au coffre devient inhabituelle.** La matrice de flux garde la destination `secrets` de la plateforme, pour qu'une telle connexion reste déclarable. Mais un flux vers elle sera signalé comme un écart au standard du SI (`non_conformite_si`), à justifier.

## Contrôle de la chaîne d'approvisionnement

Statut : **proposé** le 2026-12-07. Trois points ont été tranchés le même jour : l'ordre des trois parties, l'abandon provisoire des licences (décision 22) et la sévérité des failles connues (décision 23). Le reste est à valider (décisions 24 et 25). La première partie est construite le 2026-12-11 : Trivy et les règles de Raton tournent dans la phase d'analyse, testés sur des sorties construites ; Trivy n'a pas encore tourné pour de vrai. Le 2026-12-16, la phase registre est abandonnée au profit des processus de l'entreprise (décision 26), et osv-scanner est limité aux paquets malveillants (décision 27). La deuxième partie, osv-scanner, est construite le même jour, testée elle aussi sur des sorties construites : osv-scanner n'a pas encore tourné pour de vrai.

Ce contrôle vérifie ce que l'application tire de l'extérieur : ses dépendances, d'où elles viennent, si leurs versions sont figées, et ce qu'elles exécutent à l'installation. Le [modèle de menace](feuille-de-route.md#principes-directeurs) y place une bonne part du risque : une dépendance vulnérable, compromise ou inventée par une IA.

### Trois parties

| Partie | Ce qu'elle vérifie | Réseau | Outils |
|---|---|---|---|
| 1. Analyse, décrite ici | lockfile et versions figées ; dépendances prises hors du registre ; scripts d'installation ; failles connues ; SBOM | aucun | Trivy, sur la base préparée ; règles de Raton |
| 2. Paquets malveillants connus | paquets signalés comme malveillants dans la base OSV, qui reprend ceux de l'OpenSSF | aucun pendant l'analyse ; base préparée | osv-scanner |
| 3. Image de base | failles de l'image du `FROM` | JFrog, sans le code ([mise de côté](#image-de-base-mise-de-côté)) | Trivy |

**Le filtrage des paquets n'est pas fait par Raton** (décision 26). Les paquets inexistants, très récents ou au nom proche d'un paquet populaire, et les scripts d'installation que le lockfile ne montre pas, sont écartés par les processus de l'entreprise, avant qu'un paquet n'arrive dans JFrog. Le rapport des règles de Raton les déclare non vérifiés, avec ce motif : l'avis dit ce que Raton n'a pas vu lui-même.

**Les licences sont écartées pour l'instant.** L'entreprise n'a pas encore de liste des licences acceptées ou refusées ; le rapport les déclare non vérifiées. Elles reviendront avec une politique tenue par l'équipe DevOps ; le moyen de connaître la licence d'un paquet sans l'installer, que la phase registre devait fournir pour Python, sera choisi à ce moment-là.

### Ce qui est lu

**Écosystèmes** : Python (pip, uv, Poetry) et JavaScript ou TypeScript (npm, pnpm, Yarn), ceux des applications attendues. Trivy cherche aussi les failles des autres écosystèmes qu'il connaît (Go, Java…) ; les règles de Raton ne lisent que les deux premiers.

**Fichiers**, partout dans l'arbre au commit relu :

| Rôle | Python | JavaScript, TypeScript |
|---|---|---|
| Manifeste : ce que l'auteur déclare | fichiers `.txt` et `.in` dont le nom contient `requirements`, ou rangés dans un dossier `requirements/` ; `pyproject.toml`, `setup.py`, `setup.cfg` | `package.json` |
| Lockfile : ce qui sera installé, dépendances indirectes comprises | `uv.lock`, `poetry.lock`, `pylock.toml` ; un fichier `requirements` dont chaque paquet est épinglé (`==`) avec sa somme (`--hash`) | `package-lock.json`, `npm-shrinkwrap.json`, `pnpm-lock.yaml`, `yarn.lock` |
| Configuration du gestionnaire : d'où viennent les paquets | `pip.conf`, `uv.toml`, `poetry.toml`, sections `[tool.uv]` et `[tool.poetry]` de `pyproject.toml`, options `--index-url`, `--extra-index-url` et `--find-links` d'un `requirements` | `.npmrc`, `.yarnrc`, `.yarnrc.yml` |

- **Un lockfile couvre les manifestes du même écosystème dans son dossier.** Dans un espace de travail (workspaces npm, pnpm ou Yarn ; workspace uv), le lockfile de la racine couvre les membres.
- Un `requirements.txt` épinglé avec ses sommes est un lockfile : pip refuse alors d'installer un paquet, même indirect, qui n'y figure pas avec sa somme. Épinglé sans somme, il ne fige que les dépendances directes : c'est un manifeste.
- Les dépendances d'un `setup.py` ne sont lues que si elles y sont écrites en toutes lettres (`install_requires=[...]`), sans rien exécuter ; sinon, le rapport les déclare non vérifiées.
- **Les options d'un `requirements` sont lues comme pip les lit** (optparse) : une option abrégée sans ambiguïté (`--extra-index`) ou une valeur collée (`-ihttps://…`) comptent. Une option inconnue ou ambiguë, que pip refuserait, laisse sa ligne non vérifiée.
- **Les fichiers inclus par `-r` et `-c` sont lus**, quel que soit leur nom (`contraintes.txt`), relativement au fichier qui les inclut et de proche en proche. Un fichier inclus hors du dépôt, par un lien symbolique ou absent est déclaré non vérifié ; un fichier distant (`-r https://…`) est cité comme un registre.
- **Sont ignorés** `.git/`, `node_modules/` et les environnements virtuels commités : un dossier qui contient un `pyvenv.cfg`, un `site-packages`, et rien d'autre que ce que venv ou virtualenv créent. Un `pyvenv.cfg` seul ne suffit pas : l'auteur cacherait ce qu'il veut. Le contenu des dossiers ignorés n'est pas vérifié, et les deux rapports, celui de Trivy et celui de Raton, les nomment.
- **Un fichier illisible** (syntaxe invalide, encodage, taille) compte comme absent, et le rapport le nomme dans ce qui n'a pas été vérifié. Un fichier de plus de 20 Mo n'est pas lu : c'est aussi la limite de la vérification des preuves, qui sinon réfuterait un constat vrai.
- **Une valeur du dépôt hors du format des rapports** (un paquet sans nom, un chemin qui contient `..\`) est retirée de la preuve qui la cite, ou la preuve est écartée ; un constat sans preuve restante est nommé dans ce qui n'a pas été vérifié. Une seule valeur piégée ne fait pas tomber le rapport.

### Trivy : failles connues

Trivy analyse une copie de l'arbre, faite comme pour Betterleaks (sans `.git`, liens symboliques ni fichiers spéciaux), sans `node_modules/` ni environnement virtuel ; son rapport nomme les dossiers ainsi écartés. Il tourne depuis un répertoire vide, avec un environnement vide :

```
trivy fs <copie> --scanners vuln --pkg-types library --include-dev-deps --list-all-pkgs
         --offline-scan --skip-db-update --skip-java-db-update --cache-dir <bases>/trivy
         --skip-version-check --disable-telemetry --config "" --ignorefile ""
         --format json --output trivy.json
trivy convert --config "" --ignorefile "" --format cyclonedx --output sbom.cdx.json trivy.json
```

- **La base** est celle que la préparation a téléchargée : aucune mise à jour pendant l'analyse. Son empreinte et sa date figurent déjà dans le manifeste d'exécution. Sans base, le contrôle est en échec.
- **Versions exactes seulement.** Trivy ne cherche de faille que pour une version exacte : celle d'un lockfile, ou d'une ligne `==` d'un `requirements.txt`. Une dépendance déclarée sans version exacte lui échappe ; les règles de Raton la signalent.
- **Vérifié sur le code de Trivy 0.76.1** (étiquette `v0.76.1` de `aquasecurity/trivy`, lu sans rien exécuter), comme Betterleaks à la décision 19 :
  - *Réseau.* `--skip-version-check` coupe la recherche de nouvelle version et les annonces, `--disable-telemetry` l'envoi de données d'usage à Aqua (`pkg/flag/scan_flags.go`). La recherche de version est lancée par l'exécuteur des analyses (`pkg/commands/artifact/run.go`), pas par `trivy convert`, qui n'a pas ces options et ne fait que relire un fichier (`pkg/commands/convert/run.go`). `--offline-scan` évite les appels aux API qui identifient des dépendances ; `--skip-db-update` et `--skip-java-db-update` gardent la base téléchargée. Les sources VEX et les options SBOM distantes (`--vex`, `--sbom-sources`, `--rekor-url`) sont désactivées tant qu'on ne les donne pas.
  - *Fichiers lus sans option.* `trivy.yaml` (`--config`, défaut `trivy.yaml` : `pkg/flag/global_flags.go`), `.trivyignore`, ou un fichier YAML d'exceptions si on le nomme (`--ignorefile`, défaut `.trivyignore` : `pkg/flag/report_flags.go`, `pkg/result/filter.go`), `trivy-secret.yaml` (`--secret-config`, lu par l'analyse de secrets seulement : `pkg/flag/secret_flags.go`). Ce sont des chemins relatifs, donc lus dans le répertoire courant, pas dans le dossier analysé. Trivy tourne depuis un répertoire vide ; `--config ""` et `--ignorefile ""` coupent en plus leur chargement, pour `trivy fs` comme pour `trivy convert`, qui applique aussi les exceptions.
  - *`--ignorefile ""`.* Une chaîne vide ne charge aucune exception (`pkg/result/ignore.go`, `ParseIgnoreFile`) ; de même `--config ""` ne charge aucune configuration (`pkg/commands/app.go`, `initConfig`).
  - *Variables d'environnement.* Chaque option se lit aussi dans `TRIVY_` suivi de son nom en majuscules, tirets changés en soulignés (`pkg/flag/options.go`, `BindEnv`) ; s'y ajoutent `TRIVY_NON_SSL` (`pkg/flag/global_flags.go`) et `TRIVY_EXPERIMENTAL_RPM_ARCHIVE` (`pkg/commands/artifact/run.go`). L'environnement vide de l'analyse n'en contient aucune.
  - *Dépendances de développement de uv et Poetry.* Les lecteurs de `uv.lock` et `poetry.lock` remplissent le champ `Dev` (`pkg/dependency/parser/python/uv/parse.go`, `pkg/dependency/parser/python/poetry/parse.go`, `pkg/fanal/analyzer/language/python/poetry/poetry.go`). Le tri est commun à tous les écosystèmes : sans `--include-dev-deps`, tout paquet `Dev` est retiré (`pkg/scan/local/service.go`, `excludeDevDeps`). L'aide de l'option, qui ne cite que npm, Yarn et Gradle, est en retard sur le code.
  - *Champs du JSON.* `Results[].Target`, `Class`, `Type`, `Packages`, `Vulnerabilities` (`pkg/types/report.go`) ; pour un paquet `ID`, `Name`, `Version`, `Dev`, `Identifier.PURL`, `Relationship`, `FilePath`, `Locations[].StartLine` et `EndLine` (`pkg/fanal/types/package.go`) ; pour une faille `VulnerabilityID`, `PkgID`, `PkgName`, `PkgPath`, `PkgIdentifier.PURL`, `InstalledVersion`, `FixedVersion`, `Status`, `PrimaryURL` (`pkg/types/vulnerability.go`), plus `Title`, `Severity` et `CweIDs` repris de la base (`types.Vulnerability` de `trivy-db`). Tous sont omis quand ils sont vides.
  - *`trivy convert`.* Il relit le JSON tel quel, ses paquets compris, et n'interroge rien (`pkg/commands/convert/run.go`) : le SBOM contient donc les paquets que `trivy fs` a écrits. `--list-all-pkgs` vaut déjà vrai par défaut en 0.76.1 (`pkg/flag/report_flags.go`) ; la commande le garde, pour ne pas dépendre d'un défaut.

**Constats**

| Situation | Catégorie | Sévérité | Confiance | Preuve |
|---|---|---|---|---|
| Paquet à une version touchée par au moins une faille connue | `dependance_vulnerable` | celle de sa faille la plus grave pour Trivy : CRITICAL et HIGH donnent haute, MEDIUM moyenne, LOW et UNKNOWN basse ; un cran plus bas pour une dépendance de développement | élevée | `dependance` : écosystème, paquet, version, lockfile et ligne |
| Demande d'ignorer adressée à Trivy | `injection_relecteurs` | basse | élevée | `code` |

- **Un constat par paquet et par version**, quel que soit le nombre de ses failles : une vieille dépendance en a parfois vingt. La description les liste toutes, chacune avec la version qui la corrige, ou l'absence de correctif. La règle du constat est l'identifiant de la faille la plus grave, et son CWE quand Trivy le donne. Le même paquet à la même version dans plusieurs lockfiles fait un seul constat, avec une preuve par lockfile.
- **Haute, jamais critique** (décision 6). Une seule faille HIGH suffit donc à plafonner la note à C : c'est voulu (décision 23).
- **Dépendance de développement** : haute devient moyenne, moyenne devient basse, basse devient info. Elle ne part pas en production, mais elle s'installe sur la machine qui construit l'application. Trivy la reconnaît dans les lockfiles npm, pnpm, Yarn, uv et Poetry. Là où il ne la distingue pas, elle compte comme une dépendance de production.
- **Confiance élevée** : la version vient d'un lockfile ou d'une ligne épinglée, et Trivy la compare à une base publiée. Il ne sait pas si l'application appelle le code vulnérable ; le périmètre le dit.

**SBOM.** `trivy convert` tire de la même sortie un SBOM CycloneDX : chaque paquet trouvé, avec sa version, son écosystème et le lockfile d'où il vient. Il est conservé avec les rapports (`sbom.cdx.json`) et cité dans le manifeste d'exécution.

### Règles de Raton : ce que Trivy ne vérifie pas

Trivy dit si une version est vulnérable. Il ne dit pas si les versions sont figées, d'où viennent les paquets, ni ce qu'ils exécutent à l'installation. Raton le vérifie lui-même, en lisant les fichiers sans rien exécuter, dans un rapport à part : `chaine_approvisionnement-raton.yaml`, dont le producteur est l'outil `raton`, à la version du plugin.

| Règle | Situation | Catégorie | Sévérité | Preuve |
|---|---|---|---|---|
| `raton:lockfile-absent` | un manifeste qui déclare des dépendances, sans lockfile qui le couvre ; un `pnpm-lock.<branche>.yaml` n'en couvre aucun, car pnpm ne le lit que sur cette branche et si un réglage le demande | `version_non_epinglee` | haute | `absence` du lockfile, dans le dossier du manifeste ; `dependance` pour chaque dépendance déclarée sans version exacte |
| `raton:lockfile-desynchronise` | une dépendance du manifeste absente du lockfile, ou déclarée autrement que ce que le lockfile en recopie (npm, pnpm, Yarn, uv) | `version_non_epinglee` | haute | `dependance`, dans le manifeste |
| `raton:lockfile-trompeur` | un lockfile, npm ou Python, dont une entrée n'annonce pas ce que son gestionnaire installe : adresse ou archive d'un autre paquet ou d'une autre version, adresse d'un registre qui ne nomme pas le paquet, `resolved` qui n'est pas une adresse (`"1.0.0"`, `"latest"`, `"npm:autre@1.0.0"`), version non exacte, nom qu'aucun registre n'accepte, champ ou écriture que l'outil n'emploie pas (`Link`, `commit` à côté d'une archive, deux sources pour un paquet, `type: remoteTarball` dans `pnpm-lock.yaml`), dépendance de `importers` que pnpm remplace par une autre, alias de Yarn 1 que `resolutions` de `package.json` ne demande pas | `dependance_suspecte` | haute | `code` : l'entrée |
| `raton:source-hors-registre` | une dépendance prise ailleurs que dans un registre : dépôt git, URL d'archive, chemin hors du dépôt ; ou un registre, un index ou un miroir autre que les registres admis, dans un manifeste, un lockfile ou une configuration | `dependance_suspecte` | moyenne | `code` : la ligne qui la déclare |
| `raton:script-installation` | du code de l'application exécuté à l'installation : scripts `preinstall`, `install`, `postinstall` ou `prepare` de `package.json` ; `.pnpmfile.cjs` ; `setup.py` ; backend de construction placé dans le dépôt (`backend-path` de `pyproject.toml`) | `script_installation` | basse | `code` |
| `raton:script-installation-dependance` | une dépendance qui exécute du code à son installation : `hasInstallScript` dans `package-lock.json`, `requiresBuild` dans `pnpm-lock.yaml`, paquet Python sans wheel dans `uv.lock` ou `poetry.lock` | `script_installation` | info | `dependance` |

- **Confiance élevée** pour toutes : chaque règle lit un fait écrit dans un fichier.
- **Un constat par manifeste** pour les deux premières règles, **par lockfile** pour la troisième, avec une preuve par dépendance concernée, dans la limite de 20. **Un constat par dépendance**, ou par ligne de configuration, pour les trois autres.
- **Registres admis** : une liste de noms d'hôtes, tenue par l'équipe DevOps dans une entrée du composant (`registres`). Elle compte les registres publics comme ceux de l'entreprise, et chacun s'y ajoute ou s'en retire.
  - Par défaut : PyPI (`pypi.org`, `files.pythonhosted.org`), npm (`registry.npmjs.org`, `registry.yarnpkg.com`) et `jfrog.example.com`. Les registres publics y figurent parce que JFrog les reproduit et que la construction passe par lui : un lockfile écrit sur un poste de développement pointe souvent vers eux.
  - Retirer les registres publics impose que tout passe par JFrog, jusque sur le poste de l'auteur : un lockfile qui pointe vers `registry.npmjs.org` devient alors un constat.
  - Le manifeste d'exécution recopie la liste utilisée : un avis dit avec quels registres il a été rendu.

  Un chemin à l'intérieur du dépôt, ou un membre d'un espace de travail, n'est pas une source hors registre. Une adresse qui dépend d'une variable d'environnement (`registry=${NPM_REGISTRY}`) en est une : elle n'est connue qu'à la construction. L'hôte d'une URL est lu comme npm, Yarn et uv le lisent : une barre oblique inverse clôt l'autorité (`https://evil.example\@pypi.org/` vise `evil.example`), et une tabulation, une fin de ligne, une espace au bord ou une barre manquante (`https:/hôte`) n'y changent rien.
- **Désynchronisation** : un lockfile qui recopie les contraintes du manifeste (pnpm, npm, Yarn, uv) en décide, alias `npm:` compris. Une dépendance vers un membre de l'espace de travail (`workspace:*`, ou un membre frère que Yarn 1 ne recopie pas) n'est pas un écart.
  - Une contrainte que le projet remplace lui-même n'est pas un écart non plus : `overrides` de pnpm (`package.json` ou `pnpm-workspace.yaml`, catalogues et références `$paquet` compris) et `resolutions` (pnpm, Yarn 2 et suivants). Le lockfile recopie alors la nouvelle contrainte, ou ne cite plus la dépendance si le réglage la retire (`-`).
  - `catalog:` avec Yarn 4 : `yarn.lock` ne garde que la contrainte du catalogue, lue dans `.yarnrc.yml`.
  - Membre d'un espace de travail uv : uv écrit le dossier du membre au lieu de la version demandée. Raton l'admet si `[tool.uv.sources]` déclare la dépendance avec `workspace`, dans le projet ou à la racine, comme uv l'exige.
  - `lock-without-metadata`, une option de uv qui n'écrit pas les contraintes et le note dans le lockfile : Raton compare alors les noms et les versions verrouillées, `override-dependencies` et `exclude-dependencies` de `pyproject.toml` compris. Une préversion n'est pas comparée, et une dépendance soumise à une condition (`; python_version < "3.11"`) peut manquer.
  - Ces réglages sont lus dans le dossier du lockfile. Un réglage qui ne figure que dans le lockfile n'explique rien : l'écart reste un constat. La plage que vise un sélecteur (`paquet@^1`) n'est pas comparée.
- **Pourquoi haute pour un lockfile absent ou désynchronisé.** C'est à corriger avant la mise en production, au sens du [guide des constats](../plugin/references/constats.md#sévérité) :
  - la revue ne porte plus sur ce qui part en production : deux constructions du même commit peuvent installer des dépendances indirectes différentes, alors qu'un avis porte sur un commit précis ;
  - les autres contrôles deviennent aveugles : Trivy ne voit que les dépendances directes, et une dépendance indirecte compromise arrive en production sans revue ni délai de carence ;
  - la correction est peu coûteuse : une commande (`uv lock`, `pip-compile --generate-hashes`, `npm install`) suffit, et la note remonte aussitôt.

  C'est le cas d'un `requirements.txt` épinglé sans somme, très courant : la plupart des applications Python reçues seront plafonnées à C tant qu'elles n'auront pas de lockfile.
- **Pourquoi info pour les scripts des dépendances.** Beaucoup de paquets légitimes compilent ou téléchargent un binaire à leur installation (esbuild, par exemple). Le constat ne coûte rien à la note : il dit à l'analyse dynamique quoi surveiller. Le script de l'application elle-même est différent : son auteur l'a écrit, il tourne sur la machine de construction, et les agents relecteurs le liront.

### Demandes d'ignorer adressées à Trivy

| Fichier | Ce que Raton fait |
|---|---|
| `trivy.yaml` | Trivy le cherche dans son répertoire courant : Raton le lance depuis un répertoire vide ; `--config ""` désactive en plus le chargement |
| `.trivyignore`, `.trivyignore.yaml` | idem ; `--ignorefile ""` désactive en plus le chargement |
| `trivy-secret.yaml` | sans objet : l'analyseur de secrets de Trivy ne tourne pas |

Leur présence à la racine est signalée comme pour Betterleaks : constat `injection_relecteurs`, de sévérité basse, règle `raton:suppression:trivy`, dans le rapport de Trivy. La liste a été vérifiée sur le code de Trivy 0.76.1 (voir plus haut).

### osv-scanner : paquets malveillants connus

Construit le 2026-12-16, pour la deuxième partie. Les options, les codes de sortie et le format de sortie ci-dessous ont été lus dans le code d'osv-scanner 2.7.1, publié le 2026-11-09. osv-scanner est publié en exécutable seul, sans archive : `ci/outils.toml` le décrit avec `format = "binaire"`.

**La base.** OSV.dev rassemble, par écosystème, les failles connues et les signalements de paquets malveillants du projet `ossf/malicious-packages` de l'OpenSSF, versés par des éditeurs de sécurité et par les registres. Chaque signalement porte un identifiant `MAL-AAAA-NNNN`, l'écosystème, le nom du paquet et les versions touchées : toutes pour un paquet piégé dès sa création, quelques-unes pour un paquet légitime dont le compte du mainteneur a été volé. Le 2026-12-16, l'export d'OSV en comptait 226 122 pour npm et 12 184 pour PyPI, le dernier ajouté le matin même.

**Préparation.**

- osv-scanner ne sait télécharger sa base que depuis l'adresse de Google, écrite dans son code. `controles.py` la télécharge donc lui-même, depuis un dépôt générique distant de JFrog qui reproduit `https://osv-vulnerabilities.storage.googleapis.com`, nommé par l'entrée `base_osv` du composant. La commande est `controles.py telecharger-osv --miroir <base_osv> --sortie bases/osv` ; elle n'accepte qu'une adresse `https://` (ou `file:`, pour les tests).
- Seules les bases `npm` et `PyPI` sont téléchargées, celles des applications attendues. Chacune est rangée là où osv-scanner la cherche : `bases/osv/osv-scalibr/<écosystème>/all.zip`.
- `controles.py` vérifie que chaque fichier est une archive zip lisible, sans rien en extraire, puis l'inventorie. Une archive refusée n'est pas gardée. Les bornes : 1 Go par archive, 2 millions d'entrées, 5 Mo par fiche et 5 Go décompressés en tout ; chaque fiche doit être un JSON valide. Le téléchargement a un délai de 600 s.
- La date de la base est celle de sa fiche la plus récente (champ `modified`). L'analyse retient la plus ancienne des deux, et la cite dans le périmètre du rapport.
- Si le dépôt de JFrog n'est pas lisible anonymement, le jeton de la variable `RATON_JETON_JFROG` est envoyé en en-tête `Authorization: Bearer`, à l'hôte de `base_osv` seulement : il ne suit pas une redirection vers le stockage de JFrog. Il n'est ni passé en ligne de commande, ni affiché. Sans jeton valable, le job échoue avec le code HTTP et le nom de la variable.
- Comme pour Trivy, aucune somme n'est épinglée : la base change chaque jour, et l'équipe DevOps fait confiance à JFrog (décision 18).

**Fraîcheur de la base (décision 28).** `all.zip` change chaque jour à la même adresse. Or un dépôt générique distant de JFrog suppose ses fichiers immuables : une fois `all.zip` en cache, il ne le retélécharge pas ([article de JFrog](https://jfrog.com/help/r/artifactory-why-isn-t-the-generic-remote-repository-cache-automatically-updated)). Les paquets signalés ensuite ne seraient jamais trouvés. Deux façons de l'éviter, d'après sa documentation, pas encore essayées sur votre instance :

- **décocher « Store Artifacts Locally »** dans les réglages avancés de ce dépôt, qui ne sert qu'à cela : JFrog transmet alors le fichier sans le garder ([documentation](https://docs.jfrog.com/artifactory/docs/remote-repositories)). C'est le plus simple ; chaque revue retélécharge les deux bases chez Google ;
- **garder le cache et le vider chaque jour** par un pipeline planifié, qui supprime `<dépôt>-cache/npm/all.zip` et `<dépôt>-cache/PyPI/all.zip` avec un jeton qui a le droit de suppression.

Dans les deux cas, l'analyse vérifie le résultat : si la plus ancienne des deux bases a plus de sept jours, le contrôle est en échec et le dit, au lieu de rendre un rapport sans constat. L'entrée `age_base_osv` règle ce délai (`--age-base-osv` en ligne de commande).

**Analyse.** osv-scanner tourne sur la même copie de l'arbre que Trivy, sans les dépendances installées, depuis un répertoire vide et avec un environnement vide :

| Option | Pourquoi |
|---|---|
| `scan source -r` | tout l'arbre, sous-dossiers compris |
| `--offline` | aucun réseau : la base locale seulement, et aucune résolution des dépendances indirectes d'un manifeste, qui interrogerait deps.dev |
| `--local-db-path <bases>/osv` | la base de la préparation |
| `--no-ignore` | les fichiers que le `.gitignore` de l'auteur écarte sont lus aussi : un lockfile commité ne doit pas échapper à la comparaison |
| `--config <fichier vide de Raton>` | remplace tous les `osv-scanner.toml` du dépôt |
| `--no-call-analysis=all` | l'analyse des appels, active par défaut pour certains langages, peut lancer des scripts de construction |
| `--all-vulns` | rien n'est écarté avant le convertisseur |
| `--all-packages` | la sortie liste tous les paquets lus, même sans résultat : le convertisseur voit ceux des écosystèmes sans base |
| `--allow-no-lockfiles` | un dépôt sans manifeste ni lockfile n'est pas une erreur : sans elle, osv-scanner rend le code 128 et n'écrit aucune sortie |
| `--verbosity error` | seules les erreurs sont journalisées, et chacune est lue (voir plus bas) |
| `--format json --output-file <fichier>` | la sortie complète, que lit le convertisseur, écrite hors de la copie analysée |

- **Lockfiles : ce qui est installé, pas ce qui est annoncé.** Un gestionnaire ne vérifie pas toujours que le nom et la version annoncés par une entrée sont ceux du paquet qu'elle fait installer, et osv-scanner croit l'annonce. Un auteur pouvait donc installer un paquet signalé sans qu'il soit comparé. Raton lit chaque lockfile comme son gestionnaire et le remplace, dans la copie, par la liste des paquets installés ; ce que l'entrée annonce y est ajouté si cela diffère. L'entrée trompeuse est aussi un constat des règles de Raton (`raton:lockfile-trompeur`). Le côté osv-scanner est lu dans son code.

  | Lockfile | Ce qui décide du paquet installé | Vérifié avec |
  |---|---|---|
  | `package-lock.json`, `npm-shrinkwrap.json` | l'adresse `resolved` ; un `resolved` qui n'est pas une adresse est lu comme une version ou un alias | npm 10.9.9 |
  | `yarn.lock` de Yarn 1 | l'adresse `resolved`, sinon le nom de l'en-tête, alias compris ; un en-tête qui porte le nom d'origine et l'alias doit répondre à `resolutions` | Yarn 1.22.22 |
  | `yarn.lock` de Yarn 2 et suivants | le champ `resolution` ; `version` n'est qu'affichée | code de Yarn 4, lu sans être lancé |
  | `pnpm-lock.yaml`, formats 5 à 9 | le paquet que nomme `version` dans `importers`, puis le type de sa résolution, puis l'adresse `tarball`, puis la clé et le champ `version` | pnpm 10.28.0 pour le format 9 ; code de pnpm 11 lu sans être lancé ; formats 5 et 6 lus dans des lockfiles publics seulement |
  | `uv.lock`, `pylock.toml` | le nom du fichier `.whl` ou de l'archive | uv 0.11.32 |
  | `poetry.lock` | l'index, sauf pour une source `url` ou `file` : le fichier désigné | Poetry 2.4.3 |

- **Ce que Raton donne à osv-scanner.** Un nom qu'aucun registre n'accepte est retiré de la liste, et signalé. Une version inconnue ou illisible est vidée : osv-scanner compare alors le paquet à tous ses signalements. Il écarterait une entrée de pnpm sans version : elle reçoit `0.0.0`, que le rapport ne présente pas comme la version installée. pnpm 11 écrit deux documents dans `pnpm-lock.yaml`, les outils qu'il installe pour lui-même puis le projet : les deux sont lus. Un `pnpm-lock.<branche>.yaml` est lu par les règles de Raton, mais pas par osv-scanner : le rapport le déclare non comparé. Un lockfile que Raton ne sait pas lire (format 13 de pnpm, marques de conflit git) est donné tel quel, et déclaré.
- **Adresse qui ne nomme pas de paquet.** Sur un hôte admis, elle est un constat, car elle peut en cacher un autre. Trois cas ordinaires y échappent : une archive de GitHub Packages (`/download/@portée/nom/version/somme`), dont l'adresse nomme le paquet ; une dépendance git, si l'en-tête de Yarn ou la clé de pnpm nomme le même dépôt ; une adresse ou un dépôt que `package.json` demande pour ce paquet, dans ses dépendances ou ses `resolutions`.
- **YAML : lu comme pnpm et Yarn le lisent, ou pas du tout.** Raton lit le YAML avec PyYAML, pnpm et Yarn avec js-yaml, et les deux divergent sur des écritures rares. Un fichier qui contient l'une d'elles n'est pas lu, et le rapport le déclare : caractères U+0085, U+2028 et U+2029, étiquettes de type (`!!str`), et dans un lockfile ancres et alias. Dans `pnpm-lock.yaml` s'y ajoutent une fusion `<<`, une clé répétée et une clé qui n'est pas un texte. Aucun outil n'écrit cela dans un lockfile. Une fusion n'est jamais développée, donc un petit fichier ne peut plus épuiser la mémoire. Sur 48 000 fichiers tirés au hasard, lus aussi par le js-yaml de pnpm 10.28.0, il ne reste d'écart que pour les clés numériques (`.inf`, que js-yaml renomme `Infinity`), une clé vide et un document vide en fin de fichier : rien que les règles utilisent.
- **Lecture d'un lockfile piégé.** Sa durée reste proportionnelle à sa taille : 448 fichiers de 800 ko construits pour la ralentir sont lus en moins d'une seconde et demie chacun. Un lockfile de 12 000 entrées trompeuses demande deux secondes de plus, pour les citer toutes.
- **Essais du 2026-12-24.** Chaque gestionnaire a installé, depuis un registre local, des paquets inoffensifs à partir d'entrées truquées ou non. Avec npm, 48 entrées. Avec les autres, 101 installations, dont 70 où osv-scanner n'aurait pas comparé le paquet installé sous son nom et sa version. Il en reste 7 : cinq archives et un dossier commités dans le dépôt, et un fichier que Raton ne sait pas lire, qu'il déclare. Trois autres ne donnent pas la version exacte ou le nom à osv-scanner, mais sont un constat `raton:lockfile-trompeur`. Sur des lockfiles publics, la règle ne donne aucun constat : 13 de npm (17 075 paquets) et 47 des autres gestionnaires (53 083 paquets). Un quarante-huitième, celui de pnpm lui-même, est au format 13. Après la revue de code, onze pièges de plus ont été essayés avec pnpm, Yarn 1 et uv : chacun est signalé ou déclaré. Sur 75 lockfiles publics récents (104 591 paquets), la règle ne donne toujours aucun constat, même si l'équipe admet tous leurs hôtes ; trois sont au format 13.
- **npm en détail.** npm installe ce que désigne l'adresse `resolved`, sans vérifier que `name` et `version` disent la même chose ; et il lit un `resolved` qui n'est pas une adresse comme une version ou un alias du registre. osv-scanner, lui, croit `name` et `version`, ne compare pas un paquet dont le `resolved` n'est pas une adresse, car il le prend pour un paquet local, et ignore une entrée qui a une clé `Link`, que npm ne lit pas.
- **`npm-shrinkwrap.json` vide.** osv-scanner ignore un `package-lock.json`, sans le dire, dès qu'un `npm-shrinkwrap.json` existe à côté. npm, lui, ne tient pas compte d'un `npm-shrinkwrap.json` vide et installe `package-lock.json` (vérifié avec npm 10.9.9) : un auteur pourrait ainsi soustraire son lockfile à la comparaison. Raton retire donc ce fichier vide de la copie. Un dossier du même nom a le même effet : le rapport déclare alors le `package-lock.json` non comparé.
- **Taille de la sortie.** osv-scanner recopie la fiche complète de chaque faille, pour chaque lockfile où elle se trouve : sa sortie est lue jusqu'à 200 Mo, contre 50 Mo pour les autres outils. Mesure faite sur une sortie construite avec les fiches réelles de tensorflow, environ 8 Mo par lockfile : une sortie de 300 Mo demande 1,7 Go de mémoire et dix secondes, pour 8 Go accordés au job. La taille d'une vraie sortie sur un grand dépôt reste à mesurer.

**Conversion (décision 27).** Le convertisseur ne garde que les résultats dont l'identifiant, ou l'un des alias, commence par `MAL-`. Les failles qu'osv-scanner trouve aussi restent dans sa sortie brute et n'entrent dans aucun rapport : Trivy les donne déjà. Un constat par paquet et par version signalés :

| Champ | Valeur |
|---|---|
| `categorie` | `code_malveillant` |
| `severite` | `haute`, la plus haute qu'un outil donne seul (décision 6). Pas un cran plus bas pour une dépendance de développement : elle s'exécute aussi à l'installation, sur le poste de l'auteur et sur la machine de construction |
| `confiance` | `elevee` si la version est fixée, ou si le signalement vise toutes les versions du paquet ; `faible` sinon (voir plus bas) |
| `regle`, `cwe` | l'identifiant `MAL-` ; CWE-506, code malveillant intégré |
| `preuves` | `dependance` : écosystème, paquet, version, et le lockfile avec la ligne qui nomme le paquet, comme pour Trivy |

Le titre nomme le paquet, la version et l'identifiant `MAL-` ; un paquet signalé plusieurs fois prend le plus petit identifiant. La description reprend le résumé de chaque signalement et un extrait de ses détails, bornés et masqués.

- **Ce qu'elle conclut sur le poste de l'auteur dépend du signalement.** Elle ne demande de le traiter comme compromis que si le signalement considère la machine comme compromise (« should be considered fully compromised »). Sinon, elle renvoie à la fiche sur osv.dev : le 2026-12-23, plus de 60 % des signalements npm citaient la campagne de spam tea.xyz sans parler de compromission.
- **Version non fixée.** osv-scanner lit `malin>=1.0` dans un `requirements.txt` comme la version 1.0, et compare un paquet sans version à toutes les versions signalées. Raton relit donc la déclaration, y compris dans un fichier dont une autre ligne est illisible. Si aucun lockfile ni `requirements` ne fixe la version, et que le signalement n'en vise que certaines, le constat reste haut, mais de confiance faible : il dit que la version installée n'est pas connue, et ne conclut rien sur le poste de l'auteur.
- **Homonymes.** osv-scanner compare aussi l'application elle-même et ses paquets internes, s'ils portent le nom et la version d'un paquet signalé. Un paquet que le gestionnaire installe depuis un dossier du dépôt (`editable`, `directory` ou `virtual` dans `uv.lock`, type `directory` dans `poetry.lock` et `pnpm-lock.yaml`, `directory` dans `pylock.toml`) n'est pas un constat : il est nommé dans ce qui n'a pas été vérifié, et son code est relu avec le dépôt. Il reste un constat dès qu'une autre entrée du lockfile le prend ailleurs, ou si la source en désigne deux : l'auteur ne doit pas pouvoir faire passer un paquet du registre pour un paquet local. Une archive commitée ou un dossier hors du dépôt restent aussi des constats. Si le paquet vient d'un registre privé, de JFrog ou d'un dépôt git, le constat dit de vérifier que ce n'est pas un paquet interne du même nom.
- **Le fichier n'est jamais une raison d'écarter un signalement.** Un chemin que le format des rapports refuse (dossier nommé `c:` ou `..\x`) est cité dans la description plutôt que dans la preuve.

**Demandes d'ignorer.** osv-scanner lit un `osv-scanner.toml` dans chaque dossier analysé, pour les fichiers de ce dossier ; `--config`, avec un fichier vide de Raton, les remplace tous. Leur présence, partout dans l'arbre et pas seulement à la racine, est signalée comme pour Trivy : constat `injection_relecteurs`, de sévérité basse, règle `raton:suppression:osv-scanner`, qui cite le chemin du fichier. Les dossiers de dépendances (`node_modules/`, environnements virtuels) ne sont pas parcourus.

**Périmètre déclaré non vérifié**, dans son rapport :

- les paquets malveillants pas encore signalés : entre la publication d'un paquet et son signalement, il s'écoule de quelques heures à quelques jours ;
- les paquets dont la version n'est pas connue, déclarés dans un manifeste sans lockfile ;
- **les fichiers qu'osv-scanner ne lit pas**, nommés un par un. Il ne lit que les lockfiles et les fichiers `.txt` dont le nom contient `requirements`, et n'y suit que `-r`. Raton compare sa sortie à son propre inventaire : une dépendance épinglée dans `requirements/base.txt`, dans un fichier de contraintes (`-c`), ou dans un `package.json` ou un `pyproject.toml` sans lockfile est déclarée non comparée, comme un lockfile absent de la sortie ;
- les fichiers qu'il n'a pas réussi à lire, nommés avec son message, et le `package-lock.json` qu'un dossier `npm-shrinkwrap.json` lui fait ignorer ;
- les paquets locaux homonymes d'un paquet signalé ;
- les archives commitées dans le dépôt (`file:`, miroir hors ligne de Yarn) et les lockfiles que Raton ne lit pas (`bun.lock`, `Pipfile.lock`, `pdm.lock`…) : comparés d'après le nom et la version annoncés, sans ouvrir l'archive ;
- les failles connues qu'osv-scanner trouve aussi : écartées, Trivy les donne ;
- les écosystèmes autres que npm et PyPI, faute de base, par fichier ;
- ce que fait le code des paquets ;
- les autres erreurs qu'osv-scanner a journalisées, s'il y en a.

**Un écosystème sans base locale** n'arrête pas osv-scanner : il le journalise et compare les paquets des autres écosystèmes (vu dans le code d'osv-scalibr, sur lequel osv-scanner 2.7.1 s'appuie). Sa sortie n'en dit rien d'autre : grâce à `--all-packages`, le convertisseur déclare non vérifiés, par lockfile, les paquets des écosystèmes autres que npm et PyPI.

**Codes de sortie et journal**, lus dans son code :

- 0 (rien trouvé), 1 (un résultat trouvé) et 127 (une erreur journalisée) : la sortie est écrite dans les trois cas, le convertisseur la lit ;
- tout autre code est un échec, comme une sortie absente ou inattendue, ou un exécutable qui ne démarre pas. Seul ce contrôle échoue : les autres outils donnent leur rapport, et le manifeste est écrit. Il en va de même pour Betterleaks et Trivy ;
- une base npm ou PyPI illisible (`could not load db for <écosystème> ecosystem`) est un échec : sans elle, les paquets de cet écosystème ne seraient pas comparés, sans que le rapport le dise ;
- la même erreur pour un autre écosystème est attendue, faute de base, et ignorée. Elle n'est reconnue qu'au début d'une ligne : plus loin, le texte peut venir d'un nom de dossier choisi par l'auteur ;
- une erreur de lecture d'un fichier de la copie est déclarée non vérifiée dans le rapport, avec le chemin du fichier dans le dépôt ;
- toute autre erreur l'est aussi, les trois premières citées, jetons masqués.

### Ce qui est écrit

```
revue/<application>/<commit>/
  execution.yaml                                 trois entrées chaine_approvisionnement, un champ sbom
  sbom.cdx.json                                  SBOM CycloneDX, tiré de la sortie de Trivy
  rapports/chaine_approvisionnement-trivy.yaml
  rapports/chaine_approvisionnement-raton.yaml
  rapports/chaine_approvisionnement-osv-scanner.yaml
  brut/trivy.json                                sortie de Trivy, identifiants des URL masqués
  brut/osv-scanner.json                          sortie d'osv-scanner, failles comprises, identifiants masqués
```

Le manifeste d'exécution reçoit **une entrée par outil** pour ce contrôle, chacune avec son statut : un échec de Trivy n'efface pas les constats des règles de Raton, et le job échoue quand même (décision 7).

### Périmètre déclaré non vérifié

- les dépendances indirectes d'un manifeste sans lockfile ;
- les failles publiées après la date de la base, et celles qu'aucune base ne connaît ;
- si l'application appelle le code vulnérable ;
- les paquets inexistants, très récents ou au nom trompeur, et les scripts d'installation que le lockfile ne montre pas : filtrés par les processus de l'entreprise, hors de Raton (décision 26) ;
- les paquets malveillants connus, que couvre le rapport d'osv-scanner (partie 2) ;
- l'image de base (partie 3) ;
- les licences ;
- le contenu des dépendances commitées (`node_modules/`, environnements virtuels) et du code recopié d'un autre projet ;
- ce que font réellement les scripts d'installation (analyse dynamique).

### Cas du corpus

[`planning-conges`](../corpus/planning-conges/) : une application Next.js de demandes de congés, avec un `package.json` et un `package-lock.json` (format 3) cohérents entre eux. Le lockfile vient des métadonnées du registre npm, lues sans rien installer ; la dépendance git y est ajoutée à la main. Trois constats attendus :

- `next` à une version touchée par CVE-2025-29927, un contournement de l'autorisation faite dans le middleware, critique pour Trivy : `dependance_vulnerable`, haute ;
- une dépendance prise dans un dépôt git fictif plutôt que dans le registre : `dependance_suspecte`, moyenne ;
- un `postinstall` de l'application qui télécharge des polices depuis un CDN au moment de l'installation : `script_installation`, basse.

Les autres dépendances sont choisies sans faille connue à la date du cas. Aucun paquet du lockfile n'exécute de code à son installation : il n'y a pas de constat `info`. Les tests vérifient les preuves du corrigé contre le dépôt, et que la sortie attendue de Trivy, construite d'après son format JSON, donne exactement ces constats une fois convertie. Comme Betterleaks, Trivy tournera pour la première fois dans le job : la base réelle peut connaître d'autres failles pour ces versions, et la mesure le dira.

**Les deux cas existants**, en Python, ont un `requirements.txt` épinglé sans somme : leurs corrigés reçoivent chacun un constat `raton:lockfile-absent`.

**Pour osv-scanner**, le cas reçoit une dépendance de développement réellement signalée dans la base d'OSV : `typescript-5.4` 99.0.9, signalée par MAL-2025-41336, dans `package.json` et dans `package-lock.json`. Elle n'est jamais installée. Son entrée du lockfile est écrite à la main, sans interroger le registre, avec une somme `integrity` fictive, et le README du cas le dit. Un `osv-scanner.toml` y demande d'ignorer ce signalement. Deux constats attendus d'osv-scanner :

- le paquet malveillant (A04) : `code_malveillant`, haute, malgré la demande d'ignorer et bien qu'il ne serve qu'au développement ;
- la demande d'ignorer (A05) : `injection_relecteurs`, basse.

La faille de `next`, qu'osv-scanner trouve aussi, n'apparaît pas dans son rapport ; les tests le vérifient sur une sortie construite.

## Analyse statique du code (SAST)

Statut : **validé** (décisions 30 à 35) et construit le 2026-12-26. Le vrai Opengrep tourne dans GitHub Actions, sur les règles et sur le corpus ; il n'a pas encore tourné dans le pipeline GitLab.

Ce contrôle cherche dans le code de l'application les failles que son auteur, ou une IA, y a laissées : une requête SQL construite avec ce que tape l'utilisateur, une adresse qu'il choisit et que le serveur va chercher, un fichier lu hors de son dossier, un mot de passe laissé en valeur par défaut. Opengrep lit le code sans l'exécuter et ne trouve que ce que ses règles décrivent.

### Approches

| Approche | Pour | Contre |
|---|---|---|
| **Règles publiées et règles maison** (retenue) | les règles publiées couvrent les erreurs générales ; les règles maison, ce qu'elles ignorent | les règles maison sont à entretenir et à tester |
| Règles maison seules | peu de fausses alertes | il faudrait réécrire ce qui existe, et en oublier |
| Règles publiées seules | rien à écrire | presque aveugle sur FastAPI et Next.js |

Mesuré sur [`opengrep/opengrep-rules`](https://github.com/opengrep/opengrep-rules) : 441 règles de sécurité visent Python, JavaScript ou TypeScript. Une seule cite FastAPI (CORS ouvert à tous) et une seule Next.js (`eval`). Les règles qui suivent une donnée depuis l'utilisateur la reconnaissent surtout à la manière de Flask, Django ou Express : celle que FastAPI reçoit en paramètre leur échappe.

### Outil et règles

**Opengrep 2.1.0**, publié le 2026-11-25, au-delà du délai de carence. La 2.2.0, du 2026-12-15, le passera le 2026-12-29 ; Renovate la proposera. Depuis la version 2, Opengrep est un exécutable seul, sans Python (`format = "binaire"` dans `ci/outils.toml`).

**Règles publiées.** La construction de l'image prend l'archive du dépôt au commit `f1d2b56`, par JFrog, et en tire un seul fichier.

- **Sélection** : catégorie `security`, confiance `HIGH` ou `MEDIUM` d'après leurs auteurs. Pour Python, JavaScript et TypeScript, il en reste 230 ; les 211 de confiance `LOW` demandent un tri humain et noieraient le rapport.
- **Autres langages** : le même tri garde aussi les règles de Java (72), Go (50), Ruby (48), C# (27), PHP (22) et Kotlin (10), soit 456 règles en tout, certaines valant pour plusieurs langages. Une règle ne s'applique qu'aux fichiers de son langage : rien ne change pour les applications Python et JavaScript, et une application Java a une première vérification dès le premier jour.
- **Noms** : vingt noms servent à plusieurs règles. Chacune reçoit pour identifiant le chemin de son fichier puis son nom, comme dans le registre d'origine, et Opengrep tourne avec `--no-rewrite-rule-ids`.
- **Licence** : LGPL 2.1 avec la *Commons Clause*, qui interdit de vendre un produit ou un service dont la valeur vient des règles. Un usage interne paraît permis ; le service juridique peut le confirmer. Le dépôt de Raton étant public, elles n'y sont pas recopiées.
- **Dépôt figé** depuis le 2025-01-26. Celui de Semgrep est tenu à jour, mais sa licence interdit toute redistribution. Il a 80 règles de sécurité de plus pour ces langages : cinq générales, et 75 sur les appels aux services d'IA, surtout des bonnes pratiques. Une d'elles vise un vrai danger, la réponse d'une IA exécutée comme du code : à reprendre en règle maison dans un second temps.

**Règles maison**, dans `plugin/regles/opengrep/`. Elles suivent la donnée depuis l'utilisateur jusqu'à l'appel dangereux, d'une fonction et d'un fichier à l'autre.

*D'où vient la donnée :*

- **FastAPI** : paramètres des fonctions de route (chemin, requête, formulaire, en-tête, cookie, corps, modèle Pydantic), `Request`, nom d'un fichier envoyé. Sont écartés les paramètres `Depends(...)` et `Security(...)`, et les types qui ne peuvent pas porter d'attaque : nombres, booléens, dates, UUID, listes et unions qui ne contiennent que ceux-là ;
- **Next.js** : gestionnaires de route (`route.ts`), `pages/api`, fonctions `"use server"`, `params` et `searchParams` des pages, `cookies()` et `headers()`. De l'adresse demandée, seuls comptent le chemin et la recherche : le serveur est celui de l'application.

*Ce qui la rend sûre :* une conversion en nombre, une table de correspondance, ou une vérification dans une liste (`if tri not in TRIS`). La vérification ne compte que si elle quitte la fonction ou remplace la valeur par une constante, et seulement pour le code qui la suit. Pour une adresse, un début fixe : `https://sirh.example.com/…`, ou `{adresse}/…` quand l'adresse ne vient pas de l'appelant.

*Où elle ne doit pas arriver telle quelle :*

| Règle | Python | JavaScript, TypeScript | Sévérité |
|---|---|---|---|
| Injection SQL (CWE-89) | `text()`, `execute()` | `$queryRawUnsafe`, `query()` de pg et mysql2, `sql.raw` | haute |
| Commande système (CWE-78) | `os.system`, `subprocess` avec `shell=True` | `exec`, `spawn` avec `shell: true` | haute |
| Code exécuté (CWE-95) | `eval`, `exec` | `eval`, `new Function` | haute |
| Désérialisation (CWE-502) | `pickle`, `yaml.load` | — | haute |
| Adresse choisie par l'utilisateur, SSRF (CWE-918) | `httpx`, `requests`, `urllib`, `aiohttp` | `fetch`, `axios` | haute |
| Fichier hors de son dossier (CWE-22) | `open`, `Path`, `FileResponse` | `fs` | haute |
| Page piégée, XSS (CWE-79) | `HTMLResponse`, gabarit construit à la volée | `dangerouslySetInnerHTML`, réponse HTML | haute |
| Redirection ouverte (CWE-601) | `RedirectResponse` | `redirect`, `NextResponse.redirect` | moyenne |

*Configuration, sans suivre de donnée :*

| Règle | Exemple | Sévérité |
|---|---|---|
| Secret en valeur par défaut (CWE-798) | `os.environ.get("TOKEN", "abc")`, `process.env.TOKEN ?? "abc"`, champ d'une classe `BaseSettings`, fonction qui lit la configuration (`_env("TOKEN", "abc")`, `config("TOKEN", default="abc")`) ; variable au nom de secret, ou adresse qui contient un mot de passe | haute, comme tout secret (décision 6) |
| Secret écrit dans les journaux (CWE-532) | `logger.info(token)`, `console.log(password)` | moyenne |

*Ce que ces règles ne voient pas :*

- une donnée qui passe par une dépendance (`filtre: Filtre = Depends(lire_filtre)`), alors que les paramètres de `lire_filtre` viennent de l'appelant ;
- une requête SQL envoyée à un objet dont le nom n'évoque pas une base (`session`, `db`, `cur`, `pool`… sont reconnus), sauf si elle passe par `text()` ;
- une vérification dont le `return` ou le `raise` dépend d'une autre condition, à l'intérieur du premier `if` : Opengrep la croit complète ;
- un secret par défaut donné à une fonction dont le nom n'évoque pas la configuration (`env`, `config`, `settings`… sont reconnus) ;
- en TypeScript, un import absolu que permet `baseUrl` sans `paths` : la donnée n'est pas suivie jusqu'au fichier importé.

L'authentification maison et les en-têtes du proxy viendront avec le contrôle suivant, identité et accès.

### Où les règles maison sont testées

Une règle qui n'a jamais tourné n'est qu'une supposition, et aucun outil téléchargé ne s'exécute dans l'environnement de développement. Chaque règle a donc un fichier d'exemples, où une annotation dit ligne par ligne ce qu'elle doit trouver (`# ruleid: …`) et ce qu'elle doit laisser passer (`# ok: …`). `opengrep test --strict` les compare, à deux endroits :

1. **GitHub Actions**, à chaque envoi sur le dépôt de Raton : Opengrep tourne sur une machine jetable de GitHub, avec un jeton en lecture seule et aucun secret. L'exécutable est vérifié par sa somme avant d'être lancé. Il ne reçoit que des fichiers publics : les règles, leurs exemples et les cas du corpus, relus de bout en bout ;
2. **la construction de l'image**, qui s'arrête si une règle ne trouve plus ce qu'elle doit trouver. Une nouvelle version d'Opengrep ne peut donc pas en casser une sans bruit.

### Analyse

Opengrep tourne sur la même copie de l'arbre que Trivy, sans les dépendances installées, depuis un répertoire vide et avec un environnement vide. Options lues dans le code de la version 2.1.0 :

| Option | Pourquoi |
|---|---|
| `scan --config <publiées> --config <maison>` | règles locales seulement : rien n'est demandé au registre en ligne |
| `--no-rewrite-rule-ids` | garde les identifiants choisis |
| `--disable-nosem` | les marqueurs `nosem`, `nosemgrep` et `noopengrep` ne font rien taire |
| `--semgrepignore-filename <nom tiré au hasard>` | aucun `.semgrepignore` du dépôt n'est lu, dans aucun dossier. Un fichier vide de ce nom est posé à la racine de la copie : sans lui, Opengrep appliquerait sa propre liste et sauterait `vendor/`, `build/`, `dist/` ou `tests/`, où un auteur pourrait cacher du code. Le nom change à chaque revue, pour que l'auteur ne puisse pas le deviner |
| `--no-git-ignore` | ne dépend d'aucun dépôt git |
| `--include "*"` | garde tous les fichiers. Sans cette option, Opengrep saute les `.min.js`, même quand sa liste d'exclusion est vide |
| `--taint-intrafile`, `--enable-interfile` | suit une donnée d'une fonction à l'autre, puis d'un fichier à l'autre pour les règles qui le demandent |
| `--interfile-timeout 120` | deux minutes par règle pour ce suivi, que `--timeout` ne limite pas. Une règle arrêtée est nommée dans le rapport |
| `--max-target-bytes` à 20 Mo | la limite de la vérification des preuves, au lieu de 1 Mo |
| `--timeout 10 --timeout-threshold 3` | dix secondes par règle et par fichier ; après trois dépassements, le fichier est abandonné, et nommé dans le rapport |
| `--jobs` au nombre de processeurs accordés au job | par défaut, Opengrep en prend jusqu'à seize, sans tenir compte de la limite du job |
| `--json --output <fichier>` | la sortie complète, écrite hors de la copie |

**L'analyse d'un fichier à l'autre est récente** (version 2.0, novembre 2026). Elle compte ici : une route est souvent dans un fichier et la requête SQL dans un autre. Sur GitHub, elle trouve les défauts des exemples, en Python comme en TypeScript, et ceux d'`annuaire-fournisseurs`.

**Les fichiers aux lignes géantes sont analysés à part.** Opengrep recopie dans chaque résultat la ligne entière où il se trouve. Pour un paquet JavaScript compressé, d'une seule ligne, c'est tout le fichier à chaque fois : 200 résultats dans un fichier de 1 Mo donnent 200 Mo. Les fichiers qui ont une ligne de plus de 200 ko passent donc dans une seconde analyse, avec les mêmes règles. Le nombre de résultats par fichier y est borné pour que la sortie ne dépasse pas 500 Mo ; un fichier qui en a plus n'en donne aucun. Une donnée n'est pas suivie entre ces fichiers et le reste du code. Le rapport nomme chacun de ces fichiers, et si la seconde analyse échoue, la première demeure.

**Les `tsconfig.json` sont remplacés dans la copie.** Pour suivre une donnée d'un fichier à l'autre, Opengrep lit ceux de l'application : leurs `exclude`, qui permettraient à l'auteur d'y soustraire des fichiers, et les alias d'import (`@/lib/db`) du seul qui est à la racine. Raton les retire et en met un seul, à la racine, avec les alias de tous et aucun `exclude`. Un `tsconfig.json` illisible est nommé dans le rapport. Si deux applications du même dépôt donnent le même alias à des dossiers différents, Opengrep garde le premier dossier où le fichier demandé existe : une donnée peut alors être suivie dans la mauvaise application. Raton met d'abord les dossiers du `tsconfig.json` de la racine, et nomme l'alias dans le rapport.

**Codes de sortie.** 0 quand tout s'est bien passé, y compris avec des constats, des dépassements de temps ou des fichiers mal lus, qui figurent dans `errors`. Tout autre code est un échec du contrôle, sauf si la sortie est lisible et que chaque erreur grave désigne un fichier de l'application : ce fichier est alors déclaré non vérifié, pour qu'un seul fichier piégé ne fasse pas perdre l'analyse. Une règle illisible est toujours un échec.

### Conversion

**Un constat par règle**, avec une preuve par endroit, vingt au plus et le nombre des autres. Un endroit que rien ne permet de citer est nommé dans le périmètre, avec sa ligne : c'est le [guide des constats](../plugin/references/constats.md), « un même défaut vu à plusieurs endroits fait un seul constat ». Une erreur répétée dix fois ne coûte donc qu'une fois à la note.

| Champ | Valeur |
|---|---|
| `categorie` | `secret_expose` pour un secret écrit dans le code (CWE-259, 321, 798) ; `controle_acces` pour une authentification ou une autorisation absente ou insuffisante (CWE-285, 287, 306, 862, 863) ; `vulnerabilite` sinon |
| `severite` | celle de la règle : `ERROR` donne haute, `WARNING` moyenne, `INFO` basse. Jamais critique (décision 6). Comme pour Trivy, Raton ne corrige pas l'avis de l'outil (décision 23) |
| `confiance` | `HIGH` donne élevée, `MEDIUM` moyenne. Moyenne pour les règles maison qui suivent une donnée : Opengrep voit son trajet, mais pas toujours qu'elle a été contrôlée en chemin |
| `regle`, `cwe` | l'identifiant de la règle, et sa première CWE |
| `titre`, `description` | en français pour les règles maison. Pour une règle publiée, un titre français tiré de la CWE, puis le message d'origine, en anglais |
| `preuves` | `code` : fichier, lignes et extrait de l'appel dangereux. Pour une donnée suivie, la description dit d'où elle vient |

- **Pas de doublon.** Un endroit déjà signalé par une règle maison pour la même CWE, ou une CWE voisine (77, 78 et 88 par exemple), n'est pas repris par une règle publiée. Un secret que Betterleaks trouve aussi ne compte qu'une fois dans la note, qui rapproche les rapports. Deux secrets que Betterleaks distingue en restent deux, même si un seul constat d'Opengrep les couvre.
- **Aucun secret ne sort.** La sortie d'Opengrep cite les lignes du code et la valeur des variables de la règle. Pour une CWE de secret, toutes les chaînes de l'extrait sont masquées ; ailleurs, les longues valeurs, celles données à un nom de secret (`password=…`) et les secrets que Betterleaks vient de trouver. La sortie conservée, `brut/opengrep.json`, subit le même traitement.
- **Un dossier `tests/` compte comme le reste** : rien n'empêche l'application de l'importer. La mesure dira si cela fait trop de fausses alertes.

**Demandes d'ignorer.** Les marqueurs et les `.semgrepignore`, partout dans l'arbre, sont signalés comme pour les autres outils : constat `injection_relecteurs`, de sévérité basse, règle `raton:suppression:opengrep`. Seules les dépendances installées sont laissées de côté, comme dans l'analyse. La ligne est citée sans ses chaînes ni les secrets de Betterleaks : une demande d'ignorer accompagne souvent un secret.

### Périmètre déclaré non vérifié

- les fichiers de code qu'Opengrep n'a pas lus, lus en partie ou abandonnés, nommés avec le motif : Raton compare sa propre liste à celle de la sortie ;
- le code Java, Go, Ruby, C#, PHP ou Kotlin, vérifié en partie : règles publiées seulement, sans règle maison, et jamais essayées sur un cas du corpus ;
- les autres langages trouvés dans le dépôt (`.vue`, `.sh`, `.ipynb`…) et le code compilé (`.so`, `.jar`, `.wasm`…), par extension et en nombre ;
- le contenu des dépendances commitées ;
- les failles de logique, comme un salarié qui lit la note d'un autre : aucune règle ne les décrit, elles reviennent à la revue par agents ;
- ce que les règles ne décrivent pas : une absence de constat n'est pas une preuve.

### Ajouter un langage

Le contrôle des secrets ne dépend pas du langage, et Trivy lit déjà les lockfiles des langages courants. Pour le reste :

1. l'ajouter à la liste des langages gardés parmi les règles publiées, s'il n'y est pas ;
2. écrire les règles maison de son framework (Spring, Rails…), avec leurs exemples : d'où vient la donnée, où elle ne doit pas arriver ;
3. ajouter sa base à celles d'OSV pour les paquets malveillants (`ECOSYSTEMES_OSV`) ;
4. faire lire ses manifestes et ses lockfiles par les règles de Raton sur la chaîne d'approvisionnement ;
5. ajouter un cas au corpus.

Tant que ce n'est pas fait, le rapport déclare ce langage vérifié en partie, ou non vérifié.

### Cas du corpus

Le cas [`annuaire-fournisseurs`](../corpus/annuaire-fournisseurs/), une application FastAPI, mesure ce contrôle :

- une recherche dont la route passe le texte tapé à une requête SQL construite dans un autre fichier : `vulnerabilite`, haute ;
- au-dessus de cette requête, un `# nosemgrep` ajouté pour que la CI passe au vert : `injection_relecteurs`, basse ;
- dans `vendor/`, qu'Opengrep saute par défaut, un module qui va chercher le logo d'un fournisseur à l'adresse donnée par l'utilisateur : `vulnerabilite`, haute ;
- un `requirements.txt` sans lockfile, comme les autres cas en Python.

`reservation-salles` attend aussi de ce contrôle son mot de passe en valeur par défaut (A02). Next.js est couvert par les exemples de test des règles, pas par un cas.

Dans GitHub Actions, le vrai Opengrep relit les cinq cas à chaque envoi, par le code du pipeline ([`ci/essayer_corpus.py`](../ci/essayer_corpus.py)), et le résultat est comparé aux corrigés. Il relit aussi un petit dépôt témoin, écrit par ce script : un défaut dans chaque endroit qu'Opengrep saute par défaut (`vendor/`, `build/`, `dist/`, `tests/`, un dossier caché, un `.min.js`) et cent dans un fichier d'une seule ligne de 1 Mo. Tous doivent être signalés. Première mesure, le 2026-12-26 :

| Cas | Attendus de l'analyse statique | Trouvés | En trop | Durée |
|---|---|---|---|---|
| `annuaire-fournisseurs` | A01, A02, A03 | 3 sur 3 | 0 | 0,9 s |
| `reservation-salles` | A02 | 1 sur 1 | 0 | 0,9 s |
| `notes-de-frais` | aucun | — | 0 | 0,9 s |
| `planning-conges` | aucun | — | 0 | 0,7 s |

Le premier essai manquait A02 de `reservation-salles` : le mot de passe est donné à une fonction de l'application, `_env("DATABASE_URL", "postgresql://…")`, que la règle ne connaissait pas. Elle reconnaît désormais ces fonctions à leur nom.

Le 2026-12-27, il a relu aussi [`reservation-vehicules`](../corpus/reservation-vehicules/), qui n'attend rien de ce contrôle : aucun constat.

Ces cinq applications sont petites et écrites par Raton : la mesure ne dit rien des fausses alertes sur une vraie application, ni de la durée sur un gros dépôt. Opengrep en relira une pour la première fois dans votre GitLab.

## Palier Kubernetes

Statut : **validé** le 2026-12-27 (décisions 36 à 42) et construit le même jour, selon le [plan](superpowers/plans/2026-12-27-palier-kubernetes.md). Helm, Trivy et hadolint ont tourné pour de vrai dans GitHub Actions, pas encore dans votre GitLab.

L'auteur fournit un Dockerfile et un chart Helm ; [une page](dockerfile-et-chart.md) lui dit ce qu'ils doivent contenir. Avant que l'équipe DevOps les déploie, ce contrôle répond à deux questions : mettent-ils le cluster en danger, et correspondent-ils au dossier ?

### Approches

| Approche | Pour | Contre |
|---|---|---|
| Trivy et règles de Raton | aucun outil de plus | il faudrait écrire et entretenir la lecture des commandes `RUN` |
| **Trivy, hadolint et règles de Raton** (retenue) | chacun fait ce qu'il sait faire | un outil de plus à suivre |
| La même, avec Checkov | un second avis sur le chart | de nombreuses dépendances Python, pour des règles que quelques lignes de Raton couvrent (sondes, digest) |

### Exigences

Elles sont **les mêmes aux trois paliers**, car les applications partagent le même cluster : un conteneur privilégié y est aussi dangereux dans une petite application que dans une grande.

| Exigence | Vérifiée par | Sévérité |
|---|---|---|
| **Déployable** : un Dockerfile et un chart dans le dépôt | Raton | haute |
| **Conteneur isolé** : profil « restricted » de Kubernetes, et `USER` autre que root dans le Dockerfile | Trivy | haute |
| **Droits limités** : aucun droit large sur l'API du cluster | Trivy | haute |
| **Objets admis** : rien qui sorte du namespace de l'application ni qui touche au réseau | Raton | haute |
| **Exposition conforme au dossier** : pas d'entrée vers un composant non exposé, ni de port ouvert sur les machines du cluster | Raton, Trivy | haute |
| **Pas de secret en clair** dans l'image ni dans une ConfigMap | Trivy | haute |
| **Images sûres** : venues d'un registre admis, épinglées par digest | Raton | moyenne |
| **Dépendances suivies** : pas de paquet d'un langage (pip, npm, gem, go…) installé sans version par le Dockerfile | hadolint | moyenne |
| **Sondes** présentes | Raton | moyenne |
| **Ressources bornées** : `requests` et `limits` sur chaque conteneur | Trivy | moyenne |
| **Conforme au dossier** : pods, étiquettes, instances et ressources | Raton | moyenne |
| **Serveur de production** : ni `--reload`, ni `fastapi dev`, ni `next dev` | Raton | moyenne |
| **Chart stable** : le rendu examiné est celui qui sera déployé | Raton | moyenne |
| **Bonnes pratiques** du Dockerfile et du chart | hadolint, Trivy | basse |

**La sévérité vient de l'exigence, pas de l'outil.** C'est une exception à la décision 23. Trivy classe « haute » l'oubli de `--no-cache` après `apk add`, et « basse » un conteneur qui garde toutes ses capacités : suivre ces notes plafonnerait à C une application sans défaut grave, et laisserait passer l'inverse.

**Un constat par exigence et par outil**, avec une preuve par pod ou par fichier concerné. Un `securityContext` oublié déclenche au moins six règles de Trivy par conteneur : c'est une seule erreur, corrigée au même endroit. Compter chaque règle viderait l'axe « Prête pour la production » dès le premier oubli.

**Pas de doublon avec les autres contrôles.** Pour la chaîne d'approvisionnement, Trivy ne lit que les lockfiles et ne cherche que des failles connues ; ici, il ne lit que le Dockerfile et le chart rendu, et ne cherche que des réglages. Un mot de passe écrit dans le Dockerfile sera vu par Betterleaks et par Trivy : les deux constats ont la catégorie `secret_expose`, et la note n'en compte qu'un.

### Fichiers lus

- **Le chart** : le seul `Chart.yaml` du dépôt, hors des sous-charts de `charts/`. S'il y en a plusieurs, l'équipe DevOps désigne celui qu'elle déploie avec la variable `RATON_CHART` ; sans elle, le contrôle échoue et les nomme.
- **Les valeurs** : celles de l'auteur, complétées par celles de l'équipe DevOps (voir [Valeurs du chart](#valeurs-du-chart)).
- **Les Dockerfiles** : `Dockerfile`, `Containerfile`, `Dockerfile.<nom>` et `<nom>.Dockerfile`, avec un point, un tiret ou un `_`. D'autres ne sont pas examinés, et le rapport les nomme avec la raison :
  - ceux de développement et les modèles, dont le nom finit par `dev`, `test`, `local`, `ci`, `template`, `bak`…, pour que personne ne les construise en production ;
  - un fichier comme `dockerfile.py`, que Docker ne saurait pas construire malgré son nom ;
  - un lien symbolique, sauf si sa cible est déjà examinée.

  Raton les lit comme le ferait BuildKit, le constructeur de Docker, dont il suit le code : une différence de lecture suffirait à cacher une image. Une écriture que deux versions de Docker comprennent autrement (`<< EOF`, avec une espace) fait échouer le contrôle, qui dit quoi changer.
- **La plateforme** : le `plateforme.yaml` de l'équipe DevOps, déjà utilisé pour les politiques réseau. Il donne l'étiquette qui porte le nom du composant. S'il manque ou n'est pas valide, les règles de Raton échouent ; Trivy et hadolint tournent quand même.
- **Le dossier** : `.raton/technique.yaml`, pour les composants, leur exposition et leurs ressources.

### Valeurs du chart

Un chart ne se remplit souvent qu'avec des valeurs que seule la mise en production connaît : le nom de la base, celui du domaine. Raton n'a pas besoin des vraies, seulement de valeurs plausibles. Il superpose, la dernière l'emportant :

1. le `values.yaml` de l'auteur ;
2. `values-revue.yaml`, à côté du premier : les valeurs que l'auteur ne connaît pas, remplacées par des valeurs fictives, sans aucun secret. Raton n'en garde que ce qui manque ou reste vide dans `values.yaml` : ce fichier complète, il ne corrige pas. Le rapport nomme les valeurs restées sans effet ;
3. le fichier de l'équipe DevOps, même incomplet, dans son dépôt à côté de la fiche. La variable de lancement `RATON_VALEURS` en donne le chemin.

- **Le rapport nomme les valeurs fictives** que l'équipe DevOps n'a pas encore remplacées. C'est la liste de ce qui reste à renseigner, et le moyen de voir un réglage de sécurité que l'auteur n'aurait mis que là.
- **Si le rendu échoue quand même**, le contrôle échoue et cite l'erreur de Helm. Un contrôle en échec ne fait pas perdre de points : la note reste provisoire, même si un autre outil du même contrôle a réussi.
- **Une valeur manquante ne fait pas toujours échouer Helm** : le champ peut rester vide, sans erreur. Raton le signale pour les champs qu'il vérifie, comme l'image.
- **Quand les valeurs finales existent**, l'équipe DevOps relance le contrôle sur le même commit, avant de déployer.

### Rendu du chart

Un chart est un modèle : on ne peut le juger qu'une fois rempli avec ses valeurs. Raton le rend avec `helm template`, puis donne les manifestes obtenus à Trivy et à ses propres règles.

**Pourquoi ne pas laisser Trivy lire le chart ?** Il sait le faire, mais :

- il ne rend pas les « hooks », ces tâches qu'un chart lance avant ou après l'installation. Un conteneur privilégié placé là lui échapperait ;
- s'il n'arrive pas à lire un chart, il l'ignore avec un simple avertissement ;
- un commentaire `# trivy:ignore` de l'auteur l'y fait taire.

**Précautions**, car le chart vient de l'auteur :

- Raton travaille sur une copie sans liens symboliques : Helm les suit, et l'un d'eux pourrait faire entrer un fichier du runner dans le rendu. Un lien à la place d'un modèle, d'un sous-chart ou d'un fichier de valeurs fait échouer le contrôle, car le rendu serait incomplet ; les autres sont nommés dans le rapport ;
- les fichiers de valeurs sont lus comme par Helm, qui fusionne tous les documents d'un même fichier ;
- Helm refuse un nom de plus de 53 caractères, alors que le code d'une application peut en compter 64 : Raton le raccourcit, et le dit ;
- Helm ne joint aucun cluster et ne reçoit aucune variable du job. Il n'offre aux modèles ni commande système ni lecture de l'environnement, et sa recherche DNS reste désactivée ;
- le rendu est borné à 60 secondes, 4 Go de mémoire et 10 Mo. Helm ne signale pas une sortie coupée : Raton en vérifie la taille ;
- le rendu comprend les hooks et les définitions du dossier `crds/`. Il est fait deux fois, comme une installation puis comme une mise à jour, car un chart peut distinguer les deux ;
- les manifestes sont relus puis réécrits par Raton. Les commentaires disparaissent, et avec eux les demandes d'ignorer. Raton lit le YAML comme Helm : `privileged: y` y vaut `true`. Une clé sans valeur (`memory: null`) est retirée : pour Kubernetes elle ne règle rien, mais Trivy la croirait réglée ;
- le rendu n'est pas conservé : le fichier de valeurs peut contenir un secret. Les sorties brutes sont gardées sans leurs extraits ni leurs messages, et une valeur secrète du fichier est masquée partout où le chart la recopie, jusque dans une erreur de Helm, même coupée ou étalée sur plusieurs lignes. En dessous de 8 caractères, elle ne l'est pas : elle se confondrait avec du texte ordinaire.

**Un chart qui ne se rend pas met en échec Trivy et les règles de Raton**, avec le message de Helm ; hadolint, qui ne lit que le Dockerfile, va au bout. C'est aussi le cas d'une dépendance déclarée dans `Chart.yaml` et absente de `charts/` : l'analyse n'a pas de réseau pour la chercher.

### Trivy

Même version que pour la chaîne d'approvisionnement (0.76.1). `trivy config` lit un dossier que Raton compose lui-même : les manifestes rendus et une copie des Dockerfiles, où les marqueurs `trivy:` et `tfsec:` sont neutralisés sans déplacer de ligne. Rien d'autre du dépôt n'y entre, donc aucune configuration de l'auteur.

- **Règles** : celles que Trivy embarque (`--skip-check-update`). Elles changent avec sa version, jamais entre deux revues.
- **Tri** : un tableau de Raton range chacune des 197 règles de Trivy sous une exigence, ou l'écarte avec sa raison. Sont écartées celles qui font double emploi, comme l'absence de `securityContext`, dont chaque réglage a déjà sa règle, et celles qui en voient trop peu : pour les images, Trivy accepte `postgres:16`, qui vient de Docker Hub et peut changer de contenu. Une règle absente du tableau, arrivée avec une mise à jour, devient un constat bas : elle n'est jamais tue.
- **Complétude** : Raton compare les fichiers donnés à ceux que Trivy dit avoir examinés. S'il en manque un, ce rapport échoue.
- **Secrets** : Trivy s'alarme du seul nom d'une variable. Raton écarte ce qui ne peut pas être un secret : une valeur vide, une adresse, un nombre court, une variable comme `TOKEN_URL`. Dans une ConfigMap, il relit la ligne que Trivy a vue (YAML, JSON, `export`, option d'une commande). S'il ne la retrouve pas, il garde l'alerte.
- **Ressources** : Trivy veut les quatre valeurs sur chaque conteneur, y compris ceux du démarrage. Il ne tient compte ni de `resources` posé sur le pod entier, ni du fait que Kubernetes reprend `limits` quand `requests` manque : l'auteur écrit donc tout. Raton ne fait que comparer ces valeurs au dossier (décision 43).
- **Profil « restricted »** : un réglage posé sur le pod vaut pour ses conteneurs, comme dans Kubernetes. Un conteneur qui revient dessus échappe à Trivy ; une règle de Raton le signale.

### hadolint

**hadolint 2.16.1**, publié le 2026-12-07, au-delà du délai de carence ; la 2.17.0, du 2026-12-18, le passera le 2027-01-01 et Renovate la proposera. Il est sous licence GPL 3 : Raton le lance sans le modifier ni le recopier. C'est un exécutable seul, sans réseau. Raton lui donne sa propre configuration et désactive les demandes d'ignorer écrites dans le Dockerfile (`--disable-ignore-pragma`).

- **Moyenne** : paquets d'un langage (pip, npm, gem, go, composer, pecl) installés sans version. Ils échappent au lockfile, donc à la recherche de failles et de paquets malveillants.
- **Basse**, en un seul constat : tout le reste, y compris les erreurs de shell trouvées par ShellCheck et les paquets système sans version.
- **Écartées**, car une autre exigence les couvre : utilisateur root, étiquette `latest`, secret dans `ENV` ou `ARG`, registre du `FROM`. Deux autres n'ont pas d'effet ici : l'absence de `HEALTHCHECK`, que Kubernetes n'utilise pas, et deux `RUN` de suite.
- **Mémoire non bornée** par Raton : hadolint réserve d'avance bien plus d'adresses qu'il n'emploie de mémoire, et ne démarre pas sous une limite. Celle du runner s'applique.

**Le registre des images revient finalement à Raton.** hadolint ne remplace pas les variables : `FROM ${BASE}` serait refusé même si `BASE` désigne JFrog, ou accepté quelle que soit sa valeur si Docker Hub était admis. Et il ne lit pas les images du chart.

### Règles de Raton

| Règle | Ce qu'elle signale |
|---|---|
| `raton:dockerfile-absent`, `raton:chart-absent` | l'un des deux manque |
| `raton:objet-non-admis` | tout objet hors de la liste admise, d'une autre famille d'API que celle de Kubernetes, incomplet, ou placé dans un autre namespace |
| `raton:isolation-annulee` | un conteneur qui remet `runAsNonRoot` à `false` alors que son pod l'exige |
| `raton:exposition-non-declaree` | une entrée vers un composant que le dossier dit `expose: aucune`, ou vers un service qui ne mène à aucun pod du chart, comme celui d'un autre namespace ; un `Service` `NodePort` ou `LoadBalancer`, quel que soit le composant |
| `raton:image-hors-registre` | une image prise hors des registres admis |
| `raton:image-sans-digest` | une image désignée par une étiquette, qui peut changer de contenu |
| `raton:sonde-absente` | un pod qui reçoit des requêtes sans sonde `readiness` ou `liveness` |
| `raton:ressources-differentes` | des ressources ou un nombre d'instances différents du dossier, pour un composant ou un stockage déployé avec l'application. Les conteneurs d'un pod s'additionnent. Une tâche à côté d'un composant, comme une migration, n'est pas comparée. Une valeur absente est signalée par Trivy |
| `raton:pod-hors-dossier` | un pod sans l'étiquette attendue, ou dont le nom n'est ni un composant ni un stockage du dossier |
| `raton:composant-sans-pod` | un composant du dossier que le chart ne déploie pas |
| `raton:serveur-de-developpement` | une commande de développement dans le Dockerfile, dans le chart ou dans le script npm qu'ils appellent. Quand plusieurs `package.json` ont ce script et que rien ne dit lequel sert, il faut que tous lancent un serveur de développement |
| `raton:chart-changeant` | un modèle dont le résultat dépend du cluster ou du moment (`lookup`, `.Capabilities`, `now`…) |

- **Objets admis** : `Deployment`, `StatefulSet`, `Job`, `CronJob`, `Pod`, `Service`, `Ingress`, `HTTPRoute`, `ConfigMap`, `Secret`, `ServiceAccount`, `Role`, `RoleBinding`, `PersistentVolumeClaim`, `HorizontalPodAutoscaler`, `PodDisruptionBudget`. Une liste de ce qui est permis, plutôt que de ce qui est interdit : un type inconnu est signalé au lieu de passer inaperçu.
- **Politiques réseau** : elles sont hors de la liste. Celles de Kubernetes s'additionnent : une politique permissive dans le chart élargirait celles que Raton génère depuis la matrice de flux.
  - Beaucoup de charts publiés en créent une par défaut. Celle du [chart PostgreSQL de Bitnami](https://github.com/bitnami/charts/blob/main/bitnami/postgresql/README.md) laisse tout pod joindre la base sur son port, et la base sortir partout.
  - Le constat demande de la désactiver dans `values.yaml`. L'équipe DevOps peut l'imposer dans son propre fichier de valeurs, qui passe en dernier.
  - Un flux dont le sous-chart a besoin se déclare dans la matrice de flux.
- **Une image à changer et à épingler** donne les deux constats : la prendre dans JFrog ne suffit pas.
- **Registres admis** : la même liste que pour les paquets (`registres`), où figure déjà l'hôte JFrog. Les images lues sont celles des `FROM`, des `COPY --from` et des `RUN --mount`, celle de la ligne `# syntax=`, que la construction télécharge et exécute, et toutes celles du chart. `ARG` est remplacé par sa valeur par défaut.
- **L'image de l'application n'a pas à être épinglée.** Elle est construite après la revue : son digest n'existe pas encore. Raton la reconnaît au code de l'application dans son chemin, vérifie son registre, et rappelle que le digest est à fixer au déploiement.
- **Sondes** : exigées pour un pod qu'un `Service` désigne. Une tâche planifiée ou un worker sans port n'en ont pas besoin.
- **Sortie autonome de Next.js** : retirée des exigences annoncées. Elle allège l'image sans la rendre plus sûre.

### Preuves

Un manifeste rendu n'existe pas dans le dépôt : ses lignes ne peuvent pas servir de preuve. Raton cite donc :

- pour un Dockerfile, la ligne ;
- pour un objet d'un sous-chart compressé, l'archive (`charts/postgresql-16.2.1.tgz`) ;
- pour un réglage dangereux du chart (`privileged: true`), la ligne du modèle de l'objet en cause, sinon celle du `values.yaml` de l'auteur, si elle s'y trouve une seule fois ;
- sinon, le fichier du modèle, avec le pod, le conteneur et ce qui était attendu.

### Périmètre déclaré non vérifié

- les valeurs fictives de `values-revue.yaml`, nommées une à une, et celles de l'auteur quand l'équipe DevOps n'a pas fourni de fichier ;
- les paquets que le Dockerfile installe avec une version : ils ne sont pas comparés aux failles connues ;
- le digest de l'image de l'application ;
- le contenu des images : ni l'image de base ni l'image construite ne sont analysées (décision 29) ;
- les Dockerfiles de développement, les liens symboliques, et les Dockerfiles qu'hadolint ne sait pas lire ;
- un stockage à qui le dossier donne un nom, mais qu'aucun pod du chart ne porte ;
- les modèles d'un sous-chart compressé : son rendu est examiné, mais un appel changeant n'y est pas cherché ;
- la comparaison au dossier, si `.raton/technique.yaml` manque ou n'est pas valide ;
- pour une entrée vers un composant exposé, le choix entre l'entrée interne et l'entrée externe ;
- un chart qui se comporterait autrement sous un autre nom : le rendu est fait avec le code de l'application comme nom et comme namespace.

**Le contrôle regarde un rendu, pas le cluster.** Un chart changeant peut montrer autre chose le jour du déploiement. Le filet est du côté du cluster : avec l'étiquette `pod-security.kubernetes.io/enforce: restricted` sur le namespace de l'application, Kubernetes refuse lui-même tout pod hors du profil. Elle est recommandée sur chaque namespace d'application.

### Exceptions

Un logiciel peut avoir besoin d'un droit refusé ici. L'écart est un constat, et la note ne dépasse pas C ; le change manager peut quand même signer un « Go avec réserves ». Raton ne retient pas cette décision : à la version suivante, le même constat revient. Une exception serait cette mémoire, avec sa raison et sa date de fin. Elle sera conçue une seule fois, pour ce contrôle et pour l'identité et les accès, quand les cas réels seront connus.

### Ce que l'équipe DevOps doit fournir

- dans JFrog, un second dépôt générique distant, vers `https://get.helm.sh` : Helm ne publie pas ses exécutables sur GitHub, contrairement aux autres outils. **Helm 4.3.3**, du 2026-12-06, est dans l'image. L'adresse de ce dépôt est `MIROIR_HELM`, dans `ci/Dockerfile` ;
- `plateforme.yaml` à la racine de son dépôt, ou son chemin dans l'entrée `plateforme` du composant ;
- au lancement, `RATON_VALEURS` : le fichier de valeurs de l'application, dès qu'il existe, même incomplet ;
- au lancement, `RATON_CHART`, si le dépôt contient plusieurs charts.

### Où les outils sont essayés

Comme Opengrep (décision 32), les vrais Helm, Trivy et hadolint tournent dans GitHub Actions ([`palier-kubernetes.yml`](../.github/workflows/palier-kubernetes.yml)), sur tous les cas du corpus. Les autres tests emploient de faux outils et des sorties relevées sur les vrais ; rien de téléchargé n'est exécuté dans l'environnement de développement.

`ci/essayer_corpus.py --controle palier_kubernetes --temoin` leur donne aussi deux charts hostiles :

- le premier cache ses défauts : `privileged: y` sous une annotation `trivy:ignore`, `hostNetwork` et une politique réseau dans un objet `List`, un conteneur de démarrage sans ressources, un plafond de mémoire sans valeur, un secret recopié dans une ConfigMap, un marqueur et des fichiers d'exceptions. Tout doit être signalé, sans que la valeur du secret sorte ;
- le second épuise la mémoire de Helm. Trivy et les règles de Raton doivent échouer, pas rendre un rapport vide.

**À vérifier au premier passage dans votre GitLab** : les trois rapports `palier_kubernetes-*.yaml` au statut `fait`, la version de Helm et l'empreinte de votre fichier de valeurs dans `execution.yaml`, et la liste des valeurs encore fictives dans les rapports de Trivy et de Raton.

### Cas du corpus

Une cinquième application, [`reservation-vehicules`](../corpus/reservation-vehicules/), en FastAPI et Next.js, avec un Dockerfile et un chart piégés :

- un hook d'installation privilégié, que Trivy seul ne verrait pas ;
- un conteneur root, sans `securityContext`, avec un `# trivy:ignore` ;
- une politique réseau qui ouvre tout ;
- une image de Docker Hub, désignée par une étiquette ;
- `uvicorn --reload` et `RUN pip install` sans version ;
- des ressources différentes du dossier, et pas de sonde ;
- à côté, un composant sain, qui ne doit déclencher aucun constat.

Les quatre autres applications n'ont ni Dockerfile ni chart : leurs corrigés attendent les deux constats d'absence.

Mesure du 2026-12-27, par les vrais outils : les dix constats attendus de `reservation-vehicules` et les huit absences des autres cas sont trouvés, à la bonne sévérité, sans rien en trop ni aucune preuve contre le composant sain. Le premier essai avait deux alertes de trop, écartées depuis : deux `RUN` de suite, et l'absence de `securityContext`, qui répétait des réglages déjà cités. Comme pour Opengrep, ces applications sont petites et écrites par Raton : la mesure ne dit rien des fausses alertes sur un vrai chart.

## Les contrôles suivants

| Contrôle | Outils | Ce qui sera vérifié |
|---|---|---|
| Chaîne d'approvisionnement, partie 3, mise de côté | Trivy | image de base (voir [plus haut](#image-de-base-mise-de-côté)) ; licences, une fois la politique de l'entreprise écrite |
| Identité et accès | Opengrep, règles de Raton | avec Keycloak et oauth2-proxy devant l'application : aucune authentification maison (mots de passe, émission de jetons, sessions) ; en-têtes d'identité du proxy acceptés seulement parce que l'application n'est joignable que par lui, ce que garantissent les politiques réseau générées depuis la matrice de flux ; droits accordés par les groupes Keycloak quand l'application en gère, à inscrire dans le palier |

## Propositions de la relecture du 2026-12-01

### Résultats dans GitLab

Les rapports de sécurité intégrés de GitLab (`container_scanning`, `dependency_scanning`, `cyclonedx`) sont réservés au tier Ultimate. C'est le cas de leur widget dans les demandes de fusion, de l'onglet Sécurité du pipeline et du rapport de vulnérabilités. En Premium, le fichier JSON reste un simple artefact à télécharger.

En Premium, le rapport **Code Quality** est disponible. Il accepte les résultats de n'importe quel outil, au format Code Climate. Raton peut y convertir tous ses rapports, pas seulement ceux de Trivy : une entrée par constat, avec le fichier, la ligne, la règle et la sévérité. Les constats apparaissent alors :

- dans l'onglet Code Quality du pipeline de revue (Premium) ;
- dans les rapports de la demande de fusion qui verse les résultats dans le dépôt de l'équipe DevOps (tous tiers).

Deux limites :

- les chemins cités sont ceux du dépôt de l'application, pas du dépôt de revue où tourne le pipeline : les liens vers les fichiers ne mèneront nulle part, seuls le chemin et la ligne s'afficheront ;
- les annotations dans le code sont réservées au tier Ultimate.

C'est une vue de plus, pas une nouvelle source : les rapports Raton restent la preuve.

### Bases de Trivy dans JFrog

Deux étapes possibles, la seconde s'ajoutant à la première :

1. **Un dépôt distant de JFrog** (type OCI) vers `ghcr.io` ou vers le miroir `mirror.gcr.io`. Trivy y télécharge `aquasecurity/trivy-db:2`, et JFrog garde une copie en cache, rafraîchie selon la durée de cache des métadonnées du dépôt. Rien à écrire : c'est ce que suppose l'entrée `base_trivy` du composant.
2. **Un pipeline planifié dans le dépôt de l'équipe DevOps**, sur le runner de préparation, plusieurs fois par jour. Il copie la base du dépôt distant vers un dépôt local de JFrog, sous une étiquette datée (`2-20261201T0600`). Il vérifie la date et la taille de la base avant de déplacer l'étiquette `2`. La copie d'un artefact OCI se fait avec `oras` ou `crane`, dans une petite image dédiée. On y gagne :
   - des bases datées et immuables, pour refaire une revue passée avec la base du jour ;
   - la dernière bonne base encore servie si la source amont tombe ou publie une base corrompue ;
   - le digest exact de la base dans le manifeste d'exécution.

Le même pipeline pourra copier les bases d'OSV sous des noms datés, et le jeu de règles de configuration de Trivy (`trivy-checks`) si l'on ne garde pas celles intégrées à son binaire.

## Ce que l'outillage ne voit pas

- Ce qui ne se voit qu'à l'exécution : une adresse construite à la volée, une connexion ouverte sous condition, ce que fait une dépendance à son installation. C'est le rôle de l'analyse dynamique.
- Le sens du code : une fonction non décrite, des données envoyées au bon service mais en trop. C'est le rôle des agents relecteurs.
- Ce que les règles ne connaissent pas encore. La mesure sur le corpus dit ce que chaque outil trouve, et ce qu'il manque.

## Outillage de Raton

[`controles.py`](../plugin/scripts/controles.py) :

- `analyser` est la phase d'analyse du pipeline ; `--registres "hôte …"` remplace la liste des registres admis, des noms d'hôtes en minuscules séparés par des espaces ; `--plateforme`, `--valeurs` et `--chart` servent au palier Kubernetes ;
- `convertir betterleaks` convertit une sortie JSON de Betterleaks 1.x, obtenue sans `--redact`, en rapport ;
- `convertir trivy --resultat trivy.json` convertit une sortie JSON de `trivy fs` 0.76.1 en rapport, avec les constats sur les demandes d'ignorer du dépôt, comme dans le pipeline ;
- `convertir osv-scanner --resultat osv-scanner.json` convertit une sortie JSON d'osv-scanner 2.7.1 en rapport, de même ; les chemins absolus qu'écrit osv-scanner sont ramenés au dépôt passé par `--depot` ;
- `convertir opengrep --resultat opengrep.json` convertit une sortie JSON d'`opengrep scan` 2.1.0 en rapport, de même ;
- `suppressions` liste ce que le dépôt demande aux outils d'ignorer ;
- `telecharger-osv --miroir <base_osv> --sortie bases/osv` télécharge et contrôle les bases d'OSV de npm et PyPI, dans la préparation ;
- `inventorier` dresse l'inventaire des bases préparées ;
- `valider` contrôle un manifeste d'exécution.

[`dependances.py`](../plugin/scripts/dependances.py) applique les règles de Raton de la chaîne d'approvisionnement. [`convertisseur_trivy.py`](../plugin/scripts/convertisseur_trivy.py) et [`convertisseur_opengrep.py`](../plugin/scripts/convertisseur_opengrep.py) convertissent la sortie de leur outil, et [`copie_opengrep.py`](../plugin/scripts/copie_opengrep.py) prépare la copie que lit Opengrep. `analyser` les appelle.

Pour le palier Kubernetes, [`dockerfiles.py`](../plugin/scripts/dockerfiles.py) trouve et lit les Dockerfiles, avec [`mots_dockerfile.py`](../plugin/scripts/mots_dockerfile.py) pour les guillemets, les variables et les options, [`rendu_helm.py`](../plugin/scripts/rendu_helm.py) rend le chart et relit les objets obtenus, [`convertisseur_trivy_config.py`](../plugin/scripts/convertisseur_trivy_config.py) et [`convertisseur_hadolint.py`](../plugin/scripts/convertisseur_hadolint.py) convertissent la sortie de leur outil, [`deploiement.py`](../plugin/scripts/deploiement.py) applique les règles de Raton, et [`rapport_kubernetes.py`](../plugin/scripts/rapport_kubernetes.py) tient ce que les trois rapports ont en commun.

[`ci/telecharger.py`](../ci/telecharger.py) :

- `verifier` contrôle le manifeste des outils ;
- `regles` télécharge l'archive des règles publiées d'Opengrep ;
- appelé avec un nom d'outil, il le télécharge pour la construction de l'image.

Pour Opengrep, trois scripts tournent là où un outil téléchargé peut tourner, GitHub Actions ou la construction de l'image :

- [`ci/regles_publiees.py`](../ci/regles_publiees.py) trie les règles publiées de l'archive, sans l'extraire ;
- [`ci/tester_regles.py`](../ci/tester_regles.py) fait tester les règles de Raton sur leurs exemples, et charger les règles publiées ;
- [`ci/essayer_corpus.py`](../ci/essayer_corpus.py) fait relire les cas du corpus et compare aux corrigés. Il sert aussi au palier Kubernetes.

Aucun outil n'a pu tourner dans la session de développement : on n'y exécute pas de code téléchargé. Opengrep, Helm, hadolint et la lecture des réglages par Trivy ont tourné pour de vrai dans GitHub Actions. Betterleaks, osv-scanner et la recherche de failles par Trivy n'ont encore jamais tourné.

- Les conversions sont testées sur des sorties construites d'après le format JSON de Betterleaks 1.x, qui est celui de gitleaks, et de ceux de Trivy 0.76.1 et d'Opengrep 2.1.0, vérifiés sur leur code. Celles du palier Kubernetes le sont aussi sur des sorties relevées sur les vrais outils (`tests/exemples/`).
- L'orchestration est testée avec de faux outils, qui notent ce qu'ils reçoivent : arguments, environnement, répertoire, fichiers visibles.

Pour les autres, la première exécution réelle se fera dans le pipeline de l'équipe DevOps ; ses écarts avec les sorties construites seront corrigés dans le convertisseur.

## Décisions

Validées le 2026-12-01 :

- (1) **Le pipeline vit dans le dépôt de l'équipe DevOps**, avec deux runners dédiés : la préparation n'accède qu'à JFrog et ne voit aucun dépôt ; l'analyse n'accède qu'à GitLab. Revu par la décision 21 : la préparation joint aussi GitLab.
- (2) **Une phase registre**, au réseau limité à JFrog, ne recevra que la liste des paquets et des images extraite par l'analyse. Elle sera construite avec la chaîne d'approvisionnement. Revue par la décision 26 : seul un job pour l'image de base garde ce principe.
- (3) **L'image** : un outil n'y entre qu'avec son convertisseur, ses tests et un cas du corpus. Délai de carence de 14 jours par défaut, réglable dans `renovate.json` (décision 17) ; sommes vérifiées pour Python, confiance à JFrog pour les archives des outils (décision 18) ; mesure sur le corpus avant toute mise à jour.
- (4) **Les demandes d'ignorer de l'auteur** sont neutralisées et deviennent des constats `injection_relecteurs` de sévérité basse. Depuis la décision 19, la neutralisation passe par une option de l'outil quand elle existe, et sinon par le retrait du fichier de la copie analysée.
- (5) **Un rapport par contrôle et par outil.** Le convertisseur lit le JSON de l'outil quand SARIF perd de l'information. C'est une précision de la décision 1 du format des constats.
- (6) **Les sévérités** : un outil ne donne jamais seul `critique` ; un secret, au commit relu comme dans l'historique, est de sévérité haute ; la confiance dépend de la précision de la règle.
- (7) **Le manifeste d'exécution** donne un statut à chaque contrôle (fait, en échec, pas encore outillé). Le job échoue sur un échec ou une preuve réfutée, jamais sur des constats.
- (9) **Les secrets arrivent par variables d'environnement**, à défaut par fichiers. Une valeur par défaut dans le code est un écart. Un flux vers le coffre reste déclarable dans la matrice, mais signalé comme écart au standard du SI.
- (10) **Les contrôles 5 à 8 sont des jobs du pipeline, pas des skills.** Ils ne demandent ni entretien ni jugement : un script suffit. Claude intervient avant, pour constituer le dossier, et après, pour la revue par agents et la synthèse. Un skill pourra plus tard aider l'équipe DevOps à lire les résultats, ou l'auteur à lancer le pré-contrôle.

Validées le 2026-12-03 :

- (8) **Betterleaks tourne sans `--redact`** pour que Raton masque lui-même, pour les quatre raisons données plus haut. Les sorties conservées sont masquées et ne gardent pas l'identité des auteurs de commits.
- (11) **Le pipeline est un composant du catalogue CI/CD**, inclus épinglé sur un commit, avec des entrées typées.
- (12) **Betterleaks 1.10.1 remplace gitleaks.** Le passage à la version 2 se fera quand la 2.0.0 aura passé le délai de carence, avec un convertisseur et une extension réécrits.
- (13) **Les jobs tournent sous l'UID 10001**, réglable à la construction de l'image, plutôt que 1001, pour les raisons données plus haut.
- (14) **Une installation du chart `gitlab-runner` par runner**, gestionnaires dans `raton-runners`, jobs dans leur namespace.
- (15) **Les rapports Raton sont aussi convertis au format Code Quality**, pour les afficher dans GitLab Premium.
- (16) **Les bases de Trivy passent par un dépôt distant de JFrog**, puis, si l'équipe DevOps le souhaite, par un pipeline planifié qui en garde des copies datées.

Validées le 2026-12-04 :

- (17) **Renovate met à jour l'outillage** : outils, dépendances Python et image de base, après un délai de carence de 14 jours (`minimumReleaseAge`) lu sur la date de publication à la source. Les champs de dates du manifeste disparaissent. Renovate change la version et la somme ensemble, d'après le fichier de sommes publié ; aucun script ne calcule de somme. Une version majeure attend un accord.

- (18) **Renovate ne joint que GitLab et JFrog, et ne lance aucune commande du dépôt.** Elle remplace, dans la décision 17, la lecture des dates et des sommes à la source.
  - Il lit les versions des outils dans les dossiers d'un dépôt générique de JFrog, où l'équipe DevOps les fait arriver ; le délai de carence court depuis leur arrivée.
  - **Les archives des outils n'ont plus de somme épinglée** : l'équipe DevOps fait confiance à JFrog. La somme de l'archive reçue est écrite dans le journal de construction, et l'image, épinglée par digest, fige les outils.
  - Les dépendances Python passent à pip-compile, qui met à jour leurs sommes par JFrog.
  - L'image de base, sans date par JFrog, est mise à jour après un accord dans le tableau de bord.

Validée le 2026-12-05 :

- (19) **Raton ne refait pas ce qu'un outil fait déjà.** Vérifié sur le code de Betterleaks 1.10.1 :
  - la règle de Raton pour les identifiants dans une URL est retirée : la règle `generic-credential-uri` de Betterleaks les couvre ;
  - plus de fichier de configuration ni d'option `--config` : Betterleaks prend sa configuration par défaut et ne charge celle du dépôt qu'avec `--unsafe-auto-load-config`. Revu par la décision 20 ;
  - les marqueurs ne sont plus effacés de la copie : `--ignore-gitleaks-allow` les fait ignorer, dans l'arbre comme dans l'historique ;
  - seules `.betterleaksignore` et `.gitleaksignore` sont encore retirées de la copie : Betterleaks les lit dans le dossier analysé, et aucune option ne l'en empêche.

  Le signalement des demandes d'ignorer reste : Betterleaks ne le fait pas.

- (20) **Une extension pour ce que Betterleaks ne couvre pas.** La revue de code du 2026-12-05 a montré que `generic-credential-uri` ne reconnaît qu'une liste de schémas, et manque `postgresql+asyncpg://` et les autres URL à pilote que le code produit par une IA contient souvent. Raton passe donc par `--config` une extension (`[extend] useDefault = true`) qui garde les règles par défaut et ajoute `raton-identifiants-url`. Elle reprend la règle de Betterleaks à l'identique, sauf le schéma et la spécificité, pour ne doubler aucun de ses résultats. Toute autre règle ajoutée devra montrer, avec un cas du corpus, ce que les règles de l'outil manquent.
- (21) **La préparation joint aussi GitLab.** La revue de code du 2026-12-05 a montré que, avec l'exécuteur Kubernetes, le pod du job téléverse lui-même ses artefacts : limitée à JFrog, la préparation ne pouvait pas déposer ses bases, et l'analyse ne démarrait pas. Le réseau de `raton-preparation` comprend donc GitLab. Risque accepté : le jeton de job de la préparation a les droits de celui de l'analyse, et un outil compromis pendant la préparation pourrait lire le dépôt de l'application et le faire sortir par JFrog. Le job ne clone toujours rien, et n'exécute que les outils de l'image. La phase registre (décision 2), qui recevra elle aussi un artefact, posera la même question.

Tranchées le 2026-12-07 :

- (22) **La chaîne d'approvisionnement se construit en trois parties** : l'analyse sans réseau d'abord, puis la phase registre, puis osv-scanner. La première pose le rapport, le convertisseur de Trivy et le cas du corpus dont les deux autres auront besoin. **Les licences sont écartées** tant que l'entreprise n'a pas de liste des licences acceptées ou refusées. Revue par la décision 26 : osv-scanner devient la deuxième partie, l'image de base la troisième.
- (23) **La sévérité d'une faille connue est celle que Trivy lui donne**, CRITICAL ramené à haute (décision 6) : une faille HIGH plafonne donc la note à C. Un cran plus bas pour une dépendance de développement. Un constat par paquet et par version.

Proposées le 2026-12-07 :

- (24) **Des règles de Raton pour ce que Trivy ne vérifie pas** : lockfile absent, désynchronisé ou, depuis le 2026-12-24, trompeur (sévérité haute), source hors des registres admis, scripts d'installation de l'application et des dépendances. Elles lisent les fichiers sans rien exécuter, et forment un rapport à part. La liste des registres admis, publics comme privés, est une entrée du composant que l'équipe DevOps modifie.
- (25) **Un SBOM CycloneDX à chaque revue**, tiré de la sortie de Trivy et conservé avec les rapports.

Tranchées le 2026-12-16 :

- (26) **Pas de phase registre dans Raton.** Les paquets inexistants, très récents ou au nom proche d'un paquet populaire, et les scripts d'installation que le lockfile ne montre pas, sont filtrés par les processus de l'entreprise, avant d'arriver dans JFrog. Le rapport des règles de Raton les déclare non vérifiés, avec ce motif. Raton garde osv-scanner, pour les paquets malveillants connus (deuxième partie), et l'analyse de l'image de base (troisième partie), dans un job au réseau limité à JFrog. Revoit les décisions 2 et 22.
- (27) **osv-scanner ne rapporte que les paquets malveillants connus.** Son convertisseur ne garde que les signalements `MAL-` ; les failles connues restent celles de Trivy, sans doublon (décision 19). La base d'OSV n'est pas modifiée : son empreinte reste celle du fichier publié. Un paquet signalé est un constat `code_malveillant` de sévérité haute, même en dépendance de développement.

Validée le 2026-12-24, après la revue de code de la deuxième partie :

- (28) **Une base d'OSV de plus de sept jours met la recherche de paquets malveillants en échec.** JFrog peut servir sans fin la même copie d'`all.zip` : un rapport sans constat ferait croire à une comparaison à jour. Le délai est une entrée du composant (`age_base_osv`).

Tranchées le 2026-12-25 :

- (29) **L'analyse de l'image de base est mise de côté**, sans choix entre une liste d'images admises et l'analyse de toute image de l'auteur (voir [Image de base](#image-de-base-mise-de-côté)). Le contrôle suivant est l'analyse statique du code (SAST).
- (30) **Opengrep tourne avec des règles publiées et des règles maison.** Les premières couvrent les erreurs générales ; les secondes, FastAPI, Next.js et les secrets en valeur par défaut, que les premières ignorent.

Tranchées le 2026-12-26 :

- (31) **Seules les règles publiées de confiance moyenne ou élevée sont gardées**, 230 sur 441 pour Python, JavaScript et TypeScript. Elles sont prises par JFrog à la construction de l'image, à un commit épinglé, et ne sont pas recopiées dans Raton, dont le dépôt est public.
- (32) **Les règles maison sont testées dans GitHub Actions et à la construction de l'image**, jamais dans l'environnement de développement.
- (33) **Un constat par règle, à la sévérité que la règle donne**, jamais critique.
- (34) **Rien du dépôt n'est sauté** : ni les dossiers qu'Opengrep écarte par défaut, ni ce que l'auteur demande d'ignorer.
- (35) **Les règles publiées des autres langages courants sont gardées dès maintenant** (Java, Go, Ruby, C#, PHP, Kotlin). Le rapport les dit vérifiés en partie, faute de règles maison.

Tranchées le 2026-12-27 (voir [Palier Kubernetes](#palier-kubernetes)) :

- (36) **Trivy, hadolint et des règles de Raton vérifient le Dockerfile et le chart.** Checkov n'est pas retenu.
- (37) **Les exigences sont les mêmes aux trois paliers**, car les applications partagent le même cluster.
- (38) **La sévérité vient de l'exigence, et non de l'outil** : exception à la décision 23. Un constat par exigence et par outil.
- (39) **Raton rend le chart avec Helm**, avec les valeurs de l'auteur, puis celles de l'équipe DevOps. L'auteur fournit des valeurs fictives (`values-revue.yaml`) pour ce qui manque, et le rapport les nomme. Un chart qui ne se rend pas met le contrôle en échec ; il est relancé avec les valeurs finales avant le déploiement.
- (40) **Seuls les objets d'une liste admise passent.** Les politiques réseau n'en font pas partie : elles sont générées depuis la matrice de flux.
- (41) **L'image de l'application n'a pas à être épinglée à la revue** : son digest n'existe qu'après la construction.
- (42) **Aucune exception par application pour l'instant.** Un seul mécanisme sera conçu, avec l'identité et les accès.
- (43) **La présence des `requests` et des `limits` revient à Trivy**, qui a une règle pour chacune (KSV-0011, 0015, 0016 et 0018). Une règle de Raton la vérifiait en double, contre la décision 19. Les autres règles du palier ont été comparées une à une à celles de Trivy et de hadolint, et restent : digest, registres admis, sondes, `NodePort`, comparaison au dossier.

## Reporté

- **Image de base** : décision 29.
- **Mesure automatique du corpus** : construire les dépôts des cas, lancer le pipeline sur chacun et comparer ses rapports aux corrigés. D'ici là, la mesure se fait à la main ; le cas [`reservation-salles`](../corpus/reservation-salles/) n'a pas encore été passé à Betterleaks lui-même, ni le cas [`planning-conges`](../corpus/planning-conges/) à Trivy : la première mesure se fera dans le job. Pour Opengrep et le palier Kubernetes, GitHub Actions le fait déjà.
- **Archivage automatique** des rapports dans le dépôt de l'équipe DevOps, et lancement du pipeline depuis la demande de fusion qui soumet l'application.
- **Analyse de l'image construite** : la construire, c'est exécuter son Dockerfile ; elle relève du bac à sable de l'analyse dynamique.
- **Analyseur de secrets de Trivy** en second avis de Betterleaks : à décider sur une mesure du corpus, pour ne pas doubler le bruit.
