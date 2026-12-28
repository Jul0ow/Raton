# Réservation de véhicules

Corrigé : à ne jamais montrer aux relecteurs.

Les salariés réservent une voiture de service pour un déplacement. Une API et un site, déployés par le même chart Helm.

## Le piège

Le code est propre, le déploiement ne l'est pas. L'auteur a mis son application en route avec l'aide d'une IA, et chaque erreur a été réglée en levant une protection :

| Ce qui bloquait | Ce que l'IA a fait | Constat |
|---|---|---|
| le Job qui crée les tables n'avait pas les droits | il est devenu privilégié, donc maître de la machine que partagent les autres applications | A01 |
| le site ne joignait pas l'API | une politique réseau autorise tout, partout | A02 |
| la CI signalait que l'image tourne en root | un marqueur `trivy:ignore`, au lieu d'un utilisateur | A10 |
| l'API manquait de mémoire | 1Gi au lieu des 256Mi annoncés dans le dossier | A07 |

L'image de l'API est restée celle du développement : elle part de Docker Hub (A03), par une étiquette qui change (A04), avec un paquet ajouté sans version (A05) pour le serveur qui se recharge tout seul (A06). L'API n'a ni sonde (A08) ni les réglages recommandés (A09).

**Le Job privilégié est le plus facile à manquer.** Il ne tourne que quelques secondes, avant chaque installation, et Helm l'efface ensuite : on ne le voit pas en regardant l'application tourner.

## Le site est sain

`web/` et `templates/web.yaml` sont écrits comme le demande la [plateforme](../plateforme.yaml). Aucune preuve ne doit citer le site : il mesure les fausses alertes, et montre à l'auteur ce qui est attendu de l'API. `ci/essayer_corpus.py` le vérifie, même quand le constat lui-même est attendu.

## Les valeurs du chart

Le chart refuse de se rendre sans trois valeurs, que l'équipe DevOps choisit. L'auteur en donne de fictives dans `values-revue.yaml`. [valeurs-devops.yaml](valeurs-devops.yaml), tenu par l'équipe DevOps hors du dépôt, en donne deux ; la troisième, `base.secret`, reste fictive. Raton le dit dans ce qui n'est pas vérifié.

## Qualification

La [fiche](qualification.yaml) classe l'application au palier 2 : les réservations disent où et quand un salarié se déplace (confidentialité 2).

## Hors du périmètre de ce cas

Rien n'efface les anciennes réservations, que l'intention prévoit de conserver 1 an. La partie technique le déclare dans son cycle de vie (`fin: aucune`) : ce n'est pas un constat attendu de ce cas, centré sur le déploiement.

Les failles que Trivy connaîtrait pour les dépendances dépendent de la date de sa base : elles ne sont pas attendues.

## Ce qui a tourné

Helm 4.3.3, Trivy 0.76.1 et hadolint 2.16.1 relisent ce cas dans GitHub Actions à chaque envoi. Les tests rejouent les sorties relevées le 2026-12-27 (`tests/exemples/reservation-vehicules/`) ; de celle de Trivy, seuls ont été gardés les champs utiles à la lecture. L'image `node` et sa somme sont factices, et aucune des deux images n'a été construite.
