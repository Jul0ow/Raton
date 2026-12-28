# Réservation de véhicules

Les salariés réservent une voiture de service pour un déplacement. L'application remplace le tableur partagé de l'accueil.

- `api/` : API (FastAPI, PostgreSQL)
- `web/` : site (Next.js)
- `deploiement/` : chart Helm

## Construire et déployer

```bash
docker build -t jfrog.example.com/apps/reservation-vehicules-api:1.0.0 api
docker build -t jfrog.example.com/apps/reservation-vehicules-web:1.0.0 web
helm upgrade --install reservation-vehicules deploiement
```

`deploiement/values-revue.yaml` donne des valeurs fictives pour ce que l'équipe DevOps choisit : adresse du site, SSO, nom du secret de la base.

L'entrée interne authentifie les salariés (oauth2-proxy) et transmet leur jeton au site, qui le passe à l'API. L'API le vérifie.
