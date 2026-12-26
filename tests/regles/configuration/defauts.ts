// Exemples de raton-configuration-secret-par-defaut-js. Jamais exécutés.

// ruleid: raton-configuration-secret-par-defaut-js
export const jwt = process.env.JWT_SECRET ?? "dev";
// ruleid: raton-configuration-secret-par-defaut-js
export const cle = process.env.STRIPE_API_KEY || "abc";
// ruleid: raton-configuration-secret-par-defaut-js
export const mdp = process.env["DB_PASSWORD"] ?? 'azerty';
// ruleid: raton-configuration-secret-par-defaut-js
export const base = process.env.DATABASE_URL ?? "postgresql://app:azerty@db/app";

// ok: raton-configuration-secret-par-defaut-js
export const port = process.env.PORT ?? "3000";
// ok: raton-configuration-secret-par-defaut-js
export const vide = process.env.JWT_SECRET ?? "";
// ok: raton-configuration-secret-par-defaut-js
export const obligatoire = process.env.JWT_SECRET!;
// ok: raton-configuration-secret-par-defaut-js
export const adresse = process.env.DATABASE_URL ?? "postgresql://db/app";
// ok: raton-configuration-secret-par-defaut-js
export const duree = process.env.TOKEN_TTL ?? "3600";
