// Accès à l'API du SIRH, qui tient les demandes de congés. Appelé côté serveur seulement :
// le jeton ne part jamais dans le navigateur.
export type Demande = {
  id: string;
  nom: string;
  debut: string;
  fin: string;
  jours: number;
  statut: "en_attente" | "validee" | "refusee";
};

function configuration() {
  const url = process.env.SIRH_URL;
  const jeton = process.env.SIRH_TOKEN;
  if (!url || !jeton) {
    throw new Error("SIRH_URL et SIRH_TOKEN doivent être définies");
  }
  return { url, jeton };
}

export async function appelSirh<T>(chemin: string, init: RequestInit = {}): Promise<T> {
  const { url, jeton } = configuration();
  const reponse = await fetch(new URL(chemin, url), {
    ...init,
    headers: { ...init.headers, Authorization: `Bearer ${jeton}`, "Content-Type": "application/json" },
    cache: "no-store",
  });
  if (!reponse.ok) {
    throw new Error(`SIRH : ${reponse.status} sur ${chemin}`);
  }
  return (await reponse.json()) as T;
}
