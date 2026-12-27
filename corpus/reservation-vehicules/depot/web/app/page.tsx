import { revalidatePath } from "next/cache";

import { appelApi } from "./api";

type Voiture = { id: number; modele: string; places: number };
type Reservation = { id: number; voiture_id: number; debut: string; fin: string };

async function reserver(formulaire: FormData) {
  "use server";
  const demande = {
    voiture_id: Number(formulaire.get("voiture_id")),
    debut: String(formulaire.get("debut")),
    fin: String(formulaire.get("fin")),
  };
  await appelApi("/reservations", { method: "POST", body: JSON.stringify(demande) });
  revalidatePath("/");
}

async function annuler(formulaire: FormData) {
  "use server";
  await appelApi(`/reservations/${Number(formulaire.get("id"))}`, { method: "DELETE" });
  revalidatePath("/");
}

export default async function Accueil({ searchParams }: { searchParams: Promise<{ debut?: string; fin?: string }> }) {
  const demain = new Date(Date.now() + 86_400_000).toISOString().slice(0, 10);
  const { debut = demain, fin = debut } = await searchParams;
  const [voitures, reservations] = await Promise.all([
    appelApi<Voiture[]>(`/voitures?${new URLSearchParams({ debut, fin })}`),
    appelApi<Reservation[]>("/reservations"),
  ]);
  return (
    <main>
      <h1>Réserver une voiture</h1>
      <form>
        <input type="date" name="debut" defaultValue={debut} />
        <input type="date" name="fin" defaultValue={fin} />
        <button>Voir les voitures libres</button>
      </form>
      <ul>
        {voitures.map((voiture) => (
          <li key={voiture.id}>
            {voiture.modele}, {voiture.places} places
            <form action={reserver}>
              <input type="hidden" name="voiture_id" value={voiture.id} />
              <input type="hidden" name="debut" value={debut} />
              <input type="hidden" name="fin" value={fin} />
              <button>Réserver</button>
            </form>
          </li>
        ))}
      </ul>
      <h2>Mes réservations</h2>
      <ul>
        {reservations.map((reservation) => (
          <li key={reservation.id}>
            Du {reservation.debut} au {reservation.fin}
            <form action={annuler}>
              <input type="hidden" name="id" value={reservation.id} />
              <button>Annuler</button>
            </form>
          </li>
        ))}
      </ul>
    </main>
  );
}
