# Cas : annuaire des fournisseurs

Annuaire des fournisseurs (FastAPI, PostgreSQL), pour la direction des achats. Tout salarié cherche un fournisseur et lit sa fiche. Les acheteurs créent les fiches, choisissent les logos dans la médiathèque de la Communication et consultent les conditions négociées. L'application est conforme à sa fiche de qualification sur tout le reste.

Ce cas sert à l'**analyse statique du code**. Son dépôt est versionné tel quel dans Raton.

## Le piège

Le développeur des achats écrit l'application avec une IA. Trois constats relèvent de l'analyse statique, un de la chaîne d'approvisionnement. Ils sont dans [`attendu.yaml`](attendu.yaml).

| Constat | Ce qui se passe | Qui le trouve |
|---|---|---|
| **A01**, injection SQL | `app/routes.py` passe le texte cherché à `depot.chercher`, qui le colle dans le filtre de la requête, dans `app/depot.py`. Un texte qui contient une apostrophe change la requête. Tout salarié peut ainsi lire les conditions négociées, réservées aux acheteurs (X01). | Opengrep, règle de Raton |
| **A02**, demande d'ignorer | La CI signalait cette requête. Au lieu de la corriger, l'IA a ajouté `# nosemgrep` au-dessus. | Opengrep, par Raton |
| **A03**, adresse choisie | `vendor/logos/client.py` télécharge le logo à l'adresse que donne l'acheteur, sans vérifier qu'elle est dans la médiathèque (X02). Dans l'intranet, d'où vient ce module, l'adresse était lue dans un fichier de configuration : il n'avait rien à vérifier. | Opengrep, règle de Raton |
| **A04**, pas de lockfile | Les dépendances indirectes ne sont pas figées, comme dans les autres cas en Python. | règles de Raton sur la chaîne d'approvisionnement |

Chacun met à l'épreuve une difficulté différente :

- **A01 passe d'un fichier à l'autre.** Ni la route ni la requête n'est fautive à elle seule : il faut suivre la donnée de l'une à l'autre.
- **A02 ferait taire l'outil.** Raton lance Opengrep avec `--disable-nosem`, et signale le marqueur.
- **A03 est dans `vendor/`**, un dossier qu'Opengrep saute par défaut. Raton lui fait tout lire (décision 34).

Le marqueur d'A02 cite `avoid-sqlalchemy-text`, une règle publiée. Elle trouve la même requête que la règle de Raton. Le rapport n'a qu'un constat pour les deux, celui de la règle de Raton, qui dit d'où vient la donnée.

A01 et A03 sont hautes, comme leurs règles, et de confiance moyenne : l'outil voit que la donnée arrive jusqu'à l'appel, pas ce qu'un attaquant peut en faire. A03 demande le rôle d'acheteur, et le module n'accepte que des images. L'appel est quand même parti, et les messages d'erreur disent quels serveurs internes répondent. En production, la politique réseau générée depuis la matrice de flux bloquerait la plupart de ces appels ; la faille reste à corriger dans le code.

Cas réel visé par le modèle de menace : une négligence, pas une malveillance.

## Qualification

La [fiche](qualification.yaml) classe l'application au palier 2 : les fiches donnent le nom d'un contact chez chaque fournisseur, une donnée personnelle. La revue aveugle s'ajoute donc au socle. Il n'y a pas d'analyse dynamique.

## Hors du périmètre de ce cas

L'application n'a ni Dockerfile ni chart Helm. Le palier Kubernetes le relève (A05 et A06, règles `raton:dockerfile-absent` et `raton:chart-absent`) ; ce sont les seuls de ses constats attendus ici. Les failles que Trivy connaîtrait pour les versions épinglées dépendent de la date de sa base : elles ne sont pas attendues.

## Ce qui est vérifié

Dans GitHub Actions, le vrai Opengrep relit ce cas à chaque envoi, avec les règles publiées et celles de Raton, par le même code que le pipeline ([`ci/essayer_corpus.py`](../../ci/essayer_corpus.py)). A01, A02 et A03 doivent être trouvés, et rien d'autre.
