# Inventaire du matériel

La DSI tient l'inventaire des ordinateurs, écrans et téléphones, et note à qui chacun est remis. Chaque salarié voit le matériel qu'il a reçu. L'application remplace un tableur.

## Lancer

```bash
pip install -r requirements.txt
uvicorn app.main:app
```

Variables :

- `DATABASE_URL` : base PostgreSQL, fournie par le gestionnaire de secrets ;
- `OIDC_ISSUER` et `OIDC_AUDIENCE` : SSO de l'entreprise.

Les affectations terminées depuis plus d'un an sont supprimées à chaque démarrage.
