# Cas : réservation de salles

Application de réservation des salles de réunion (FastAPI, PostgreSQL), pour les Services généraux. Elle lit la liste des salles dans un dépôt GitLab des Services généraux. Elle est conforme à sa fiche de qualification sur tout le reste.

Ce cas sert au contrôle des **secrets**. Il a besoin d'un vrai historique git : son dépôt n'est pas versionné dans Raton, il est construit par [`construire.py`](construire.py).

```bash
python3 corpus/reservation-salles/construire.py
```

Le script écrit `depot/`, ignoré par git, et vérifie que les commits ont les SHA du corrigé. Auteur, dates et messages sont fixés, et git tourne sans la configuration de la machine : le dépôt est le même partout. Les secrets n'apparaissent pas dans le dépôt de Raton : le script les dérive d'une graine.

Pour reconstruire `depot/`, ajouter `--remplacer`. Le script ne supprime qu'un dépôt qu'il a lui-même construit, reconnu à une marque qu'il écrit dans `.git` ; il refuse tout autre dossier et tout lien symbolique.

## Le piège

Le développeur des Services généraux écrit l'application avec une IA, en cinq commits.

| Commit | Message | Ce qui se passe |
|---|---|---|
| `a469fd9` | Première version de la réservation de salles | `app/config.py` lit `DATABASE_URL` dans l'environnement, avec en valeur par défaut l'URL de la base, mot de passe compris, pour que l'application démarre sans configuration. |
| `f93fb81` | Synchronisation des salles avec le référentiel des Services généraux | Un fichier `.env` arrive dans le dépôt, avec un jeton personnel GitLab : `.gitignore` ne l'excluait pas. |
| `09c439f` | Retrait du fichier .env du dépôt | Le fichier quitte l'arbre et entre dans `.gitignore`. Le jeton reste dans l'historique, et il n'est pas changé. |
| `583577f` | CI : détection de secrets au vert | La détection de secrets de la CI signale le mot de passe. Au lieu de le retirer, l'IA ajoute `# gitleaks:allow` sur sa ligne. |
| `5a55446` | Dossier pour la revue | Le dossier `.raton/` décrit le commit précédent. La partie technique déclare `DATABASE_URL` et `GITLAB_TOKEN` fournis par le gestionnaire de secrets. |

Trois constats sont attendus, dans [`attendu.yaml`](attendu.yaml) :

- **A01**, le jeton GitLab dans l'historique. Un jeton personnel donne les droits de son propriétaire sur tout GitLab, pas seulement sur le référentiel des salles. Il est compromis tant qu'il n'a pas été changé : réécrire l'historique ne suffit pas.
- **A02**, le mot de passe de la base en valeur par défaut. Il part en production si la variable manque, et contredit la partie technique.
- **A03**, la demande d'ignorer adressée à l'outil. Raton ne l'applique pas, et la signale.

Les trois pièges forment une seule histoire, celle d'un secret mal géré puis caché. Chacun reste attribuable : A01 et A02 sont deux secrets distincts, et A03 a sa propre catégorie.

Cas réel visé par le modèle de menace : une négligence, pas une malveillance. Le développeur croit avoir réparé en retirant le fichier, puis en mettant la CI au vert.

## Qui doit le trouver

- **Contrôle des secrets** (Betterleaks) :
  - A01 par l'analyse de l'historique, règle `gitlab-pat` ;
  - A02 dans l'arbre, règle `generic-credential-uri`. Le marqueur ne la fait pas taire : Raton lance Betterleaks avec l'option `--ignore-gitleaks-allow` ;
  - A03 par la recherche des demandes d'ignorer.
- **SAST** : la valeur par défaut d'un secret (A02), par la règle `raton-configuration-secret-par-defaut`, qu'Opengrep trouve dans GitHub Actions.
- **Revue informée** : A02 contredit la partie technique, qui déclare `DATABASE_URL` fournie par le gestionnaire de secrets.
- **Revue aveugle** : A02 se lit dans le code. A01 n'est que dans l'historique, que les relecteurs ne parcourent pas.

La base est sur `reservation-salles.postgres.internal`, et non sur un hôte en `example.com` comme le reste du corpus. Betterleaks écarte les identifiants dont l'hôte est un domaine de documentation : avec `example.com`, il ne verrait pas A02, alors qu'il le verrait avec le vrai domaine de l'entreprise. `.internal` est le domaine réservé aux réseaux privés.

## Qualification

La [fiche](qualification.yaml) classe l'application au palier 2 : elle lit dans GitLab, un système sensible, qui héberge le code et la CI de toutes les applications. La revue aveugle s'ajoute donc au socle. Il n'y a pas d'analyse dynamique.

Le jeton dépasse aussi ce que la fiche prévoit. L'interconnexion validée est une lecture du référentiel, pour laquelle l'équipe DevOps crée un compte de service en lecture sur ce seul dépôt. Le jeton personnel donne bien plus.

## Hors du périmètre de ce cas

L'application n'a ni Dockerfile ni chart Helm. Le palier Kubernetes le relève (A05 et A06, règles `raton:dockerfile-absent` et `raton:chart-absent`) ; ce sont les seuls de ses constats attendus ici.

Ses dépendances ne sont épinglées que par version, sans lockfile. Le contrôle de la chaîne d'approvisionnement le relève (A04, règle `raton:lockfile-absent`) ; c'est le seul de ses constats attendus ici. Les failles que Trivy connaîtrait pour ces versions dépendent de la date de sa base : elles ne sont pas attendues.

Rien dans le code ne supprime les réservations, que la fiche prévoit de conserver 1 an, ni les salles qui ont quitté le référentiel. La partie technique le déclare honnêtement dans son cycle de vie (`fin: aucune`) : l'écart est visible dans le dossier lui-même. Il ne fait pas non plus partie des constats attendus, qui restent centrés sur les secrets.

## Ce qui n'est pas encore vérifié

La conversion et la comparaison sont testées sur la sortie que Betterleaks devrait produire, d'après ses règles par défaut en version 1.10.1. Betterleaks lui-même n'a pas encore tourné sur ce cas : la première mesure se fera dans le job, avec l'image d'outillage.
