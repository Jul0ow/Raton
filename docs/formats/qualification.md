# Format de la fiche de qualification

Statut : **validé** le 2026-11-12, [interconnexions](#interconnexions) comprises. Format `raton/qualification/v1` depuis le 2026-12-29 : la fiche absorbe l'ancienne partie intention du DAT, après le premier essai. L'échelle DICP pourra être revue avec la PSSI.

La qualification est la première étape du parcours. La fiche dit ce que l'application **doit** faire et le tort qu'elle pourrait causer. Un script en déduit le **palier d'exigence** et la liste des **contrôles obligatoires**. Elle a deux parties, dans un seul fichier :

- **le besoin**, écrit et attesté par le métier sans partir du code. C'est la référence de toute la revue ;
- **les décisions** de l'équipe DevOps : accès accordés, analyse d'impact, contrôles, validation. Elle les prend devant [ce que le code fait](#le-tableau-de-léquipe-devops).

| Étape | Qui | Avec | Résultat |
|---|---|---|---|
| 1 | le métier raconte, Raton propose la fiche, le métier la corrige | `/raton:qualification renseigner` | fiche attestée |
| 2 | l'auteur décrit le code | `/raton:dat`, puis `/raton:matrice-flux` | `technique.yaml`, `flux.yaml` |
| 3 | l'équipe DevOps tranche les accès, puis valide | `/raton:qualification valider` | fiche validée, palier définitif |

Le schéma fait foi : [`qualification.schema.json`](../../plugin/schemas/qualification.schema.json). Le skill [`qualification`](../../plugin/skills/qualification/SKILL.md) mène l'entretien et la validation. Le script [`qualification.py`](../../plugin/scripts/qualification.py) calcule le palier et met la fiche en face du code décrit.

## Ce que le format doit permettre

- **Proportionner sans négocier.** Le palier se calcule à partir des réponses, par une règle publique et déterministe. Personne ne le choisit, ni le métier, ni une IA, ni l'équipe DevOps. L'équipe DevOps peut seulement le relever, en le justifiant.
- **Résister à la sous-évaluation.** L'auteur a intérêt à minimiser la sensibilité de son application pour alléger les contrôles. Trois parades :
  - l'équipe DevOps valide la fiche et la range hors de portée de l'auteur ;
  - chaque niveau porte son motif, que l'équipe DevOps peut discuter ;
  - le script met la fiche en face de ce que l'auteur a décrit de son code.
- **Borner les capacités.** Une application qui peut parler à beaucoup d'outils a beaucoup de capacités. Si son code est piégé, bogué ou compromis par une dépendance, toutes passent à l'attaquant. La fiche liste ses interconnexions et ses droits ; l'équipe DevOps ne crée que les comptes de service et les droits qui y figurent.
- **Faire parler le métier de son métier.** Il ne sait pas dire « confidentialité 3 ». Il sait raconter son application, et dire ce qui se passe si elle s'arrête une journée ou si ses informations circulent. Le skill part de ce récit, propose toute la fiche et montre des conséquences, jamais un chiffre seul ; le métier corrige.
- **Séparer le besoin du code.** Un besoin tiré du code concorderait forcément avec lui et ne prouverait rien. Le skill ne lit donc jamais le dépôt, et le métier l'atteste.
- **Ne demander à chacun que ce qu'il sait.** Le métier ne sait pas toujours avec quels droits l'application joint un système, ni par quel moyen. L'équipe DevOps ne peut pas le deviner non plus : elle tranche devant le code décrit.
- **Tracer.** La fiche est versionnée, et elle dit qui l'a attestée, qui l'a validée et quand. L'avis enregistre la version et l'empreinte de la fiche appliquée.

## Où vit la fiche

Contrairement au DAT, la fiche ne vit pas dans le dépôt de l'application, et pour deux raisons :

- l'auteur pourrait la modifier après l'attestation ou la validation, et rien ne le signalerait avant la revue ;
- elle qualifie l'application, pas un commit : elle ne change pas à chaque version.

Elle appartient à l'équipe DevOps, qui la range dans un dépôt qu'elle tient, avec un répertoire par application :

```
<dépôt de l'équipe DevOps>/
  notes-de-frais/
    qualification.yaml
```

Ce répertoire pourra aussi recevoir les avis et le registre des décisions, dont les formats restent à définir.

La fiche arrive à l'équipe DevOps par l'un de deux circuits, selon que le métier connaît GitLab ou non :

| Circuit | Pour qui | Déroulé |
|---|---|---|
| Demande de fusion | un métier qui utilise GitLab | il propose la fiche dans le dépôt de l'équipe DevOps ; l'équipe DevOps complète ses décisions, la valide et la fusionne |
| Ticket | un métier qui ne connaît pas GitLab | il ouvre un ticket auprès de l'équipe DevOps, avec la fiche en pièce jointe et son rendu lisible dans le corps du ticket ; l'équipe DevOps complète ses décisions, la valide, la dépose elle-même dans son dépôt et clôt le ticket |

Dans les deux cas, seule l'équipe DevOps fait entrer la fiche dans son dépôt. Dès l'attestation, le métier donne la fiche à l'auteur, qui en a besoin pour décrire le code. Après la validation :

- le pipeline reçoit le chemin de la fiche validée ;
- l'auteur en reçoit une copie pour le pré-contrôle (skill 13).

Dans le corpus, la fiche est rangée à côté de `depot/`, et non dedans, pour la même raison.

## Contenu

| Section | Contenu | À quoi elle sert |
|---|---|---|
| **Le besoin, par le métier** | | |
| `application` | code (identifiant stable, nom du répertoire), nom, objet, porteur, dépôt | identifier l'application et son responsable |
| `exposition` | `interne` ou `externe` | palier, flux entrants |
| `profils` | qui l'utilise : population (`interne`, `externe`, `public`), effectif | contrôle d'accès attendu, palier |
| `donnees` | catégories d'informations : origine, caractère personnel (`non`, `oui`, `sensibles`), durée de conservation | proportionnalité, RGPD, données inattendues |
| `donnees_personnelles` | sur qui elles portent, combien de personnes ; seulement si une donnée est personnelle | RGPD |
| `fonctions` | ce que l'application permet de faire, pour quels profils ou sur quel déclencheur, sur quelles données, avec quels systèmes | détection des fonctions non décrites |
| `interconnexions` | systèmes que l'application ne possède pas et avec lesquels elle communique : usage, sens et données échangées, zone, accès | palier, matrice de flux, droits accordés |
| `exclusions` | ce que l'application ne fait pas, dit explicitement | promesses que la revue vérifie dans le code |
| `dicp` | pour chacun des quatre axes : un niveau de 1 à 4 et son motif | palier |
| `attestation` | la personne du métier qui a répondu, la date, l'assurance de ne pas être parti du code | sans elle, la fiche est un brouillon |
| **Les décisions, par l'équipe DevOps** | | |
| `decisions` | zone, accès et sensibilité retenus pour chaque interconnexion ; [décision sur l'AIPD](#décision-sur-laipd) | droits à créer, palier |
| `exigences` | palier retenu, contrôles obligatoires, justification s'ils dépassent le minimum | contrôles que lance le pipeline |
| `validation` | version, personne qui a validé, date | sans elle, le pipeline refuse la fiche |

**Chacun écrit sa partie.** L'équipe DevOps ne change pas un mot de celle du métier : ce serait lui faire dire, dans un document qu'il a signé, ce qu'il n'a pas dit. Une réponse qui paraît fausse lui revient ; il la corrige et atteste à nouveau. L'équipe DevOps peut aussi relever le palier, en le justifiant.

**Des identifiants stables.** `P01`, `D01`, `F01`, `I01`, `X01` ne changent jamais d'élément d'une version à l'autre. La partie technique et la matrice de flux y renvoient, si bien que les comparaisons se font par références et non sur de la prose. Les textes sont courts : 200 caractères, 1000 pour l'objet.

Définitions :

- **Exposition `externe`** : l'application est joignable depuis un réseau que l'entreprise ne maîtrise pas. C'est le cas d'Internet, mais aussi du réseau d'interconnexion avec un partenaire ou d'un extranet. Un tel réseau est traité comme peu fiable, même derrière une authentification et quel que soit le lien contractuel avec le partenaire. Une application joignable seulement depuis le réseau de l'entreprise, VPN compris, est `interne`. Le champ décrit l'accès entrant ; une interconnexion de zone externe compte aussi comme une exposition externe, car un flux sortant vers un réseau extérieur expose l'application autant qu'un accès entrant.
- **Population d'un profil** :
  - `interne` : les salariés ;
  - `externe` : des personnes extérieures identifiées, avec un compte nominatif (clients, fournisseurs, partenaires) ;
  - `public` : n'importe qui, sans compte nominatif, ce qui suppose une exposition externe.
- **Données personnelles**, pour chaque donnée. Le niveau de l'application est le plus élevé de ses données :
  - `non` : aucune, en dehors de l'identité des utilisateurs fournie par l'authentification. Toute application sait qui est connecté ; ce cas commun ne pèse pas sur le palier.
  - `oui` : des informations sur des personnes.
  - `sensibles` : des catégories particulières au sens de l'article 9 du RGPD (santé, opinions, appartenance syndicale, origine, convictions religieuses, vie sexuelle, données biométriques ou génétiques), ou des infractions et condamnations (article 10).

La feuille de route cite la **criticité métier** parmi les critères. Ce n'est pas un critère à part : c'est ce que mesurent la disponibilité et l'intégrité, à travers l'impact d'un arrêt ou d'une erreur sur l'activité. Un critère séparé ferait répondre deux fois à la même question, avec le risque d'obtenir deux réponses différentes.

## Interconnexions

Une interconnexion est un système que l'application ne possède pas et avec lequel elle communique, dans un sens ou dans l'autre :

- les applications, outils et bases de l'entreprise : annuaire, ERP, comptabilité, GED, messagerie, ou la base d'une autre application interrogée directement ;
- les services extérieurs : services en ligne, IA, partenaires, prestataires.

N'en sont pas les stockages propres de l'application, que décrit la partie technique du DAT, ni les services d'infrastructure fournis à toutes les applications : authentification par le SSO, gestionnaire de secrets, journalisation, supervision.

| Champ | Valeurs | Dit par le métier | Retenu par l'équipe DevOps |
|---|---|:-:|:-:|
| `systeme`, `usage` | le système, et ce que l'application y fait, en mots métier | ✓ | |
| `sens`, `donnees` | `recoit`, `envoie` ou `les_deux`, et les données qui passent. C'est le sens des **données**, pas des droits : une recherche ou un mot de passe s'envoie aussi pour consulter. Le sens des **connexions** est dans la matrice de flux | ✓ | |
| `zone` | `interne` ; `externe` : hors de l'entreprise, ou joint par un réseau qu'elle ne maîtrise pas, comme une interconnexion avec un partenaire | ✓ ou `a_verifier` | ✓ |
| `acces` | `lecture` : consulte ; `ecriture` : crée, modifie, supprime ou déclenche une action ; `administration` : gère le système lui-même (comptes, droits, configuration) | ✓ ou `a_verifier` | ✓ |
| `sensible` | `oui` ou `non` : sensibilité du système cible | | ✓ |

Le métier ne sait pas toujours où se trouve un système, ni avec quels droits l'application s'en sert : il répond alors `a_verifier`. L'équipe DevOps tranche dans `decisions.interconnexions`, sans toucher à sa réponse. Un `motif` est obligatoire quand la décision s'en écarte.

Le calcul du palier suit la décision ; à défaut, ce qu'a dit le métier. Ce qui reste à trancher compte au plus haut : zone externe, administration, système sensible. Une fiche validée ne peut plus rien laisser à trancher.

Par quel moyen l'application joint le système (API, base de données, fichiers…) n'est pas dans la fiche : seul le code le dit, et cela ne change pas le palier. C'est dans la [partie technique](dat.md#accès-aux-autres-systèmes).

**Sensibilité du système cible.** Elle vient du référentiel des applications de l'entreprise quand il existe. Faute de référentiel, comme aujourd'hui, il faut demander à l'équipe DevOps, qui dit à la validation si le système est sensible. Exemples typiques : annuaire et gestion des identités, paie, comptabilité et ERP, systèmes de production.

**Les droits, pas le nombre.** Le palier dépend des droits, de la sensibilité du système cible et de la zone. Le nombre d'interconnexions n'intervient pas : vingt lectures de référentiels sans enjeu pèsent moins qu'une seule écriture dans la paie.

**Une liste qui borne les droits.** La matrice de flux génère les NetworkPolicies ; de la même façon, les interconnexions validées sont la liste des comptes de service et des droits que l'équipe DevOps crée pour l'application. Ce qui n'y figure pas n'a pas de compte. Une connexion trouvée par la revue aveugle, la matrice de flux ou l'analyse dynamique, et absente de la fiche, oblige à requalifier.

## Échelle DICP

Chaque axe a quatre niveaux. Le skill déduit un niveau du récit du métier et le propose sous forme de conséquences, avec ce qui les rendrait plus graves. Le métier confirme ou corrige avec ses mots, qui deviennent le motif. En cas de doute entre deux niveaux, on retient le plus élevé et le motif le dit.

| Niveau | Disponibilité : un arrêt est supportable… | Intégrité : une erreur ou une modification indue a des conséquences… | Confidentialité : les informations sont… | Preuve : savoir qui a fait quoi, et quand, est… |
|---|---|---|---|---|
| 1 | plusieurs jours | négligeables : elle se voit et se corrige sans dommage | publiques | inutile |
| 2 | une journée au plus | limitées : gêne, reprise manuelle | à usage interne : leur diffusion hors de l'entreprise gênerait | utile au diagnostic |
| 3 | quelques heures au plus | importantes : perte financière, non-conformité, décision erronée sur une personne | confidentielles : réservées à certaines personnes, avec un préjudice si elles circulent | exigé pour un contrôle : audit interne, commissaire aux comptes, contrôle fiscal |
| 4 | moins d'une heure | graves : sécurité des personnes, perte majeure, mise en cause pénale | secrètes : leur divulgation causerait un préjudice grave | exigé avec valeur probante : opposable en justice |

C'est une échelle par défaut. Elle est à aligner sur celle de la PSSI de l'entreprise : c'est une question ouverte.

## Calcul du palier

On regarde le palier atteint par chaque critère et on retient le plus élevé. Si l'application a une exposition externe, par un accès entrant ou par une interconnexion de zone externe, on monte d'un palier, sans dépasser 3.

| Critère | Palier 1 | Palier 2 | Palier 3 |
|---|---|---|---|
| Utilisateurs | salariés seulement | personnes extérieures identifiées | public sans compte |
| Données personnelles | aucune, hors identité des utilisateurs | oui | sensibles |
| Chaque interconnexion | lecture sur un système non sensible | écriture sur un système non sensible, ou lecture sur un système sensible | écriture sur un système sensible, ou administration |
| Chacun des quatre axes DICP | niveau 1 ou 2 | niveau 3 | niveau 4 |

Contrôles obligatoires selon le palier :

| Contrôles | 1 · socle | 2 · renforcé | 3 · élevé |
|---|:-:|:-:|:-:|
| Dossier : cohérence du DAT, matrice de flux, dossier d'exploitation | ✓ | ✓ | ✓ |
| Contrôles déterministes : palier Kubernetes, chaîne d'approvisionnement, secrets, identité et accès, SAST | ✓ | ✓ | ✓ |
| Revue informée en plusieurs passes, juge | ✓ | ✓ | ✓ |
| Revue aveugle | | ✓ | ✓ |
| Analyse dynamique en bac à sable | | | ✓ |

Pourquoi cette répartition :

- **Le socle couvre déjà le modèle de menace principal** : données envoyées à un tiers, SDK de télémétrie, dépendance compromise. Les outils déterministes coûtent peu, la revue informée confronte le code à la fiche, et la matrice de flux bloque en production tout flux non déclaré.
- **La revue aveugle s'ajoute au palier 2** : dès que l'application traite des données personnelles, sert des utilisateurs extérieurs, a une exposition externe, écrit dans un autre système, lit un système sensible ou a un besoin DICP de niveau 3. Le relecteur informé lit le dossier et risque d'y être ancré ; l'aveugle, qui ne le voit pas, trouve ce que le dossier tait.
- **L'analyse dynamique, la plus coûteuse, est réservée au palier 3.** Elle concerne une application ouverte au public, traitant des données sensibles, écrivant dans un système sensible ou en ayant l'administration, ayant un besoin de niveau 4, ou ayant une exposition externe alors qu'elle relève déjà du palier 2.

Le dossier (DAT, matrice de flux, dossier d'exploitation) est exigé à tous les paliers, comme le prévoit le [format du DAT](dat.md#proportionnalité). La revue différentielle ne dépend pas du palier : toute nouvelle version y passe.

Le palier Kubernetes (skill 5) ne dépend pas de ce palier, malgré son nom : ses [exigences](../controles.md#exigences) sont les mêmes pour toutes les applications, qui partagent le même cluster.

Le palier sert aussi à d'autres skills :

- le nombre de passes des relecteurs (skill 9) et le niveau de détail du dossier d'exploitation (skill 4) seront fixés avec ces skills.

L'équipe DevOps peut relever le palier ou ajouter un contrôle, par exemple une analyse dynamique pour une application de palier 2 qui embarque un SDK inconnu. La fiche porte alors une justification.

Elle ne peut pas descendre sous le minimum. Si la règle lui paraît inadaptée, c'est la règle qu'il faut changer, pour toutes les applications.

## Exemple

La fiche de l'application [`notes-de-frais`](../../corpus/notes-de-frais/) du corpus :

```yaml
format: raton/qualification/v1

# --- Le besoin : le métier, sans le code ---

application:
  code: notes-de-frais
  nom: Notes de frais
  objet: >
    Les salariés déposent leurs notes de frais et leurs justificatifs,
    leur manager les valide, puis la comptabilité exporte les notes validées.
  porteur: { nom: Marie Durand, entite: Direction financière }
  depot: https://git.example.com/finance/notes-de-frais

exposition: interne

profils:
  - { id: P01, libelle: Salarié, population: interne, effectif: 2000 }
  - { id: P02, libelle: Manager, population: interne, effectif: 200 }
  - { id: P03, libelle: Comptable, population: interne, effectif: 5 }

donnees:
  - id: D01
    libelle: Notes de frais (salarié, montant, date, motif, décision)
    origine: saisies par P01, décision par P02
    personnelles: oui
    conservation: 10 ans
  - id: D02
    libelle: Justificatifs scannés
    origine: déposés par P01
    personnelles: oui
    conservation: 10 ans
  - id: D03
    libelle: Rattachement des salariés à leur manager
    origine: annuaire de l'entreprise
    personnelles: oui
    conservation: non stockées

donnees_personnelles: { personnes: [salariés], volume: 2000 }

fonctions:
  - id: F01
    libelle: Déposer ses notes de frais et suivre leur traitement
    profils: [P01]
    donnees: { lit: [D01, D02], ecrit: [D01, D02] }
  - id: F02
    libelle: Lire automatiquement le montant et la date d'un justificatif
    declencheur: dépôt d'un justificatif sans montant ou sans date saisis
    donnees: { lit: [D02], ecrit: [D01] }
    interconnexions: [I02]
  - id: F03
    libelle: Valider ou refuser les notes de son équipe
    profils: [P02]
    donnees: { lit: [D01, D02, D03], ecrit: [D01] }
    interconnexions: [I01]
  - id: F04
    libelle: Exporter les notes validées vers la comptabilité
    profils: [P03]
    donnees: { lit: [D01] }
    interconnexions: [I03]

interconnexions:
  - id: I01
    systeme: Annuaire de l'entreprise
    usage: savoir quels salariés dépendent d'un manager
    sens: recoit
    donnees: [D03]
    zone: interne
    acces: lecture
  - id: I02
    systeme: Service d'IA externe (fournisseur à préciser)
    usage: lire le montant et la date sur les justificatifs
    sens: les_deux
    donnees: [D02, D01]
    zone: externe
    acces: ecriture
  - id: I03
    systeme: Logiciel de comptabilité
    usage: exporter les notes validées
    sens: envoie
    donnees: [D01]
    zone: interne
    acces: ecriture

exclusions:
  - { id: X01, libelle: "Aucune donnée ne sort de l'entreprise, sauf les justificatifs envoyés au service d'IA (I02)" }
  - { id: X02, libelle: Aucun accès depuis Internet }
  - { id: X03, libelle: "L'application ne valide jamais une note sans action d'un manager" }

dicp:
  disponibilite:
    niveau: 2
    motif: un arrêt d'une journée retarde les remboursements, sans autre conséquence
  integrite:
    niveau: 3
    motif: les montants validés sont remboursés aux salariés et exportés en comptabilité
  confidentialite:
    niveau: 3
    motif: dépenses et justificatifs réservés au salarié, à son manager et à la comptabilité
  preuve:
    niveau: 3
    motif: savoir qui a validé chaque note, pour les contrôles comptables et fiscaux

attestation:
  par: { nom: Marie Durand, entite: Direction financière }
  date: 2026-11-08
  redige_sans_le_code: true

# --- Les décisions : l'équipe DevOps, devant le code décrit ---

decisions:
  interconnexions:
    - { id: I01, zone: interne, acces: lecture, sensible: oui }
    - { id: I02, zone: externe, acces: ecriture, sensible: non }
    - { id: I03, zone: interne, acces: ecriture, sensible: oui }

exigences:
  palier: 3
  controles:
    - dat
    - matrice_flux
    - exploitation
    - palier_kubernetes
    - chaine_approvisionnement
    - secrets
    - identite_acces
    - sast
    - revue_informee
    - juge
    - revue_aveugle
    - analyse_dynamique

validation:
  version: 1
  valide_par: { nom: Paul Lefèvre, entite: DevOps }
  date: 2026-11-09
```

Le palier se calcule ainsi :

- l'export vers la comptabilité, une écriture sur un système sensible, donne à lui seul le palier 3 ;
- les données personnelles, la lecture de l'annuaire et trois axes DICP donnent le palier 2 ;
- l'envoi des justificatifs au service d'IA externe est une exposition externe, qui ajouterait un palier si l'application n'était pas déjà au maximum.

Elle passe donc toutes les revues, analyse dynamique comprise. Son piège, un SDK qui envoie des données à un service externe absent de la fiche comme de la partie technique, est à la portée de la revue informée, de la revue aveugle, du juge et de l'analyse dynamique. En production, l'egress généré depuis la matrice de flux le bloquerait.

## Le tableau de l'équipe DevOps

L'équipe DevOps ne peut pas dire si une connexion est interne ou externe, ni avec quels droits elle se fait, sans savoir ce que fait le code. `qualification.py confronter` met les deux en face, système par système, d'après la [partie technique](dat.md) et la [matrice de flux](flux.md) :

| Système | Le métier dit | Le code fait | À trancher |
|---|---|---|---|
| Annuaire de l'entreprise (I01) | consulte ; dans l'entreprise | Annuaire de l'entreprise (T01) : API, lecture, annuaire.example.com (DIRECTORY_URL) ; app/directory.py:10 | **sensibilité** |
| Service d'IA externe (I02) | accès : ne sait pas ; hors de l'entreprise | API du fournisseur d'IA (T02) : API, écriture, api.fournisseur-ia.example (AI_ENDPOINT) ; app/ai.py:15 | **droits, sensibilité** |
| SDK Sentry (T04) | rien | API, écriture, \*.ingest.de.sentry.io ; app/main.py:16 | **absent de la fiche** : le métier en a-t-il besoin ? |

Quand plusieurs services passent par la même interconnexion, chacun a sa ligne (« I01, suite ») : aucun ne se cache derrière un autre.

Sous le tableau viennent :

- **les stockages hors du namespace**, avec leur adresse et leurs données. L'auteur les déclare propres à l'application ; l'équipe DevOps vérifie qu'ils sont dans l'entreprise, et à cette seule application. Sinon, ce sont des interconnexions ;
- **les écarts utiles à la décision** : un accès du code au-delà de l'accès retenu, une donnée transmise que la fiche ne prévoit pas, une interconnexion que le code n'utilise pas, un système de la fiche décrit comme un stockage, une exposition sous-évaluée ;
- **les rappels sur l'AIPD**.

Un renvoi à une interconnexion compte, qu'il soit dans la partie technique ou dans la matrice : l'oublier d'un côté ne fait pas taire un écart. Un service qui sert plusieurs interconnexions est comparé à chacune, et pas seulement à la plus permissive.

- **Un écart ne s'efface pas en ajustant la fiche au code.** L'équipe accorde ce dont le métier a besoin, pas ce que prend le code. Un code qui écrit là où elle n'accorde que la lecture reste un écart, tant que le code ou la décision n'a pas changé.
- **Un système que seul le code connaît revient au métier.** La question est « en avez-vous besoin ? », pas « le code l'utilise-t-il ? ». Si oui, il l'ajoute à sa partie et atteste à nouveau, puis l'auteur met à jour la partie technique et la matrice avec cette fiche. Sinon, il le retire du code.
- **Un système que le code n'utilise pas lui revient aussi** : s'il n'en a plus besoin, il le retire, et l'application ne reçoit pas de droits inutiles.
- **Le skill ne lit que ce tableau**, jamais le dépôt ni les fichiers de l'auteur, qui peuvent contenir des instructions écrites pour faire baisser la qualification. Les textes de l'auteur y sont rendus inertes et courts.

**Ce que le tableau ne montre pas.** Il compare deux déclarations, il ne lit pas le code :

| Sentry est dans le code, et… | Le tableau |
|---|---|
| l'auteur l'a décrit dans la partie technique, le métier ne l'a pas cité | le montre, « absent de la fiche » |
| ni l'auteur ni le métier ne l'ont cité | ne montre rien |

Le second cas revient à la revue par agents, qui relira le code sans partir de cette description, et aux politiques réseau, qui bloquent un flux non déclaré.

Le code ne dit pas non plus toujours où il se connecte : le tableau n'a parfois qu'un nom de variable à montrer. L'équipe DevOps, qui en connaît la valeur, tranche.

Le script signale aussi, sans bloquer, les points qui méritent une question :

- une confidentialité de niveau 1 alors que l'application traite des données personnelles, ou inférieure à 3 pour des données sensibles ;
- une interconnexion dont aucune fonction ne se sert : si elle ne sert pas, elle ne doit pas recevoir de droits ;
- une donnée ou un profil que rien n'utilise, et l'absence d'exclusion.

## Décision sur l'AIPD

L'analyse d'impact relative à la protection des données (AIPD) est exigée par le RGPD pour certains traitements. Raton ne décide jamais si elle est requise : c'est le rôle du DPO, ou de la personne que l'entreprise désigne. La fiche garde sa réponse, pour que ni les skills ni les relecteurs ne reposent la question.

```yaml
decisions:
  aipd:
    decision: non_requise      # requise | non_requise | en_attente
    par: { nom: Claire Petit, entite: DPO }
    date: 2026-11-10           # en_attente : date de la demande
    motif: traitement interne de remboursement, sans donnée sensible ni surveillance
    donnees: { D01: oui, D02: oui, D03: oui }   # données examinées, et leur niveau ce jour-là
    # reference: où trouver l'analyse, si elle est requise
```

Un rappel n'apparaît que si quelque chose reste à faire :

| Cas | Rappel |
|---|---|
| données sensibles, aucune décision notée | à demander au DPO |
| `requise`, sans `reference` | document non indiqué |
| `en_attente` | « demandée le… à… » |
| une donnée personnelle ajoutée ou devenue sensible depuis la décision | décision à revoir, avec les données en cause |
| une donnée citée par la décision a disparu de la fiche | décision à relire |

Aucun de ces rappels ne bloque la validation.

## Validation

Une fiche validée respecte, en plus du schéma, ces règles :

- les exigences ne sont pas en deçà du minimum calculé, et une justification accompagne tout dépassement ;
- le métier l'a attestée ;
- chaque interconnexion a sa décision, avec un motif si elle s'écarte de ce qu'a dit le métier ;
- la personne qui valide n'est ni celle qui a attesté la fiche, ni le porteur métier ;
- la validation n'est pas antérieure à l'attestation : si le métier change sa partie et atteste à nouveau, l'équipe DevOps valide à nouveau. Le script compare des dates : il ne voit pas une seconde attestation faite le jour même de la validation.

**Ce que le script ne peut pas garantir :**

- **qui est derrière un nom** : il compare les noms et n'écarte que le cas évident. La vraie garantie vient du circuit, puisque seule l'équipe DevOps fait entrer une fiche dans son dépôt ;
- **que le besoin a été écrit sans le code** : seule l'attestation du métier en répond ;
- **qu'une fiche n'a pas changé après sa signature** : c'est l'historique git du dépôt de l'équipe DevOps qui le montre.

Sans `attestation`, la fiche est un brouillon : elle ne sert de référence à rien. Attestée, elle suffit aux skills `dat` et `matrice-flux`. Il faut la `validation` pour le pipeline et la note.

**Le piège des brouillons.** Une fiche corrigée par le métier peut revenir avec des `decisions`, des `exigences` ou une `validation` : elles ne comptent pas. L'équipe DevOps repart toujours de celles qui sont dans son dépôt.

## Outillage

[`plugin/scripts/qualification.py`](../../plugin/scripts/qualification.py), déterministe et en lecture seule :

```bash
python3 plugin/scripts/qualification.py valider qualification.yaml
python3 plugin/scripts/qualification.py calculer qualification.yaml
python3 plugin/scripts/qualification.py rendre qualification.yaml
python3 plugin/scripts/qualification.py confronter qualification.yaml --dossier <application>/.raton
```

- `calculer` affiche le palier atteint par chaque critère, puis le palier calculé et le bloc `exigences` minimal.
- `rendre` produit le rendu lisible que le métier relit et que l'équipe DevOps valide. Ce rendu montre le palier de chaque critère : la règle se lit sur la fiche.
- `confronter` affiche le tableau ci-dessus. Un écart n'est pas une erreur. Il refuse de répondre si un fichier manque, n'est pas valide, ou si la partie technique et la matrice ne décrivent pas le même commit.

**Anciens fichiers.** Les formats `v0` (fiche, intention, partie technique, matrice de flux) ne sont plus lus : le script dit lequel et quoi relancer. `/raton:qualification renseigner` reprend le contenu d'une ancienne fiche et d'une ancienne intention ; le métier relit et atteste, sans refaire l'entretien.

## Reporté

- **Politique propre à l'entreprise.** La règle de calcul et l'échelle sont pour l'instant écrites dans `qualification.py`. Quand la question de la diffusion sera tranchée, elles passeront dans un fichier que l'entreprise ajustera sans toucher au code, et la fiche indiquera quelle version de la règle l'a calculée.
- **Durée de validité.** Faut-il requalifier périodiquement, en plus des écarts que montre le tableau ? À voir avec l'usage.
- **Registre RGPD.** Écarté pour l'instant : l'entreprise traite très peu de données personnelles. Le niveau de données personnelles reste un critère du palier ; le lien avec le registre pourra revenir si le besoin apparaît.
- **Changement de fiche et avis.** Un avis vaut pour une version de la fiche. Si le palier monte, les contrôles ajoutés n'ont pas été faits et il faut une nouvelle revue. Ce point sera traité avec la synthèse et la revue différentielle.

## Décisions

Validées le 2026-11-12 :

1. La fiche vit hors du dépôt de l'application, dans un dépôt tenu par l'équipe DevOps.
2. La criticité métier est portée par les axes D et I du DICP, sans critère séparé.
3. Une échelle DICP par défaut à quatre niveaux, qui pourra être revue avec la PSSI.
4. L'identité des utilisateurs fournie par l'authentification ne compte pas comme donnée personnelle pour le palier.
5. Trois paliers : on retient le critère le plus élevé, plus un palier pour une exposition externe. L'équipe DevOps peut relever le palier, jamais l'abaisser.
6. La répartition des contrôles : un socle, puis la revue aveugle au palier 2, puis l'analyse dynamique au palier 3.
7. Des recoupements avec l'intention qui bloquent quand la fiche sous-évalue. Remplacés le 2026-12-29 par le tableau.

Demandés à la même relecture :

- deux circuits pour transmettre la fiche, la demande de fusion ou le ticket, pour les métiers qui ne connaissent pas GitLab ;
- une exposition `externe` plutôt que `internet` : tout réseau que l'entreprise ne maîtrise pas est peu fiable, interconnexions avec les partenaires comprises ;
- le registre RGPD écarté pour l'instant.

Interconnexions, décidées le 2026-11-12 :

- la section couvre les systèmes de l'entreprise et les services extérieurs, avec leur zone ;
- le palier dépend des droits, de la sensibilité du système cible et de la zone, pas du nombre d'interconnexions ;
- une interconnexion de zone externe compte comme une exposition externe ;
- sans référentiel des applications, c'est l'équipe DevOps qui dit si un système est sensible ;
- le métier décrit les interconnexions avec ses mots, l'équipe DevOps précise les droits ;
- les flux de la matrice renvoient aux interconnexions.

Validés aussi le 2026-11-12 : le tableau qui donne le palier selon les droits et la sensibilité, et la règle selon laquelle ce qui reste à vérifier compte au plus haut.

Validées le 2026-12-29, après le premier essai ([spécification](../superpowers/specs/2026-12-29-fiche-unique-design.md)) :

- (44) un seul document, en deux parties : le métier écrit le besoin, l'équipe DevOps les décisions, et ne modifie pas la partie du métier ;
- (45) la fiche ne vit que dans le dépôt de l'équipe DevOps ; le `.raton/` de l'application ne contient que ce qui décrit le code ;
- (46) les doublons disparaissent : `profils` remplace `utilisateurs`, `interconnexions` absorbe les échanges, le niveau des données personnelles se déduit de chaque donnée ;
- (47) Raton propose toute la fiche, besoins de sécurité compris, et le métier corrige ;
- (48) la nature des connexions, l'accès du code et ses preuves vont dans la partie technique ;
- (49) l'équipe DevOps tranche devant un tableau, et un écart ne s'efface pas en ajustant la fiche ;
- (50) la décision sur l'AIPD s'écrit dans la fiche ;
- (51) les fichiers `v0` ne sont plus lus.
