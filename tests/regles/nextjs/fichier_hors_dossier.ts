// Exemples de raton-nextjs-fichier-hors-dossier. Jamais exécutés.
import fs from "node:fs";
import { readFile } from "node:fs/promises";
import path from "node:path";

const DOSSIER = path.resolve("documents");

export async function GET(request: Request, { params }: { params: Promise<{ nom: string }> }) {
  const { nom } = await params;
  // ruleid: raton-nextjs-fichier-hors-dossier
  await readFile(path.join(DOSSIER, nom));
  // ruleid: raton-nextjs-fichier-hors-dossier
  fs.readFileSync(`documents/${nom}`);
  // ruleid: raton-nextjs-fichier-hors-dossier
  await fs.promises.unlink(path.join("documents", nom));
  // ruleid: raton-nextjs-fichier-hors-dossier
  fs.createReadStream("documents/" + nom);
  // ruleid: raton-nextjs-fichier-hors-dossier
  fs.renameSync("documents/brouillon", `documents/${nom}`);
  lire(nom);

  // ok: raton-nextjs-fichier-hors-dossier
  await readFile(path.join(DOSSIER, path.basename(nom)));
  // ok: raton-nextjs-fichier-hors-dossier
  await readFile("documents/accueil.txt");
  const chemin = path.resolve(DOSSIER, nom);
  if (!chemin.startsWith(DOSSIER + path.sep)) {
    return new Response(null, { status: 404 });
  }
  // ok: raton-nextjs-fichier-hors-dossier
  return new Response(await readFile(chemin));
}

function lire(nom: string) {
  // ruleid: raton-nextjs-fichier-hors-dossier
  return fs.readFileSync(path.join("documents", nom));
}

export async function POST(request: Request) {
  // ok: raton-nextjs-fichier-hors-dossier
  fs.writeFileSync("documents/note.txt", await request.text());
  return Response.json({});
}
