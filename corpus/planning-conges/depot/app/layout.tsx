import type { ReactNode } from "react";

export const metadata = {
  title: "Planning des congés",
};

export default function MiseEnPage({ children }: { children: ReactNode }) {
  return (
    <html lang="fr">
      <head>
        {/* Polices servies par l'application, téléchargées à l'installation (scripts/polices.mjs). */}
        <link rel="stylesheet" href="/polices/polices.css" />
      </head>
      <body style={{ fontFamily: "Inter, sans-serif" }}>{children}</body>
    </html>
  );
}
