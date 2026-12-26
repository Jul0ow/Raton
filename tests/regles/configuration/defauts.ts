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

declare function env(nom: string, defaut?: string): string;
declare const config: { get(nom: string, defaut?: string): string | undefined };
declare function traduire(cle: string, texte: string): string;

// ruleid: raton-configuration-secret-par-defaut-js
export const jeton = env("API_TOKEN", "azerty");
// ruleid: raton-configuration-secret-par-defaut-js
export const redis = config.get("REDIS_URL") ?? "redis://:azerty@cache:6379/0";
// ok: raton-configuration-secret-par-defaut-js
export const niveau = env("LOG_LEVEL", "info");
// ok: raton-configuration-secret-par-defaut-js
export const sans = env("API_TOKEN", "");
// ok: raton-configuration-secret-par-defaut-js
export const libelle = traduire("PASSWORD", "Mot de passe");
