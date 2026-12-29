# Format du DAT

Statut : **validé** le 2026-11-08, complété les 2026-11-13 et 2026-11-17. Format `raton/technique/v1` depuis le 2026-12-29 : la partie intention a rejoint la [fiche de qualification](qualification.md), et la partie technique dit ce que le code fait dans chaque système qu'il joint. Les décisions sont rappelées à la fin, dans [Décisions](#décisions).

Le DAT (dossier d'architecture technique) décrit comment une application soumise à la revue est construite, à un commit donné. Il sert :

- à l'équipe DevOps, pour trancher la qualification devant ce que fait le code, puis pour dimensionner et déployer ;
- aux contrôles, et à la comparaison avec la revue aveugle.

Ce que l'application **doit** faire n'est pas ici : c'est la [fiche de qualification](qualification.md), écrite par le métier sans partir du code. Le schéma fait foi : [`technique.schema.json`](../../plugin/schemas/technique.schema.json). Le skill [`dat`](../../plugin/skills/dat/SKILL.md) aide à le remplir.

## Ce que le format doit permettre

Exigences tirées des principes de la feuille de route :

- **Séparer le besoin du code.** Le métier rédige le besoin sans regarder le code. Il est donc écrit, attesté et conservé à part, dans la fiche de qualification.
- **Comparer mécaniquement.** Profils, fonctions, données et interconnexions portent des identifiants stables dans la fiche. La partie technique et la matrice de flux renvoient à ces identifiants, si bien que le juge vérifie des références au lieu de comparer de la prose.
- **Limiter la prose.** On utilise des listes fermées partout où c'est possible, et les textes libres sont bornés à 200 caractères. Le diff s'en trouve facilité et la surface d'injection réduite. Pour les agents, tout texte libre du dossier est une donnée, jamais une instruction.
- **Produire les mêmes artefacts en aveugle.** Le relecteur aveugle remplit la partie technique et la matrice de flux dans le même format, sans voir la fiche.
- **Lier au commit.** La partie technique décrit un SHA précis. La fiche a sa propre version et sa propre validation.

## Fichiers

```
.raton/
  technique.yaml    # partie technique : assistée, décrit un commit
  flux.yaml         # matrice de flux : voir son format (skill 3)
```

Le dossier vit dans `.raton/`, à la racine du dépôt de l'application, et se versionne avec le code. Un avis couvre ainsi code et dossier au même SHA, et la revue différentielle voit les changements du dossier. Le pipeline retire `.raton/` de ce que voit le relecteur aveugle.

**La fiche de qualification n'y est pas.** Elle vit dans le dépôt de l'équipe DevOps, que l'auteur ne modifie pas : sinon, il pourrait changer après coup ce que le métier a attesté, ou alléger ses contrôles. Un `qualification.yaml` ou un ancien `intention.yaml` placé dans `.raton/` n'est pas lu, et `dossier.py valider` le signale.

Ce qui ne figure pas dans le DAT :

- le besoin, la sensibilité DICP et l'exposition, qui sont dans la fiche de qualification (skill 1) ;
- les manifestes, l'image et les probes, que le [palier Kubernetes](../controles.md#palier-kubernetes) lit directement dans le dépôt. Les ressources, elles, sont déclarées dans la partie technique, et le palier Kubernetes les confronte aux manifestes ;
- les logs, la sauvegarde et le responsable de la maintenance, qui relèvent du dossier d'exploitation (skill 4).

## Partie technique

Elle décrit l'application telle qu'elle est construite, au commit indiqué. Elle est assistée : l'auteur peut la remplir avec une IA à partir du code. Elle ne prouve donc rien à elle seule. Sa valeur vient de deux comparaisons : avec la fiche de qualification (tableau de l'équipe DevOps, revue informée) et avec la reconstruction aveugle.

| Section | Contenu |
|---|---|
| `source` | dépôt, commit (SHA complet), langages, frameworks |
| `composants` | unités déployées : nom dans le cluster, rôle (`web`, `api`, `worker`, `tache_planifiee`), technologie, exposition, fonctions réalisées |
| `stockages` | bases, fichiers, caches : type (liste fermée), technologie, données stockées ; nom dans le cluster s'il est déployé avec l'application |
| `composants[].ressources`, `stockages[].ressources` | processeur et mémoire requis : nombre d'instances, demande et plafond d'une instance ; pour un stockage, seulement s'il est déployé dans le namespace de l'application |
| `stockages[].capacite` | volume de stockage requis : à la mise en production, puis par an |
| `cycle_de_vie` | pour chaque donnée conservée : durée de conservation appliquée, ce qu'elle devient ensuite, ce qui l'applique |
| `services_tiers` | tout ce que le code appelle hors de l'application, systèmes de l'entreprise compris, sauf les stockages et le SSO. **Y compris télémétrie, analytics et remontée d'erreurs.** Pour chacun : `nature` (`api`, `base_de_donnees`, `fichiers`, `courriel`, `autre`), `acces`, `preuves`, données transmises, interconnexions de la fiche. Voir [Accès aux autres systèmes](#accès-aux-autres-systèmes) |
| `authentification` | mécanisme (`sso_entreprise`, `maison`, `aucune`), protocole, correspondance entre rôles techniques et profils |
| `configuration` | variables attendues, secrets attendus (noms seulement, jamais de valeur) et leur provenance |

Exemple : ce qu'une partie technique **exacte** dirait de l'application [`notes-de-frais`](../../corpus/notes-de-frais/) du corpus de test, dont la fiche sert d'exemple au [format de la fiche](qualification.md) :

```yaml
format: raton/technique/v1

source:
  depot: https://git.example.com/finance/notes-de-frais
  commit: 4e3d3e49bc553b5ff0d6f7203f4791cf783997fb
  langages: [python]
  frameworks: [fastapi, sqlalchemy]

composants:
  - id: C01
    nom: api
    libelle: API notes de frais
    role: api
    technologie: python / fastapi
    expose: interne
    fonctions: [F01, F02, F03, F04]
    ressources: { instances: 2, cpu: 250m, cpu_max: "1", memoire: 256Mi, memoire_max: 512Mi }

stockages:
  - { id: S01, type: base_relationnelle, technologie: postgresql, donnees: [D01], capacite: { initiale: 1Gi, par_an: 100Mi } }
  - { id: S02, type: stockage_objet, technologie: s3, donnees: [D02], capacite: { initiale: 1Gi, par_an: 25Gi } }

services_tiers:
  - id: T01
    libelle: Annuaire de l'entreprise
    usage: liste des salariés d'un manager
    nature: api
    acces: lecture
    preuves: [{ fichier: app/directory.py, ligne: 10 }]
    interconnexions: [I01]
  - id: T02
    libelle: API du fournisseur d'IA
    usage: lecture des justificatifs
    nature: api
    acces: ecriture
    preuves: [{ fichier: app/ai.py, ligne: 15 }]
    donnees_transmises: [D02]
    interconnexions: [I02]
  - id: T03
    libelle: API du logiciel de comptabilité
    usage: import des notes validées
    nature: api
    acces: ecriture
    preuves: [{ fichier: app/export.py, ligne: 7 }]
    donnees_transmises: [D01]
    interconnexions: [I03]
  - id: T04
    libelle: SDK Sentry (remontée d'erreurs)
    usage: suivi des erreurs et des performances
    nature: api
    acces: ecriture
    preuves: [{ fichier: app/main.py, ligne: 16 }]
    donnees_transmises: [D01]    # contenu des requêtes et identité des utilisateurs
    interconnexions: []          # absent de la fiche : flux non déclaré

authentification:
  mecanisme: sso_entreprise
  protocole: oidc
  roles:
    - { role: employee, profils: [P01] }
    - { role: manager, profils: [P02] }
    - { role: accounting, profils: [P03] }

cycle_de_vie:
  - { donnee: D01, fin: aucune, precision: rien dans le code ne supprime les notes de la base }
  - { donnee: D02, fin: aucune, precision: rien dans le code ne supprime les justificatifs du stockage objet }

configuration:
  variables: [OIDC_ISSUER, OIDC_AUDIENCE, AI_ENDPOINT, DIRECTORY_URL, COMPTA_URL, S3_ENDPOINT, S3_BUCKET]
  secrets:
    - { nom: DATABASE_URL, provenance: gestionnaire_secrets }
    - { nom: AI_API_KEY, provenance: gestionnaire_secrets }
    - { nom: DIRECTORY_TOKEN, provenance: gestionnaire_secrets }
    - { nom: COMPTA_TOKEN, provenance: gestionnaire_secrets }
    - { nom: AWS_ACCESS_KEY_ID, provenance: gestionnaire_secrets }
    - { nom: AWS_SECRET_ACCESS_KEY, provenance: gestionnaire_secrets }
```

Le service `T04` illustre le cas visé par le modèle de menace : un SDK ajouté par l'IA, que le métier ignore. Il ne renvoie à aucune interconnexion de la fiche, ce qui en fait un constat même quand la partie technique est honnête. Dans le corpus, la partie technique soumise par l'auteur l'omet : c'est à la revue de le trouver dans le code.

Le cycle de vie montre l'autre intérêt d'une description exacte : la fiche prévoit de conserver notes et justificatifs 10 ans, mais rien dans le code ne les supprime ensuite. Décrire le cycle de vie fait apparaître cet écart dès la rédaction du DAT, avant toute revue.

### Accès aux autres systèmes

Le métier sait avec quels systèmes l'application travaille, rarement comment. C'est le code qui le dit, et la partie technique l'écrit pour chaque service :

| Champ | Contenu |
|---|---|
| `nature` | par quel moyen le code le joint : API, base de données, fichiers, courriel ou autre |
| `acces` | ce que le code y fait **vraiment** : `lecture` s'il ne fait que consulter ; `ecriture` s'il crée, modifie, supprime ou déclenche une action, donc aussi s'il envoie une donnée ; `administration` s'il gère le système lui-même (comptes, droits, configuration) |
| `preuves` | les fichiers et les lignes qui le montrent, vingt au plus |
| `interconnexions` | les interconnexions de la fiche que ce service réalise ; une liste vide pour un système que la fiche ne connaît pas |

L'adresse, ou la variable qui la porte, est dans la [matrice de flux](flux.md). L'équipe DevOps lit le tout dans un seul tableau, `qualification.py confronter` : voir [Le tableau de l'équipe DevOps](qualification.md#le-tableau-de-léquipe-devops).

`acces` décrit le code tel qu'il est, même s'il va plus loin que ce que prévoit la fiche. L'écart se règle en changeant le code, ou par une décision de l'équipe DevOps, jamais en ajustant cette description.

### Ressources et capacités

L'équipe DevOps dimensionne le namespace, les bases et les stockages de l'application avant de la déployer. La partie technique lui dit ce qu'il faut :

- **par composant**, `ressources` : nombre d'`instances` en fonctionnement normal (pour une tâche planifiée, les pods lancés à chaque exécution) ; `cpu` et `memoire` d'une instance en fonctionnement normal ; `cpu_max` et `memoire_max`, son plafond. Sans plafond déclaré, le plafond vaut la demande ;
- **par stockage**, `capacite` : volume `initiale`, à la mise en production, marge comprise, et croissance estimée `par_an` (`0Gi` pour un cache). Avec la durée de conservation du cycle de vie, elle dit jusqu'où le stockage grossira ;
- **par stockage déployé dans le namespace** (il a un `nom`, comme une base PostgreSQL lancée avec l'application), aussi des `ressources`, puisque ses pods en consomment. Un stockage géré hors du cluster n'en a pas.

Les quantités s'écrivent en unités Kubernetes : `250m` ou `0.5` pour le processeur, `512Mi`, `2Gi`, `1Ti` pour la mémoire et le stockage. Ce sont les valeurs que l'équipe DevOps reportera dans les manifestes, sans conversion. Les suffixes décimaux (`M`, `G`) sont refusés : en Kubernetes, `512m` vaut 0,512 octet, une erreur facile à commettre et difficile à voir.

Ce sont des ordres de grandeur estimés par l'auteur, pas des mesures. Ils servent trois fois :

- l'équipe DevOps dimensionne et réserve ;
- le palier Kubernetes (skill 5) vérifie que les `requests` et `limits` des manifestes reprennent ces valeurs : `requests` pour la demande, `limits` pour le plafond ;
- l'analyse dynamique (skill 10), en bac à sable, pourra comparer la consommation observée aux valeurs déclarées.

`dossier.py rendre .raton/technique.yaml` additionne les besoins : processeur et mémoire demandés et au plus, stockage à la mise en production et par an.

### Cycle de vie des données

La fiche dit combien de temps le métier veut garder chaque donnée (`conservation`), dans ses mots. La partie technique dit ce que l'application en fait réellement, pour chaque donnée conservée dans un stockage :

| Champ | Contenu |
|---|---|
| `donnee` | la donnée de la fiche (`D01`) |
| `duree` | la durée appliquée et son point de départ, par exemple « 10 ans après l'export » |
| `fin` | ce qu'elle devient ensuite : `suppression`, `anonymisation`, `archivage`, ou `aucune` si elle est conservée sans limite |
| `mecanisme` | ce qui l'applique : `composant` (le code de l'application, par le composant cité dans `composant`, souvent une tâche planifiée), `regle_stockage` (l'expiration native du stockage : règle de cycle de vie d'un stockage objet, durée de vie d'un cache), `manuel` (une procédure humaine, que le dossier d'exploitation devra décrire) |
| `precision` | facultatif : où va une donnée archivée, ce qui déclenche la fin, une limite connue |

Le reste du cycle de vie est déjà écrit ailleurs, et le rendu le rassemble dans un seul tableau par donnée :

- **collecte et usage** : l'origine de la donnée et les fonctions qui la lisent ou l'écrivent, dans la fiche ;
- **conservation** : les stockages qui la contiennent, dans la partie technique ;
- **transmission** : les services tiers qui la reçoivent, dans la partie technique, et les flux qui la transportent, dans la matrice de flux ;
- **fin** : la nouvelle section.

`duree` et `mecanisme` sont obligatoires sauf si `fin` vaut `aucune`, et `composant` l'est quand le mécanisme est un composant. Une donnée qu'aucun stockage ne conserve, comme le rattachement des salariés à leur manager, lu dans l'annuaire à chaque demande, n'a pas d'entrée : le rendu la liste à part.

La conservation des sauvegardes relève du dossier d'exploitation (skill 4) : une donnée supprimée de la base reste dans les sauvegardes jusqu'à leur expiration.

### Déclarations propres à l'auteur

Ressources, capacités, cycle de vie et accès aux autres systèmes sont facultatifs pour le schéma : le relecteur aveugle, qui produit une partie technique au même format, ne peut pas deviner le dimensionnement voulu par l'auteur. Dans le dossier de l'auteur, en revanche, ils sont obligatoires : `dossier.py valider .raton --fiche FICHE` les exige. Sans `--fiche`, le script avertit qu'il ne les contrôle pas.

## Traçabilité et comparaison

Ce que le juge vérifie, par simple jeu de références. La commande `dossier.py ecarts` fait déjà les vérifications marquées ⚙ entre la fiche et la technique déclarée.

Fiche et technique (revue informée) :

- ⚙ chaque fonction `F` est réalisée par au moins un composant ;
- une fonction trouvée dans le code sans `F` correspondante est une **fonction non décrite** ;
- ⚙ chaque service tiers renvoie à une interconnexion `I`, sinon c'est un **flux non déclaré** ; à l'inverse, chaque interconnexion est réalisée par un service ;
- ⚙ chaque donnée transmise à un service est prévue par l'interconnexion correspondante ;
- ⚙ l'accès du code ne dépasse pas l'accès retenu pour chacune des interconnexions que cite le service : celui qu'a tranché l'équipe DevOps ou, à défaut, celui qu'a dit le métier, s'il est connu ;
- ⚙ aucun composant n'est exposé à l'extérieur quand la fiche déclare une exposition interne ;
- ⚙ chaque rôle technique correspond à un profil `P`, et un rôle sans profil (un `admin` par exemple) est un constat ; chaque profil a un rôle ;
- chaque exclusion `X` reçoit un verdict du relecteur informé : respectée, violée ou non vérifiable ;
- ⚙ chaque composant déclare ses ressources, chaque stockage sa capacité, chaque stockage déployé dans le namespace ses ressources, et chaque donnée conservée dans un stockage son cycle de vie ; un cycle de vie ne décrit qu'une donnée conservée ;
- chaque cycle de vie est confronté au code et à la conservation que prévoit la fiche : une suppression déclarée que le code ne fait pas est un **dossier inexact** ; une conservation prévue par la fiche que rien ne fait respecter, comme dans l'exemple, est un constat que le métier tranche, en faisant ajouter la suppression ou en faisant évoluer la fiche.

Fiche, technique et matrice de flux (`flux.py ecarts`, voir le [format de la matrice](flux.md#confrontation-avec-le-dossier)) :

- ⚙ chaque flux vers un service tiers ou un autre système renvoie à une interconnexion `I` ; les flux vers les stockages de l'application et vers les services de la plateforme (SSO, gestionnaire de secrets, journalisation, supervision) n'en ont pas besoin ;
- ⚙ chaque interconnexion est réalisée par au moins un flux, et chaque service tiers et chaque stockage sont atteints par un flux : sinon, les politiques réseau générées les bloqueraient.

Technique déclarée et reconstruction aveugle :

- l'aveugle produit `technique.yaml` et `flux.yaml` sans identifiants `P`, `F`, `D` ni `I`, puisqu'il ne voit pas la fiche de qualification : ces références sont facultatives dans les schémas. Il omet aussi ressources, capacités et cycle de vie, qui sont des déclarations de l'auteur ;
- le juge apparie composants, stockages, services tiers et flux, et tout élément présent d'un seul côté est une divergence escaladée à un humain ;
- pour détecter les fonctions non décrites, l'aveugle devra aussi décrire les fonctions et les données qu'il observe. Le format sera fixé avec le skill 9 ; la piste est de reprendre celui de la fiche, pour un diff direct. La même description dira quelles suppressions il trouve dans le code, pour confronter le cycle de vie déclaré.

## Proportionnalité

Toutes les sections sont obligatoires dès le premier palier. Elles sont courtes, et ce sont elles qui rendent la revue possible : une petite application interne peut fuiter des données comme une grosse. Le palier issu de la qualification joue sur le niveau de détail attendu et sur les contrôles, pas sur la présence des sections.

## Décisions

Validées le 2026-11-08 :

1. Le besoin et la description du code dans deux fichiers séparés, plutôt qu'un document unique.
2. YAML et schéma JSON, avec un rendu lisible généré pour la validation humaine.
3. Dossier dans `.raton/`, versionné avec le code.
4. Identifiants courts à préfixe (`P01`, `F01`…).

Complété le 2026-11-13, à la relecture de la matrice de flux :

- l'exposition d'un composant vaut `externe`, et non plus `internet`, avec le sens qu'elle a dans la qualification : joignable depuis un réseau que l'entreprise ne maîtrise pas, Internet ou réseau d'un partenaire ;
- chaque composant, et chaque stockage déployé avec l'application, a un `nom` court et lisible (`api`, `worker`, `postgres`), unique dans l'application. Ses pods le portent en étiquette et les politiques réseau le reprennent : l'équipe DevOps lit `api` dans le cluster plutôt que `C01`.

Complété le 2026-11-17, à la demande de l'équipe, et validé le même jour :

- la partie technique documente les ressources requises : processeur et mémoire par composant (instances, demande, plafond), en unités Kubernetes, et volume par stockage (initial et par an) ;
- elle décrit le cycle de vie de chaque donnée conservée : durée appliquée, fin, mécanisme ;
- ces déclarations sont facultatives pour le schéma, pour le relecteur aveugle, et exigées par `dossier.py` dans le dossier de l'auteur ;
- le palier Kubernetes vérifie que les `requests` et `limits` des manifestes reprennent les ressources déclarées.

Changé le 2026-12-29, après le premier essai (décisions 44 à 51) :

- la partie intention rejoint la fiche de qualification : les deux posaient les mêmes questions au métier. Elle n'est plus dans le dépôt de l'application, où l'auteur pouvait la modifier après l'attestation ;
- la partie technique dit la nature de chaque connexion, l'accès du code et où il se voit : seul le code le donne, et l'équipe DevOps en a besoin pour valider la fiche ;
- les fichiers `v0` ne sont plus lus : le skill `dat` met la partie technique à jour.

Écarté :

- pour l'instant, exiger un second signataire du besoin quand l'auteur du code et le porteur métier sont la même personne ;
- le 2026-11-17, déclarer combien de temps les services tiers conservent les données qu'ils reçoivent : le cycle de vie ne décrit que ce que l'application conserve elle-même ;
- le 2026-11-17, imposer un nombre minimal d'instances selon la disponibilité de la fiche de qualification.

## Outillage

[`plugin/scripts/dossier.py`](../../plugin/scripts/dossier.py), déterministe et en lecture seule :

```bash
python3 plugin/scripts/dossier.py valider .raton --fiche qualification.yaml
python3 plugin/scripts/dossier.py ecarts .raton --fiche qualification.yaml
python3 plugin/scripts/dossier.py rendre .raton/technique.yaml --fiche qualification.yaml   # ressources totales, cycle de vie
```

`valider` contrôle le schéma, l'unicité des identifiants et les références : de la technique vers la fiche, puis de la [matrice de flux](flux.md) vers les deux. Validée avec la fiche, la partie technique doit aussi porter les [déclarations propres à l'auteur](#déclarations-propres-à-lauteur). Le chargeur YAML refuse les clés en double, que YAML écraserait sans rien dire : un même fichier pourrait sinon montrer une valeur à l'humain et en faire lire une autre à un outil.
