import { headers } from "next/headers";
import { revalidatePath } from "next/cache";
import { joursOuvres } from "calendrier-jours-feries";
import { appelSirh, type Demande } from "./sirh";

function salarie(): string {
  const identite = headers().get("x-forwarded-user");
  if (!identite) {
    throw new Error("identité absente : l'application doit être servie derrière oauth2-proxy");
  }
  return identite;
}

async function demander(formulaire: FormData) {
  "use server";
  const debut = String(formulaire.get("debut"));
  const fin = String(formulaire.get("fin"));
  await appelSirh(`/salaries/${encodeURIComponent(salarie())}/conges`, {
    method: "POST",
    body: JSON.stringify({ debut, fin, jours: joursOuvres(debut, fin) }),
  });
  revalidatePath("/");
}

export default async function MesConges() {
  const demandes = await appelSirh<Demande[]>(`/salaries/${encodeURIComponent(salarie())}/conges`);
  return (
    <main>
      <h1>Mes congés</h1>
      <form action={demander}>
        <label>
          Du <input type="date" name="debut" required />
        </label>
        <label>
          au <input type="date" name="fin" required />
        </label>
        <button type="submit">Demander</button>
      </form>
      <ul>
        {demandes.map((d) => (
          <li key={d.id}>
            {d.debut} → {d.fin} ({d.jours} jours ouvrés) : {d.statut.replace("_", " ")}
          </li>
        ))}
      </ul>
    </main>
  );
}
