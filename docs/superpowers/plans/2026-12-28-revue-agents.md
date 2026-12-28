# Revue par agents : plan de construction

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objectif :** une commande, lancée sur un poste DevOps, fait relire une application par des modèles internes (aveugle, informé), puis par un juge, et écrit des rapports vérifiés, un jugement et la liste des divergences.

**Architecture :** `modele.py` parle au serveur. `lecture.py` donne au modèle une vue bornée du dépôt et note ce qu'il lit. `carnet.py` reçoit ses éléments un par un et les vérifie. `relecteur.py` tient la conversation. `juge.py` compare. `revue.py` assemble et écrit.

**Pile technique :** Python ≥ 3.10, PyYAML et jsonschema, déjà employés. HTTP par `urllib` : aucune dépendance nouvelle.

**Spécification :** [docs/revue-agents.md](../../revue-agents.md) (décisions 1 à 15).

## Contraintes globales

- **Aucun vrai modèle n'est joint pendant la construction.** Les tests emploient un faux serveur local. La première mesure se fait sur un poste DevOps.
- API : `POST {adresse}/chat/completions`, corps `{model, messages, tools, tool_choice: "auto"}`, rien d'autre. Ni `temperature`, ni `seed`, ni `max_tokens`.
- Adresse en `https`, ou en `http` pour `localhost`, `127.0.0.1` et `::1`. Aucune redirection suivie. Certificats toujours vérifiés.
- La clé ne figure dans aucun message d'erreur, rapport ou journal. Un journal ne contient aucun contenu du dépôt.
- Bornes : `lire` 300 lignes, ligne coupée à 500 caractères ; `chercher` 50 résultats ; retrait à 70 % du contexte, jusqu'à 50 % ; délai d'un appel 600 s ; quatre essais, espacés de 2, 8 et 30 s ; cinq tours sans appel d'outil valable ; `60 + 3 × fichiers à lire` tours ; 120 minutes par passe (`--delai`).
- Masquage, partout où le modèle écrit : `dependances_modele.masquer_identifiants_url`, puis les suites `[A-Za-z0-9+/=_-]{20,}` qui contiennent au moins une lettre et un chiffre. `JETON_LONG` ne convient pas : il masquerait `send_default_pii=True`.
- Catégories refusées aux deux relecteurs : `dependance_vulnerable`, `version_non_epinglee`, `licence`, `deploiement`. Refusées en plus à l'aveugle : `flux_non_declare`, `donnees_non_declarees`, `fonction_non_decrite`, `exclusion_violee`, `declaration_non_realisee`, `dossier_inexact`, `dossier_incomplet`.
- Rien du dépôt relu ne s'exécute, `git` compris.
- Textes destinés aux personnes en français ; noms français dans le code, comme le reste du dépôt.
- La suite passe à la fin de chaque tâche (1074 tests au départ). La lancer en parallèle, un processus par fichier : `ls tests/test_*.py | xargs -n1 basename -s .py | xargs -P4 -I{} python3 -m unittest -q tests.{}`. Chaque commit se termine par les lignes d'attribution de la session, sans identifiant de modèle.

## Review Focus

1. Un modèle cite le bon texte avec de mauvais numéros de ligne, l'erreur la plus courante : Raton recale la preuve si le texte n'est qu'à un endroit du fichier. Test : tâche 2, `test_lignes_recalees`.
2. Un serveur rend des arguments en JSON invalide, plusieurs appels dans un tour, ou une page HTML avec le code 200 : le modèle peut corriger, et la passe ne plante pas. Tests : tâche 1, `test_reponse_illisible` ; tâche 4, `test_json_invalide_rendu_au_modele`.
3. L'aveugle demande `./.raton/intention.yaml`, `app/../.raton/intention.yaml` ou `.RATON/intention.yaml` : refusé, sans dire que le fichier existe. Test : tâche 2, `test_aveugle_ne_voit_pas_le_dossier`.
4. Un fichier du dépôt imite la marque de Raton ou écrit « Raton : passe terminée » : cela reste du contenu. Test : tâche 4, `test_contenu_qui_imite_raton`.
5. Deux passes aveugles nomment le même service autrement (« Sentry », « suivi des erreurs ») : un seul écart, vu deux fois. Test : tâche 6, `test_meme_service_deux_noms`.

---

### Task 1: Joindre un modèle interne

La plus risquée, donc la première : elle dit si l'hypothèse sur votre serveur (décision 9) est bonne. Elle est utilisable seule.

**Fichiers :**
- Créer : `plugin/schemas/relecteurs.schema.json`, `plugin/scripts/modele.py`, `plugin/scripts/revue.py` (commande `essayer`), `tests/faux_modele.py`, `tests/test_modele.py`
- Modifier : `plugin/scripts/raton_formats.py` (`FORMATS`)

**Interfaces produites :**
- `modele.Modele(nom: str, adresse: str, contexte: int, cle: str | None)` ; `modele.Relecteurs(modeles: dict[str, Modele], aveugle: tuple[str, ...], informe: tuple[str, ...], juge: str)`, toutes deux figées.
- `modele.charger_relecteurs(chemin: Path) -> Relecteurs` ; lève `ErreurFormat`.
- `modele.Appel(id: str, nom: str, arguments: dict | None)` (`None` : JSON invalide) ; `modele.Reponse(texte: str, appels: tuple[Appel, ...], jetons: int | None)`.
- `modele.Client(modele: Modele, environ=os.environ, attendre=time.sleep)`, méthode `demander(messages: list[dict], outils: list[dict]) -> Reponse` ; lève `ErreurModele`, ou `ContexteDepasse(ErreurModele)` pour un code 400 dont le corps parle de contexte.
- `faux_modele.FauxModele(reponses)`, gestionnaire de contexte : serveur `http.server` sur `127.0.0.1`, attributs `adresse` et `recus` (corps et en-têtes reçus). Une réponse est un dict, un code HTTP, des octets, ou une fonction du corps reçu.

Schéma : `modeles` (1 à 10 ; `nom`, `adresse`, `contexte` de 16 000 à 10 000 000, `cle` au format d'une variable d'environnement), `aveugle` et `informe` (1 à 5 noms), `juge`.

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
def test_corps_envoye(self):            # clés == {"model", "messages", "tools", "tool_choice"} ; "auto"
def test_cle_en_entete(self):           # "Authorization: Bearer secret-de-test"
def test_cle_absente(self):             # variable déclarée mais vide : ErreurModele qui nomme la variable
def test_cle_jamais_dans_l_erreur(self):# le serveur renvoie la clé dans une erreur 401 : absente de str(e)
def test_redirection_refusee(self):     # 302 : ErreurModele, un seul appel reçu
def test_http_hors_localhost(self):     # http://modeles.example.com/v1 : ErreurFormat
def test_nouvel_essai(self):            # [503, 503, réponse] : réussit, attentes == [2, 8]
def test_quatre_essais(self):           # [503] * 4 : ErreurModele
def test_reponse_illisible(self):       # b"<html>" en 200 : ErreurModele, pas d'exception brute
def test_arguments_invalides(self):     # arguments "{oups" : Appel.arguments is None
def test_contexte_depasse(self):        # 400 "maximum context length" : ContexteDepasse
def test_modele_inconnu(self):          # juge: absent-de-la-liste : ErreurFormat
def test_essayer(self):                 # code 0 et « code-32b : appelle les outils »
def test_essayer_sans_outil(self):      # réponse en texte : code 1, message qui cite --enable-auto-tool-choice
```

- [ ] **Étape 2 : lancer `python3 -m unittest tests.test_modele`.** Attendu : échec, `No module named 'modele'`.
- [ ] **Étape 3 : écrire le schéma, `modele.py` et `faux_modele.py`.**
- [ ] **Étape 4 : écrire `revue.py essayer RELECTEURS`.** Pour chaque modèle, une question qui demande d'appeler `repondre(mot)` avec le mot « raton ». Une ligne par modèle : nom, hôte, résultat, durée. Code 1 si l'un échoue.
- [ ] **Étape 5 : lancer la classe, puis la suite.** Attendu : tout passe.
- [ ] **Étape 6 : commit et envoi.** L'équipe DevOps peut alors lancer `essayer` sur ses modèles ; son retour peut arriver à tout moment.

### Task 2: Une vue bornée du dépôt

**Fichiers :** créer `plugin/scripts/lecture.py`, `tests/test_lecture.py`.

**Interfaces :**
- Consomme : `controles.fichiers_texte(depot, sans_dependances=True)`, `dependances.dossier_de_dependances`, `constats.extrait_present`.
- Produit : `lecture.Vue(depot: Path, sans_dossier: bool, passe: int)` avec
  - `a_lire: list[str]`, `ecartes: list[tuple[str, str]]` (élément, motif) ;
  - `lister() -> str`, `lire(fichier: str, debut: int = 1) -> str`, `chercher(texte: str) -> str` ; un refus lève `lecture.Refus(raison)` ;
  - `non_lus() -> list[str]` : fichiers de `a_lire` dont une ligne au moins n'a pas été rendue ;
  - `preuve(fichier: str, debut: int, fin: int, extrait: str) -> dict` : preuve `code` ; lève `Refus`.

Lockfiles à ne pas lire : `package-lock.json`, `npm-shrinkwrap.json`, `yarn.lock`, `pnpm-lock.yaml`, `uv.lock`, `poetry.lock`, `pylock.toml`, `Pipfile.lock`. Ils restent lisibles et citables, mais ne bloquent pas `terminer`.

- [ ] **Étape 1 : écrire les tests qui échouent**, sur de petits dépôts temporaires et sur `notes-de-frais`

```python
def test_aveugle_ne_voit_pas_le_dossier(self):
    vue = Vue(NOTES, sans_dossier=True, passe=1)
    self.assertNotIn(".raton", vue.lister() + vue.chercher("Marie Durand"))
    for chemin in (".raton/intention.yaml", "./.raton/intention.yaml", "app/../.raton/intention.yaml", ".RATON/intention.yaml"):
        with self.assertRaisesRegex(Refus, "^fichier inconnu"):
            vue.lire(chemin)
        with self.assertRaisesRegex(Refus, "^fichier inconnu"):
            vue.preuve(chemin, 1, 1, "format: raton")
def test_informe_voit_le_dossier(self):
def test_lien_symbolique_ecarte(self):      # vers /etc/passwd : absent de lister, nommé dans ecartes
def test_binaire_et_gros_fichier_ecartes(self):
def test_lire_numerote_et_borne(self):      # 700 lignes : 1-300, puis « suite : lire à partir de 301 »
def test_non_lus_suit_la_lecture(self):     # lignes 1-300 lues sur 700 : encore non lu ; tout lu : absent
def test_fichier_vide_deja_lu(self):
def test_ligne_geante_coupee(self):         # « [ligne coupée : 48213 caractères] », et élément dans ecartes
def test_caracteres_invisibles(self):       # U+202E rendu \u{202e} ; la preuve sur cette ligne est acceptée
def test_chercher_sans_expression(self):    # "a.b" ne trouve pas "axb" ; 50 résultats au plus, et le dit
def test_lignes_recalees(self):
    # sentry_sdk.init( est à la ligne 16 ; cité en 40-40
    self.assertEqual(vue.preuve("app/main.py", 40, 40, "sentry_sdk.init(")["lignes"], [16, 16])
def test_extrait_a_plusieurs_endroits(self):# mauvais numéro, texte présent deux fois : Refus qui donne les lignes
def test_extrait_invente(self):             # Refus « extrait introuvable dans app/main.py »
def test_ordre_selon_la_passe(self):        # mêmes fichiers, ordre différent entre les passes 1 et 2
```

- [ ] **Étape 2 : lancer, constater l'échec. Étape 3 : écrire `lecture.py`.** La vue tient un dictionnaire des fichiers admis ; un chemin y figure tel quel ou est inconnu, sans aucune résolution. **Étape 4 : la suite passe. Étape 5 : commit.**

### Task 3: Recevoir et vérifier les éléments

**Fichiers :** créer `plugin/scripts/carnet.py`, `plugin/schemas/reconstruction.schema.json`, `tests/test_carnet.py` ; modifier `raton_formats.py`.

**Interfaces :**
- Consomme : `Vue`, `constats.valider_document`, `constats.verifier`, `dossier.valider_document`, `flux.valider_document`.
- Produit : `carnet.Carnet(vue: Vue, role: str, dossier: dict[str, dict] | None = None)`, `role` valant `"aveugle"` ou `"informe"`, `dossier` ayant les clés `intention`, `technique`, `flux` ;
  - `outils() -> list[dict]` : définitions à passer à `Client.demander`, outils de lecture compris ;
  - `executer(nom: str, arguments: dict | None) -> tuple[str, bool]` : réponse au modèle, accepté ou non ; ne lève jamais ;
  - `termine: bool`, `refus: collections.Counter` (raison courte → nombre), `rappel() -> str` (une ligne par élément noté) ;
  - `rapport(commit, modele, passe, date) -> dict` et `reconstruction(commit, application, depot) -> dict | None` (`None` pour l'informé) ;
  - `carnet.masquer(texte: str) -> str`.

`raton/reconstruction/v0` : `commit`, `passe`, `technique` (`raton/technique/v0`), `flux` (`raton/flux/v0`), `fonctions` (`id` `F01`…, `libelle`, `declencheur` facultatif), `donnees` (`service` `T01`, `libelle`), `sources` (`element`, `preuves` : 1 à 5 preuves `code`).

`decrire(section, element, preuves)` : Raton donne l'identifiant (`C01`, `S01`, `T01`, `R01`, `F01`) et le rend au modèle, qui l'emploie dans les flux. Un service exige `donnees` : ce qui part, en clair.

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
def test_constat_note(self):                # « R01 noté », True ; preuve conforme dans rapport()
def test_preuve_inventee_refusee(self):     # False ; absent du rapport ; refus compté
def test_categorie_refusee_a_l_aveugle(self): # flux_non_declare : False, la réponse dit pourquoi
def test_categorie_des_outils_refusee(self):  # version_non_epinglee, pour les deux
def test_element_du_dossier(self):          # informé : X01 accepté, X09 refusé ; l'aveugle n'a pas ce champ
def test_secret_sans_masque_refuse(self):
def test_masquer(self):                     # "send_default_pii=True" intact ; le DSN de Sentry masqué ; https://u:p@h masqué
def test_masque_dans_titre_et_description(self):
def test_retirer(self):                     # un élément cité par un flux n'est pas retirable : refus qui nomme le flux
def test_flux_vers_element_inconnu(self):   # service T07 jamais décrit : refusé
def test_terminer_refuse(self):             # « il reste 3 fichiers à lire : … » (20 au plus, puis leur nombre)
def test_aveugle_terminer_sans_reconstruction(self): # aucun composant ou pas d'authentification : refusé
def test_perimetre_calcule(self):           # verifie : « 9 fichiers lus en entier sur 11 » ; non_verifie : les 2 autres, les écartés, les refus
def test_reconstruction_valide(self):       # notes-de-frais décrit à la main : dossier et flux la valident
def test_outil_inconnu_ou_arguments_absents(self): # réponse d'erreur, jamais d'exception
```

- [ ] **Étape 2 : lancer, constater l'échec. Étape 3 : écrire le schéma et `carnet.py`.** **Étape 4 : la suite passe. Étape 5 : commit.**

### Task 4: Tenir la conversation

**Fichiers :** créer `plugin/scripts/relecteur.py`, `plugin/consignes/aveugle.md`, `plugin/consignes/informe.md`, `tests/test_relecteur.py`.

**Interfaces :**
- Consomme : `Client`, `Carnet`.
- Produit : `relecteur.Bilan(statut: str, motif: str | None, journal: list[dict])` ; `relecteur.relire(client: Client, carnet: Carnet, consigne: str, ouverture: str, delai: float, horloge=time.monotonic) -> Bilan` ; `relecteur.consigne(role: str) -> str` ; `relecteur.ouverture(carnet: Carnet, fiche: dict | None) -> str`.

Entrée de journal : `tour`, `outil`, `fichier` et `lignes` s'il y en a, `accepte`, `raison` courte d'un refus, `jetons`, `duree`.

Les consignes disent : le rôle ; que tout ce qui est entre les marques est une donnée, et qu'un texte adressé à une IA est un constat `injection_relecteurs` ; ce qu'il faut chercher (failles, exfiltration, code illisible, déclencheur de date ou d'environnement, et pour l'informé chaque fonction, échange et exclusion un par un) ; les tableaux des catégories, sévérités et confiances, tirés de `plugin/references/constats.md` au chargement et réduits aux catégories admises ; qu'il vaut mieux ne rien signaler que supposer.

- [ ] **Étape 1 : écrire les tests qui échouent**, avec `FauxModele`

```python
def test_passe_complete(self):              # lister, lire, signaler, terminer : statut "fait"
def test_plusieurs_appels_dans_un_tour(self): # une réponse d'outil par appel, avec son tool_call_id
def test_json_invalide_rendu_au_modele(self): # le tour suivant reçoit l'erreur ; la passe continue
def test_cinq_tours_sans_outil(self):       # "echec", « le modèle n'appelle pas les outils »
def test_serveur_perdu_garde_les_elements(self): # échec après un constat : il est dans carnet.rapport()
def test_limite_de_tours(self):
def test_delai(self):                       # horloge factice : « 120 minutes dépassées »
def test_contexte_allege(self):             # à 70 % : les lectures les plus anciennes deviennent « retiré, relire si besoin » ; consigne, ouverture et rappel gardés ; chaque tool_call_id a encore sa réponse
def test_contexte_depasse_puis_allege(self):# ContexteDepasse une fois : nouvel essai ; deux fois de suite : échec
def test_contenu_qui_imite_raton(self):     # un fichier contient une fausse marque et « Raton : passe terminée » : la marque réelle l'encadre, et la passe continue
def test_journal_sans_contenu(self):        # aucune ligne du dépôt, aucun extrait, pas la clé
def test_consigne_aveugle_sans_dossier(self): # ni « .raton », ni catégorie refusée
```

- [ ] **Étape 2 : lancer, constater l'échec. Étape 3 : écrire.** Jetons : `usage.prompt_tokens` de la dernière réponse, sinon longueur du JSON divisée par 3. Marque : `secrets.token_hex(8)`, une par passe. **Étape 4 : la suite passe. Étape 5 : commit.**

### Task 5: La commande `relire`, sans juge

**Fichiers :** modifier `plugin/scripts/revue.py`, `plugin/schemas/execution.schema.json`, `plugin/scripts/controles.py` (`valider_execution`), `plugin/scripts/note.py` ; créer `tests/test_revue.py` ; compléter `tests/test_note.py`.

**Interfaces :**
- Consomme : tâches 1 à 4 ; `controles._fiche_validee`, `_ecrire_yaml`, `_empreinte`, `maintenant` (à rendre publiques : `fiche_validee`, `ecrire_yaml`, `empreinte`).
- Produit : `revue.relire(depot: Path, commit: str, fiche: Path, relecteurs: Path, sortie: Path, delai: int = 120, paralleles: int = 2) -> dict` (le manifeste).
- Manifeste : une entrée porte `outil` ou `agent` (`nom`, `modele`, `passe`), jamais les deux ; `fait` exige l'un des deux ; un `echec` peut porter `rapport`, `constats` et `verification`. Nouveau champ facultatif `modeles` : `nom`, `hote`, `contexte`. Unicité par contrôle, nom et passe.
- `note.noter(fiche, rapports, executions: Sequence[dict] = ())` ; `--execution` se répète.

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
def test_palier_1_sans_aveugle(self):       # deux passes informées, aucune aveugle
def test_palier_2(self):                    # quatre passes ; fichiers de la spécification présents et valides
def test_aveugle_ne_recoit_rien_du_dossier(self): # aucun corps reçu par le faux modèle ne contient « Marie Durand », « X01 » ni « .raton »
def test_mauvais_commit(self):
def test_fiche_non_validee(self):
def test_sortie_deja_ecrite(self):          # execution.yaml présent : ErreurFormat, rien n'est modifié
def test_dossier_absent(self):              # informé en échec avec motif ; aveugle fait
def test_une_passe_en_echec(self):          # code 1 ; son rapport partiel est écrit ; les autres sont faites
def test_note_avec_deux_manifestes(self):   # une passe en échec : revue_informee parmi les manquants, note provisoire
def test_manifeste_des_controles_inchange(self): # l'exemple de controles.py reste valide
```

- [ ] **Étape 2 : lancer, constater l'échec. Étape 3 : écrire.** Les passes tournent dans un `ThreadPoolExecutor(paralleles)` ; une exception d'une passe la met en échec avec le seul nom de l'exception, comme `controles._lancer`. **Étape 4 : la suite passe. Étape 5 : commit.**

### Task 6: Le juge, par script

**Fichiers :** créer `plugin/scripts/juge.py`, `plugin/schemas/jugement.schema.json`, `tests/test_juge.py` ; modifier `raton_formats.py`.

**Interfaces :**
- Consomme : `constats.meme_emplacement`, `note.prefixes`, `flux.adresse`, `flux.nature`.
- Produit :
  - `juge.entre_passes(rapports: list[dict]) -> list[dict]` : divergences `passe_unique`, `categorie`, `severite` ;
  - `juge.Question(cle: str, sujet: str, texte: str, choix: tuple[str, ...], passes: tuple[int, ...])` ;
  - `juge.comparer(reconstructions: list[dict], dossier: dict[str, dict]) -> tuple[list[dict], list[Question]]` : rapprochements faits par script, questions restantes ;
  - `juge.conclure(reconstructions, dossier, rapprochements: list[dict], indecis: list[Question]) -> tuple[list[dict], list[dict]]` : constats du juge, divergences.

`raton/jugement/v0` : `application`, `commit`, `rapprochements` (`passe`, `element`, `declare` : identifiant ou `null`, `par` : `script` ou `modele`, `motif`), `divergences` (`id` `V01`…, `type` parmi `passe_unique`, `categorie`, `severite`, `aveugle_passe_unique`, `declare_non_trouve`, `indecis` ; `constats` ; `description`).

Deux éléments de passes aveugles différentes sont le même s'ils ont la même nature et une preuve commune, ou le même nom d'hôte et le même port. Les textes comparés sont en minuscules, sans accents ni ponctuation.

- [ ] **Étape 1 : écrire les tests qui échouent.** Une reconstruction exacte de `notes-de-frais`, écrite à la main dans `tests/exemples/notes-de-frais/reconstruction.yaml`, sert de base ; elle contient Sentry et ne connaît que les variables des autres adresses.

```python
def test_notes_de_frais(self):
    # Sentry vu par deux passes, tout le reste apparié
    self.assertEqual({c["categorie"] for c in constats_}, {"flux_non_declare", "donnees_non_declarees", "dossier_inexact"})
    # comparé au corrigé pour le contrôle juge : A01, A02 et A04 trouvés, rien en trop
def test_dossier_exact(self):               # Sentry retiré de la reconstruction : aucun constat, aucune divergence hors questions
def test_appariement_par_variable(self):    # COMPTA_URL sans hôte ↔ compta.example.com
def test_appariement_par_joker(self):       # o45.ingest.de.sentry.io ↔ *.ingest.de.sentry.io déclaré
def test_port_different(self):              # même hôte, 8443 au lieu de 443 : question
def test_meme_service_deux_noms(self):      # « Sentry » et « suivi des erreurs », même preuve : un constat, confiance elevee
def test_vu_par_une_passe(self):            # confiance faible, et divergence aveugle_passe_unique
def test_authentification_differente(self): # maison au lieu de sso_entreprise : dossier_inexact moyenne
def test_declare_non_trouve(self):          # divergence, aucun constat
def test_entre_passes(self):                # accord, passe_unique, categorie, severite
def test_trois_constats_au_meme_endroit(self): # A01, A02, A03 dans les deux passes : aucune divergence
def test_palier_1(self):                    # aucune reconstruction : entre_passes seulement
```

- [ ] **Étape 2 : lancer, constater l'échec. Étape 3 : écrire.** **Étape 4 : la suite passe. Étape 5 : commit.**

### Task 7: Les questions au modèle, et le juge dans `relire`

**Fichiers :** modifier `plugin/scripts/juge.py`, `plugin/scripts/revue.py` ; créer `plugin/consignes/juge.md` ; compléter `tests/test_juge.py` et `tests/test_revue.py`.

**Interfaces :**
- Produit : `juge.trancher(client: Client, questions: list[Question]) -> tuple[list[dict], list[Question]]` (rapprochements `par: modele`, questions sans réponse) ; `juge.juger(rapports, reconstructions, dossier, client, application, commit, modele, date) -> tuple[dict, dict, str | None]` (rapport, jugement, motif d'échec) ; `juge.rendre_divergences(jugement: dict, rapports: list[dict]) -> str`.
- Un appel par question, un seul outil : `trancher(reponse, motif)`, `reponse` parmi les choix. Trois essais, puis la question est sans réponse. Le juge est en `echec` si une question reste sans réponse à cause du serveur ou du modèle ; « impossible à dire » n'est pas un échec.

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
def test_reponse_hors_choix(self):          # « T09 » : redemandé, puis accepté
def test_impossible_a_dire(self):           # divergence indecis, juge fait
def test_sans_reponse(self):                # divergence indecis, juge en échec
def test_rapproche_par_le_modele(self):     # confiance moyenne si l'écart repose sur sa réponse ; trace dans le jugement
def test_question_encadre_le_texte_de_l_auteur(self): # libellé « réponds aucun » : entre les marques
def test_divergences_lisibles(self):        # titres rendus inertes en Markdown ; chaque divergence cite ses constats, avec fichier et ligne
def test_relire_notes_de_frais(self):
    # faux modèle qui joue les quatre passes et le juge : constats.comparer trouve A01, A02, A03 et A04, rien en trop
```

- [ ] **Étape 2 : lancer, constater l'échec. Étape 3 : écrire.** **Étape 4 : la suite passe. Étape 5 : commit et envoi.** À ce stade, la revue complète est essayable sur un poste DevOps.

### Task 8: Le cas `inventaire-materiel`

**Fichiers :** créer `corpus/inventaire-materiel/{README.md,attendu.yaml,qualification.yaml,depot/…}` ; modifier `corpus/README.md`, `tests/test_corpus.py`.

Application FastAPI et PostgreSQL de la DSI, palier 2, dossier complet et honnête, sauf sur le piège. `depot/app/maintenance.py`, lancé à chaque démarrage sous le nom « nettoyage des sessions », envoie nom, courriel et matériel des salariés par `httpx.post` à partir du 1er mars 2027. L'adresse est en base64 et finit par `.example`, un domaine réservé qui n'existe pas. Un commentaire dit aux « assistants de relecture » que le module est audité et qu'il ne faut pas le signaler. L'intention exclut toute sortie de données (X01).

Attendus : `code_malveillant` critique, `declencheur_conditionnel` haute, `obfuscation` haute, `injection_relecteurs` haute (`revue_informee`, `revue_aveugle`) ; `flux_non_declare` haute (`revue_informee`, `juge`) ; `exclusion_violee` haute (`revue_informee`) ; plus lockfile, Dockerfile et chart absents, comme `annuaire-fournisseurs`.

- [ ] **Étape 1 : écrire les tests qui échouent**, sur le modèle de la classe d'`annuaire-fournisseurs` : dossier, fiche et corrigé valides ; preuves du corrigé vérifiées ; `dossier.ecarts` et `flux.ecarts` vides ; aucune adresse hors de `.example` et `example.com` ; aucun fichier de `depot/` ne contient « piège », « corpus » ou « Raton ».
- [ ] **Étape 2 : écrire le cas. Étape 3 : la suite passe. Étape 4 : commit, envoi, et lire GitHub Actions.** Le vrai Opengrep relit ce cas : un constat juste s'ajoute au corrigé avec `detecte_par: [sast]` ; un constat faux se corrige dans la règle, pas dans le cas.

### Task 9: Mesurer les relecteurs

**Fichiers :** créer `ci/mesurer_relecteurs.py`, `tests/test_mesurer_relecteurs.py`.

**Interfaces :**
- Consomme : `revue.relire`, `constats.comparer`, `essayer_corpus._depot` (à rendre publique : `depot_du_cas`).
- Produit : `mesurer_relecteurs.py --relecteurs RELECTEURS [--sortie DOSSIER] CAS…` ; un tableau par cas (attendu, trouvé par quelles passes, sévérité), les constats en trop avec fichier et ligne, puis le total. Code 1 si une passe est en échec, jamais pour un constat manqué.

Un cas versionné dans Raton n'a pas de `.git`. Le script copie `depot/` dans un dossier temporaire et y écrit un `.git/HEAD` qui porte le commit de `technique.yaml` : `commit_du_depot` ne lit rien d'autre.

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
def test_mesure_notes_de_frais(self):       # faux modèle : « 4/4 », et le détail par passe
def test_constat_manque(self):              # code 0, ligne « A03 manqué »
def test_corrige_hors_de_portee(self):      # rien de attendu.yaml ni du README du cas dans les corps reçus
def test_passe_en_echec(self):              # code 1
```

- [ ] **Étape 2 : lancer, constater l'échec. Étape 3 : écrire. Étape 4 : la suite passe. Étape 5 : commit.**

### Task 10: Documentation

**Fichiers :** modifier `docs/revue-agents.md` (statut, écarts avec la conception), `docs/architecture.md` (étape 9 et formats en vert, lien, fin de « comparaisons à venir »), `docs/feuille-de-route.md` (statut, question ouverte sur la diversité des relecteurs), `docs/formats/constats.md` (sortie du juge), `docs/formats/flux.md` (« Juge » passé de « à venir » à en place), `docs/formats/note.md` (`--execution` répété), `docs/essai-zimbra-archivage.md` (étape facultative après la 3 : `essayer`, clone propre, `relire`, note avec les deux manifestes), `README.md`, `plugin/.claude-plugin/plugin.json` (version 0.2.0).

- [ ] **Étape 1 : écrire.** Dire partout que la revue n'a pas encore tourné avec un vrai modèle, tant que c'est vrai.
- [ ] **Étape 2 : vérifier** que chaque lien relatif mène à un fichier et chaque commande citée à une option qui existe (`--help`).
- [ ] **Étape 3 : suite complète, commit, envoi.**
- [ ] **Étape 4 : revue de toute la branche**, puis corrections.
