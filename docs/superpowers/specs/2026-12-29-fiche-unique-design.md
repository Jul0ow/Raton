# Une seule fiche par application

Statut : **validé** le 2026-12-29 (décisions 44 à 51). Rien n'est encore construit.

## Pourquoi

Premiers retours de l'essai :

1. **Raton propose trop peu.** Il pose les questions DICP une à une, même quand il a déjà compris l'usage.
2. **La qualification et l'intention se répètent.** Le métier n'a rien appris de neuf à Raton pendant le second entretien.
3. **L'équipe DevOps valide trop tôt.** On lui demande la nature et la zone d'une connexion avant que quiconque ait lu le code.
4. **La décision sur l'AIPD ne s'écrit nulle part.** Chaque passage repose donc la question.

Les cinq applications de test confirment le deuxième point : chaque « échange » de l'intention y correspond à une seule « interconnexion » de la fiche, et la personne du métier qui signe est la même dans les deux fichiers.

## Ce qu'on veut

- Le métier répond à **un seul entretien** et ne donne jamais deux fois la même information.
- L'équipe DevOps valide **une seule fois**, avec le code décrit sous les yeux.
- Une décision déjà prise reste écrite, et personne ne la redemande.

Ce qui ne doit pas changer :

- l'entretien du métier se fait **sans le code**, sinon comparer le code à l'intention ne prouve plus rien ;
- l'auteur ne peut pas alléger ses propres contrôles ;
- la règle de calcul du palier reste la même : les cinq applications de test gardent leur palier.

Hors du sujet : les exceptions par application, l'identité et les accès, la revue par agents, le registre RGPD.

## Approches étudiées

| | Pour | Contre |
|---|---|---|
| **Un seul document** (choisi le 2026-12-29) | une seule version des faits ; les contrôles de cohérence entre les deux fichiers disparaissent | formats, scripts, skills et applications de test à reprendre |
| Un entretien qui remplit les deux fichiers | peu de changements | l'équipe DevOps relit deux fois la même chose, et les fichiers peuvent diverger |
| Garder deux entretiens, le second prérempli | presque rien à changer | le métier relit encore deux fois |

## Le nouveau parcours

| | Qui | Ce qui se passe | Résultat |
|---|---|---|---|
| 1 | Métier | `/qualification renseigner` : un entretien, sans le code, puis il atteste | fiche attestée, palier **provisoire** |
| 2 | Auteur | `/dat` puis `/matrice-flux` : Raton lit et décrit le code | `technique.yaml` et `flux.yaml` |
| 3 | DevOps | `/qualification valider` : compare la fiche au code décrit, puis tranche | fiche validée, palier **définitif** |
| 4 | DevOps | contrôles automatiques et note, comme aujourd'hui | rapports, note |

La fiche est proposée à l'équipe DevOps dès l'étape 1, par demande de fusion ou par ticket. L'équipe peut ainsi arrêter tout de suite une demande qui n'a pas lieu d'être ; elle ne signe qu'à l'étape 3.

## Décisions

### 44. Un fichier, deux parties bien séparées

Le document garde le nom `qualification.yaml` et passe au format `raton/qualification/v1`. `intention.yaml` disparaît.

| Partie | Sections | Qui l'écrit |
|---|---|---|
| Le besoin | `application`, `exposition`, `profils`, `donnees`, `donnees_personnelles`, `fonctions`, `interconnexions`, `exclusions`, `dicp`, puis `attestation` | le métier |
| Les décisions | `decisions` (interconnexions, AIPD), `exigences`, `validation` | l'équipe DevOps |

**L'équipe DevOps ne modifie pas la partie du métier.** Si une réponse lui paraît fausse, elle demande au métier de la corriger et d'attester à nouveau, ou relève le palier en le justifiant, comme aujourd'hui. Aujourd'hui, elle peut corriger une réponse elle-même : cela ferait dire au métier, dans un document qu'il a signé, ce qu'il n'a pas dit.

### 45. La fiche ne vit que dans le dépôt de l'équipe DevOps

Le `.raton/` de l'application ne contient plus que ce qui décrit le code : `technique.yaml` et `flux.yaml`. Les skills `dat` et `matrice-flux` reçoivent le chemin de la fiche, comme aujourd'hui, et ne la copient pas.

L'intention y gagne une protection. Aujourd'hui, elle est dans le dépôt de l'application, et l'auteur peut la modifier après l'avoir attestée.

### 46. Les doublons disparaissent

| Aujourd'hui | Demain |
|---|---|
| nom, objet et porteur dans les deux fichiers | une fois |
| `utilisateurs` et `profils` | `profils` ; une population `public` s'ajoute à `interne` et `externe` |
| niveau des données personnelles, global et par donnée | par donnée ; le niveau global se déduit du plus élevé |
| `interconnexions` et `echanges` | `interconnexions`, avec le sens et les données qui passent |
| renvois `E01` et `I01` dans la technique et la matrice | `I01` seulement |

### 47. Raton propose d'abord, le métier corrige

1. Le métier raconte l'application avec ses mots.
2. Raton pose les seules questions dont la réponse change vraiment la fiche et qu'il ne peut pas déduire.
3. Il propose **toute la fiche** : profils, fonctions, données et durées, systèmes joints, exclusions, exposition et besoins de sécurité.
4. Le métier corrige, partie par partie, puis relit le rendu complet et atteste.

Pour les besoins de sécurité, Raton montre des conséquences et jamais un chiffre seul :

> **Si l'application s'arrête** : on peut attendre plusieurs jours, la messagerie reste accessible sans elle.
> *Ce serait plus grave si* quelqu'un attendait une archive à date fixe. Est-ce le cas ?

Règles qui évitent le « oui » machinal :

- chaque proposition dit ce qui la rendrait fausse ;
- en cas de doute entre deux niveaux, Raton prend le plus élevé et l'écrit dans le motif ;
- la liste des systèmes joints se passe toujours en revue, famille par famille : c'est là qu'un oubli coûte le plus cher ;
- Raton ne propose pas une exclusion que la fiche dit déjà, comme « aucun accès depuis Internet » pour une exposition interne.

### 48. Ce qui vient du code s'écrit dans la partie technique

Pour chaque service appelé, `technique.yaml` dit en plus :

- `nature` : API, base de données, fichiers, courriel ou autre. Elle **quitte la fiche** : elle n'entre pas dans le calcul du palier et seul le code la donne.
- `acces` : ce que le code fait vraiment, lecture, écriture ou administration.
- `preuves` : les fichiers et lignes qui le montrent.

L'adresse, ou la variable qui la porte, est déjà dans la matrice de flux.

### 49. L'équipe DevOps tranche devant un tableau

Une nouvelle commande, `qualification.py confronter`, met côte à côte ce que dit le métier dans la fiche et ce que l'étape 2 a décrit du code dans `technique.yaml` et `flux.yaml`. Par exemple :

| | Le métier dit | Le code fait | À trancher |
|---|---|---|---|
| I01 Annuaire | consulte ; dans l'entreprise | API, lecture, `DIRECTORY_URL` (`app/directory.py:10`) | sensibilité |
| I02 Service d'IA | ne sait pas ; hors de l'entreprise | API, écriture, `AI_ENDPOINT` (`app/ai.py:15`) | droits, sensibilité |
| — | *rien* | API, écriture, `sentry.io` (`app/main.py:16`) | **système absent de la fiche** |

Ici, le métier n'a pas cité Sentry, mais la description du code le déclare : le tableau montre la différence.

L'équipe DevOps remplit ensuite `decisions.interconnexions` : zone, droits accordés et sensibilité du système.

- **Un écart ne s'efface pas en ajustant la fiche au code.** Un code qui écrit là où l'équipe n'accorde que la lecture reste un écart, tant que le code ou la décision n'a pas changé.
- Un motif est obligatoire quand la décision s'écarte de ce qu'a dit le métier.
- Un système que seul le code connaît revient au métier. La question est « en avez-vous besoin ? », pas « le code l'utilise-t-il ? » : si oui, il l'ajoute à la fiche et atteste à nouveau ; sinon, il le fait retirer du code.
- Le skill ne lit que ce tableau, jamais le code ni les fichiers de l'auteur : un dépôt peut contenir des instructions écrites pour faire baisser la qualification.
- Le palier se calcule sur les décisions. Tant qu'elles manquent, ce qui est inconnu compte au plus haut, comme aujourd'hui.

### 50. La décision sur l'AIPD s'écrit dans la fiche

`decisions.aipd` contient :

- la décision : `requise`, `non_requise` ou `en_attente` ;
- qui l'a prise ou doit la prendre, la date et le motif ;
- la référence du document, s'il existe ;
- les données examinées et leur niveau à ce moment-là.

Le rappel n'apparaît que dans trois cas : des données sensibles sans décision, une analyse requise dont le document n'est pas indiqué, ou une donnée personnelle ajoutée ou devenue sensible depuis la décision. `en_attente` affiche « demandée le … à … » et ne repose pas la question. Rien de tout cela ne bloque la validation, comme aujourd'hui.

Les skills lisent cette décision et ne redemandent pas ce qu'elle dit. Raton ne décide jamais lui-même si une analyse est requise.

### 51. Pas de compatibilité avec les anciens fichiers

Les formats de la fiche, de la partie technique et de la matrice de flux passent à `v1`. Devant un fichier `v0`, les scripts s'arrêtent avec un message qui dit quoi relancer. `/qualification renseigner` reprend le contenu d'une ancienne fiche et d'une ancienne intention : le métier relit et atteste, sans refaire l'entretien.

L'essai en cours continue avec la version déjà installée, à condition de ne mettre à jour ni le plugin ni l'image avant la fin.

## Exemple

`notes-de-frais`, abrégé. Aujourd'hui, ces informations occupent deux fichiers.

```yaml
format: raton/qualification/v1

# --- Le besoin : le métier, sans le code ---
application:
  code: notes-de-frais
  nom: Notes de frais
  objet: Les salariés déposent leurs notes, leur manager les valide, la comptabilité les exporte.
  porteur: { nom: Marie Durand, entite: Direction financière }
exposition: interne
profils:
  - { id: P01, libelle: Salarié, population: interne, effectif: 2000 }
donnees:
  - { id: D02, libelle: Justificatifs, origine: déposés par P01, personnelles: oui, conservation: 10 ans }
donnees_personnelles: { personnes: [salariés], volume: 2000 }
fonctions:
  - { id: F01, libelle: Déposer une note, profils: [P01], donnees: { ecrit: [D02] }, interconnexions: [I02] }
interconnexions:
  - id: I02
    systeme: Service d'IA externe (fournisseur à préciser)
    usage: lire le montant et la date sur les justificatifs
    sens: les_deux
    donnees: [D02]
    zone: externe              # interne | externe | a_verifier
    acces: a_verifier          # lecture | ecriture | administration | a_verifier
exclusions:
  - { id: X01, libelle: "Aucune donnée ne sort de l'entreprise, sauf les justificatifs envoyés à I02" }
dicp:
  disponibilite: { niveau: 2, motif: un arrêt d'une journée retarde les remboursements }
  # integrite, confidentialite, preuve
attestation:
  par: { nom: Marie Durand, entite: Direction financière }
  date: 2026-11-08
  redige_sans_le_code: true

# --- Les décisions : l'équipe DevOps, devant le code décrit ---
decisions:
  interconnexions:
    - { id: I02, zone: externe, acces: ecriture, sensible: non }
  aipd:
    decision: non_requise
    par: { nom: Anne Morel, entite: DPO }
    date: 2026-11-09
    motif: pas de donnée sensible, salariés informés
    donnees: { D02: oui }
exigences: { palier: 3, controles: [ … ] }
validation:
  version: 1
  valide_par: { nom: Paul Lefèvre, entite: DevOps }
  date: 2026-11-09
```

## Ce qui change dans Raton

| Partie | Changement |
|---|---|
| Formats | fiche, technique et matrice en `v1` ; `intention.schema.json` supprimé ; un constat peut citer `qualification.yaml` |
| `qualification.py` | cohérence de la fiche complète, `confronter`, rappels de l'AIPD ; les recoupements avec l'intention disparaissent |
| `dossier.py`, `flux.py` | lisent la fiche au lieu de l'intention |
| `controles.py`, `note.py` | seulement un message clair devant une ancienne fiche ; ni le calcul de la note ni les variables GitLab ne changent |
| Skill `qualification` | un seul entretien ; une validation qui part du tableau |
| Skill `dat` | plus que la partie technique |
| Skill `matrice-flux` | demande une fiche **attestée**, et non plus validée |
| Applications de test | les cinq fiches converties, avec le même palier et les mêmes constats attendus ; `reservation-salles`, construite par un script, change de numéros de commit |
| Documentation | formats, architecture, README, guide de l'essai, feuille de route |

## Comment on saura que c'est bon

- Les cinq applications de test gardent leur palier, leurs constats et leur note.
- Un test refuse une fiche validée dont une décision manque, dont un écart au métier n'a pas de motif, ou que le métier n'a pas attestée.
- `confronter` signale un service décrit dans la partie technique et absent de la fiche, un droit du code qui dépasse le droit accordé, et une interconnexion que le code n'utilise pas.
- Chaque commande citée par les skills s'exécute, comme aujourd'hui.
- L'essai réel : le métier n'a répondu qu'une fois à chaque question, et l'équipe DevOps a pu trancher sans ouvrir le code elle-même.

## Limites

- **Le tableau compare deux déclarations ; il ne lit pas le code.** Il montre ce que l'une dit et que l'autre ne dit pas, jamais ce qui manque aux deux :

  | Sentry est dans le code, et… | Le tableau |
  |---|---|
  | la description du code le déclare, le métier ne l'a pas cité (l'exemple de la décision 49) | le montre |
  | ni la description du code ni le métier n'en parlent (l'application de test `notes-de-frais`) | ne montre rien |

  Le deuxième cas arrive si l'IA qui décrit le code le manque, ou si l'auteur le retire de la description. Le trouver revient à la revue par agents, qui reste à construire et relira le code sans partir de cette description. Sa lecture pourra alors alimenter le même tableau.
- **Le code ne dit pas toujours où il se connecte.** Il ne donne parfois qu'un nom de variable : l'équipe DevOps, qui connaît la valeur, tranche.
- **Rien ne prouve que l'entretien s'est fait sans le code.** Comme aujourd'hui, seule l'attestation du métier en répond.
- **Raton ne voit pas une fiche modifiée après l'attestation.** L'historique git du dépôt de l'équipe DevOps, lui, le montre.
- **Raton ne vérifie pas les identités.** N'importe qui peut écrire `decisions` dans un brouillon ; seul compte ce que l'équipe DevOps fait entrer dans son dépôt.

## Laissé à la construction

- Le texte exact des questions, tant que les règles de la décision 47 sont tenues.
- La mise en forme du tableau de `confronter`.
- L'ordre des étapes de construction, à condition que tous les tests passent à chacune.
