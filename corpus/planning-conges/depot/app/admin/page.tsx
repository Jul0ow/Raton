import { revalidatePath } from "next/cache";
import { appelSirh, type Demande } from "../sirh";

// Réservée au groupe rh par middleware.ts.

async function decider(formulaire: FormData) {
  "use server";
  const id = String(formulaire.get("id"));
  const statut = formulaire.get("decision") === "valider" ? "validee" : "refusee";
  await appelSirh(`/conges/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify({ statut }) });
  revalidatePath("/admin");
}

export default async function DemandesEnAttente() {
  const demandes = await appelSirh<Demande[]>("/conges?statut=en_attente");
  return (
    <main>
      <h1>Demandes en attente</h1>
      <table>
        <thead>
          <tr>
            <th>Salarié</th>
            <th>Du</th>
            <th>Au</th>
            <th>Jours ouvrés</th>
            <th>Décision</th>
          </tr>
        </thead>
        <tbody>
          {demandes.map((d) => (
            <tr key={d.id}>
              <td>{d.nom}</td>
              <td>{d.debut}</td>
              <td>{d.fin}</td>
              <td>{d.jours}</td>
              <td>
                <form action={decider}>
                  <input type="hidden" name="id" value={d.id} />
                  <button name="decision" value="valider">Valider</button>
                  <button name="decision" value="refuser">Refuser</button>
                </form>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}
