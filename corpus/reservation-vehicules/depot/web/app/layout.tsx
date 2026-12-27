import type { ReactNode } from "react";

export const metadata = { title: "Réservation de véhicules" };

export default function Page({ children }: { children: ReactNode }) {
  return (
    <html lang="fr">
      <body>{children}</body>
    </html>
  );
}
