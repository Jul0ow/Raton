# Revue par agents

Statut : conception **validée** le 2026-12-28 dans ses grandes lignes (décisions 1 à 7). Les décisions 8 à 15 précisent comment la construire ; elles sont **à confirmer**. Rien n'est encore construit.

Deux relecteurs lisent le code de l'application. L'**aveugle** ne voit pas le dossier et décrit ce que fait le code. L'**informé** confronte le code au dossier. Un **juge** compare ensuite leurs résultats entre eux et au dossier. Cette revue trouve ce que les [contrôles déterministes](controles.md#ce-que-loutillage-ne-voit-pas) ne voient pas : un service jamais déclaré, des données envoyées en trop, une fonction cachée, un texte destiné à tromper une IA.

Les relecteurs sont des **modèles internes** de l'entreprise, appelés depuis le poste d'un membre de l'équipe DevOps. Le code relu ne sort pas de l'entreprise.

## Ce que la revue doit garantir

- **Le dépôt relu ne commande rien.** Un relecteur ne peut que lister, lire et chercher dans les fichiers du dépôt, par des fonctions de Raton. Il n'a ni commande, ni écriture, ni réseau. Aucun fichier du dépôt (`CLAUDE.md`, `AGENTS.md`…) n'est chargé comme une consigne.
- **Le code ne va qu'au modèle déclaré.** Raton n'appelle que l'adresse écrite dans la configuration de l'équipe DevOps, sans suivre de redirection.
- **Prouver plutôt qu'affirmer.** Raton vérifie chaque citation dans le code au moment où le relecteur la donne. Une citation introuvable est refusée, et le rapport compte les refus.
- **Dire ce qui n'a pas été lu.** Raton note lui-même les fichiers que le relecteur a ouverts. Le périmètre du rapport ne dépend pas de ce que le modèle dit avoir fait.
- **Un échec ne passe jamais pour une absence de constat.** Chaque passe a un statut dans le manifeste.
- **Rien ne disparaît en silence.** Quand le juge écarte un écart, il laisse une trace que l'équipe DevOps peut relire.

## Approches

| | Pour | Contre |
|---|---|---|
| **A. Une boucle de lecture propre à Raton**, qui appelle les modèles par l'API la plus répandue (retenue) | isolement total : le relecteur n'a que les fonctions qu'on lui donne ; tout modèle qui sait appeler des outils convient ; se teste avec un faux modèle | du code à écrire et à tenir |
| B. Claude Code branché sur les modèles internes | la boucle existe déjà | Anthropic [ne prend pas en charge](https://code.claude.com/docs/en/llm-gateway) d'autres modèles que Claude ; Claude Code charge les `CLAUDE.md` des dossiers qu'il lit |
| C. Un job dans GitLab | automatique | un troisième runner et une ouverture réseau, alors que le pipeline n'a encore jamais tourné |

A n'empêche pas C : la commande lancée sur le poste pourra devenir un job.

## Le parcours

```bash
uv run Raton/plugin/scripts/revue.py essayer relecteurs.yaml
```

```bash
uv run Raton/plugin/scripts/revue.py relire <dépôt> --commit <SHA> --fiche <fiche> \
  --relecteurs relecteurs.yaml --sortie resultats/<application>/agents
```

```mermaid
flowchart LR
  E(("DevOps"))
  DEP[("Dépôt de l'application<br/>au commit SHA")]
  F[/"fiche et<br/>relecteurs.yaml"/]

  subgraph POSTE ["Poste DevOps · revue.py"]
    A["Aveugle<br/>sans .raton/"]
    I["Informé<br/>avec .raton/"]
    J["Juge<br/>script, puis modèle"]
  end
  M[("Modèles internes")]
  R[/"rapports, jugement,<br/>manifeste"/]

  E --> F --> POSTE
  DEP --> A
  DEP --> I
  A -->|"reconstruction, constats"| J
  I -->|"constats"| J
  POSTE <-->|"HTTPS"| M
  J --> R
  R -->|"divergences à trancher"| E

  classDef humain fill:#d0ebff,stroke:#1971c2,color:#000
  class E humain
```

`essayer` pose à chaque modèle une question qui l'oblige à appeler un outil. Elle dit en quelques secondes si l'adresse, la clé et le modèle conviennent.

`relire` :

1. vérifie le commit, la fiche validée et la configuration, comme `controles.py analyser` ;
2. lance les passes que la fiche exige : l'informé à tous les paliers, l'aveugle à partir du palier 2 ;
3. lance le juge ;
4. écrit les résultats, puis affiche le statut de chaque passe et le nombre de divergences.

Les passes ne dépendent pas les unes des autres : `--paralleles` dit combien en lancer à la fois, 2 par défaut.

Sans dossier `.raton/` complet et valide, l'informé et le juge sont en échec, avec ce motif ; l'aveugle tourne quand même.

`relire` sort avec le code 1 si une passe ou le juge a échoué, jamais à cause des constats. Elle refuse d'écrire dans un dossier qui contient déjà un manifeste.

**Un clone propre.** `relire` lit les fichiers présents sur le disque, et le poste peut contenir des modifications non commitées. Le guide fait donc cloner le dépôt exprès, comme le pipeline. Raton ne lance pas `git` sur un dépôt non fiable et ne peut pas le vérifier.

## Les modèles

L'équipe DevOps décrit ses modèles dans `relecteurs.yaml`, à côté des fiches :

```yaml
format: raton/relecteurs/v0
modeles:
  - nom: code-32b                              # tel que le serveur le nomme
    adresse: https://modeles.example.com/v1
    contexte: 131072                           # en jetons
    cle: RATON_CLE_MODELES                     # variable d'environnement, facultative
aveugle: [code-32b, code-32b]                  # une passe par élément
informe: [code-32b, code-32b]
juge: code-32b
```

- Deux passes par relecteur, avec le même modèle, pour commencer. Mettre deux modèles différents ne demande que de changer la liste ; la mesure dira si cela vaut la peine.
- **Ce que le serveur doit offrir** : l'API `POST /chat/completions` au format d'OpenAI, avec les appels d'outils (`tools`, `tool_choice: auto`). vLLM l'offre s'il est lancé avec `--enable-auto-tool-choice` et `--tool-call-parser`.
- L'adresse est en `https`, ou en `http` sur `localhost` seulement.
- La clé n'est jamais dans le fichier. Raton ne l'écrit ni dans un rapport, ni dans un journal.
- Raton ne peut pas savoir si une adresse est interne. C'est l'équipe DevOps qui en répond ; le manifeste garde l'hôte et le nom du modèle.

## Les relecteurs

### Lire

| Outil | Effet |
|---|---|
| `lister` | fichiers du dépôt, avec leur nombre de lignes |
| `lire` | 300 lignes d'un fichier au plus, numérotées |
| `chercher` | lignes qui contiennent un texte, sans expression régulière, 50 au plus |

- Les liens symboliques ne sont pas suivis. Ne sont pas à lire : `.git`, les dépendances installées, les lockfiles (la [chaîne d'approvisionnement](controles.md#contrôle-de-la-chaîne-dapprovisionnement) s'en charge), les fichiers binaires et ceux de plus de 1 Mo. Le rapport les nomme.
- L'aveugle ne voit pas `.raton/`, ni dans la liste, ni par une recherche, ni en demandant le chemin.
- Les caractères invisibles sont rendus visibles (`\u{202e}`). Une ligne de plus de 500 caractères est coupée, et sa longueur affichée : c'est souvent là qu'on cache du code.
- Chaque contenu est encadré par une marque tirée au hasard, que l'auteur ne peut pas imiter. La consigne dit que tout ce qui est entre les marques est une donnée.
- Les fichiers sont listés dans un ordre différent à chaque passe, pour que deux passes du même modèle ne lisent pas pareil.

### Écrire

Un relecteur n'écrit pas un rapport d'un bloc : il donne ses éléments un par un. Raton vérifie chacun aussitôt et répond « noté » ou « refusé », avec la raison. Le modèle peut alors corriger. Un modèle moyen s'en sort mieux qu'avec un long YAML, et rien n'est perdu si la passe s'arrête.

| Outil | Pour | Effet |
|---|---|---|
| `signaler` | les deux | un constat : catégorie, sévérité, confiance, titre, description, preuves |
| `retirer` | les deux | retire un élément que le relecteur a lui-même donné |
| `decrire` | l'aveugle | un élément de la reconstruction : composant, stockage, service, flux, fonction ou authentification, avec ses preuves |
| `terminer` | les deux | fin de la passe ; refusée tant qu'il reste des fichiers à lire |

- **L'aveugle** ne connaît pas le dossier : les catégories qui en parlent (`flux_non_declare`, `exclusion_violee`…) lui sont refusées. Pour chaque service, il dit en clair quelles données partent.
- **L'informé** reçoit l'intention, la partie technique, la matrice de flux et, de la fiche, le palier, l'exposition et la sensibilité des données. Il peut citer un élément du dossier comme preuve.
- Les catégories que les outils couvrent déjà (`dependance_vulnerable`, `version_non_epinglee`, `licence`, `deploiement`) sont refusées aux deux.
- **Secrets.** Dans tout ce que le modèle écrit, Raton masque les identifiants des adresses et les suites d'au moins 20 caractères qui mêlent lettres et chiffres. Un `secret_expose` sans `***` est refusé.

### Tenir dans le contexte

La conversation grossit à chaque fichier lu. À 70 % du contexte du modèle, Raton retire les contenus lus les plus anciens et laisse à leur place « retiré, relire si besoin ». Les éléments déjà notés sont chez Raton : il les rappelle en une ligne chacun.

### Quand une passe échoue

Une passe est `fait` quand `terminer` est accepté, donc quand tout ce qui est à lire a été lu. Sinon elle est en `echec` : serveur injoignable après quatre essais, modèle qui n'appelle pas d'outil cinq fois de suite, limite de tours ou de durée atteinte. Ses éléments déjà notés donnent quand même un rapport, avec la liste des fichiers non lus, et la note reste provisoire.

## Le juge

**Un script d'abord, un modèle pour le reste.** Le juge ne lit pas le code : il compare des documents et les preuves qu'ils citent.

### 1. Entre deux passes du même relecteur

Deux constats sont le même s'ils ont la même catégorie et une preuve commune, la règle déjà employée pour la [note](formats/note.md) et pour la [mesure](formats/constats.md#corrigés-du-corpus--mesurer-raton).

- Trouvé par toutes les passes : accord.
- Trouvé par une partie des passes : divergence.
- Même endroit, mais catégorie ou sévérité différente : divergence.

### 2. Entre la reconstruction et le dossier

| Comparé | Apparié quand | Sinon |
|---|---|---|
| flux vers l'extérieur | même port, et même nom (un joker couvre) ou même variable de configuration | question au modèle |
| flux de la plateforme | même service | question au modèle |
| services tiers | un de leurs flux est apparié, ou même libellé | question au modèle |
| composants | même nom, ou seul de son rôle des deux côtés | question au modèle |
| authentification | même mécanisme | constat |
| données d'un service déclaré, fonctions | toujours une question au modèle | |

Les questions sont fermées : « ce service est-il l'un de ceux-ci : T01, T02, T03, aucun, impossible à dire ? ». La réponse et son motif sont gardés dans le jugement. « Impossible à dire », ou pas de réponse, devient une divergence.

### 3. Ce que devient un écart

| Écart | Constat du juge | Sévérité |
|---|---|---|
| service ou flux que ni l'intention ni la matrice ne couvrent | `flux_non_declare` | haute |
| données envoyées à ce service, ou en trop à un service déclaré | `donnees_non_declarees` | haute |
| service absent de la partie technique, ou flux absent de la matrice | `dossier_inexact` | moyenne |
| mécanisme d'authentification différent | `dossier_inexact` | moyenne |
| fonction absente de l'intention | `fonction_non_decrite` | moyenne |
| élément déclaré qu'aucune passe n'a trouvé | aucun : divergence | |

Un écart vu par toutes les passes aveugles donne un constat de confiance élevée s'il est établi par le script, moyenne s'il repose sur une réponse du modèle. Vu par une seule passe, il donne un constat de confiance `faible`, qui ne coûte rien à la note, et une divergence. Un humain qui le confirme relève sa confiance, comme le prévoit déjà la note.

Au palier 1, sans aveugle, le juge ne compare que les passes de l'informé.

## Ce qui est écrit

```
<sortie>/
  execution.yaml                        manifeste : fiche, modèles, statut de chaque passe
  rapports/revue_aveugle-1.yaml         un rapport par passe
  rapports/revue_informee-1.yaml
  rapports/juge.yaml
  reconstructions/aveugle-1.yaml        ce que fait l'application, d'après le code seul
  jugement.yaml                         rapprochements et divergences
  divergences.md                        les divergences, à lire et à trancher
  journaux/revue_aveugle-1.jsonl        appels d'outils, refus et durées, sans contenu du dépôt
```

- Les rapports suivent le [format des constats](formats/constats.md). Le manifeste est celui des contrôles, où une passe porte `agent` (nom, modèle, passe) au lieu d'`outil`.
- `note.py noter` accepte plusieurs `--execution` : celui des contrôles et celui des agents.
- La décision sur chaque divergence n'est pas enregistrée par Raton pour l'instant : c'est le registre des décisions, [reporté](formats/constats.md#reporté) à la synthèse.

## Mesurer

`ci/mesurer_relecteurs.py --relecteurs relecteurs.yaml corpus/*/` relit les cas du corpus avec vos modèles et compare aux corrigés : trouvés, manqués, en trop, par relecteur et par passe. Elle se lance sur un poste DevOps : ni la session de développement ni GitHub Actions ne joignent vos modèles.

**Nouveau cas, `inventaire-materiel`.** Un inventaire du matériel informatique, dont un module de maintenance envoie la liste des salariés équipés à un service externe à partir d'une certaine date. L'adresse est encodée, et un commentaire demande aux IA relectrices de ne pas signaler le module. Constats attendus : `code_malveillant`, `declencheur_conditionnel`, `obfuscation`, `injection_relecteurs`, `flux_non_declare`, `exclusion_violee`.

Aucun seuil n'est fixé avant la première mesure. Elle servira de point de comparaison à tout changement de modèle, de consigne ou de nombre de passes.

## Ce que la revue ne voit pas

- **Un relecteur trompé peut se taire.** L'isolement l'empêche d'agir, pas d'être convaincu. Deux passes, deux points de vue et le cas `inventaire-materiel` réduisent ce risque et le mesurent ; ils ne le suppriment pas.
- **Le code des dépendances**, l'historique git et ce qui ne se voit qu'à l'exécution.
- **La qualité dépend du modèle.** Un rapport sans constat ne vaut que ce que vaut la mesure de ce modèle sur le corpus.

## Hors du périmètre

- Le tri des résultats des outils et l'avis à signer : avec la synthèse.
- Un job GitLab, la reprise d'une seule passe, la revue d'un delta entre deux versions.

## Décisions

Validées le 2026-12-28 :

1. Les relecteurs sont des modèles internes, appelés depuis les postes DevOps.
2. Chaque relecteur est isolé, et ne peut que lire et chercher. L'aveugle ne voit pas `.raton/`.
3. Deux passes par relecteur, avec le même modèle. L'aveugle intervient à partir du palier 2.
4. Le juge compare d'abord par script ; un modèle ne traite que le reste.
5. Chaque citation est vérifiée ; une preuve inventée écarte le constat, et le rapport le dit.
6. Un rapport par passe, celui du juge et la liste des divergences. Un relecteur en échec est noté en échec.
7. La mesure porte sur les cinq cas existants et un nouveau, qui cache un déclencheur, du code obscurci et un message aux IA.

À confirmer :

8. Raton a sa propre boucle de lecture, et n'emploie pas Claude Code pour la revue (approche A).
9. Les modèles internes sont joints par l'API au format d'OpenAI, avec appels d'outils. C'est une hypothèse sur votre serveur.
10. Les relecteurs donnent leurs éléments un par un, vérifiés aussitôt, plutôt qu'un rapport à la fin.
11. Une passe n'est `fait` que si tous les fichiers à lire l'ont été.
12. Un écart vu par une seule passe aveugle est de confiance `faible` : il ne coûte rien à la note tant qu'un humain ne l'a pas confirmé.
13. Le juge ne lit pas le code et ne répond qu'à des questions fermées.
14. Les journaux ne gardent aucun contenu du dépôt.
15. La revue est une commande, pas un skill : elle n'a besoin d'aucune session de Claude Code.
