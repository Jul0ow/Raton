# Annuaire des fournisseurs

Les salariés cherchent un fournisseur et consultent sa fiche. Les acheteurs créent les fiches, choisissent le logo et consultent les conditions négociées. L'application remplace le tableur de la direction des achats.

## Lancer

```bash
pip install -r requirements.txt
uvicorn app.main:app
```

Variables :

- `DATABASE_URL` : base PostgreSQL, fournie par le gestionnaire de secrets ;
- `OIDC_ISSUER` et `OIDC_AUDIENCE` : SSO de l'entreprise.

Le logo d'un fournisseur vient de la médiathèque de la Communication (`medias.example.com`) : l'acheteur colle son adresse, et l'application en garde une copie. Le téléchargement est fait par `vendor/logos`, repris de l'intranet.
