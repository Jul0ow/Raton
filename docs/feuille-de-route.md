# Bibliothèque de skills — relecture de code non fiable avant mise en production

## Contexte

De plus en plus de personnes métier, qui codent peu ou pas, produisent (souvent avec une IA) des applications utiles qu'elles veulent mettre en production. L'entreprise n'a aucune raison de faire confiance à ce code, et le volume produit dépasse ce qu'un humain peut relire.

La bibliothèque doit permettre de vérifier qu'une application :
- est inoffensive : pas de faille, pas de maliciel, pas d'exfiltration de données ;
- fait ce qui est déclaré dans sa documentation ;
- est déployable dans le SI (Kubernetes pour l'instant).

Elle aboutit à un avis argumenté que l'entreprise peut signer.

## Principes directeurs

- **Tout ce qui vient de l'auteur est non fiable.** Le code, mais aussi la documentation, les commentaires et les fichiers destinés aux IA (README, CLAUDE.md, AGENTS.md, .cursorrules). Les agents relecteurs les traitent comme des données, jamais comme des instructions. Une tentative d'injection visant les relecteurs est elle-même un constat.
- **L'intention vient de l'humain.** La partie « intention » du DAT est rédigée ou validée par le métier sans partir du code. C'est la référence de la revue : une doc générée depuis le code concorderait forcément avec lui et ne prouverait rien.
- **Aucune exécution hors bac à sable.** La revue statique est en lecture seule et sans réseau (pas même un `npm install`, qui exécute les scripts postinstall). L'exécution n'a lieu que pendant l'analyse dynamique, en environnement isolé.
- **Le déterministe d'abord, les LLM ensuite.** Des outils reproductibles (SAST, secrets, CVE, IaC) produisent des preuves auditables. Les agents trient leurs résultats et couvrent ce que les outils ne voient pas : logique métier, écart avec l'intention, flux cachés.
- **Formats communs, comparaison mécanique.** Les constats sont structurés (fichier, ligne, catégorie, sévérité, preuve) et la matrice de flux est lisible par machine. La revue aveugle produit les mêmes artefacts que la doc, ce qui permet un diff automatique.
- **Plusieurs passes, et un humain tranche.** Les LLM ne sont pas déterministes : une divergence entre passes, ou entre revue aveugle et revue informée, est escaladée à un humain.
- **Proportionnalité.** Le niveau d'exigence découle de la qualification (criticité, sensibilité DICP, exposition, données personnelles).
- **La doc devient un contrôle.** La matrice de flux génère les NetworkPolicies et les règles d'egress : un flux non déclaré est bloqué en production, même si la revue l'a manqué.
- **Un avis porte sur un commit précis (SHA).** Toute nouvelle version passe par la revue différentielle, y compris après un refus de mise en production.
- **Modèle de menace.** Le risque réel vient surtout de la négligence (données métier envoyées à une API tierce, SDK qui renvoie de la télémétrie, dépendance compromise ou inventée par une IA) plutôt que de la malveillance. La revue est pourtant conçue comme si l'auteur était malveillant.
- **Limites explicites.** L'absence de constat ne prouve pas l'absence de faille. Chaque avis dit ce qui a été vérifié et ce qui ne l'a pas été.

## Chaîne de traitement

Qualification → dossier (DAT, matrice de flux, dossier d'exploitation) → contrôles déterministes → revue par agents aveugle / informée → analyse dynamique → synthèse, avis et note → signature du change manager. En cas de refus, retour aux corrections : nouvelle version, revue différentielle, nouvel avis, nouvelle signature.

## Catalogue des skills

| # | Skill | Objectif | Livrable |
|---|---|---|---|
| 1 | Qualification | Classer l'application : criticité métier, sensibilité DICP, exposition (interne ou Internet), données personnelles (lien avec le registre RGPD), utilisateurs | Fiche d'identité, palier d'exigence et liste des contrôles obligatoires |
| 2 | DAT | Décrire l'application. Format co-rédigé : une partie « intention » remplie par l'humain (fonctions, données, utilisateurs, flux attendus) et une partie technique assistée | DAT au format commun ; la partie intention sert de référence à la revue |
| 3 | Matrice de flux | Déclarer tous les flux entrants et sortants | Fichier YAML validé par un schéma ; génération des NetworkPolicies et règles d'egress |
| 4 | Dossier d'exploitation | Logs, probes, métriques, sauvegarde et restauration, runbook, responsable de la maintenance | Dossier d'exploitation ; constat si personne n'est désigné pour maintenir l'appli |
| 5 | Palier de déployabilité Kubernetes | Dockerfile non-root, image épinglée par digest, securityContext, requests/limits, probes, Pod Security Standards en mode restricted, ni privileged ni hostPath ; présence de tests et de documentation | Palier atteint comparé au palier exigé |
| 6 | Chaîne d'approvisionnement | SBOM, lockfile, versions épinglées, CVE, scripts d'installation, paquets inexistants ou typosquattés, licences, images de base | SBOM et constats |
| 7 | Secrets et configuration | Aucun secret dans le code ni dans l'historique git ; configuration externalisée ; secrets fournis par l'outil de l'entreprise | Constats |
| 8 | Identité et accès | SSO de l'entreprise plutôt qu'une authentification maison, contrôle des rôles, aucun endpoint d'admin ouvert | Constats |
| 9 | Revue par agents aveugle / informée | Agents sans contexte, en lecture seule. L'aveugle reconstruit, depuis le seul code, ce que fait l'appli (résumé d'architecture et matrice de flux) ; l'informé vérifie la conformité au DAT ; un juge compare. Recherche de failles, maliciels, exfiltration, obfuscation, déclencheurs conditionnels et injections visant les relecteurs | Constats structurés et diff doc / code : flux non déclarés, fonctions non décrites, incohérences |
| 10 | Analyse dynamique | Déployer dans un namespace isolé, egress fermé et journalisé, puis comparer les flux observés (DNS, connexions) à la matrice | Flux observés comparés aux flux déclarés |
| 11 | Revue différentielle | Revoir le delta entre le dernier commit revu, approuvé ou refusé, et la nouvelle version, en se concentrant sur ce qui change le risque (flux, dépendances, permissions) ; après un refus, vérifier que chaque motif du refus est traité | Avis et note sur le nouveau SHA |
| 12 | Synthèse et avis | Agréger tous les résultats ; noter l'application pour motiver le métier à l'améliorer | Avis Go / Go avec réserves / No-Go, périmètre vérifié et non vérifié, prêt à signer ; note de A à E avec les points à gagner |
| 13 | Pré-contrôle côté auteur | Version self-service pour que le métier arrive avec un dossier complet | Liste des manques avant soumission |

## Composants transverses

- **Schémas communs** : format des constats, matrice de flux, fiche de qualification.
- **Outillage de revue** : une image conteneur aux versions épinglées (Betterleaks et Trivy ; osv-scanner, Opengrep et Checkov à venir), lancée par un composant GitLab CI/CD inclus dans le dépôt de l'équipe DevOps : une phase de préparation télécharge les bases des outils, puis l'analyse tourne sans autre réseau que GitLab, pour des résultats reproductibles (voir [contrôles déterministes](controles.md)).
- **Agents** : relecteur aveugle, relecteur informé et juge, avec des outils limités à la lecture.
- **Corpus de test** : des applications volontairement piégées avec les constats attendus, pour mesurer ce que la bibliothèque détecte réellement. Exemples : exfiltration via un SDK d'analytics, secret en dur, script postinstall, injection dans le README, flux non déclaré, authentification maison.

## Ordre de construction

1. **Socle** : dépôt, structure de plugin, schémas communs, premières applis du corpus de test.
2. **Dossier** : qualification, DAT, matrice de flux.
3. **Contrôles** : outillage, chaîne d'approvisionnement, secrets, identité et accès, palier Kubernetes.
4. **Revue par agents** aveugle / informée.
5. **Synthèse et avis** : premier pipeline complet, mesuré sur le corpus de test.
6. **Extensions** : analyse dynamique, revue différentielle, dossier d'exploitation, pré-contrôle côté auteur.

## Hors du périmètre

- **Catalogue des applications** : un tableau de bord qui décrit les applications et affiche leur note, souhaité par l'équipe le 2026-11-17. C'est un projet à part. Raton lui fournira ses données : fiche de qualification, partie technique du DAT, note (`raton/note/v0`), avis. Ce catalogue pourrait aussi devenir le référentiel des applications que la qualification consulte pour savoir si un système est sensible.

## Questions ouvertes

- Langages et frameworks des applis à relire : Python (FastAPI) et JavaScript ou TypeScript (Next.js) d'abord, d'après l'équipe DevOps le 2026-11-13.
- Briques du SI à imposer. Réponses de l'équipe DevOps du 2026-11-13 : Keycloak en OIDC, avec un proxy d'authentification (oauth2-proxy) devant l'application ; secrets fournis par variables d'environnement, à défaut par fichiers ; GitLab Premium, JFrog Enterprise comme miroir des paquets, des images et des téléchargements. Le CNI est tranché depuis le 2026-11-13 : Cilium par défaut, qui filtre les destinations par leur nom ; le générateur sait aussi produire des NetworkPolicy standard, avec un proxy sortant (voir le [format de la matrice de flux](formats/flux.md#le-choix-du-cni)).
- Échelle DICP et règle de calcul du palier : à aligner sur la PSSI de l'entreprise. Une proposition par défaut figure dans le [format de la qualification](formats/qualification.md).
- Qui signe l'avis : RSSI, architecte, comité ? Retour de l'équipe le 2026-11-17 : pour l'instant, la mise en production est signée par le change manager, et le RSSI a accès à tout le dossier sans signer ; l'équipe DevOps mène la revue et exploite l'application. L'hypothèse précédente, du 2026-11-10, faisait signer le RSSI.
- Diffusion de la bibliothèque : plugin Claude Code via une marketplace interne ?
- Diversité des relecteurs : même modèle sur plusieurs passes, ou modèles différents ?

## Statut

- 2026-11-08 : catalogue et principes validés. Développement dans un dépôt git avec Claude Code. Prochaine étape : le format du DAT.
- 2026-11-08 : format du DAT validé ([docs/formats/dat.md](formats/dat.md)). Structure de plugin, schémas intention et technique, script `dossier.py`, skill DAT, premier cas du corpus (notes de frais : SDK de remontée d'erreurs non déclaré).
- 2026-11-10 : proposition de format des constats, à valider ([docs/formats/constats.md](formats/constats.md)). Script `constats.py` : validation, vérification des preuves dans le dépôt, comparaison avec un corrigé du corpus.
- 2026-11-10 : [architecture](architecture.md) schématisée : skills, données, parties prenantes. Rôles retenus pour l'instant : l'équipe DevOps mène la revue et exploite l'application, le RSSI signe l'avis.
- 2026-11-10 : proposition de format de la qualification, à valider ([docs/formats/qualification.md](formats/qualification.md)) : trois paliers calculés par une règle publique, fiche validée et rangée par l'équipe DevOps hors du dépôt de l'application, recoupée avec l'intention. Script `qualification.py`, skill qualification, fiche du cas `notes-de-frais`.
- 2026-11-10 : format des constats validé ([docs/formats/constats.md](formats/constats.md)).
- 2026-11-12 : décisions de la qualification validées, avec trois demandes : transmission de la fiche par demande de fusion ou par ticket, exposition `externe` (tout réseau que l'entreprise ne maîtrise pas, interconnexions avec les partenaires comprises) plutôt que `internet`, registre RGPD écarté pour l'instant. Ajout des interconnexions de l'application à la fiche : droits, sensibilité du système cible et zone pèsent sur le palier, une interconnexion externe compte comme une exposition externe, et les échanges de l'intention y renvoient.
- 2026-11-12 : interconnexions validées, avec le tableau droits × sensibilité et la règle « ce qui reste à vérifier compte au plus haut ». Prochaine étape : la matrice de flux.
- 2026-11-12 : proposition de format de la matrice de flux, à valider ([docs/formats/flux.md](formats/flux.md)) : flux dans le sens des connexions, renvois aux échanges de l'intention et aux interconnexions de la fiche, destinations par nom ou par bloc d'adresses. Fichier de plateforme tenu par l'équipe DevOps. Script `flux.py` : validation, écarts avec le dossier, génération des politiques réseau (refus par défaut ; Cilium ou NetworkPolicy standard avec proxy sortant). Skill matrice-flux, matrice du cas `notes-de-frais`, qui omet le SDK Sentry comme sa partie technique.
- 2026-11-13 : matrice de flux validée en partie : liste unique de flux dans le sens des connexions, natures d'extrémités, destinations par nom ou par bloc d'adresses, couverture en écarts, fichier de plateforme, Cilium comme CNI par défaut. Demandés à la même relecture : définir la plateforme et distinguer interconnexion, échange et flux ; exposition `externe` plutôt que `internet` dans la partie technique, comme dans la qualification ; fiche de qualification obligatoire pour le skill. Restent à valider : les renvois, reformulés, et le nom lisible des pods (`api` plutôt que `C01`), déclaré dans la partie technique.
- 2026-11-13 : matrice de flux validée ([docs/formats/flux.md](formats/flux.md)), avec les renvois reformulés et le nom lisible des pods. Les skills DAT et matrice de flux exigent désormais la fiche de qualification validée avant de commencer. L'étape « Dossier » de l'ordre de construction est terminée (qualification, DAT, matrice de flux). Prochaine étape : les contrôles déterministes.
- 2026-11-13 : proposition d'outillage des contrôles déterministes, à valider ([docs/controles.md](controles.md)). Pipeline dans le dépôt de l'équipe DevOps, deux runners dédiés dans Kubernetes : préparation des bases par JFrog, sans dépôt ; analyse sans autre réseau que GitLab. Image épinglée (gitleaks, Trivy), demandes d'ignorer de l'auteur neutralisées, manifeste d'exécution. Premier contrôle outillé : les secrets, dans l'arbre et l'historique git. Script `controles.py`.
- 2026-11-17 : retours de l'équipe sur la présentation, intégrés comme propositions à valider :
  - pour l'instant, la mise en production est signée par le change manager et non par le RSSI, qui a accès à tout le dossier ([architecture](architecture.md#rôles)) ;
  - la partie technique du DAT documente les ressources requises (processeur, mémoire, stockage) et le cycle de vie de chaque donnée conservée ([format du DAT](formats/dat.md#ressources-et-capacités)). `dossier.py` les exige dans le dossier de l'auteur et rend la partie technique lisible, ressources totales et cycle de vie compris ;
  - une note de l'application, de A à E, calculée à la fin de la revue par une règle publique, motive le métier à la faire monter ([format de la note](formats/note.md)). Script `note.py`.
- 2026-11-17 : note de l'application validée, avec la lettre et le total ; un catalogue des applications serait utile mais reste un projet à part. Boucle de retour ajoutée au parcours : un refus du change manager renvoie aux corrections, puis à la revue différentielle et à une nouvelle signature. L'équipe infra s'appelle désormais l'équipe DevOps dans tous les documents. Restent à valider dans le DAT : les ressources et le cycle de vie, et leurs deux questions (conservation chez les services tiers, nombre d'instances selon la disponibilité).
- 2026-11-17 : ressources et capacités de la partie technique du DAT validées. Écartés : la conservation chez les services tiers et un nombre minimal d'instances selon la disponibilité. Le cycle de vie des données reste à valider.
- 2026-11-17 : cycle de vie des données de la partie technique du DAT validé. Tous les retours de la présentation sont intégrés et validés.
- 2026-12-01 : outillage validé en partie ([docs/controles.md](controles.md)) : pipeline dans le dépôt de l'équipe DevOps avec deux runners, phase registre, image et délai de carence (14 jours par défaut, réglable), demandes d'ignorer supprimées de la copie analysée et rapportées, un rapport par outil, sévérités, manifeste d'exécution, secrets par variables d'environnement, contrôles en jobs plutôt qu'en skills. Le masquage des secrets par Raton plutôt que par l'option `--redact` attend une réponse. Proposés à la même relecture : composant du catalogue CI/CD, Betterleaks 1.10.1 à la place de gitleaks, UID 10001, une installation du chart `gitlab-runner` par runner, rapports au format Code Quality pour GitLab Premium, bases de Trivy par JFrog.
- 2026-12-03 : validés le masquage par Raton sans `--redact`, le composant du catalogue CI/CD, Betterleaks 1.10.1, l'UID 10001, une installation du chart par runner, les rapports Code Quality et les bases de Trivy par JFrog. Proposé : Renovate pour mettre à jour l'outillage, avec le délai de carence en `minimumReleaseAge` à la place des dates du manifeste.
- 2026-12-04 : Renovate validé pour mettre à jour l'outillage : délai de carence en `minimumReleaseAge`, versions et sommes des outils mises à jour ensemble d'après le fichier de sommes publié, sans script.
- 2026-12-04 : Renovate limité à GitLab et JFrog, validé : versions des outils lues dans un dépôt générique de JFrog, avec le délai compté depuis leur arrivée ; plus de somme pour les archives des outils, par confiance dans JFrog, et aucune commande lancée par Renovate ; dépendances Python gérées avec pip-compile ; image de base mise à jour sur accord.
- 2026-12-05 : cas du corpus `reservation-salles` pour le contrôle des secrets ([corpus/reservation-salles](../corpus/reservation-salles/)) : vrai historique git, reconstruit à l'identique par un script, avec un jeton GitLab commité puis retiré, un mot de passe en valeur par défaut et un marqueur `gitleaks:allow`. Testé sur la sortie attendue de Betterleaks ; reste à le passer à Betterleaks lui-même.
- 2026-12-05 : décision 19 validée, Raton ne refait pas ce qu'un outil fait déjà ([docs/controles.md](controles.md#décisions)). Vérifié sur le code de Betterleaks 1.10.1 : règle de Raton pour les identifiants dans une URL retirée au profit de `generic-credential-uri`, de confiance moyenne dans les rapports ; plus de fichier de configuration ni de `--config` ; marqueurs `gitleaks:allow` ignorés par l'option `--ignore-gitleaks-allow` au lieu d'être effacés de la copie. Seules les listes d'exceptions restent retirées de la copie, faute d'option. Les demandes d'ignorer restent signalées.
- 2026-12-05 : revue de code de la branche. Décision 20 : une extension passée par `--config` ajoute aux règles par défaut de Betterleaks `raton-identifiants-url`, recopiée de `generic-credential-uri` pour tout schéma (`postgresql+asyncpg://`, `mssql://`…). La confiance de chaque constat de secret est celle que Betterleaks donne au résultat. Une ligne nue d'une liste d'exceptions n'est plus citée, même en partie. Corrigés aussi : `--remplacer` du cas du corpus, le manifeste des outils, les droits du gestionnaire des runners, l'entrée `base_trivy` du composant et la description de `.gitleaksignore` quand `.betterleaksignore` existe. Décision 21 : la préparation joint aussi GitLab, où son pod dépose les bases en artefact ; risque accepté, son jeton de job ayant les droits de celui de l'analyse.
- 2026-12-07 : proposition du contrôle de la chaîne d'approvisionnement, à valider ([docs/controles.md](controles.md#contrôle-de-la-chaîne-dapprovisionnement)). Trois parties : l'analyse sans réseau d'abord (Trivy sur la base préparée et règles de Raton : lockfile, sources hors registre, scripts d'installation, SBOM), puis la phase registre, puis osv-scanner. Tranchés : la sévérité des failles connues, celle de Trivy, CRITICAL ramené à haute ; les licences écartées tant que l'entreprise n'a pas de politique. Nouveau cas du corpus prévu, `planning-conges`, en Next.js.
- 2026-12-11 : retours sur la proposition : la liste des registres admis, publics comme privés, devient une entrée du composant modifiable par l'équipe DevOps ; un lockfile absent ou désynchronisé passe en sévérité haute.
- 2026-12-11 : première partie de la chaîne d'approvisionnement construite ([docs/controles.md](controles.md#contrôle-de-la-chaîne-dapprovisionnement)) : Trivy sur une copie de l'arbre sans les dépendances installées, depuis un répertoire vide, sur la base préparée, avec ses options vérifiées sur son code (0.76.1) ; règles de Raton dans `dependances.py` (lockfile absent ou désynchronisé, source hors des registres admis, scripts d'installation), qui lisent pip, uv, Poetry, npm, pnpm et Yarn sans rien exécuter ; SBOM CycloneDX ; deux entrées par contrôle dans le manifeste d'exécution ; entrée `registres` du composant. Cas du corpus `planning-conges` ([corpus/planning-conges](../corpus/planning-conges/)) : Next.js à une version touchée par CVE-2025-29927, dépendance prise dans un dépôt GitHub, script d'installation. Lockfile absent ajouté aux corrigés de `notes-de-frais` et `reservation-salles`. Trivy n'a pas encore tourné sur le cas : la première mesure se fera dans le job.
- 2026-12-16 : phase registre abandonnée ([docs/controles.md](controles.md#décisions), décision 26) : les paquets inexistants, très récents ou au nom trompeur, et les scripts d'installation que le lockfile ne montre pas, sont filtrés par les processus de l'entreprise, hors de Raton. Raton garde osv-scanner, désormais deuxième partie, et l'analyse de l'image de base, troisième partie. Décision 27 : osv-scanner ne rapporte que les paquets malveillants connus (signalements `MAL-` de la base OSV), les failles restant celles de Trivy. Conception d'osv-scanner proposée ([docs/controles.md](controles.md#osv-scanner--paquets-malveillants-connus)).
