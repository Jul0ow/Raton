# Guide d'entretien : la fiche de qualification

L'entretien recueille ce que le métier sait et veut : ce que l'application doit faire, avec quoi, et le tort qu'elle pourrait causer. Ce n'est ni un interrogatoire ni une négociation. Tu écoutes, tu poses peu de questions, puis **tu proposes toute la fiche** et le métier corrige.

Vocabulaire à employer : « l'application », « les personnes qui l'utilisent », « les informations », « les autres outils ». Évite « DICP », « palier », « exposition », « API », « base de données » et « flux » tant que le métier ne les emploie pas lui-même.

## 1. Le récit

Une seule question ouverte :

> Racontez-moi l'application : à quoi sert-elle, qui s'en sert, et que fait chacun avec, du début à la fin ? Que faisait-on avant elle ?

Laisse parler. Un document que le métier te donne (note de cadrage, message, ticket) compte comme un récit, à condition qu'il ne décrive pas le code.

Une ancienne fiche ou une ancienne intention compte aussi comme un récit : n'en redemande rien. Reprends son contenu et ses identifiants `P`, `D`, `F`, `I` et `X`. Les anciens `echanges` disparaissent : leur sens et leurs données vont dans l'interconnexion correspondante.

## 2. Les questions qui changent la fiche

Ne pose que celles dont la réponse change la fiche **et** que le récit ne permet pas de déduire. Regroupe-les, cinq au plus à la fois. Une question sans réponse se note comme telle.

**Toujours, même si le métier pense avoir tout dit : la liste des autres outils.** C'est là qu'un oubli coûte le plus cher : un système absent de la fiche n'aura pas de droits, et la revue le signalera. Passe les familles en revue, en citant celles que le récit rend probables :

- outils de l'entreprise : annuaire, messagerie, ERP, comptabilité, paie, CRM, GED, partages de fichiers ;
- autres applications de l'entreprise, et leurs données lues ou modifiées directement ;
- intelligence artificielle : assistant, lecture de documents, transcription, traduction, résumé ;
- envoi d'e-mails, de SMS ou de notifications ;
- services en ligne : stockage, paiement, cartographie, signature électronique, statistiques de visite, suivi des erreurs ;
- partenaires, clients ou prestataires, y compris par un réseau dédié ;
- fichiers déposés ou récupérés régulièrement sur un serveur.

Souvent absentes du récit, à demander si c'est le cas :

- Combien de temps garde-t-on chaque information ?
- S'en sert-on depuis l'extérieur du réseau de l'entreprise : chez soi sans VPN, sur un téléphone, chez un partenaire ?
- Des personnes extérieures y ont-elles accès ?
- L'application fait-elle des choses toute seule, à heure fixe ou après un événement ?
- Quelqu'un gère-t-il les comptes ou les réglages ? C'est un profil à part entière.
- Combien de personnes l'utilisent, à peu près ?
- Qui en est responsable côté métier (nom, direction ou service) ?

## 3. La proposition

Propose **toute** la fiche, dans l'ordre ci-dessous, en mots simples. Chaque partie dit ce qui la rendrait fausse, pour que le métier cherche l'erreur au lieu d'acquiescer. Distingue ce qu'il a dit de ce que tu as déduit : « vous m'avez dit que… », « j'en déduis que… ».

### Identité (`application`)

- `objet` : à quoi sert l'application, en deux ou trois phrases, dans ses mots.
- `code` : tiré du nom, en minuscules avec des tirets (`notes-de-frais`). Il ne change plus ensuite.
- `depot` : l'adresse du dépôt, si le métier la connaît.

### Qui l'utilise (`profils`, `exposition`)

- Un profil par groupe de personnes qui n'a pas les mêmes droits. `population` : `interne` pour des salariés, `externe` pour des personnes extérieures qui ont un compte, `public` pour n'importe qui, sans compte.
- `exposition` : `externe` s'il faut pouvoir s'en servir depuis un réseau que l'entreprise ne maîtrise pas : Internet, ou le réseau d'un partenaire ou d'un client, même par une interconnexion dédiée. Un public sans compte implique toujours `externe`.

### Les informations (`donnees`, `donnees_personnelles`)

- Regroupe par catégorie (« notes de frais », « justificatifs ») plutôt que champ par champ. Pour chacune, `origine` dit d'où elle vient, et `conservation` combien de temps elle est gardée. Une information consultée sans être gardée se note « non stockées ».
- `personnelles` : `oui` si elle porte sur des personnes. L'identité de ceux qui se connectent ne compte pas : toute application la connaît. `sensibles` pour la santé, les opinions politiques, les convictions religieuses, l'appartenance syndicale, l'origine, la vie sexuelle, les données biométriques ou génétiques, les infractions ou les condamnations.
- S'il y en a, `donnees_personnelles` dit de qui il s'agit (salariés, clients, candidats, patients…) et combien de personnes environ.

### Ce qu'on y fait (`fonctions`)

Pour chaque profil, ce qu'il fait ; puis ce que l'application fait seule, avec ce qui la déclenche (`declencheur`). Chaque fonction dit les informations qu'elle lit ou écrit et les systèmes dont elle se sert.

### Les autres outils (`interconnexions`)

- `systeme`, `usage` : lequel, et ce que l'application en fait. Un système dont le nom n'est pas connu se note tel quel : « service d'IA externe (fournisseur à préciser) ».
- `sens`, `donnees` : les informations vont-elles vers lui (`envoie`), en viennent-elles (`recoit`), ou `les_deux` ? Lesquelles ?
- `zone` : `externe` s'il est hors de l'entreprise, ou joint par le réseau d'un partenaire ; sinon `interne`.
- `acces` : `lecture` si l'application ne fait que consulter ; `ecriture` si elle crée, modifie ou supprime quelque chose, ou déclenche une action comme un envoi ou un paiement ; `administration` si elle gère le système lui-même : comptes, droits, réglages. Transmettre une donnée n'est pas écrire : une recherche ou un mot de passe s'envoie aussi pour consulter.

Si le métier ne sait pas, écris `a_verifier`, sans insister : l'équipe DevOps tranchera devant le code. Ne lui demande jamais par quel moyen technique l'application joint un système, ni si ce système est sensible.

Ne compte pas les stockages propres de l'application, ni les services communs à toutes les applications : authentification par le compte de l'entreprise, gestionnaire de secrets, journalisation, supervision.

### Ce qu'elle ne fait pas (`exclusions`)

Une exclusion est une promesse vérifiable : la revue la confrontera au code. Propose celles que le récit rend probables et ne garde que celles que le métier confirme sans hésiter :

- aucune information ne sort de l'entreprise, sauf vers tel système ;
- elle ne prend aucune décision sans action humaine ;
- elle ne supprime ni ne modifie rien dans les autres outils ;
- elle n'envoie rien aux personnes extérieures.

**Ne propose pas ce que la fiche dit déjà.** « Aucun accès depuis Internet » n'apporte rien quand l'exposition est interne, ni « aucune donnée sensible » quand aucune donnée n'est déclarée sensible.

### Ce qui se passerait en cas de problème (`dicp`)

Déduis les quatre niveaux du récit et propose-les tous. **Montre des conséquences, jamais un chiffre seul**, et dis toujours ce qui ferait monter d'un niveau :

> **Si l'application s'arrête** : on peut attendre plusieurs jours, la messagerie reste accessible sans elle.
> *Ce serait plus grave si* quelqu'un attendait une archive à date fixe. Est-ce le cas ?

En cas de doute entre deux niveaux, prends le plus élevé et écris-le dans le motif. Le motif reprend les mots du métier, en 200 caractères au plus.

**Disponibilité — si l'application s'arrête**

| Niveau | Un arrêt est supportable… | Ce serait plus grave si… |
|---|---|---|
| 1 | plusieurs jours | quelqu'un l'utilisait tous les jours, sans autre solution |
| 2 | une journée au plus | une échéance pouvait tomber dans la journée |
| 3 | quelques heures au plus | un arrêt bloquait aussitôt une activité ou des personnes |
| 4 | moins d'une heure | — |

**Intégrité — si une information est fausse, ou modifiée par quelqu'un qui n'en a pas le droit**

| Niveau | Conséquences | Ce serait plus grave si… |
|---|---|---|
| 1 | négligeables : l'erreur se voit et se corrige sans dommage | il fallait la reprendre à la main, ou si personne ne la voyait |
| 2 | limitées : gêne, reprise manuelle | elle changeait un paiement, un droit ou une décision sur quelqu'un |
| 3 | importantes : perte financière, non-conformité, décision erronée sur une personne | elle mettait quelqu'un en danger ou l'entreprise en cause au pénal |
| 4 | graves : sécurité des personnes, perte majeure, mise en cause pénale | — |

**Confidentialité — si tout devenait visible de tous les salariés, ou publié sur Internet**

| Niveau | Les informations sont… | Ce serait plus grave si… |
|---|---|---|
| 1 | publiques : aucune conséquence | quelqu'un, dehors, n'aurait pas dû les voir |
| 2 | à usage interne : leur diffusion hors de l'entreprise gênerait | un collègue n'aurait pas dû les voir non plus |
| 3 | confidentielles : réservées à certaines personnes, avec un préjudice si elles circulent | leur divulgation causait un tort grave ou irréparable |
| 4 | secrètes : leur divulgation causerait un préjudice grave | — |

**Preuve — s'il fallait dire, après coup, qui a fait quoi et quand**

| Niveau | Savoir qui a fait quoi est… | Ce serait plus grave si… |
|---|---|---|
| 1 | inutile | il fallait comprendre une erreur après coup |
| 2 | utile au diagnostic | un auditeur ou un contrôleur pouvait le demander |
| 3 | exigé pour un contrôle : audit interne, commissaire aux comptes, contrôle fiscal | la preuve devait servir devant un juge |
| 4 | exigé avec valeur probante : opposable en justice | — |

## 4. La correction et l'attestation

Le métier corrige partie par partie. Une correction peut en toucher d'autres : une information de plus change les fonctions, les personnes concernées, la confidentialité. Suis-la jusqu'au bout et dis ce qui a changé. Un « oui » donné à tout sans une seule correction mérite une dernière question, sur la partie dont tu es le moins sûr.

## Signes de sous-évaluation

À vérifier avant de proposer, puis par l'équipe DevOps pendant la validation :

- aucune donnée personnelle alors que l'application gère des dossiers, des demandes ou des comptes de personnes autres que ses utilisateurs ;
- une confidentialité de niveau 1 ou 2 pour des informations sur des personnes, des montants, des contrats ou des documents internes ;
- une intégrité de niveau 1 ou 2 pour une application qui calcule des montants, déclenche des paiements ou prend des décisions sur des personnes ;
- des utilisateurs tous salariés alors que l'objet parle de clients, de fournisseurs ou de candidats ;
- une exposition interne alors que l'usage décrit se fait en déplacement, chez des tiers ou depuis le réseau d'un partenaire ;
- une interconnexion en lecture alors que l'usage décrit une modification, un envoi ou une action ;
- une interconnexion interne alors que le système appartient à un partenaire ou à un prestataire ;
- aucune interconnexion pour une application dont l'objet parle d'export, de synchronisation ou de notifications ;
- un motif qui décrit un impact plus fort que le niveau choisi.

## Identifiants

`P01`, `D01`, `F01`, `I01`, `X01`, numérotés dans l'ordre d'apparition. D'une version à l'autre, un identifiant ne change jamais d'élément, et le numéro d'un élément supprimé ne se réutilise pas : la partie technique et la matrice de flux y renvoient.

## Squelette

```yaml
format: raton/qualification/v1
application:
  code: …
  nom: …
  objet: >
    …
  porteur: { nom: …, entite: … }
  depot: …                     # si connu
exposition: interne            # interne | externe
profils:
  - { id: P01, libelle: …, population: interne, effectif: … }   # interne | externe | public
donnees:
  - { id: D01, libelle: …, origine: …, personnelles: oui, conservation: … }   # non | oui | sensibles
donnees_personnelles:          # seulement si une donnée porte sur des personnes
  personnes: [salariés]
  volume: …
fonctions:
  - id: F01
    libelle: …
    profils: [P01]             # ou declencheur: … pour une fonction automatique
    donnees: { lit: [D01], ecrit: [D01] }
    interconnexions: [I01]     # si elle s'en sert
interconnexions:               # liste vide s'il n'y en a aucune
  - id: I01
    systeme: …
    usage: …
    sens: envoie               # recoit | envoie | les_deux
    donnees: [D01]
    zone: interne              # interne | externe | a_verifier
    acces: a_verifier          # lecture | ecriture | administration | a_verifier
exclusions:
  - { id: X01, libelle: … }
dicp:
  disponibilite: { niveau: …, motif: … }
  integrite: { niveau: …, motif: … }
  confidentialite: { niveau: …, motif: … }
  preuve: { niveau: …, motif: … }
# attestation : { par: { nom, entite }, date, redige_sans_le_code: true }, après l'accord explicite du métier
# Le reste de la fiche appartient à l'équipe DevOps.
```
