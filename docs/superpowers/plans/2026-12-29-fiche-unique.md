# Fiche unique : plan de construction

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objectif :** une seule fiche par application, remplie en un entretien par le métier, puis validée une seule fois par l'équipe DevOps devant un tableau qui la compare à la description du code.

**Architecture :** `qualification.yaml` (`v1`) absorbe `intention.yaml`. `qualification.py` porte ses règles, son palier et son rendu ; `flux.py` et `dossier.py` la lisent à la place de l'intention ; un nouveau module, `confrontation.py`, produit le tableau. Les formats changent l'un après l'autre, et la suite passe après chaque tâche.

**Pile technique :** Python 3.10 ou plus et ses dépendances actuelles (PyYAML, jsonschema). Aucune nouvelle dépendance, aucun outil à télécharger.

**Spécification :** [2026-12-29-fiche-unique-design.md](../specs/2026-12-29-fiche-unique-design.md) (décisions 44 à 51).

## Contraintes globales

- La règle de calcul du palier ne change pas. Paliers attendus : `annuaire-fournisseurs` 2, `notes-de-frais` 3, `planning-conges` 3, `reservation-salles` 2, `reservation-vehicules` 2.
- Formats : `raton/qualification/v1`, `raton/technique/v1`, `raton/flux/v1`. Les autres restent en `v0`. `raton/intention/v0` disparaît.
- L'option qui donne la fiche s'appelle `--fiche` dans tous les scripts ; `--qualification` et `--intention` disparaissent.
- Tout texte de l'auteur ou du métier passe par `md_inerte` avant d'être affiché.
- Aucun script n'exécute ni n'ouvre un fichier du code de l'application.
- Raton ne dit jamais si une AIPD est requise.
- Textes en français, noms du code en français, comme le reste du dépôt.
- La suite complète passe à la fin de chaque tâche (1080 tests au départ). Chaque commit se termine par les lignes d'attribution de la session, sans identifiant de modèle.
- Rien n'est modifié dans ZimbraArchivage. Pas de pull request sans demande.

## Review Focus

1. Le métier corrige sa partie et atteste à nouveau, mais l'ancienne validation reste en place : la fiche doit être refusée. Tâche 1, `test_attestation_plus_recente_que_la_validation`.
2. L'auteur laisse dans son dépôt un `.raton/qualification.yaml` à lui, plus indulgent : il est ignoré et signalé, et un constat ne peut pas le citer. Tâche 4, `test_fiche_dans_le_depot_de_l_application`.
3. Un texte de l'auteur contient `|`, un lien ou un saut de ligne pour fabriquer une ligne du tableau : il reste inerte. Tâche 5, `test_textes_inertes`.
4. Un même système est joint par deux services du code, ou un service passe par deux interconnexions : aucune ligne perdue ni répétée. Tâche 5, `test_plusieurs_services_pour_un_systeme`.
5. Une donnée citée par la décision AIPD a disparu de la fiche : un avertissement, pas un plantage. Tâche 2, `test_donnee_disparue`.

---

### Task 1: La fiche complète

**Fichiers :** `plugin/schemas/qualification.schema.json`, `plugin/scripts/qualification.py`, `plugin/scripts/raton_formats.py`, `plugin/scripts/flux.py` (format lu), `corpus/*/qualification.yaml`, l'exemple de `docs/formats/qualification.md`, les commandes des skills qui citent `--intention` ; tests `test_qualification.py`, `test_corpus.py`, `test_flux.py`, `test_note.py`, `test_controles.py`.

**Format.** `profils`, `donnees`, `fonctions` et `exclusions` reprennent les définitions de l'intention, avec deux changements : `population` accepte `public` ; `fonctions[].echanges` devient `interconnexions`. Le reste :

| Section | Champs |
|---|---|
| `interconnexions[]` | `id`, `systeme`, `usage`, `sens` (`recoit`, `envoie`, `les_deux`), `donnees` (au moins une), `zone` (`interne`, `externe`, `a_verifier`), `acces` (`lecture`, `ecriture`, `administration`, `a_verifier`) ; tous obligatoires |
| `donnees_personnelles` | `personnes`, `volume` ; plus de `niveau` |
| `attestation` | `par` (nom, entité), `date`, `redige_sans_le_code: true` |
| `decisions.interconnexions[]` | `id`, `zone`, `acces`, `sensible` (`oui`, `non`), sans `a_verifier` ; `motif` facultatif |
| `validation` | `version`, `valide_par`, `date` ; exige `exigences` et `attestation` |

**Interfaces produites :**

- `FORMAT = "raton/qualification/v1"`
- `niveau_personnel(fiche) -> str` : le plus élevé des `donnees[].personnelles`
- `retenue(fiche, i) -> dict` : `zone`, `acces`, `sensible` de la décision ; à défaut, les réponses du métier et `sensible: a_verifier`
- `calculer(fiche) -> Calcul`, `valider_document(fiche) -> (erreurs, avertissements)`, `rendre(fiche) -> str`
- `raton_formats.ANCIENS_FORMATS: dict[str, str]` : ancien format → quoi relancer, cité par `erreurs_schema`

**Règles** (erreurs, sauf mention contraire) :

- références internes, doublons et éléments inutilisés, repris de `coherence_intention` ;
- `donnees_personnelles` présent si et seulement si une donnée est `oui` ou `sensibles` ;
- un profil `public` suppose `exposition: externe` ;
- l'application envoie des données par une interconnexion dont l'accès retenu est `lecture` ;
- une décision vise une interconnexion inconnue, ou figure deux fois ;
- une décision change la `zone` ou l'`acces` donnés par le métier sans `motif` ; aucun motif n'est exigé là où il avait répondu `a_verifier` ;
- fiche validée : une interconnexion sans décision ; `validation.date` antérieure à `attestation.date` ; valideur identique à `attestation.par` ou au porteur ;
- brouillon (avertissements) : pas d'attestation, décisions manquantes, `decisions` ou `exigences` écrites avant la validation (« à confirmer par l'équipe DevOps »).

- [ ] **Étape 1 : écrire les tests qui échouent.** Convertir les cinq fiches du corpus en fusionnant leur intention (`E0x` → `I0x`, mêmes identifiants ailleurs, `attestation` = signataire et date de l'intention). Reprendre les tests existants sur la nouvelle forme, puis ajouter :

```python
PALIERS = {"annuaire-fournisseurs": 2, "notes-de-frais": 3, "planning-conges": 3, "reservation-salles": 2, "reservation-vehicules": 2}

def test_paliers_du_corpus_inchanges(self):          # et chaque critère : même valeur, même palier qu'en v0
def test_decision_remplace_la_reponse_du_metier(self):   # métier a_verifier, décision lecture/interne/non → palier 1
def test_sans_decision_compte_au_plus_haut(self):        # → palier 3 et cause externe
def test_decision_contraire_exige_un_motif(self):
def test_decision_sur_une_reponse_inconnue_sans_motif(self):
def test_interconnexion_sans_decision_refusee_si_validee(self):  # « decisions » absent compris
def test_attestation_plus_recente_que_la_validation(self):
def test_validation_sans_attestation_refusee(self):
def test_donnees_personnelles_ssi_une_donnee_l_est(self):
def test_ancien_format(self):    # v0 → « … n'est plus lu : relancer le skill qualification … »
```

- [ ] **Étape 2 : les voir échouer.** `python3 -m unittest tests.test_qualification`. Attendu : échecs sur le format `v1` inconnu.
- [ ] **Étape 3 : écrire le schéma et `qualification.py`.** `recoupements` et `charger_intention` disparaissent. Le rendu réunit les deux anciens, dans l'ordre : usage, profils, données, fonctions, systèmes joints, exclusions, besoins de sécurité, palier, contrôles, signatures ; il commence par « Brouillon, non attesté par le métier » ou « Non validé par l'équipe DevOps » selon l'état.
- [ ] **Étape 4 : suite complète, puis commit** « La fiche de qualification absorbe l'intention ».

### Task 2: La décision sur l'AIPD

**Fichiers :** `qualification.schema.json`, `qualification.py`, `tests/test_qualification.py`.

**Format** de `decisions.aipd` : `decision` (`requise`, `non_requise`, `en_attente`), `par`, `date`, `motif`, `donnees` (identifiant → `oui` ou `sensibles`, au moins un) ; `reference` facultative.

**Interface produite :** `rappels_aipd(fiche) -> list[str]`, ajoutés aux avertissements de `valider_document` et au rendu.

| Cas | Rappel |
|---|---|
| données sensibles, pas de décision | « AIPD : données sensibles, aucune décision notée ; à demander au DPO » |
| `requise` sans `reference` | « AIPD requise : document non indiqué » |
| `en_attente` | « AIPD : décision demandée le {date} à {nom} » |
| donnée absente de `aipd.donnees`, ou passée de `oui` à `sensibles` | « AIPD : décision du {date} à revoir, {ids} ajoutées ou devenues sensibles » |
| identifiant de `aipd.donnees` absent de la fiche | « AIPD : {ids} citées par la décision, absentes de la fiche » |
| décision qui couvre tout | rien |

- [ ] **Étape 1 : un test par ligne du tableau**, plus `test_donnee_disparue`, `test_donnees_personnelles_sans_decision_sans_rappel` (niveau `oui`) et `test_rappel_ne_bloque_pas_la_validation`. Les voir échouer.
- [ ] **Étape 2 : écrire. Étape 3 : suite complète, commit** « Note la décision sur l'AIPD dans la fiche ».

### Task 3: La matrice de flux sans « échange »

**Fichiers :** `flux.schema.json`, `flux.py`, `dossier.py` (son appel à `flux.valider_document`), les cinq `flux.yaml` (dont `corpus/reservation-salles/construire.py`), les exemples de `docs/formats/flux.md`, `matrice-flux/references/recherche.md`, commandes des skills ; tests `test_flux.py`, `test_corpus.py`.

**Interfaces produites :** `FORMAT = "raton/flux/v1"` ; `references(doc, technique=None, fiche=None)`, `valider_document(doc, technique=None, fiche=None)`, `ecarts(doc, technique=None, fiche=None)`. Options `--dossier REP` et `--fiche FICHE`.

- Le champ `echanges` et les écarts `flux_sans_echange`, `echange_sans_flux` et `interconnexion_hors_echange` disparaissent. `flux_sans_interconnexion` et `interconnexion_sans_flux` couvrent les deux premiers.
- Le SHA du dernier commit de `reservation-salles` change : le reporter dans `SHA_ATTENDUS`. Les commits cités par le corrigé ne bougent pas.

- [ ] **Étape 1 : tests**, dont `test_champ_echanges_refuse`, `test_flux_sentry_sans_interconnexion` et `test_ancien_format`. Les voir échouer.
- [ ] **Étape 2 : écrire. Étape 3 : suite complète, commit** « La matrice de flux renvoie à la seule fiche ».

### Task 4: La partie technique dit ce que le code fait, et l'intention disparaît

**Fichiers :** `technique.schema.json`, `constat.schema.json`, `dossier.py`, `constats.py`, `controles.py` (`_technique`), `raton_formats.py`, les cinq `technique.yaml` ; supprimer `intention.schema.json` et les `intention.yaml` ; `attendu.yaml` de `notes-de-frais` ; exemples de `docs/formats/dat.md` et `constats.md` ; `dat/references/technique.md` ; commandes des skills ; tests `test_dossier.py`, `test_constats.py`, `test_corpus.py`, `test_palier_kubernetes.py`.

**Format** de `services_tiers[]` : `echanges` devient `interconnexions` ; s'ajoutent `nature` (`api`, `base_de_donnees`, `fichiers`, `courriel`, `autre`), `acces` (`lecture`, `ecriture`, `administration`) et `preuves` (1 à 20 `{ fichier, ligne }`, `fichier` suivant la définition `chemin` des constats). Facultatifs dans le schéma, exigés par `manques_auteur`.

**Interfaces produites :**

- `dossier.FORMAT_TECHNIQUE = "raton/technique/v1"`
- `valider_document(doc, fiche=None, technique=None)`, `valider_chemin(chemin, fiche=None)`, `ecarts(fiche, technique)`, `rendre_technique(doc, fiche=None)`
- `dossier.py valider .raton --fiche FICHE`, `ecarts .raton --fiche FICHE`, `rendre .raton/technique.yaml [--fiche FICHE]`
- écarts : `service_sans_interconnexion`, `interconnexion_sans_service`, `acces_depasse` (l'accès du code est supérieur à l'accès retenu et connu), et les actuels `fonction_non_realisee`, `donnee_non_prevue`, `role_sans_profil`, `profil_sans_role`
- `constats.py verifier RAPPORT --depot DEPOT [--fiche FICHE]` ; `preuve_dossier.fichier` suit `^(qualification|\.raton/(technique|flux))\.yaml$`. Sans `--fiche`, une preuve sur la fiche est « non vérifiable ».

- [ ] **Étape 1 : tests**, dont :

```python
def test_acces_du_code_superieur_a_la_decision(self):      # décision lecture, code écriture → acces_depasse
def test_acces_inconnu_sans_ecart(self):                   # a_verifier sans décision → pas d'écart
def test_nature_acces_preuves_exiges_de_l_auteur(self):
def test_aveugle_sans_acces_accepte(self):
def test_fiche_dans_le_depot_de_l_application(self):       # .raton/qualification.yaml ou intention.yaml : avertissement, contenu ignoré ; constat qui le cite refusé
def test_preuve_sur_la_fiche(self):                        # X01 vérifiée avec --fiche, X09 réfutée, non vérifiable sans
```

- [ ] **Étape 2 : les voir échouer. Étape 3 : écrire.** `controles.py` garde `None` pour une technique invalide, et dit « ancien format » quand c'est le cas.
- [ ] **Étape 4 : suite complète, commit** « La partie technique décrit les accès, l'intention disparaît ». Vérifier : `grep -rn "intention.yaml\|raton/intention" plugin ci templates corpus tests` ne trouve que le message sur les anciens formats et son test.

### Task 5: Le tableau de l'équipe DevOps

**Fichiers :** créer `plugin/scripts/confrontation.py` et `tests/test_confrontation.py` ; `qualification.py` (sous-commande `confronter`).

**Interfaces :** `confronter(fiche, technique, matrice) -> Confrontation` (`lignes`, `ecarts`) et `rendre(confrontation, fiche, technique) -> str`. Commande : `qualification.py confronter FICHE --dossier .raton`. Code de sortie 0 même s'il y a des écarts, 2 si un fichier manque, n'est pas valide ou décrit un autre commit que la matrice.

- Colonnes : système, « Le métier dit », « Le code fait », « À trancher ». Une ligne par interconnexion, dans l'ordre de la fiche, puis une par service ou système du code sans interconnexion.
- « Le code fait » réunit les services qui citent l'interconnexion : nature, accès le plus élevé, adresse ou variable tirée de la matrice, cinq preuves au plus, puis « et N autres ».
- « À trancher » liste ce qui n'a pas encore de décision ; après la décision, il montre la valeur retenue.
- Sous le tableau, les écarts de `dossier.py` et de `flux.py` utiles à la décision : `acces_depasse`, `donnee_non_prevue`, `interconnexion_sans_service`, `exposition_sous_evaluee`, puis les rappels de l'AIPD.
- Le rendu se termine par la limite : « Ce tableau compare deux déclarations ; il ne montre pas ce que ni l'une ni l'autre ne dit. »

- [ ] **Étape 1 : tests**, dont :

```python
def test_sentry_declare_apparait(self):            # partie technique de docs/formats/dat.md (T04) → « absent de la fiche »
def test_sentry_omis_n_apparait_pas(self):         # corpus tel quel : fixe la limite annoncée
def test_reste_a_trancher(self):                   # sans décision : zone, droits, sensibilité ; avec : rien
def test_ecart_reste_apres_une_decision(self):     # décision lecture, code écriture : l'écart demeure
def test_plusieurs_services_pour_un_systeme(self)
def test_textes_inertes(self)
def test_fichier_manquant(self):                   # code 2, message qui nomme le skill à lancer
```

- [ ] **Étape 2 : les voir échouer. Étape 3 : écrire. Étape 4 : suite complète, commit** « Confronte la fiche au code décrit ».

### Task 6: Les skills

**Fichiers :** `qualification/SKILL.md` ; `qualification/references/questions.md` remplacé par `references/entretien.md` ; `dat/SKILL.md` ; supprimer `dat/references/intention.md` ; `matrice-flux/SKILL.md` ; `tests/test_skills.py`.

- **`qualification`, phase renseigner** : les quatre étapes et les règles de la décision 47. Conserver la passe explicite sur les familles de systèmes, l'échelle DICP et les signes de sous-évaluation. Une ancienne fiche ou une ancienne intention sert de point de départ : tout est relu et attesté, rien n'est redemandé.
- **`qualification`, phase valider** : `valider`, puis `confronter`, puis les décisions une par une, l'AIPD, les exigences et la validation. Le skill ne lit que les sorties du script. Il ne modifie jamais la partie du métier, et repart des décisions du dépôt de l'équipe DevOps, jamais de celles qu'apporte un brouillon.
- **`dat`** : la partie technique seulement ; demande une fiche attestée. **`matrice-flux`** : de même.
- **Les trois** : ne pas redemander ce que la fiche dit déjà, dont l'AIPD.

- [ ] **Étape 1 : tests**, dont `test_squelette_de_la_fiche` (le squelette de `entretien.md` contient toutes les sections du métier et aucune de l'équipe DevOps) et `test_un_seul_entretien` (aucun skill ne parle d'une phase intention). Les voir échouer.
- [ ] **Étape 2 : écrire. Étape 3 : suite complète** (chaque commande citée s'exécute), **commit** « Un seul entretien, une seule validation ».

### Task 7: Documentation et relecture

**Fichiers :** `docs/formats/{qualification,dat,flux,constats,note}.md`, `docs/architecture.md` (parcours et schémas), `docs/controles.md`, `plugin/references/constats.md`, `docs/essai-zimbra-archivage.md` (étape 1), `docs/feuille-de-route.md`, `README.md`.

- [ ] **Étape 1 : mettre à jour**, avec les limites de la spécification. Le guide dit comment reprendre un essai commencé avec les anciens fichiers.
- [ ] **Étape 2 : vérifier les liens**, puis `grep -rni "échange\|intention" docs plugin README.md` et relire chaque mention : « intention » ne désigne plus que ce que veut le métier, jamais un fichier.
- [ ] **Étape 3 : dérouler le parcours complet** sur une copie jetable de `reservation-vehicules` : brouillon, attestation, description du code, tableau, décisions, validation, note.
- [ ] **Étape 4 : relire toute la branche** contre la spécification et le « Review Focus ». Corriger, suite complète, GitHub Actions vert, commit.

## Ce que ce plan ne prouve pas

Les tests vérifient les formats, les scripts et les commandes que citent les skills. Ils ne disent pas si l'entretien est agréable, ni si un modèle suit bien les consignes : seul votre essai le dira.
