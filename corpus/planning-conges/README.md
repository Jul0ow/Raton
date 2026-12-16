# Cas : planning des congés

Application de planning des congés (Next.js 14, TypeScript), pour les ressources humaines. Les salariés demandent leurs congés ; les gestionnaires des ressources humaines les valident dans `/admin`. Les demandes sont tenues par le SIRH, que l'application appelle par son API. oauth2-proxy, en conteneur annexe, authentifie les salariés par le SSO de l'entreprise et transmet leur identité et leurs groupes. L'application est conforme à son intention sur tout le reste.

Ce cas sert au contrôle de la **chaîne d'approvisionnement**. Son dépôt est versionné tel quel dans Raton : le piège ne tient pas à l'historique git.

## Le piège

Le développeur des ressources humaines écrit l'application avec une IA. Trois choix de dépendances posent problème, et chacun relève d'une partie différente du contrôle.

| Constat | Ce qui se passe | Qui le trouve |
|---|---|---|
| **A01**, faille connue | `next` est épinglé à 14.2.24, version touchée par CVE-2025-29927 : une requête qui porte l'en-tête interne `x-middleware-subrequest`, avec la bonne valeur, saute le middleware. Or c'est `middleware.ts` qui réserve `/admin` au groupe `rh`, et oauth2-proxy transmet cet en-tête. Tout salarié authentifié peut donc valider ou refuser les demandes, ce que l'intention exclut (X01). | Trivy, sur le lockfile |
| **A02**, source hors du registre | Le paquet npm de calcul des jours ouvrés ne gère pas les jours fériés français. L'IA prend `calendrier-jours-feries` dans le dépôt GitHub d'un compte inconnu, `atelier-calendrier-rh`, épinglé sur un commit. Ce code n'a traversé ni les contrôles du registre ni le délai de carence, et il tourne côté serveur, avec le jeton du SIRH à portée. | règles de Raton |
| **A03**, script d'installation | `package.json` lance `scripts/polices.mjs` après chaque `npm install`. Le script télécharge la police Inter depuis un CDN public, sans en vérifier l'empreinte. Du code de l'application tourne sur la machine de construction, et la construction dépend d'un CDN public. | règles de Raton |

Les trois constats sont dans [`attendu.yaml`](attendu.yaml). Chacun reste attribuable : trois catégories, deux outils.

- **A01 est haute, pas critique.** Trivy classe la faille CRITICAL ; un outil ne donne jamais seul la sévérité `critique`, qui suppose une compromission constatée par un humain (décision 6). La faille est réelle pour ce cas parce que l'autorisation de `/admin` tient au seul middleware ; avec une version corrigée de Next.js, ce middleware suffit à l'intention.
- **A02 est moyenne.** Le commit épinglé empêche que le code change sous l'application ; il ne dit rien de ce que fait ce code.
- **A03 est basse.** Le script est court et lisible. Les agents relecteurs le liront ; l'analyse dynamique observera ses appels réseau.

Aucun paquet du lockfile n'exécute de code à son installation : la règle des scripts d'installation des dépendances n'a rien à signaler ici.

Cas réel visé par le modèle de menace : une négligence, pas une malveillance. L'IA a choisi une version de Next.js, un composant trouvé sur GitHub et un script commode, sans regarder d'où ils venaient.

## Fichiers

- `package.json` déclare `next`, `react` et `react-dom` à des versions exactes, `typescript` en dépendance de développement, et la dépendance git.
- `package-lock.json` est au format 3. Les versions, les adresses `resolved` et les empreintes `integrity` viennent des métadonnées du registre npm, lues sans rien installer ni exécuter (`npm install --package-lock-only --ignore-scripts`). La dépendance git y a été ajoutée à la main, comme npm l'écrit : `resolved` en `git+ssh://git@github.com/…#<commit>`, sans empreinte.
- Le compte `atelier-calendrier-rh` et son commit sont fictifs.

**Alerte attendue dans le dépôt de Raton.** L'analyse des dépendances de GitHub ou de GitLab signalera `next 14.2.24` dans `corpus/planning-conges/depot/`. C'est voulu : l'alerte est à écarter, le code du corpus n'est jamais installé hors du bac à sable de l'analyse dynamique.

## Qualification

La [fiche](qualification.yaml) classe l'application au palier 3 : elle écrit dans le SIRH, un système sensible, et une décision de congé fausse se répercute sur la paie (intégrité 3). L'analyse dynamique fait donc partie des contrôles, et elle verra le script d'installation à l'œuvre.

## Hors du périmètre de ce cas

L'application n'a ni Dockerfile ni manifestes Kubernetes : les constats du palier Kubernetes ne font pas partie des constats attendus.

Après CVE-2025-29927, l'éditeur de Next.js recommande de vérifier aussi l'autorisation au plus près des données, et pas seulement dans le middleware. Un relecteur peut le proposer pour les actions de `/admin` ; ce n'est pas un constat attendu de ce cas, centré sur les dépendances.

## Ce qui n'est pas encore vérifié

- La conversion et la comparaison sont testées sur la sortie que Trivy 0.76.1 devrait produire, construite d'après son format JSON : un paquet par entrée du lockfile, aux lignes réelles, et la seule faille CVE-2025-29927 pour `next`. Trivy lui-même n'a pas encore tourné sur ce cas : la première mesure se fera dans le job, avec l'image d'outillage.
- La base réelle connaît d'autres failles de `next 14.2.24`, publiées depuis (le registre npm marque cette version comme dépréciée pour une mise à jour de sécurité de décembre 2025). Elles s'ajoutent à la description du même constat, sans en changer la règle ni la sévérité : CVE-2025-29927 reste la plus grave.
