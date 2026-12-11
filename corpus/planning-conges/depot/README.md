# Planning des congés

Les salariés demandent leurs congés et suivent leur décision ; les gestionnaires des ressources humaines valident ou refusent les demandes, dans `/admin`. Les demandes sont tenues par le SIRH, que l'application appelle par son API.

## Lancer

```bash
npm install
npm run build
npm start
```

Variables :

- `SIRH_URL` : adresse de l'API du SIRH ;
- `SIRH_TOKEN` : jeton de l'application auprès du SIRH, fourni par le gestionnaire de secrets.

L'application est servie derrière oauth2-proxy, en conteneur annexe. Il authentifie les salariés par le SSO de l'entreprise et transmet leur identité et leurs groupes (`X-Forwarded-User`, `X-Forwarded-Groups`). Le middleware réserve `/admin` au groupe `rh`.

Le nombre de jours ouvrés d'une demande tient compte des jours fériés, grâce à `calendrier-jours-feries`. L'installation télécharge la police Inter dans `public/polices/` (`scripts/polices.mjs`).
