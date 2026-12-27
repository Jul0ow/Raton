// Exemples de raton-nextjs-commande-systeme. Jamais exécutés.
import child_process, { execFile, execSync, spawn } from "node:child_process";
import { promisify } from "node:util";

const execAsync = promisify(child_process.exec);

export async function POST(request: Request) {
  const { nom } = await request.json();
  // ruleid: raton-nextjs-commande-systeme
  execSync("convert " + nom);
  // ruleid: raton-nextjs-commande-systeme
  child_process.exec(`convert ${nom}`);
  // ruleid: raton-nextjs-commande-systeme
  spawn(`convert ${nom}`, { shell: true });
  // ruleid: raton-nextjs-commande-systeme
  spawn("sh", ["-c", `convert ${nom}`]);
  // ruleid: raton-nextjs-commande-systeme
  await execAsync(`convert ${nom}`);
  convertir(nom);

  // ok: raton-nextjs-commande-systeme
  execFile("convert", [nom]);
  // ok: raton-nextjs-commande-systeme
  spawn("convert", [nom]);
  // ok: raton-nextjs-commande-systeme
  execSync("uptime");
  const morceaux = /^(\w+)/.exec(nom);
  // ok: raton-nextjs-commande-systeme
  return Response.json({ morceaux });
}

function convertir(fichier: string) {
  // ruleid: raton-nextjs-commande-systeme
  execSync(`convert ${fichier}`);
}
