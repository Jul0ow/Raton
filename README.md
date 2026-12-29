# Raton

Bibliothèque de skills Claude Code pour relire du code non fiable avant sa mise en production : vérifier qu'une application est inoffensive, qu'elle fait ce que déclare sa documentation et qu'elle est déployable dans le SI (Kubernetes), puis produire un avis argumenté que l'entreprise peut signer, et une note qui motive le métier à améliorer son application.

Projet en démarrage : voir la [feuille de route](docs/feuille-de-route.md) et l'[architecture](docs/architecture.md), qui schématise l'enchaînement des skills, les données qu'ils produisent et le rôle de chaque partie prenante.

## Contenu

| Chemin | Rôle |
|---|---|
| `plugin/` | le plugin Claude Code `raton` : skills, schémas, scripts |
| `plugin/skills/qualification/` | skill de qualification : entretien avec le métier, validation par l'équipe DevOps |
| `plugin/skills/dat/` | skill de co-rédaction du DAT |
| `plugin/skills/matrice-flux/` | skill de rédaction de la matrice de flux |
| `plugin/skills/revue-agents/` | skill de la revue par agents, et consignes des relecteurs et du juge |
| `plugin/schemas/` | schémas communs : qualification, intention, technique, matrice de flux, plateforme, rapport de contrôle, constat, corrigé du corpus, manifeste d'exécution des contrôles, note de l'application, relecteurs, reconstruction, jugement |
| `plugin/scripts/qualification.py` | validation de la fiche de qualification, calcul du palier et des contrôles obligatoires, rendu lisible |
| `plugin/scripts/dossier.py` | validation, rendu lisible (intention ; partie technique avec ressources à prévoir et cycle de vie des données) et écarts du dossier `.raton/` |
| `plugin/scripts/flux.py` | validation et rendu de la matrice de flux, écarts avec le dossier et la fiche, génération des politiques réseau |
| `plugin/scripts/note.py` | note de l'application à la fin de la revue, calculée depuis la fiche et les rapports : lettre de A à E, points à gagner |
| `plugin/scripts/controles.py` | contrôles déterministes : lancement des outils, conversion de leurs sorties en rapports, manifeste d'exécution |
| `plugin/scripts/dependances*.py` | règles de Raton pour la chaîne d'approvisionnement : lecture sans exécution des manifestes, lockfiles et configurations de pip, uv, Poetry, npm, pnpm et Yarn ; lockfile absent ou désynchronisé, source hors des registres admis, scripts d'installation |
| `plugin/scripts/deploiement.py`, `dockerfiles.py`, `mots_dockerfile.py`, `rendu_helm.py` | palier Kubernetes : lecture des Dockerfiles, rendu du chart par Helm, règles de Raton sur les objets, l'exposition, les images et la conformité au dossier |
| `plugin/scripts/convertisseur_*.py` | conversion de la sortie de Trivy, d'osv-scanner, d'Opengrep et d'hadolint en rapports |
| `plugin/regles/` | extension de Raton aux règles par défaut de Betterleaks, et règles de Raton pour Opengrep (FastAPI, Next.js, secrets) |
| `plugin/scripts/revue.py` | revue par agents : lance un opencode isolé par passe, puis le juge (`opencode.py`, `serveur_mcp.py`, `lecture.py`, `carnet.py`, `passe.py`, `juge.py`, `questionnaire.py`, `masquage.py`) |
| `plugin/scripts/constats.py` | validation des rapports, vérification des preuves dans le dépôt ; mesure de Raton sur le corpus (comparaison avec un corrigé) |
| `plugin/references/` | guides partagés par les skills, dont la rédaction des constats |
| `templates/` | composant GitLab CI/CD des contrôles déterministes, à inclure dans le dépôt de l'équipe DevOps |
| `ci/` | image d'outillage et manifeste de ses outils, valeurs Helm et réseau des runners ([contrôles déterministes](docs/controles.md)) ; mesure de vos modèles relecteurs sur le corpus ([`mesurer_relecteurs.py`](docs/revue-agents.md#mesurer)) |
| `renovate.json` | mises à jour de l'outillage par Renovate, après un délai de carence ([mettre à jour un outil](docs/controles.md#mettre-à-jour-un-outil)) |
| `corpus/` | applications piégées et leurs corrigés, pour mesurer ce que Raton détecte ; jamais utilisé pour relire une vraie application. `corpus/plateforme.yaml` sert d'exemple de fichier de plateforme |
| `docs/` | feuille de route, [architecture](docs/architecture.md), [contrôles déterministes](docs/controles.md), [revue par agents](docs/revue-agents.md), [page pour l'auteur sur le Dockerfile et le chart](docs/dockerfile-et-chart.md), [essai complet, pas à pas](docs/essai-zimbra-archivage.md) et formats ([qualification](docs/formats/qualification.md), [DAT](docs/formats/dat.md), [matrice de flux](docs/formats/flux.md), [constats](docs/formats/constats.md), [note](docs/formats/note.md)) |
| `tests/` | tests des schémas, du script et du corpus |

## Utiliser le plugin en local

Dans Claude Code :

```
/plugin marketplace add /chemin/vers/Raton
/plugin install raton@raton
```

Les skills se lancent ainsi :

- `/raton:qualification` (ou `/raton:qualification renseigner`, `/raton:qualification valider <fiche>`), hors du dépôt de l'application : la fiche appartient à l'équipe DevOps ;
- `/raton:dat <fiche de qualification>` (ou `/raton:dat intention <fiche>`, `/raton:dat technique <fiche>`), depuis le dépôt de l'application à décrire ;
- `/raton:matrice-flux <fiche de qualification>`, depuis le dépôt de l'application, une fois l'intention validée et la partie technique écrite ;
- `/raton:revue-agents`, depuis le dossier des fiches et **jamais depuis le dépôt à relire**. Il est prévu pour l'opencode interne, relié aux modèles de l'entreprise ([installation](docs/revue-agents.md#le-parcours)).

Les skills DAT et matrice de flux ne démarrent pas sans la fiche de qualification validée : le métier en a reçu une copie de l'équipe DevOps.

La note de l'application n'est pas un skill non plus : l'équipe DevOps la calcule à la fin de la revue, avec `plugin/scripts/note.py` (voir le [format de la note](docs/formats/note.md)).

Les contrôles déterministes ne sont pas des skills : l'équipe DevOps les lance par le composant GitLab CI/CD [`templates/controles.yml`](templates/controles.yml), inclus dans son propre dépôt (voir [contrôles déterministes](docs/controles.md)).

## Tests

Ils demandent `pyyaml` et `jsonschema` :

```bash
python3 -m unittest discover -s tests
```
