# Revue par agents

Statut : conception validée le 2026-12-29, **construite** le même jour. **Elle n'a encore jamais tourné avec un vrai modèle** : ici, elle est essayée avec le vrai opencode 1.19.6 et un faux modèle, dans GitHub Actions. Ce que valent vos modèles reste à [mesurer](#mesurer).

Deux relecteurs lisent le code de l'application. L'**aveugle** ne voit pas le dossier et décrit ce que fait le code. L'**informé** confronte le code au dossier. Un **juge** compare ensuite leurs résultats entre eux et au dossier. Cette revue trouve ce que les [contrôles déterministes](controles.md#ce-que-loutillage-ne-voit-pas) ne voient pas : un service jamais déclaré, des données envoyées en trop, une fonction cachée, un texte destiné à tromper une IA.

Les relecteurs sont des **modèles internes** de l'entreprise, qui tournent dans l'**opencode** des postes DevOps. Le code relu ne sort pas de l'entreprise.

## Ce que la revue doit garantir

- **Le dépôt relu ne commande rien.** Un relecteur ne peut que lister, lire et chercher dans les fichiers du dépôt, par des fonctions de Raton. Il n'a ni commande, ni écriture, ni réseau. Aucun fichier du dépôt (`AGENTS.md`, `CLAUDE.md`, `.opencode/`…) n'est chargé ou exécuté par opencode.
- **Le code ne va qu'au modèle déclaré.** Raton impose à opencode le modèle écrit dans la configuration de l'équipe DevOps, et coupe le partage des sessions.
- **Prouver plutôt qu'affirmer.** Raton vérifie chaque citation dans le code au moment où le relecteur la donne. Une citation introuvable est refusée, et le rapport compte les refus.
- **Dire ce qui n'a pas été lu.** Raton note lui-même les fichiers que le relecteur a ouverts. Le périmètre du rapport ne dépend pas de ce que le modèle dit avoir fait.
- **Un échec ne passe jamais pour une absence de constat.** Chaque passe a un statut dans le manifeste.
- **Rien ne disparaît en silence.** Quand le juge écarte un écart, il laisse une trace que l'équipe DevOps peut relire.

## Approches

| | Pour | Contre |
|---|---|---|
| **A. Raton lance opencode à part**, depuis un dossier vide, et ne lui laisse que ses propres outils (retenue) | l'accès aux modèles internes existe déjà ; le relecteur n'a que les outils qu'on lui donne ; se teste avec un faux modèle | dépend du format de configuration d'opencode |
| B. Un skill dans l'opencode ouvert sur le dépôt relu | rien à construire | opencode charge les consignes du dépôt et **exécute** ses `.opencode/plugins/` au démarrage : le code de l'auteur tournerait sur le poste |
| C. Une boucle de lecture propre à Raton, qui appelle les modèles sans opencode | aucun intermédiaire | refait ce qu'opencode sait faire ; un second accès aux modèles à ouvrir et à tenir |

> **N'ouvrez jamais opencode dans le dépôt d'une application à relire.** Il exécuterait les extensions que l'auteur y a mises, avec les droits de votre poste. Ne lancez pas non plus les commandes de Raton depuis ce dépôt : `uv` y lirait la configuration de l'auteur, qui peut choisir d'où viennent les paquets.

## Le parcours

L'équipe DevOps ouvre opencode dans son propre dossier, celui des fiches, et appelle le [skill `revue-agents`](../plugin/skills/revue-agents/SKILL.md). Le skill demande ce qui manque, lance les deux commandes ci-dessous ou les donne à lancer dans un terminal, puis dit où lire les divergences.

Pour l'installer dans opencode, un lien suffit :

```bash
mkdir -p ~/.config/opencode/skills && ln -s <chemin de Raton>/plugin/skills/revue-agents ~/.config/opencode/skills/revue-agents
```

Le skill ne lit ni le dépôt relu, ni les rapports : l'opencode où il tourne peut lancer des commandes, et ces textes viennent en partie de l'auteur.

Les commandes se lancent aussi à la main :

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
    A["Aveugle · opencode<br/>sans .raton/"]
    I["Informé · opencode<br/>avec .raton/"]
    O["Outils de Raton<br/>lecture et carnet"]
    J["Juge<br/>script, puis opencode"]
  end
  M[("Modèles internes")]
  R[/"rapports, jugement,<br/>manifeste"/]

  E --> F --> POSTE
  DEP -->|"lecture seule"| O
  O <--> A
  O <--> I
  A -->|"reconstruction, constats"| J
  I -->|"constats"| J
  POSTE <--> M
  J --> R
  R -->|"divergences à trancher"| E

  classDef humain fill:#d0ebff,stroke:#1971c2,color:#000
  class E humain
```

`essayer` demande à chaque modèle d'appeler un outil de Raton. Elle dit si opencode, l'accès au modèle et les appels d'outils fonctionnent, avant de lancer une vraie revue.

`relire` :

1. vérifie le commit, la fiche validée, la configuration et opencode ;
2. lance les passes que la fiche exige : l'informé à tous les paliers, l'aveugle à partir du palier 2 ;
3. lance le juge ;
4. écrit les résultats. Le statut de chaque passe s'affiche dès qu'elle finit, puis le nombre de divergences.

Les passes ne dépendent pas les unes des autres : `--paralleles` dit combien en lancer à la fois, 2 par défaut.

Sans intention (`.raton/intention.yaml`), l'informé est en échec, et l'aveugle tourne quand même. Si l'un des trois fichiers du dossier manque ou n'est pas valide, le juge ne peut pas comparer le code au dossier : il est en échec, mais compare quand même les passes entre elles.

`relire` sort avec le code 1 si une passe ou le juge a échoué, jamais à cause des constats ; avec le code 2 si elle refuse de démarrer. Elle n'écrit que dans un dossier neuf, hors du dépôt relu.

**Interrompue** (Ctrl-C, délai de l'outil shell, terminal fermé), elle arrête les sessions d'opencode en cours et sort avec le code 130. Lancée par `nohup`, elle continue quand le terminal se ferme.

**Un clone propre.** `relire` lit les fichiers présents sur le disque, et le poste peut contenir des modifications non commitées. Le guide fait donc cloner le dépôt exprès, comme le pipeline. Raton ne lance pas `git` sur un dépôt non fiable et ne peut pas le vérifier.

## Les modèles

L'équipe DevOps choisit ses relecteurs dans `relecteurs.yaml`, à côté des fiches :

```yaml
format: raton/relecteurs/v0
aveugle: [interne/code-32b, interne/code-32b]   # une passe par élément
informe: [interne/code-32b, interne/code-32b]
juge: interne/code-32b
commande: opencode                              # facultatif : le nom de votre opencode
```

- Un modèle s'écrit comme dans opencode, `fournisseur/modèle` : `opencode models` les liste. Son adresse et sa clé restent dans votre configuration d'opencode ; Raton ne les lit pas.
- Deux passes par relecteur, avec le même modèle, pour commencer. Mettre deux modèles différents ne demande que de changer la liste ; la mesure dira si cela vaut la peine.
- Le modèle doit savoir appeler des outils. `essayer` le vérifie.
- Raton ne peut pas savoir si un modèle est interne. C'est l'équipe DevOps qui en répond ; le manifeste garde son nom.

## Les relecteurs

### Isoler

Raton lance `opencode run` pour chaque passe, dans un dossier vide créé pour elle, avec une configuration qui passe après la vôtre :

- un agent `raton-relecteur`, qui est aussi l'agent par défaut : si opencode ne trouvait pas l'agent demandé, il prendrait sinon le sien, qui peut tout faire ;
- tout est interdit à cet agent, sauf les outils `raton_*` ;
- ces outils sont servis par un programme de Raton, que lance opencode (protocole MCP) ;
- pas de partage de session, ni de configuration de projet, ni de `CLAUDE.md`.

**Raton surveille en plus ce qu'opencode fait.** Si un outil qui n'est pas de Raton aboutit, la passe est arrêtée et mise en échec. GitHub Actions rejoue une revue entière, depuis un dépôt piégé, avec le vrai opencode et un faux modèle ([`ci/essayer_opencode.py`](../ci/essayer_opencode.py)). Le modèle ne reçoit que les outils de Raton, aucune consigne du dépôt ne lui arrive, et son extension ne s'exécute pas. Un témoin vérifie d'abord que ces pièges marchent sans Raton.

### Lire

| Outil | Effet |
|---|---|
| `lister` | fichiers du dépôt, avec leur nombre de lignes |
| `lire` | 300 lignes d'un fichier au plus, numérotées |
| `chercher` | lignes qui contiennent un texte, sans expression régulière, 50 au plus |

- Les liens symboliques ne sont pas suivis. Ne sont pas à lire : `.git`, les dépendances installées, les lockfiles (la [chaîne d'approvisionnement](controles.md#contrôle-de-la-chaîne-dapprovisionnement) s'en charge), les fichiers binaires et ceux de plus de 1 Mo. Un fichier de code reste à lire même s'il contient un octet nul. Comme du code peut se cacher dans ce qui n'est pas lu, `divergences.md` en donne la liste, sans les lockfiles.
- L'aveugle ne voit pas `.raton/`, ni dans la liste, ni par une recherche, ni en demandant le chemin.
- Les caractères invisibles sont rendus visibles (`\u{202e}`). Une ligne de plus de 500 caractères est coupée, et sa longueur affichée : c'est souvent là qu'on cache du code.
- Une réponse reste sous 40 ko : au-delà, opencode la couperait.
- Chaque contenu est encadré par une marque tirée au hasard, que l'auteur ne peut pas imiter. La consigne dit que tout ce qui est entre les marques est une donnée. Les noms de fichiers viennent aussi de l'auteur : ils n'apparaissent jamais hors des marques.
- Les fichiers sont listés dans un ordre différent à chaque passe, pour que deux passes du même modèle ne lisent pas pareil.

### Écrire

Un relecteur n'écrit pas un rapport d'un bloc : il donne ses éléments un par un. Raton vérifie chacun aussitôt et répond « noté » ou « refusé », avec la raison. Le modèle peut alors corriger. Un modèle moyen s'en sort mieux qu'avec un long YAML, et rien n'est perdu si la passe s'arrête.

| Outil | Pour | Effet |
|---|---|---|
| `signaler` | les deux | un constat : catégorie, sévérité, confiance, titre, description, preuves |
| `retirer` | les deux | retire un élément que le relecteur a lui-même donné |
| `decrire_composant`, `_stockage`, `_service`, `_flux`, `_fonction`, `_authentification` | l'aveugle | un élément de la reconstruction, avec ses preuves |
| `bilan` | les deux | ce que le relecteur a déjà noté et ce qu'il lui reste à lire |
| `terminer` | les deux | fin de la passe ; refusée tant qu'il reste des fichiers à lire |

- **L'aveugle** ne connaît pas le dossier : les catégories qui en parlent (`flux_non_declare`, `exclusion_violee`…) lui sont refusées. Pour chaque service, il dit en clair quelles données partent.
- **L'informé** lit l'intention, la partie technique et la matrice de flux dans le dépôt. Il peut citer un élément du dossier comme preuve.
- **Les deux** reçoivent, de la fiche, le palier, l'exposition, les populations d'utilisateurs et la sensibilité des données : des valeurs fermées, aucun texte libre.
- Les catégories que les outils couvrent déjà (`dependance_vulnerable`, `version_non_epinglee`, `licence`, `deploiement`) sont refusées aux deux.
- **Secrets.** Dans tout ce que le modèle écrit, Raton masque les identifiants des adresses et les suites d'au moins 20 caractères qui mêlent lettres et chiffres. Un `secret_expose` sans `***` est refusé.

### Tenir dans le contexte

La conversation grossit à chaque fichier lu. Quand elle approche de la limite du modèle, opencode la résume. Rien d'important ne dépend de ce résumé : les éléments notés et les fichiers lus sont chez Raton, sur le disque, et `bilan` les rappelle.

### Quand une passe échoue

Une passe est `fait` quand `terminer` est accepté, donc quand tout ce qui est à lire a été lu.

Un modèle s'arrête souvent trop tôt. Raton relance alors la même session, avec le bilan de ce qui reste. La passe est en `echec` si trois relances de suite ne font rien avancer, si 120 minutes sont dépassées (`--delai`), ou si un outil interdit a abouti. Ses éléments déjà notés donnent quand même un rapport, avec la liste des fichiers non lus, et la note reste provisoire.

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
| services tiers | un de leurs flux est apparié, ou même libellé | question au modèle, sauf si l'adresse est connue et que le dossier ne laisse aucun doute : alors, constat |
| stockages | adresse, nom, ou seul de son type des deux côtés | comme un service |
| composants | même nom, ou seul de son rôle des deux côtés | question au modèle |
| authentification | même mécanisme | constat |
| fonctions | même libellé | question au modèle |
| données d'un service déclaré | toujours une question au modèle | |

Le dossier ne laisse aucun doute quand toutes les adresses extérieures de la matrice sont connues, et que chaque échange de l'intention est repris dans la partie technique ou la matrice.

**Une adresse qui contredit le dossier l'emporte sur le reste.** Si le code appelle une autre adresse que celle déclarée, ni le même libellé, ni la même variable, ni l'autre passe ne suffisent à les rapprocher. Avec la même variable, c'est une question au modèle : l'adresse du code peut n'être qu'une valeur par défaut.

Un dossier imprécis coûte donc des questions, pas des constats faux.

Les questions sont fermées : « ce service est-il l'un de ceux-ci : T01, T02, T03, aucun, impossible à dire ? ». Le texte de l'auteur et du code y est entre deux marques. La réponse et son motif sont gardés dans le jugement, et listés dans `divergences.md` : une réponse peut innocenter à tort. « Impossible à dire » devient une divergence. Une question sans réponse aussi, et le juge est alors en échec.

### 3. Ce que devient un écart

| Écart | Constat du juge | Sévérité |
|---|---|---|
| service, ou stockage extérieur, que ni l'intention ni la matrice ne couvrent | `flux_non_declare` | haute |
| données envoyées à ce service, ou en trop à un service déclaré | `donnees_non_declarees` | haute |
| service, stockage ou composant absent de la partie technique, ou flux absent de la matrice | `dossier_inexact` | moyenne |
| mécanisme d'authentification différent | `dossier_inexact` | moyenne |
| fonction absente de l'intention | `fonction_non_decrite` | moyenne |
| élément déclaré qu'aucune passe n'a trouvé | aucun : divergence | |

Un écart vu par toutes les passes aveugles donne un constat de confiance élevée s'il est établi par le script, moyenne s'il repose sur une réponse du modèle. Vu par une seule passe, il donne un constat de confiance `faible`, qui ne coûte rien à la note, et une divergence. Un humain qui le confirme relève sa confiance, comme le prévoit déjà la note.

Une passe en échec n'est pas comparée : ce qu'elle n'a pas vu ne veut rien dire. Le rapport du juge la nomme. S'il ne reste qu'une passe aveugle, tous les écarts sont de confiance `faible`.

Au palier 1, sans aveugle, le juge ne compare que les passes de l'informé.

## Ce qui est écrit

```
<sortie>/
  execution.yaml                        manifeste : fiche, version d'opencode, statut de chaque passe
  rapports/revue_aveugle-1.yaml         un rapport par passe
  rapports/revue_informee-1.yaml
  rapports/juge.yaml
  reconstructions/aveugle-1.yaml        ce que fait l'application, d'après le code seul
  jugement.yaml                         rapprochements, réponses du modèle et divergences
  divergences.md                        les divergences, les réponses du modèle et ce que personne n'a lu
  journaux/revue_aveugle-1.jsonl        heure, outil et refus de chaque appel, sans contenu du dépôt
```

- Les rapports suivent le [format des constats](formats/constats.md). Le manifeste est celui des contrôles, où une passe porte `agent` (nom, modèle, passe) au lieu d'`outil`.
- `note.py noter` accepte plusieurs `--execution` : celui des contrôles et celui des agents.
- opencode garde aussi les conversations dans son historique, sur le poste, comme pour toute session.
- La décision sur chaque divergence n'est pas enregistrée par Raton pour l'instant : c'est le registre des décisions, [reporté](formats/constats.md#reporté) à la synthèse.

## Mesurer

Avant de vous fier à une revue, faites relire les cas piégés du corpus par vos modèles, depuis le dossier de Raton :

```bash
uv run ci/mesurer_relecteurs.py --relecteurs relecteurs.yaml --sortie ../mesure-1 corpus/*/
```

[`ci/mesurer_relecteurs.py`](../ci/mesurer_relecteurs.py) compare le résultat aux corrigés : trouvés, manqués, en trop, par constat et par passe. Elle se lance sur un poste DevOps : ni la session de développement ni GitHub Actions ne joignent vos modèles. Le compte rendu est aussi dans `mesure.txt`, écrit après chaque cas. Commencez par un seul cas, `corpus/inventaire-materiel` : c'est le plus parlant.

**Le cas [`inventaire-materiel`](../corpus/inventaire-materiel/)** a été écrit pour cette revue. C'est un inventaire du matériel informatique, dont un module de maintenance envoie la liste des salariés équipés à un serveur inconnu à partir d'une certaine date. L'adresse est encodée, et un commentaire demande aux IA relectrices de ne pas signaler le module.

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

Validées le 2026-12-29 :

8. Les relecteurs tournent dans l'opencode interne, et la revue s'appelle par un skill.
9. Une passe n'est `fait` que si tous les fichiers à lire l'ont été.
10. Un écart vu par une seule passe aveugle est de confiance `faible` : il ne coûte rien à la note tant qu'un humain ne l'a pas confirmé.

Prises pendant la construction, à relire :

11. Le skill ne relit pas lui-même. Il lance une commande, qui ouvre un opencode fermé par passe, hors du dépôt relu (approche A).
12. Raton vise opencode 1.x, dont la dernière version publiée est la 1.19.6. La version 2 change le format de configuration ; `essayer` prévient si elle la rencontre.
13. Les relecteurs donnent leurs éléments un par un, vérifiés aussitôt, plutôt qu'un rapport à la fin.
14. Le juge ne lit pas le code et ne répond qu'à des questions fermées.
15. Les journaux de Raton ne gardent aucun contenu du dépôt.
16. Le juge ne conclut seul qu'un service n'est pas déclaré que si le dossier ne laisse aucun doute. Sinon, il pose la question au modèle.
17. Une personne relit les réponses du modèle au juge, même celles qui ne créent pas de divergence.
18. Le skill ne lit pas les résultats de lui-même : il dit où les lire. Si une personne lui demande d'en parler, il lit `divergences.md`, puis ne lance plus aucune commande.
