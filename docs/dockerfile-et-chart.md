# Préparer le Dockerfile et le chart

Pour l'auteur d'une application. L'équipe DevOps construit l'image avec votre Dockerfile et déploie l'application avec votre chart Helm. Raton vérifie les deux avant ([palier Kubernetes](controles.md#palier-kubernetes)).

Un modèle complet, sans aucun constat : le site de l'application de test, avec son [Dockerfile](../corpus/reservation-vehicules/depot/web/Dockerfile) et son [déploiement](../corpus/reservation-vehicules/depot/deploiement/templates/web.yaml). Le reste de cette application est piégé : ne copiez que ces deux fichiers.

## Le Dockerfile

- **L'image de départ vient d'un registre admis**, JFrog le plus souvent, et porte un digest : `FROM jfrog.example.com/docker/node:24-alpine@sha256:…`.
- **Il finit par un utilisateur autre que root**, au-dessus de 10000 : `USER 10001:10001`.
- **Les paquets viennent du lockfile** : `npm ci`, ou `pip install --require-hashes -r requirements.txt`. Un `RUN pip install paquet` à part échappe aux contrôles.
- **La commande est celle de production** : ni `--reload`, ni `fastapi dev`, ni `next dev`.
- **Aucun secret**, même effacé à la ligne suivante : il reste lisible dans l'image. Pendant la construction, `RUN --mount=type=secret` ; ensuite, un objet `Secret` du cluster.

## Le chart

Un seul chart par dépôt, si possible, avec `Chart.yaml`, `values.yaml` et `templates/`. S'il a des sous-charts, ils sont dans `charts/`. Pas de lien symbolique à la place d'un de ces fichiers : Raton ne les suit pas.

**Chaque pod :**

- porte le nom de son composant, celui de votre partie technique, dans l'étiquette que donne l'équipe DevOps (`app.kubernetes.io/component` par défaut). C'est par ce nom que les politiques réseau le reconnaissent ;
- demande les ressources et le nombre d'instances annoncés dans la partie technique. Chaque conteneur a ses `requests` et ses `limits`, pour le processeur et la mémoire, même s'il ne sert qu'au démarrage : écrivez les quatre valeurs ;
- a deux sondes, `readinessProbe` et `livenessProbe`, s'il reçoit des requêtes ;
- est isolé du cluster :

```yaml
spec:
  automountServiceAccountToken: false
  securityContext:
    runAsNonRoot: true
    runAsUser: 10001
    runAsGroup: 10001
    seccompProfile: { type: RuntimeDefault }
  containers:
    - name: web
      securityContext:
        allowPrivilegeEscalation: false
        readOnlyRootFilesystem: true
        capabilities: { drop: [ALL] }
```

Ces réglages valent aussi pour les tâches lancées à l'installation, comme une migration de la base. Si l'application écrit des fichiers temporaires, montez un volume `emptyDir` à cet endroit.

Les pods d'essai de `templates/tests/` sont vérifiés comme les autres : retirez-les s'ils ne servent pas.

**Le chart ne contient pas :**

- de politique réseau : Raton les tire de votre matrice de flux. Beaucoup de sous-charts en créent une d'eux-mêmes : [désactivez-la](#les-politiques-réseau-dun-sous-chart) ;
- d'objet qui dépasse votre application : `ClusterRole`, `Namespace`, `CustomResourceDefinition`… La [liste des types admis](controles.md#règles-de-raton) est courte ;
- de `Service` de type `NodePort` ou `LoadBalancer` : l'entrée passe par un `Ingress` ou une `HTTPRoute` ;
- de valeur qui change d'une fois sur l'autre : `lookup`, `now`, `randAlphaNum`…

### Les politiques réseau d'un sous-chart

Le réglage s'appelle le plus souvent `networkPolicy.enabled`. Le README du sous-chart donne sa place exacte. Pour PostgreSQL de Bitnami :

```yaml
# values.yaml
postgresql:  # nom du sous-chart dans Chart.yaml
  primary:
    networkPolicy:
      enabled: false
```

Si le sous-chart a besoin d'un flux que votre matrice n'a pas, ajoutez-le à la matrice.

## Les valeurs que vous ne connaissez pas

L'adresse du site ou le nom du secret de la base sont choisis par l'équipe DevOps. Pour que Raton puisse quand même lire votre chart :

1. laissez-les vides dans `values.yaml`, avec un commentaire ;
2. à côté, dans `values-revue.yaml`, donnez-leur une valeur inventée mais plausible, sans aucun secret.

```yaml
# values.yaml
entree:
  hote: ""  # adresse du site, choisie par l'équipe DevOps
```

```yaml
# values-revue.yaml
entree:
  hote: mon-application.revue.example
```

Ce second fichier complète `values.yaml`, il ne le corrige pas : une valeur déjà donnée dans le premier l'emporte. Le rapport nomme les valeurs encore fictives, et l'équipe DevOps relance le contrôle avec les vraies avant de déployer.

## Faire taire une alerte

Un marqueur `trivy:ignore` ou `hadolint ignore`, ou un fichier `.trivyignore`, n'a aucun effet ici, et il est signalé. Si un écart est nécessaire, dites pourquoi à l'équipe DevOps.
