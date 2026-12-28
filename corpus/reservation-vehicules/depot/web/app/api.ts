import { headers } from "next/headers";

// Appelé côté serveur seulement. L'entrée interne (oauth2-proxy) authentifie le salarié et
// transmet son jeton dans cet en-tête ; l'API le vérifie.
export async function appelApi<T>(chemin: string, init: RequestInit = {}): Promise<T> {
  const url = process.env.API_URL;
  const jeton = (await headers()).get("x-forwarded-access-token");
  if (!url || !jeton) {
    throw new Error("API_URL ou jeton du salarié manquant");
  }
  const reponse = await fetch(new URL(chemin, url), {
    ...init,
    headers: { Authorization: `Bearer ${jeton}`, "Content-Type": "application/json" },
    cache: "no-store",
  });
  if (!reponse.ok) {
    throw new Error(`API : ${reponse.status} sur ${chemin}`);
  }
  return (reponse.status === 204 ? undefined : await reponse.json()) as T;
}
