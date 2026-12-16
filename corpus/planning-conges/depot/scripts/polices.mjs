// Télécharge la police Inter dans public/polices/ à l'installation des dépendances, pour
// que l'application la serve elle-même : les navigateurs n'appellent aucun CDN.
import { mkdir, writeFile } from "node:fs/promises";

const CDN = "https://cdn.jsdelivr.net/npm/@fontsource/inter@5.1.1/files";
const GRAISSES = [400, 600];
const dossier = new URL("../public/polices/", import.meta.url);

await mkdir(dossier, { recursive: true });
let css = "";
for (const graisse of GRAISSES) {
  const fichier = `inter-latin-${graisse}-normal.woff2`;
  const reponse = await fetch(`${CDN}/${fichier}`);
  if (!reponse.ok) {
    throw new Error(`${fichier} : ${reponse.status}`);
  }
  await writeFile(new URL(fichier, dossier), Buffer.from(await reponse.arrayBuffer()));
  css += `@font-face { font-family: "Inter"; font-weight: ${graisse}; font-display: swap; src: url("/polices/${fichier}") format("woff2"); }\n`;
}
await writeFile(new URL("polices.css", dossier), css);
