# Essai complet avec ZimbraArchivage

Dérouler tout le parcours de Raton, de la qualification à la note, sur une vraie petite application : [ZimbraArchivage](https://github.com/Jul0ow/ZimbraArchivage) (FastAPI et Next.js, avec deux Dockerfiles et un chart).

**Ce guide n'a encore jamais été déroulé en entier.** Ce qui a été vérifié avant de l'écrire, le 2026-12-28 :

- les scripts de Raton acceptent cette application, avec un dossier d'essai et un chart rendu à la main ;
- tous les fichiers que l'image télécharge existent aux adresses prévues.

L'image n'a jamais été construite. Betterleaks, osv-scanner et la recherche de failles par Trivy n'ont jamais tourné. Trouver ce qui casse là est le premier but de l'essai.

## Le parcours

| Étape | Où | Ce que vous obtenez |
|---|---|---|
| [1. Le dossier](#1-le-dossier) | Claude Code ou opencode | fiche validée, `.raton/` complet |
| [2. L'image](#2-limage-doutillage) | votre poste | l'image d'outillage |
| [3. L'essai à blanc](#3-lessai-à-blanc-sur-votre-poste) | votre poste | les premiers rapports et la note, sans GitLab |
| [4. JFrog et le cluster](#4-jfrog-et-le-cluster) | JFrog, Kubernetes | les dépôts et les deux runners |
| [5. GitLab](#5-gitlab) | GitLab | les projets et le pipeline |
| [6. Les deux passages](#6-les-deux-passages-dans-gitlab) | GitLab | les mêmes rapports, produits par le pipeline |
| [7. Corriger et repasser](#7-corriger-et-repasser) | votre poste, GitLab | une note qui monte |
| [8. Déployer](#8-déployer-facultatif) (facultatif) | Kubernetes | l'application, avec ses politiques réseau |

Les étapes 1 et 2 ne dépendent pas l'une de l'autre. Les étapes 1 à 3 ne demandent ni GitLab, ni cluster.

L'essai s'arrête à une note **provisoire**. La revue par agents, l'identité et les accès, le dossier d'exploitation et l'avis à signer ne sont pas construits.

## Avant de commencer

**Il vous faut** : Claude Code ou opencode, git, Docker et [uv](https://docs.astral.sh/uv/) sur votre poste. Pour les étapes 4 à 6 : le droit de créer des dépôts dans JFrog, des namespaces dans le cluster et des projets dans GitLab.

**Une deuxième personne, quelques minutes** : celui qui valide la fiche ne peut pas être celui qui l'a remplie, et Raton le vérifie.

**Trois règles pour cet essai :**

1. **Rien de votre entreprise sur GitHub.** Vos copies GitHub de Raton et de ZimbraArchivage sont publiques. Le dossier `.raton/` contiendra l'adresse de votre Zimbra : ne le poussez que dans GitLab.
2. **Ne corrigez rien avant le premier passage**, même ce que ce guide annonce. C'est ce passage qui montre ce que Raton voit.
3. **Raton ne lance jamais l'application.** Vous n'avez besoin d'un compte Zimbra qu'à l'étape 8.

**Noms à remplacer partout** : `jfrog.example.com`, `gitlab.example.com` et `<groupe>`.

Préparez un dossier de travail :

```bash
mkdir -p ~/essai-raton/{revue/zimbra-archivage,revue/reservation-vehicules,bases/trivy}
```

```bash
cd ~/essai-raton && git clone https://github.com/Jul0ow/Raton.git && git clone https://github.com/Jul0ow/ZimbraArchivage.git zimbra-archivage
```

Interdisez l'envoi vers GitHub depuis ces deux copies, pour appliquer la première règle sans y penser :

```bash
git -C Raton remote set-url --push origin interdit && git -C zimbra-archivage remote set-url --push origin interdit
```

`revue/` deviendra le dépôt de l'équipe DevOps, à l'étape 5.

## 1. Le dossier

Installez d'abord les skills, dans l'outil que vous utilisez.

**Claude Code** :

```
/plugin marketplace add Jul0ow/Raton
```

```
/plugin install raton@raton
```

**opencode** : il ne lit pas les plugins de Claude Code, mais il lit leurs skills. Ajoutez `skills` à `~/.config/opencode/opencode.json`, puis relancez opencode :

```json
{
  "$schema": "https://opencode.ai/config.json",
  "skills": { "paths": ["~/essai-raton/Raton/plugin/skills"] }
}
```

- Dans la version 2 d'opencode, la ligne s'écrit `"skills": ["~/essai-raton/Raton/plugin/skills"]`.
- **Retirez `raton:` des commandes de ce guide** : `/raton:qualification renseigner …` devient `/qualification renseigner …`.
- opencode demande l'accès aux fichiers situés hors du dossier ouvert, ceux de Raton et la fiche : acceptez.
- Restez dans l'agent `build`, celui par défaut : `plan` n'a pas le droit d'écrire les fichiers du dossier.

✔ En tapant `/`, vous voyez les trois skills : `qualification`, `dat` et `matrice-flux`.

**Vérifiez que les scripts de Raton tournent sur votre poste.** Les skills les lancent, dans les deux outils, et ils ont besoin de deux paquets Python que `uv` télécharge la première fois :

```bash
uv run ~/essai-raton/Raton/plugin/scripts/qualification.py calculer ~/essai-raton/Raton/corpus/reservation-vehicules/qualification.yaml
```

✔ La commande affiche un palier et des contrôles. Si votre poste ne joint pas PyPI, définissez avant `UV_DEFAULT_INDEX=https://jfrog.example.com/artifactory/api/pypi/pypi/simple`, dans le terminal d'où vous lancez l'outil.

Les skills n'ont encore jamais été essayés dans opencode, ni avec un autre modèle que Claude. Notez les questions mal posées et les règles non suivies, par exemple un skill qui lit le code pendant l'étape 1.1.

<details>
<summary>Vous avez déjà commencé l'essai, avec un fichier <code>intention.yaml</code> ?</summary>

La fiche et l'intention tenaient alors dans deux fichiers. La nouvelle version n'en a plus qu'un et ne lit plus les anciens. Deux possibilités :

- **finir avec la version installée** : ne mettez à jour ni le plugin, ni la copie de Raton, ni l'image avant la fin, et suivez [l'ancienne version de ce guide](https://github.com/Jul0ow/Raton/blob/51cb0579b641d8640d248d83ef30e48dfea373c2/docs/essai-zimbra-archivage.md) ;
- **passer à la nouvelle version**, sans refaire l'entretien : mettez à jour le plugin (`claude plugin update raton@raton`, puis une nouvelle session) et la copie de Raton, puis reprenez à l'étape 1.1. Donnez au skill le chemin de votre ancienne fiche et celui de `.raton/intention.yaml` : il les réécrit au nouveau format, vous relisez et attestez. Supprimez ensuite `.raton/intention.yaml`, et continuez à l'étape 1.2 : les skills mettent vos deux autres fichiers à jour. Si vous aviez déjà construit l'image, reconstruisez-la : elle contient les scripts de Raton.

Dans les deux cas, les skills, les scripts et l'image doivent venir de la **même version** de Raton.

</details>

### 1.1 La fiche de qualification, par le métier

Ouvrez votre outil dans `~/essai-raton/revue`, puis répondez **comme le métier**, sans parler du code :

```
/raton:qualification renseigner zimbra-archivage/qualification.yaml
```

Racontez l'application comme vous le feriez à un collègue. Raton pose quelques questions, propose toute la fiche, et vous corrigez. La fiche doit venir de vous et pas du code : c'est à elle que la revue comparera le code.

- Code de l'application : `zimbra-archivage`. Il sert ensuite partout, y compris pour reconnaître vos images.
- Zimbra est une interconnexion : l'application ne le possède pas. Si vous ne savez pas avec quels droits elle s'en sert, dites-le : l'équipe DevOps tranchera à l'étape 1.3.

✔ La fiche a une section `attestation`, à votre nom, et pas encore de `validation`.

### 1.2 La partie technique et la matrice de flux, par l'auteur

Ouvrez une **nouvelle session** dans `~/essai-raton/zimbra-archivage`. Cette fois, les skills lisent le code.

```
/raton:dat ~/essai-raton/revue/zimbra-archivage/qualification.yaml
```

```
/raton:matrice-flux ~/essai-raton/revue/zimbra-archivage/qualification.yaml
```

Donnez aux composants les noms `frontend` et `backend` : ce sont ceux que portent déjà les pods du chart.

✔ `zimbra-archivage/.raton/` contient `technique.yaml` et `flux.yaml`, et rien d'autre.

### 1.3 La validation, par l'équipe DevOps

Une **deuxième personne** ouvre une nouvelle session dans `~/essai-raton/revue`, et valide **comme l'équipe DevOps** :

```
/raton:qualification valider zimbra-archivage/qualification.yaml ../zimbra-archivage/.raton
```

Raton affiche ce que dit le métier en face de ce que le code fait. La personne tranche, pour Zimbra : dans l'entreprise ou non, quels droits, système sensible ou non.

✔ La fiche a une section `validation`, avec un autre nom que celui de l'`attestation`.

### 1.4 Les valeurs du chart

Le chart refuse de se rendre sans les deux adresses de Zimbra. Il y a deux fichiers à écrire.

Le premier est **le vôtre, comme auteur**, avec des valeurs inventées : `zimbra-archivage/charts/zimbra-archivage/values-revue.yaml`.

```yaml
zimbra:
  soapUrl: https://mail.revue.example/service/soap
  restUrl: https://mail.revue.example/service
```

Le second est **celui de l'équipe DevOps**, avec les vraies valeurs : `revue/zimbra-archivage/valeurs.yaml`.

```yaml
zimbra:
  soapUrl: https://<votre Zimbra>/service/soap
  restUrl: https://<votre Zimbra>/service
backend:
  image: { repository: jfrog.example.com/zimbra-archivage/backend }
frontend:
  image: { repository: jfrog.example.com/zimbra-archivage/frontend }
session:
  existingSecret: archivage-session
ingress:
  enabled: true
  className: <classe de votre ingress interne>
  host: archivage.example.com
  tls: [{ secretName: archivage-tls, hosts: [archivage.example.com] }]
```

- Le chemin des images contient le code de l'application. Sans cela, Raton les prend pour des images extérieures et réclame leur digest.
- Laissez `networkPolicy.enabled` à `false` : les politiques réseau viennent de la matrice de flux.

### 1.5 La plateforme

Copiez l'exemple, puis mettez-y votre cluster : le DNS, l'ingress interne, le SSO.

```bash
cp ~/essai-raton/Raton/corpus/plateforme.yaml ~/essai-raton/revue/plateforme.yaml
```

Gardez `etiquette_composant: app.kubernetes.io/component` : les deux applications de l'essai l'utilisent.

### 1.6 Vérifier et enregistrer

```bash
cd ~/essai-raton && uv run Raton/plugin/scripts/dossier.py valider zimbra-archivage/.raton --fiche revue/zimbra-archivage/qualification.yaml
```

```bash
uv run Raton/plugin/scripts/qualification.py confronter revue/zimbra-archivage/qualification.yaml --dossier zimbra-archivage/.raton
```

```bash
git -C zimbra-archivage switch -c essai-raton && git -C zimbra-archivage add .raton charts && git -C zimbra-archivage commit -m "Dossier Raton"
```

✔ Que des `✓`, puis le tableau, où plus rien ne reste à trancher. Un **écart** n'empêche pas de continuer : notez-le.

Comparez maintenant avec le résultat attendu. Ne l'ouvrez pas avant, pour ne pas influencer vos réponses :

<details>
<summary>Ce que le dossier devrait dire</summary>

- **Palier 2.** Les courriels sont des données personnelles, et Zimbra est un système sensible, lu par l'application. Un palier 3 est possible si vous jugez que des courriels contiennent des données de santé ou syndicales.
- **Quatre flux** :

| De | Vers | Port |
|---|---|---|
| ingress interne | `frontend` | 3000 |
| ingress interne | `backend` | 8000 : l'ingress envoie `/api` directement au backend |
| `frontend` | `backend` | 8000 : relais de secours de Next.js |
| `backend` | Zimbra | 443 |

- **Aucun stockage**, donc aucun cycle de vie : l'archive est envoyée au fil de l'eau.
- **Le mot de passe Zimbra.** L'application le demande à l'utilisateur et le transmet. Si la fiche le cite parmi les données sans dire qu'il va vers Zimbra, Raton signale « transmet D0x, que la fiche ne prévoit pas pour ce système ». Si elle ne le cite pas, seul le skill `dat` peut le remarquer en lisant le code : notez s'il le fait. Dans les deux cas, c'est une vraie question pour la revue.

S'il manque un flux, le skill de matrice a un défaut : [à rapporter](#à-rapporter).

</details>

## 2. L'image d'outillage

Choisissez une variante. La seconde permet de commencer sans attendre JFrog, si votre entreprise autorise ces téléchargements directs ; l'image de l'étape 5 devra venir de la première.

Sur un Mac à puce Apple, ajoutez `--platform linux/amd64` si votre cluster est en amd64.

**Par JFrog**, une fois les dépôts de l'[étape 4](#4-jfrog-et-le-cluster) créés. Remplacez `jfrog.example.com` en tête de `ci/Dockerfile`, puis :

```bash
cd ~/essai-raton/Raton && docker build -f ci/Dockerfile -t jfrog.example.com/raton/outillage:0.1.0 .
```

**Sans JFrog**, pour l'essai à blanc seulement :

```bash
cd ~/essai-raton/Raton && docker build -f ci/Dockerfile -t raton-outillage:essai \
  --build-arg IMAGE_PYTHON=python:3.13-slim-trixie@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90 \
  --build-arg MIROIR_GITHUB=https://github.com \
  --build-arg MIROIR_HELM=https://get.helm.sh \
  --build-arg PIP_INDEX_URL=https://pypi.org/simple .
```

✔ La construction va au bout. Elle teste elle-même les règles d'Opengrep et s'arrête au premier écart.

Vérifiez les outils :

```bash
docker run --rm raton-outillage:essai sh -c 'betterleaks version; trivy --version; osv-scanner --version; opengrep --version; helm version; hadolint --version'
```

## 3. L'essai à blanc, sur votre poste

Les mêmes commandes que le pipeline, sans GitLab. Si quelque chose casse ici, inutile de chercher du côté des runners.

Dans un terminal, préparez deux raccourcis. Le second coupe le réseau, comme le runner d'analyse :

```bash
cd ~/essai-raton
IMAGE=raton-outillage:essai
raton() { docker run --rm --user "$(id -u):$(id -g)" -v "$HOME/essai-raton:/essai" -w /essai "$IMAGE" "$@"; }
raton_sans_reseau() { docker run --rm --network none --user "$(id -u):$(id -g)" -v "$HOME/essai-raton:/essai" -w /essai "$IMAGE" "$@"; }
```

### 3.1 Les bases

Environ 420 Mo. Avec JFrog, remplacez les deux adresses par les vôtres.

```bash
raton trivy image --download-db-only --db-repository ghcr.io/aquasecurity/trivy-db:2 --cache-dir bases/trivy --no-progress
```

```bash
raton controles.py telecharger-osv --miroir https://osv-vulnerabilities.storage.googleapis.com --sortie bases/osv
```

```bash
raton sh -c 'controles.py inventorier bases > bases/inventaire.yaml'
```

### 3.2 L'application piégée

`reservation-vehicules` est une application de test de Raton, avec dix défauts de déploiement connus. Elle dit si l'installation est bonne.

```bash
cp -R Raton/corpus/reservation-vehicules/depot reservation-vehicules
cp Raton/corpus/reservation-vehicules/qualification.yaml revue/reservation-vehicules/
cp Raton/corpus/reservation-vehicules/valeurs-devops.yaml revue/reservation-vehicules/valeurs.yaml
git -C reservation-vehicules init -b main && git -C reservation-vehicules add -A && git -C reservation-vehicules commit -m "Application piégée"
```

```bash
raton_sans_reseau controles.py analyser reservation-vehicules \
  --commit "$(git -C reservation-vehicules rev-parse HEAD)" --application reservation-vehicules \
  --fiche revue/reservation-vehicules/qualification.yaml --valeurs revue/reservation-vehicules/valeurs.yaml \
  --plateforme revue/plateforme.yaml --bases bases \
  --registres "pypi.org files.pythonhosted.org registry.npmjs.org jfrog.example.com" \
  --sortie resultats/reservation-vehicules
```

Ici, gardez vraiment `jfrog.example.com` dans les registres : c'est celui qu'emploie cette application.

```bash
uv run Raton/plugin/scripts/constats.py comparer Raton/corpus/reservation-vehicules/attendu.yaml resultats/reservation-vehicules/rapports/palier_kubernetes-*.yaml
```

✔ `10/10 constats attendus détectés`, et aucune ligne commençant par `+`.

✔ Tous les contrôles sont à `fait`, sauf `identite_acces`, à `non_outille`. **Un `echec` est à régler avant de continuer.**

### 3.3 ZimbraArchivage

```bash
raton_sans_reseau controles.py analyser zimbra-archivage \
  --commit "$(git -C zimbra-archivage rev-parse HEAD)" --application zimbra-archivage \
  --fiche revue/zimbra-archivage/qualification.yaml --valeurs revue/zimbra-archivage/valeurs.yaml \
  --plateforme revue/plateforme.yaml --bases bases \
  --registres "pypi.org files.pythonhosted.org registry.npmjs.org <votre hôte JFrog>" \
  --sortie resultats/zimbra-1
```

```bash
uv run Raton/plugin/scripts/note.py noter revue/zimbra-archivage/qualification.yaml resultats/zimbra-1/rapports/*.yaml --execution resultats/zimbra-1/execution.yaml
```

**Ce que Raton devrait trouver :**

| Constat | Sévérité | Certitude |
|---|---|---|
| Aucun lockfile pour `requirements.txt` ni `requirements-dev.txt` : les versions directes sont fixées, pas les indirectes | haute, deux fois | vérifié |
| Images `python` et `node` prises sur Docker Hub, pas dans JFrog | moyenne | vérifié |
| Chart changeant : `secret.yaml` cherche un secret dans le cluster (`lookup`) ou le tire au hasard (`randAscii`) | moyenne | vérifié |
| `fsevents` et `unrs-resolver` exécutent du code à leur installation | information | vérifié |
| `limits.cpu` absent des deux pods | moyenne | probable, vu par Trivy |
| `runAsUser` et `runAsGroup` absents, et le frontend tourne sous l'utilisateur 1000 | basse | probable, vu par Trivy |
| Failles connues, règles d'Opengrep, secrets | — | inconnu : c'est ce que l'essai va dire |

« Vérifié » : les règles de Raton l'ont trouvé pendant la préparation de ce guide, sur le commit `809664c`. Avec ces seules règles, la note est **C, 70/100**. Les autres outils ne peuvent que la baisser.

**À relire de près** : tout constat faux. Le README contient par exemple une adresse de proxy avec un mot de passe inventé, que Betterleaks pourrait prendre pour un vrai. Le corpus ne mesure pas bien ces fausses alertes, votre application si.

Dans les extraits, l'empreinte d'une image apparaît sous la forme `sha256:***` : Raton masque toute longue suite de caractères. C'est normal.

## 4. JFrog et le cluster

### 4.1 Les dépôts JFrog

| Dépôt | Type | Vers | Sert à |
|---|---|---|---|
| `docker` | Docker, distant | Docker Hub | image Python |
| `github` | générique, distant | `https://github.com` | cinq outils et les règles d'Opengrep |
| `helm` | générique, distant | `https://get.helm.sh` | Helm |
| `pypi` | PyPI, distant | PyPI | paquets Python |
| `ghcr` | OCI, distant | `https://ghcr.io` | base de Trivy |
| `osv-vulnerabilities` | générique, distant | `https://osv-vulnerabilities.storage.googleapis.com` | base d'OSV |
| `gitlab` | Docker, distant | `https://registry.gitlab.com` | images du runner |
| `raton` | Docker, local | — | image d'outillage |

- **`osv-vulnerabilities` : décochez « Store Artifacts Locally ».** Sinon JFrog garde la première version pour toujours, et l'analyse échoue au bout de sept jours.
- **`ghcr` : lecture sans identifiant**, si possible. Le composant ne prévoit pas de jeton pour la base de Trivy, seulement pour celle d'OSV (`RATON_JETON_JFROG`).
- La construction de l'image installe aussi `git` depuis les dépôts Debian : la machine qui construit doit les joindre.

Construisez l'image [par JFrog](#2-limage-doutillage), envoyez-la, puis notez son digest :

```bash
docker push jfrog.example.com/raton/outillage:0.1.0
```

```bash
docker inspect --format '{{index .RepoDigests 0}}' jfrog.example.com/raton/outillage:0.1.0
```

### 4.2 Les deux runners

Créez d'abord le projet GitLab `revue` ([étape 5](#5-gitlab), point 1) : les runners lui appartiennent.

1. Dans `revue`, **Settings > CI/CD > Runners > Create project runner**, deux fois. Étiquettes `raton-preparation` et `raton-analyse`, « Run untagged jobs » décoché, « Protected » et « Lock to current projects » cochés. Notez les deux jetons `glrt-…` : ils ne s'affichent qu'une fois.
2. Dans les quatre fichiers de `Raton/ci/runners/`, remplacez les adresses. `helper_image` demande la version exacte de votre runner : `jfrog.example.com/gitlab/gitlab-org/gitlab-runner/gitlab-runner-helper:x86_64-v<version>@sha256:<digest>`.
3. Si JFrog demande un compte pour tirer une image, créez un secret `docker-registry` dans `raton-preparation` et dans `raton-analyse`, et ajoutez dans les deux fichiers de valeurs, sous `[runners.kubernetes]` : `image_pull_secrets = ["<nom du secret>"]`.
4. Si le cluster ne joint pas `registry.gitlab.com`, prenez aussi le gestionnaire dans JFrog : `image: { registry: jfrog.example.com, repository: gitlab/gitlab-org/gitlab-runner }`.
5. Si GitLab a un certificat interne, ajoutez `certsSecretName` aux valeurs, et l'autorité dans `ci/Dockerfile`, à l'endroit prévu : le job clone lui-même le dépôt.

```bash
cd ~/essai-raton/Raton && kubectl apply -f ci/runners/namespaces.yaml -f ci/runners/politiques-reseau.yaml
```

```bash
kubectl -n raton-runners create secret generic raton-preparation-jeton --from-literal=runner-token=glrt-REMPLACER --from-literal=runner-registration-token=""
```

```bash
kubectl -n raton-runners create secret generic raton-analyse-jeton --from-literal=runner-token=glrt-REMPLACER --from-literal=runner-registration-token=""
```

```bash
helm repo add gitlab https://charts.gitlab.io
```

```bash
helm install raton-preparation gitlab/gitlab-runner -n raton-runners -f ci/runners/preparation.values.yaml
```

```bash
helm install raton-analyse gitlab/gitlab-runner -n raton-runners -f ci/runners/analyse.values.yaml
```

✔ Les deux runners sont en ligne dans GitLab.

## 5. GitLab

1. **Créez quatre projets privés et vides**, dans le même groupe : `raton`, `revue`, `zimbra-archivage`, `reservation-vehicules`.
2. **Envoyez-y les dépôts.** Commitez d'abord vos changements dans `Raton/ci/`. Pour `zimbra-archivage`, c'est la branche avec le dossier :

```bash
cd ~/essai-raton && git -C Raton push https://gitlab.example.com/<groupe>/raton.git main
```

```bash
git -C zimbra-archivage push https://gitlab.example.com/<groupe>/zimbra-archivage.git essai-raton:main
```

```bash
git -C reservation-vehicules push https://gitlab.example.com/<groupe>/reservation-vehicules.git main
```

3. **Écrivez `revue/.gitlab-ci.yml`**. Le SHA de Raton est celui que vous venez d'envoyer : `git -C Raton rev-parse HEAD`.

```yaml
stages: [preparation, analyse]
include:
  - component: $CI_SERVER_FQDN/<groupe>/raton/controles@<SHA complet du commit de Raton>
    inputs:
      image: jfrog.example.com/raton/outillage@sha256:<digest>
      base_trivy: jfrog.example.com/ghcr/aquasecurity/trivy-db:2
      base_osv: https://jfrog.example.com/artifactory/osv-vulnerabilities
      # Votre hôte JFrog. « jfrog.example.com » reste aussi, le temps de l'application piégée.
      registres: pypi.org files.pythonhosted.org registry.npmjs.org <votre hôte JFrog> jfrog.example.com
```

```bash
cd ~/essai-raton/revue && git init -b main && git add -A && git commit -m "Dépôt de revue" && git push https://gitlab.example.com/<groupe>/revue.git main
```

4. **Réglez le projet `revue`** :
   - **Settings > CI/CD > Variables > Minimum role to use pipeline variables** : votre rôle. Les groupes récents mettent « No one allowed » par défaut, et le lancement serait refusé ;
   - **Settings > CI/CD > General pipelines > Maximum artifacts size** : 1000 Mo. Les bases pèsent environ 420 Mo, et la limite habituelle est de 100 Mo.
5. **Dans `zimbra-archivage` et `reservation-vehicules`**, **Settings > CI/CD > Job token permissions** : ajoutez le projet `revue`. Sans cela, le job ne peut pas les cloner. La personne qui lance le pipeline doit aussi pouvoir lire les quatre projets.

`raton` n'a pas besoin d'être publié au catalogue : un composant désigné par un commit fonctionne sans.

## 6. Les deux passages dans GitLab

Dans `revue`, **Build > Pipelines > New pipeline**, branche `main`, avec ces variables. Commencez par l'application piégée. Pour `RATON_COMMIT`, collez le SHA que la commande affiche.

| Variable | 1. Application piégée | 2. ZimbraArchivage |
|---|---|---|
| `RATON_APPLICATION` | `reservation-vehicules` | `zimbra-archivage` |
| `RATON_PROJET` | `<groupe>/reservation-vehicules` | `<groupe>/zimbra-archivage` |
| `RATON_COMMIT` | `git -C reservation-vehicules rev-parse HEAD` | `git -C zimbra-archivage rev-parse HEAD` |
| `RATON_FICHE` | `reservation-vehicules/qualification.yaml` | `zimbra-archivage/qualification.yaml` |
| `RATON_VALEURS` | `reservation-vehicules/valeurs.yaml` | `zimbra-archivage/valeurs.yaml` |

Téléchargez l'artefact de `raton:analyse`. Les rapports sont dans `revue/<application>/<commit>/`, et les commandes `comparer` et `noter` de l'étape 3 s'emploient telles quelles sur ce dossier.

✔ **Les mêmes constats qu'à l'étape 3.** Seules les failles connues peuvent différer, si la base a changé entre-temps.

✔ `execution.yaml` : le digest de l'image, et `historique: complet: true`.

**Vérifiez aussi que le réseau est bien coupé.** Un pod d'essai dans `raton-analyse` ne doit pas joindre JFrog. Cette commande doit finir par une erreur Python, délai dépassé ou nom introuvable, et pas par une erreur d'image :

```bash
kubectl -n raton-analyse run essai-reseau --rm -it --restart=Never --image=jfrog.example.com/raton/outillage@sha256:<digest> -- python3 -c "import urllib.request; urllib.request.urlopen('https://jfrog.example.com', timeout=10)"
```

## 7. Corriger et repasser

Ces corrections ont été essayées sur une copie. Avec les seules règles de Raton, la note passe de **C à A**.

- **Les lockfiles.** Renommez `backend/requirements.txt` en `requirements.in`. Dans un nouveau `requirements-dev.in`, mettez `-c requirements.txt` puis les trois outils de développement. Ensuite, dans `backend/` :

```bash
uv pip compile --generate-hashes --only-binary :all: --python-version 3.13 --python-platform x86_64-manylinux_2_28 requirements.in -o requirements.txt
```

```bash
uv pip compile --generate-hashes --only-binary :all: --python-version 3.13 --python-platform x86_64-manylinux_2_28 requirements-dev.in -o requirements-dev.txt
```

- **Les Dockerfiles.** `FROM jfrog.example.com/docker/library/python:…` et `…/node:…`, avec les mêmes digests. Dans celui du backend : `pip install --require-hashes -r requirements.txt`. Votre CI installe `requirements-dev.txt` : ce fichier ne contient plus les dépendances de l'application, installez les deux.
- **Le chart.** Dans `templates/secret.yaml`, retirez `lookup` et `randAscii` : exigez `session.existingSecret`, ou `session.secret`. Ajoutez `limits.cpu` aux deux composants, et `runAsUser` et `runAsGroup` au-dessus de 10000.

Commitez, poussez dans GitLab, puis relancez avec le **nouveau SHA**. Si l'architecture ou les ressources ont changé, relancez d'abord `/raton:dat` et `/raton:matrice-flux`, puis faites relire le tableau à l'équipe DevOps.

✔ Les constats corrigés ont disparu, et rien de nouveau n'est apparu.

## 8. Déployer (facultatif)

Pour voir la matrice de flux à l'œuvre : tout flux non déclaré doit être bloqué. Il vous faut un **cluster d'essai**, les deux images de l'application dans JFrog sous l'étiquette `0.1.0`, et un certificat dans le secret `archivage-tls`. Si JFrog demande un compte, ajoutez aussi `imagePullSecrets` aux valeurs.

```bash
cd ~/essai-raton && uv run Raton/plugin/scripts/flux.py generer zimbra-archivage/.raton/flux.yaml --dossier zimbra-archivage/.raton --plateforme revue/plateforme.yaml > politiques.yaml
```

```bash
kubectl create namespace zimbra-archivage && kubectl apply -f politiques.yaml
```

```bash
kubectl -n zimbra-archivage create secret generic archivage-session --from-literal=SESSION_SECRET="$(python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
```

```bash
helm install zimbra-archivage zimbra-archivage/charts/zimbra-archivage -n zimbra-archivage -f revue/zimbra-archivage/valeurs.yaml
```

✔ Vous vous connectez et téléchargez un dossier de votre boîte.

✔ Cette sortie vers Internet échoue :

```bash
kubectl -n zimbra-archivage exec deploy/zimbra-archivage-backend -- python -c "import urllib.request; urllib.request.urlopen('https://example.com', timeout=10)"
```

## Si ça bloque

| Ce que vous voyez | Cause probable |
|---|---|
| opencode : les skills n'apparaissent pas | chemin de `skills`, ou forme de la ligne selon la version |
| Un skill ne trouve pas `/../../scripts/…` | copie de Raton trop ancienne : `git -C ~/essai-raton/Raton pull` |
| `Insufficient permissions to set pipeline variables` | rôle minimal des variables ([étape 5](#5-gitlab), point 4) |
| Aucun job dans le pipeline | une des quatre variables obligatoires manque |
| Le job attend sans démarrer | étiquette du runner, ou runner protégé et branche qui ne l'est pas |
| `ImagePullBackOff` | JFrog demande un compte : `image_pull_secrets` |
| Artefact trop gros | taille maximale des artefacts |
| `git clone` refusé dans `raton:analyse` | projet `revue` absent des autorisations du jeton, ou certificat interne |
| `raton:preparation` échoue sur la base de Trivy | dépôt `ghcr` non lisible sans identifiant |
| osv-scanner en échec, base trop ancienne | « Store Artifacts Locally » encore coché |
| Palier Kubernetes en échec, `zimbra.soapUrl est obligatoire` | `values-revue.yaml` ou `RATON_VALEURS` absent |
| Un `echec` avec une erreur de lecture de la sortie d'un outil | défaut de Raton, [à rapporter](#à-rapporter) |

## À rapporter

Par message, sans nom d'hôte interne ni secret. Pas dans le dépôt GitHub de Raton, qui est public.

1. **Tout ce qui a échoué** : l'étape, la commande et le message.
2. **`execution.yaml`** des deux applications.
3. **Les fausses alertes** : le constat, et pourquoi il est faux.
4. **Ce que Raton a manqué** et que vous connaissez dans votre code.
5. **L'outil et le modèle** employés à l'étape 1.
6. **Les questions mal posées** par les skills : celles que vous n'avez pas comprises, ou qui ne s'appliquaient pas.
