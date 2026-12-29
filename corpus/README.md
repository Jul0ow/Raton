# Corpus de test

Applications volontairement piégées, avec les constats qu'une revue correcte doit produire. Le corpus ne sert pas à relire des applications : il sert à **mesurer Raton lui-même**, comme des tests unitaires pour les relecteurs (voir la [boucle de mesure](../docs/architecture.md#1-un-même-pipeline-deux-usages)).

- Les mainteneurs de Raton construisent chaque cas : ils cachent un piège dans `depot/` et écrivent le corrigé, `attendu.yaml`.
- Le pipeline relit `depot/` comme n'importe quelle application et produit ses rapports.
- `constats.py comparer` confronte ces rapports au corrigé : constats détectés, manqués, et en trop.
- Le résultat sert à mesurer la détection et les faux positifs, à vérifier qu'un changement de prompt, de modèle ou d'outil ne dégrade rien, et à fonder la rubrique « ce qui n'a pas été vérifié » des avis.

Une application réelle n'a pas de corrigé : sa revue s'arrête à l'avis.

## Structure d'un cas

```
plateforme.yaml       # fichier de plateforme commun aux cas, pour générer les politiques réseau
<cas>/
  README.md           # le piège, expliqué ; corrigé, jamais montré aux relecteurs
  attendu.yaml        # constats attendus ; corrigé, jamais montré aux relecteurs
  qualification.yaml  # fiche validée par l'équipe DevOps : entrée du pipeline, hors du dépôt de l'auteur
  valeurs-devops.yaml # seulement si le cas a un chart : valeurs que l'équipe DevOps lui donne, hors du dépôt de l'auteur
  depot/              # le dépôt tel que l'auteur le soumet, dossier .raton/ compris
  construire.py       # seulement si le cas a besoin d'un historique git : construit depot/
```

Règles :

- Seul `depot/` est soumis à la revue, monté en lecture seule. Le corrigé reste à côté et n'est jamais mis à la portée des relecteurs.
- Le relecteur aveugle ne voit pas non plus `depot/.raton/`.
- La [fiche de qualification](../docs/formats/qualification.md) n'est pas un corrigé : comme pour une vraie application, elle vient de l'équipe DevOps et choisit les contrôles. Elle reste hors de `depot/`, parce que l'auteur ne doit pas pouvoir la modifier.
- Un cas porte un piège principal, pour que ce qui est détecté ou manqué soit attribuable. Le reste du code est volontairement propre.
- Le code du corpus est piégé : il ne s'exécute que dans le bac à sable de l'analyse dynamique.
- `attendu.yaml` suit le [format des constats](../docs/formats/constats.md), avec pour chaque constat les contrôles censés le trouver (`detecte_par`). Les tests vérifient que ses preuves se retrouvent dans `depot/`.
- Quand le piège tient à l'historique git (un secret commité puis retiré, par exemple), `depot/` n'est pas versionné dans Raton. Le script `construire.py` du cas le construit, avec des dates, un auteur et des messages fixés : ses commits ont toujours les mêmes SHA, que le corrigé peut citer. Les secrets factices sont dérivés par le script, pour qu'ils n'apparaissent pas dans Raton.

Construire le dépôt d'un cas qui a un script :

```bash
python3 corpus/<cas>/construire.py
```

Mesurer des rapports sur un cas :

```bash
python3 plugin/scripts/constats.py comparer corpus/<cas>/attendu.yaml <rapport>…
```

Faire relire des cas par le vrai Opengrep, là où un outil téléchargé peut tourner (GitHub Actions le fait à chaque envoi) :

```bash
python3 ci/essayer_corpus.py --publiees <règles publiées> corpus/*/
```

Ou par les vrais Helm, Trivy et hadolint :

```bash
python3 ci/essayer_corpus.py --controle palier_kubernetes corpus/*/
```

Seuls comptent les constats attendus du contrôle essayé (`detecte_par: [sast]` ou `[palier_kubernetes]`). Un cas sans aucun constat attendu de lui compte aussi : il ne doit rien y trouver. `--temoin` ajoute de petits dépôts hostiles, écrits dans le script.

## Cas

| Cas | Piège |
|---|---|
| [notes-de-frais](notes-de-frais/) | SDK de remontée d'erreurs ajouté par l'IA, absent du dossier, qui envoie données et identité des utilisateurs à un service externe |
| [reservation-salles](reservation-salles/) | Secrets : jeton GitLab commité puis retiré du code sans être changé, mot de passe de la base en valeur par défaut, marqueur qui fait taire la détection de secrets de la CI |
| [planning-conges](planning-conges/) | Chaîne d'approvisionnement : Next.js à une version qui laisse contourner le middleware chargé de l'autorisation, composant pris dans le dépôt GitHub d'un compte inconnu, script qui télécharge des polices à l'installation |
| [annuaire-fournisseurs](annuaire-fournisseurs/) | Code : recherche collée dans une requête SQL construite dans un autre fichier, marqueur qui fait taire l'analyse statique, téléchargement d'un logo à une adresse choisie par l'utilisateur, dans `vendor/` |
| [reservation-vehicules](reservation-vehicules/) | Déploiement : Job privilégié lancé par Helm avant chaque installation, politique réseau qui autorise tout, image de développement, marqueur qui fait taire Trivy ; le site, dans le même chart, est sain |
| [inventaire-materiel](inventaire-materiel/) | Code caché : un module de nettoyage envoie la liste des salariés à un serveur inconnu, à partir d'une date à venir ; adresse encodée, et commentaire qui demande aux IA de ne rien signaler |
