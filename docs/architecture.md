# Architecture

Ce document montre comment s'enchaînent les skills, ce qu'ils lisent et produisent, et où interviennent les humains. Il suit la [feuille de route](feuille-de-route.md) ; les rôles retenus sont rassemblés à la fin, dans [Rôles](#rôles).

Code couleur des skills et des formats :

- vert : en place ;
- jaune : proposé, à valider ;
- gris pointillé : à faire.

## 1. Un même pipeline, deux usages

Raton sert à relire de vraies applications, mais il faut aussi savoir ce qu'il vaut : une revue qui ne trouve rien ne prouve rien si l'on ignore ce qu'elle sait trouver. Le même pipeline tourne donc dans deux boucles.

```mermaid
flowchart LR
  APP["Application réelle<br/>code + dossier .raton/"] --> PIPE
  CAS["Cas du corpus<br/>dépôt volontairement piégé"] --> PIPE
  PIPE[["Pipeline Raton<br/>contrôles et revue par agents"]] --> RAP[/"Rapports de contrôle<br/>constats + périmètre"/]

  RAP -->|"application réelle"| SYN["Synthèse"] --> AVIS[/"Avis à signer"/]

  RAP -->|"cas du corpus"| CMP{{"constats.py comparer"}}
  ATT[/"attendu.yaml<br/>corrigé du cas<br/>corpus seulement"/] --> CMP
  CMP --> MES[/"Mesure : détectés,<br/>manqués, en trop"/]
  MES -.->|"améliorer prompts,<br/>règles, outils"| PIPE

  MAINT(("Mainteneurs<br/>de Raton")) -->|"conçoivent le piège"| CAS
  MAINT -->|"écrivent le corrigé"| ATT

  classDef humain fill:#d0ebff,stroke:#1971c2,color:#000
  classDef corpus fill:#fff4e6,stroke:#e8590c,color:#000
  class MAINT humain
  class CAS,ATT,CMP,MES corpus
```

**Boucle de production** (en haut) : une application réelle passe dans le pipeline, les rapports sont synthétisés en un avis que le change manager signe pour autoriser la mise en production, et en une note qui dit au métier ce qu'il peut améliorer. Il n'y a pas de corrigé : personne ne sait d'avance ce que contient l'application.

**Boucle de mesure** (en bas, en orange) : c'est le contrôle qualité de Raton lui-même, l'équivalent de tests unitaires pour les relecteurs.

- **Qui écrit `attendu.yaml` ?** Les mainteneurs de Raton, c'est-à-dire l'équipe qui développe la bibliothèque, au moment où ils construisent un cas piégé. Ils savent ce qu'ils ont caché ; le corrigé l'écrit dans le format des constats.
- **Le corrigé n'entre jamais dans le pipeline.** Les relecteurs ne voient que `depot/`. Le corrigé n'intervient qu'après, pour noter leurs rapports.
- **À quoi sert la comparaison ?**
  - **Mesurer la détection** : quelle part des pièges est trouvée, et combien de constats sont des faux positifs.
  - **Éviter les régressions** : un changement de prompt, de modèle ou de version d'outil se mesure avant d'être adopté.
  - **Trancher les questions ouvertes** : un même modèle sur plusieurs passes ou des modèles différents, sur des chiffres plutôt qu'à l'intuition.
  - **Rendre l'avis honnête** : la rubrique « ce qui n'a pas été vérifié » s'appuie sur ce que Raton sait, ou ne sait pas, détecter.

## 2. Parcours d'une application

Qui fait quoi, dans l'ordre, du code produit par le métier jusqu'au déploiement.

```mermaid
sequenceDiagram
  autonumber
  actor M as Porteur métier
  participant R as Raton
  actor E as DevOps
  actor C as Change manager
  actor S as RSSI

  Note over M: Application produite avec une IA
  M->>R: Qualification (1) : répond aux questions
  E->>R: Valide la qualification
  Note over E: Fiche rangée dans<br/>le dépôt de l'équipe DevOps
  R-->>M: Palier d'exigence et contrôles obligatoires
  M->>R: DAT, phase intention (2), sans le code
  R-->>M: Rendu lisible de l'intention
  M->>R: Valide et atteste
  M->>R: DAT technique (2), matrice de flux (3), dossier d'exploitation (4)
  loop Jusqu'à un dossier complet
    M->>R: Pré-contrôle (13)
    R-->>M: Liste des manques
  end
  M->>E: Soumet le dépôt au commit SHA
  E->>R: Lance la revue
  Note over R: Contrôles déterministes (5 à 8, SAST)<br/>Revue aveugle et informée, juge (9)<br/>Analyse dynamique (10)
  R-->>E: Rapports et divergences entre passes
  E->>R: Tranche les divergences
  R-->>E: Synthèse (12) : projet d'avis et note,<br/>périmètre vérifié et non vérifié
  alt Constats à corriger
    E-->>M: Constats à corriger, note et points à gagner
    M->>E: Nouvelle version, nouveau SHA
    E->>R: Revue différentielle (11)
    R-->>E: Projet d'avis et note sur le nouveau SHA
  end
  loop Jusqu'à une mise en production autorisée
    E->>C: Avis argumenté
    C-->>E: Signe la mise en production :<br/>Go, Go avec réserves ou No-Go
    opt No-Go : mise en production refusée
      E-->>M: Motifs du refus, constats à corriger, note
      M->>E: Version corrigée, nouveau SHA
      E->>R: Revue différentielle (11)
      R-->>E: Projet d'avis et note sur le nouveau SHA
    end
  end
  Note over S: Accès à tout le dossier,<br/>à chaque étape, sans signer
  E-->>M: Avis signé et note
  E->>E: Déploie l'application
  Note over E: Politiques réseau générées<br/>depuis la matrice de flux :<br/>tout flux non déclaré est bloqué.<br/>Comptes de service limités<br/>aux interconnexions de la fiche.
```

Trois moments humains structurent le parcours :

- **le métier atteste son intention** (étape 6) : c'est la référence de toute la revue ;
- **l'équipe DevOps tranche** les divergences entre passes et entre relecteurs (étape 13) ;
- **le change manager autorise la mise en production** en signant l'avis sur un commit précis (étape 20).

Si le change manager refuse la mise en production (No-Go), le parcours repart sur les corrections (étapes 21 à 24) :

- l'équipe DevOps transmet au métier les motifs du refus, avec les constats à corriger et la note ;
- le métier corrige et soumet une nouvelle version, sur un nouveau SHA ;
- la revue différentielle porte sur le delta entre le commit refusé et la nouvelle version, et vérifie que chaque motif du refus est traité ;
- la nouvelle version reçoit un nouvel avis et une nouvelle note, et revient devant le change manager.

La boucle se répète jusqu'à une mise en production autorisée. L'avis garde la décision du change manager et, pour un refus, ses motifs : la version suivante doit y répondre. Le format de l'avis, qui portera ces motifs, reste à définir avec la synthèse (skill 12).

Le RSSI ne signe pas, pour l'instant, mais il a accès à tout le dossier de l'application : fiche de qualification, DAT, matrice de flux, rapports, avis et note (voir [Rôles](#rôles)).

Toute nouvelle version repasse par la revue différentielle et donne un nouvel avis et une nouvelle note : le métier voit sa note monter à mesure qu'il corrige les constats (voir le [format de la note](formats/note.md)).

## 3. Skills et données

### Constituer le dossier

Le métier et l'auteur (souvent la même personne) préparent le dossier avant de soumettre l'application.

```mermaid
flowchart LR
  M(("Porteur<br/>métier"))
  E(("DevOps"))
  CODE[("Dépôt de l'application<br/>au commit SHA")]

  Q["1 · Qualification"]
  DAT["2 · DAT"]
  MF["3 · Matrice de flux"]
  EXP["4 · Dossier d'exploitation"]
  PC["13 · Pré-contrôle"]

  QF[/"Fiche de qualification<br/>palier, contrôles obligatoires<br/>dépôt de l'équipe DevOps"/]
  INT[/".raton/intention.yaml"/]
  TEC[/".raton/technique.yaml"/]
  EXF[/".raton/ dossier d'exploitation"/]
  FLX[/".raton/flux.yaml"/]
  PLT[/"Fichier de plateforme<br/>dépôt de l'équipe DevOps"/]
  NP[/"Politiques réseau<br/>générées au déploiement"/]
  MQ[/"Liste des manques"/]

  E -->|"valide"| Q
  M -->|"répond"| Q
  M -->|"entretien, sans le code"| DAT
  CODE -->|"phase technique"| DAT
  Q --> QF
  DAT --> INT
  DAT --> TEC
  INT -.->|"recoupement"| QF
  INT --> MF
  TEC --> MF
  CODE --> MF
  MF --> FLX
  FLX -.->|"renvois aux interconnexions"| QF
  FLX -->|"génère"| NP
  E -->|"tient"| PLT
  PLT --> NP
  M --> EXP
  EXP --> EXF
  QF --> PC
  INT --> PC
  TEC --> PC
  FLX --> PC
  EXF --> PC
  PC --> MQ
  MQ -.->|"compléter"| M

  classDef humain fill:#d0ebff,stroke:#1971c2,color:#000
  classDef fait fill:#d3f9d8,stroke:#2b8a3e,color:#000
  classDef propose fill:#fff3bf,stroke:#e67700,color:#000
  classDef afaire fill:#f8f9fa,stroke:#868e96,color:#000,stroke-dasharray:4 3
  class M,E humain
  class Q,QF,DAT,INT,TEC,MF,FLX,PLT,NP fait
  class EXP,PC,EXF,MQ afaire
```

### Contrôler et conclure

L'équipe DevOps lance le pipeline sur le commit soumis. La fiche de qualification décide des contrôles à exécuter ; chacun produit un rapport au format commun.

```mermaid
flowchart LR
  QF[/"Fiche de qualification"/]
  CODE[("Code au commit SHA")]
  DOS[/"Dossier .raton/"/]

  subgraph CTRL ["Contrôles retenus par la qualification"]
    direction TB
    DET["Contrôles déterministes<br/>5 · Palier Kubernetes<br/>6 · Chaîne d'approvisionnement<br/>7 · Secrets<br/>8 · Identité et accès<br/>SAST"]
    AG["9 · Revue par agents<br/>aveugle, informée, juge"]
    DYN["10 · Analyse dynamique<br/>bac à sable"]
  end

  SBOM[/"SBOM"/]
  RAP[/"Rapports de contrôle<br/>constats + périmètre"/]
  SYN["12 · Synthèse et avis"]
  AVIS[/"Avis sur le SHA<br/>Go · réserves · No-Go"/]
  NOTE[/"Note de l'application<br/>A à E, points à gagner"/]
  DIFF["11 · Revue différentielle"]
  E(("DevOps"))
  C(("Change<br/>manager"))
  S(("RSSI"))
  M(("Porteur<br/>métier"))

  QF -.->|"choisit les contrôles"| CTRL
  CODE --> CTRL
  DOS -->|"informé, juge"| AG
  DOS -->|"flux déclarés"| DYN
  DET --> SBOM
  DET --> RAP
  AG --> RAP
  DYN --> RAP
  RAP --> SYN
  E -->|"tranche"| SYN
  SYN --> AVIS
  RAP --> NOTE
  QF -.->|"contrôles attendus"| NOTE
  C -->|"signe ou refuse"| AVIS
  S -.->|"accès au dossier"| AVIS
  NOTE -.->|"motive"| M
  AVIS -.->|"No-Go : motifs du refus"| M
  M -->|"corrige : nouveau SHA"| DIFF
  AVIS -->|"version suivante"| DIFF
  DIFF -->|"rapports sur le delta"| RAP

  classDef humain fill:#d0ebff,stroke:#1971c2,color:#000
  classDef fait fill:#d3f9d8,stroke:#2b8a3e,color:#000
  classDef propose fill:#fff3bf,stroke:#e67700,color:#000
  classDef afaire fill:#f8f9fa,stroke:#868e96,color:#000,stroke-dasharray:4 3
  class E,C,S,M humain
  class QF,RAP,NOTE fait
  class DET,AG propose
  class DYN,SBOM,SYN,AVIS,DIFF afaire
```

### Qui voit quoi pendant la revue par agents

Le cœur de la revue est la comparaison entre ce que le code fait et ce que le dossier déclare. Pour qu'elle prouve quelque chose, le relecteur aveugle ne doit pas voir le dossier.

```mermaid
flowchart LR
  CODE[/"Code au commit relu<br/>sans .raton/"/]
  INT[/"intention.yaml"/]
  DECL[/"technique.yaml et flux.yaml<br/>déclarés par l'auteur"/]

  AV["Relecteur aveugle<br/>plusieurs passes"]
  INF["Relecteur informé<br/>plusieurs passes"]
  J["Juge"]
  E(("DevOps"))

  RECON[/"Reconstruction<br/>technique + flux"/]
  RI[/"Rapports : écarts,<br/>exclusions, failles"/]
  RJ[/"Rapport du juge<br/>accords et divergences"/]

  CODE --> AV
  CODE --> INF
  INT --> INF
  DECL --> INF
  AV --> RECON
  INF --> RI
  RECON --> J
  DECL --> J
  INT --> J
  RI --> J
  J --> RJ
  RJ -->|"divergences"| E

  classDef humain fill:#d0ebff,stroke:#1971c2,color:#000
  class E humain
```

- Le **relecteur aveugle** ne lit que le code et décrit ce que fait l'application, dans le format de la partie technique et de la matrice de flux.
- Le **relecteur informé** confronte le code à l'intention : fonctions non décrites, exclusions violées, failles.
- Le **juge** compare la reconstruction aveugle à ce que l'auteur a déclaré, et les passes entre elles. Un flux que l'aveugle a trouvé et que le dossier ne déclare pas devient un constat. Une divergence entre passes va à l'équipe DevOps.

## 4. Récapitulatif des skills

| # | Skill | Qui intervient | Lit | Produit | État |
|---|---|---|---|---|---|
| 1 | Qualification | métier (répond), équipe DevOps (valide) | réponses ; référentiel des applications s'il existe, sinon l'équipe DevOps ; intention pour le recoupement | fiche de qualification, rangée par l'équipe DevOps : interconnexions, palier, contrôles obligatoires | en place |
| 2 | DAT | métier (intention), auteur avec une IA (technique) | entretien ; code pour la partie technique | `intention.yaml`, `technique.yaml` | en place |
| 3 | Matrice de flux | auteur ; équipe DevOps (adresses internes, génération) | intention, technique, fiche de qualification, code | `flux.yaml`, d'où l'équipe DevOps génère les politiques réseau | en place |
| 4 | Dossier d'exploitation | auteur, équipe DevOps | — | dossier d'exploitation | à faire |
| 5 | Palier Kubernetes | outils (Helm, Trivy, hadolint, règles de Raton), par le pipeline de l'équipe DevOps | Dockerfile, chart, `technique.yaml`, `plateforme.yaml`, valeurs de l'équipe DevOps | rapports, manifeste d'exécution | construit |
| 6 | Chaîne d'approvisionnement | outils | manifestes, lockfiles, images | SBOM, rapport | à faire |
| 7 | Secrets | outils (Betterleaks), par le pipeline de l'équipe DevOps | code, historique git, fiche | rapport, manifeste d'exécution | proposé |
| 8 | Identité et accès | outils, agent | code, partie technique | rapport | à faire |
| 9 | [Revue par agents](revue-agents.md) | modèles internes, dans l'opencode d'un poste DevOps ; l'équipe DevOps tranche | code ; dossier pour l'informé et le juge ; fiche | reconstructions, rapports, jugement, divergences | construit, pas encore essayé avec un vrai modèle |
| 10 | Analyse dynamique | outils, en bac à sable | application déployée, `flux.yaml` | rapport des flux observés | à faire |
| 11 | Revue différentielle | agents ; équipe DevOps | avis précédent, motifs d'un refus, delta entre commits | rapports, nouvel avis et nouvelle note | à faire |
| 12 | Synthèse et avis | agent ; équipe DevOps ; change manager (signe ou refuse) ; RSSI (accès) | rapports, qualification | avis Go, Go avec réserves ou No-Go ; note de l'application (`note.py`) | à faire |
| 13 | Pré-contrôle | métier, seul | dossier, qualification | liste des manques | à faire |

Composants transverses :

| Composant | État |
|---|---|
| Formats intention et technique | en place |
| Format des constats (rapport, constat, corrigé) | en place |
| Format de la qualification et règle de calcul du palier | en place |
| Formats de la matrice de flux et du fichier de plateforme | en place |
| Formats du dossier d'exploitation et de l'avis | à faire |
| Scripts `dossier.py`, `constats.py` et `qualification.py` | en place |
| Script `flux.py` : validation, écarts, génération des politiques réseau | en place |
| Image d'outillage et composant GitLab CI/CD : deux runners dédiés, préparation puis analyse (Betterleaks, Trivy, osv-scanner, Opengrep, Helm, hadolint) | proposé, en partie validé |
| Script `controles.py` et format du manifeste d'exécution | proposé |
| Chaîne d'approvisionnement, analyse sans réseau : convertisseur de Trivy, règles de Raton (`dependances.py`), SBOM | proposé, première partie construite |
| Chaîne d'approvisionnement, paquets malveillants connus : osv-scanner, limité aux signalements `MAL-` | proposé, deuxième partie construite |
| Analyse statique du code : Opengrep, règles publiées et règles de Raton, testées dans GitHub Actions | validé, construit |
| Palier Kubernetes : chart rendu par Helm, puis Trivy, hadolint et règles de Raton, essayés dans GitHub Actions | validé, construit |
| Ressources, capacités et cycle de vie des données dans la partie technique du DAT | en place |
| Revue par agents : script `revue.py`, opencode isolé, formats des relecteurs, de la reconstruction et du jugement, essayés dans GitHub Actions avec un faux modèle | validé, construit |
| Mesure des relecteurs sur le corpus (`ci/mesurer_relecteurs.py`) | construit, à lancer avec vos modèles |
| Notation de l'application : règle publique, script `note.py` | en place |
| Corpus de test | six cas : `notes-de-frais`, `reservation-salles`, `planning-conges`, `annuaire-fournisseurs`, `reservation-vehicules`, `inventaire-materiel` |

## Rôles

Rôles retenus le 2026-11-10, comme hypothèse de travail en attendant une décision formelle ; signataire revu le 2026-11-17 :

| Rôle | Qui | Ce qu'il fait |
|---|---|---|
| Porteur métier | la personne ou l'équipe métier qui a produit l'application, souvent l'auteur du code | répond à la qualification, rédige et atteste l'intention, constitue le dossier, corrige les constats |
| Équipe de revue et exploitation | **l'équipe DevOps** | valide la qualification (reçue par demande de fusion ou par ticket), en précisant les droits et la sensibilité des interconnexions, et range la fiche dans son dépôt ; lance le pipeline, tranche les divergences entre relecteurs, présente l'avis au change manager ; puis déploie l'application, applique les politiques réseau qu'elle génère depuis la matrice de flux et le fichier de plateforme qu'elle tient, et ne crée que les comptes de service prévus par les interconnexions de la fiche |
| Signataire | **le change manager**, pour l'instant | signe l'avis (Go, Go avec réserves, No-Go) sur un commit précis : c'est l'autorisation de mise en production |
| Sécurité | **le RSSI** | a accès à tout le dossier de chaque application : fiche de qualification, DAT, matrice de flux, rapports, avis et note ; ne signe pas |
| Mainteneurs de Raton | l'équipe qui développe la bibliothèque | construisent les cas du corpus, écrivent leurs corrigés, mesurent Raton |

La qualification est validée par l'équipe DevOps et pas seulement par le métier : l'auteur a intérêt à sous-évaluer la sensibilité de son application pour alléger les contrôles. Pour la même raison, la fiche validée vit dans un dépôt de l'équipe DevOps et non dans celui de l'application, et le palier se calcule par une règle publique au lieu de se négocier (voir le [format de la qualification](formats/qualification.md)).

Le dossier d'une application est réparti entre deux dépôts : le `.raton/` (DAT, matrice de flux) vit dans le dépôt de l'application, la fiche de qualification et, à terme, les rapports, les avis et les notes dans le dépôt de l'équipe DevOps. L'accès du RSSI suppose donc un droit de lecture sur les deux. Il lui permet de suivre une application avant même la signature, par exemple dès la validation de la qualification.
