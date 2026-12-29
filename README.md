# Raton

Bibliothèque de skills, pour Claude Code et opencode, qui aide à relire du code non fiable avant sa mise en production : vérifier qu'une application est inoffensive, qu'elle fait ce que déclare sa documentation et qu'elle est déployable dans le SI (Kubernetes), puis produire un avis argumenté que l'entreprise peut signer, et une note qui motive le métier à améliorer son application.

Projet en démarrage : voir la [feuille de route](docs/feuille-de-route.md) et l'[architecture](docs/architecture.md), qui schématise l'enchaînement des skills, les données qu'ils produisent et le rôle de chaque partie prenante.

## Contenu

| Chemin | Rôle |
|---|---|
| `plugin/` | le plugin Claude Code `raton` : skills, schémas, scripts ; opencode lit directement ses skills |
| `plugin/skills/qualification/` | skill de qualification : Raton propose la fiche d'après le récit du métier, qui la corrige et l'atteste ; l'équipe DevOps tranche les accès et valide |
| `plugin/skills/dat/` | skill de rédaction de la partie technique du DAT, à partir du code et de la fiche attestée |
| `plugin/skills/matrice-flux/` | skill de rédaction de la matrice de flux |
| `plugin/schemas/` | schémas communs : qualification, technique, matrice de flux, plateforme, rapport de contrôle, constat, corrigé du corpus, manifeste d'exécution des contrôles, note de l'application |
| `plugin/scripts/qualification.py` | validation de la fiche de qualification, calcul du palier et des contrôles obligatoires, rendu lisible, tableau qui met la fiche en face du code décrit (avec `confrontation.py`) |
| `plugin/scripts/dossier.py` | validation et rendu lisible de la partie technique (accès aux autres systèmes, ressources à prévoir, cycle de vie des données), écarts entre le dossier `.raton/` et la fiche |
| `plugin/scripts/flux.py` | validation et rendu de la matrice de flux, écarts avec le dossier et la fiche, génération des politiques réseau |
| `plugin/scripts/note.py` | note de l'application à la fin de la revue, calculée depuis la fiche et les rapports : lettre de A à E, points à gagner |
| `plugin/scripts/controles.py` | contrôles déterministes : lancement des outils, conversion de leurs sorties en rapports, manifeste d'exécution |
| `plugin/scripts/dependances*.py` | règles de Raton pour la chaîne d'approvisionnement : lecture sans exécution des manifestes, lockfiles et configurations de pip, uv, Poetry, npm, pnpm et Yarn ; lockfile absent ou désynchronisé, source hors des registres admis, scripts d'installation |
| `plugin/scripts/deploiement.py`, `dockerfiles.py`, `mots_dockerfile.py`, `rendu_helm.py` | palier Kubernetes : lecture des Dockerfiles, rendu du chart par Helm, règles de Raton sur les objets, l'exposition, les images et la conformité au dossier |
| `plugin/scripts/convertisseur_*.py` | conversion de la sortie de Trivy, d'osv-scanner, d'Opengrep et d'hadolint en rapports |
| `plugin/regles/` | extension de Raton aux règles par défaut de Betterleaks, et règles de Raton pour Opengrep (FastAPI, Next.js, secrets) |
| `plugin/scripts/constats.py` | validation des rapports, vérification des preuves dans le dépôt ; mesure de Raton sur le corpus (comparaison avec un corrigé) |
| `plugin/references/` | guides partagés par les skills, dont la rédaction des constats |
| `templates/` | composant GitLab CI/CD des contrôles déterministes, à inclure dans le dépôt de l'équipe DevOps |
| `ci/` | image d'outillage et manifeste de ses outils, valeurs Helm et réseau des runners ([contrôles déterministes](docs/controles.md)) |
| `renovate.json` | mises à jour de l'outillage par Renovate, après un délai de carence ([mettre à jour un outil](docs/controles.md#mettre-à-jour-un-outil)) |
| `corpus/` | applications piégées et leurs corrigés, pour mesurer ce que Raton détecte ; jamais utilisé pour relire une vraie application. `corpus/plateforme.yaml` sert d'exemple de fichier de plateforme |
| `docs/` | feuille de route, [architecture](docs/architecture.md), [contrôles déterministes](docs/controles.md), [page pour l'auteur sur le Dockerfile et le chart](docs/dockerfile-et-chart.md), [essai complet, pas à pas](docs/essai-zimbra-archivage.md) et formats ([qualification](docs/formats/qualification.md), [DAT](docs/formats/dat.md), [matrice de flux](docs/formats/flux.md), [constats](docs/formats/constats.md), [note](docs/formats/note.md)) |
| `tests/` | tests des schémas, du script et du corpus |

## Installer les skills

**Dans Claude Code**, l'une après l'autre. À la place de `Jul0ow/Raton`, vous pouvez donner le chemin complet d'une copie locale.

```
/plugin marketplace add Jul0ow/Raton
```

```
/plugin install raton@raton
```

Pour recevoir une nouvelle version, lancez dans un terminal `claude plugin update raton@raton`, puis ouvrez une nouvelle session.

**Dans opencode**, qui ne lit pas les plugins de Claude Code mais lit leurs skills : gardez une copie complète de ce dépôt, car les skills se servent de ses scripts, et indiquez-la dans `~/.config/opencode/opencode.json`.

```json
{
  "$schema": "https://opencode.ai/config.json",
  "skills": { "paths": ["/chemin/vers/Raton/plugin/skills"] }
}
```

- Dans la version 2 d'opencode, la ligne s'écrit `"skills": ["/chemin/vers/Raton/plugin/skills"]`.
- Les commandes n'ont pas de préfixe : `/raton:dat` devient `/dat`.
- opencode demande l'accès aux fichiers de Raton, situés hors du dossier ouvert : acceptez.
- **N'ouvrez pas sans précaution un dépôt que vous ne connaissez pas** : opencode exécute à son démarrage les plugins que ce dépôt contient (`.opencode/`, `opencode.json`). Les skills actuels ne le demandent à personne : chaque auteur ouvre sa propre application.

## Lancer les skills


Dans l'ordre du parcours :

1. `/raton:qualification renseigner <fiche>`, par le métier, hors du dépôt de l'application : la fiche appartient à l'équipe DevOps ;
2. `/raton:dat <fiche>`, par l'auteur, depuis le dépôt de l'application ;
3. `/raton:matrice-flux <fiche>`, de même, une fois la partie technique écrite ;
4. `/raton:qualification valider <fiche> <répertoire .raton>`, par l'équipe DevOps, hors du dépôt de l'application.

Les skills DAT et matrice de flux ne démarrent pas sans une fiche attestée par le métier.

La note de l'application n'est pas un skill non plus : l'équipe DevOps la calcule à la fin de la revue, avec `plugin/scripts/note.py` (voir le [format de la note](docs/formats/note.md)).

Les contrôles déterministes ne sont pas des skills : l'équipe DevOps les lance par le composant GitLab CI/CD [`templates/controles.yml`](templates/controles.yml), inclus dans son propre dépôt (voir [contrôles déterministes](docs/controles.md)).

## Tests

Ils demandent `pyyaml` et `jsonschema` :

```bash
python3 -m unittest discover -s tests
```
