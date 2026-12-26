// Exemples de raton-nextjs-commande-systeme : formes de promisify. Jamais exécutés.
import { exec } from "node:child_process";
import util, { promisify } from "node:util";

const execAsync = util.promisify(exec);
const lancer = promisify(require("child_process").exec);
const lire = util.promisify(require("fs").readFile);

export async function POST(request: Request) {
  const { nom } = await request.json();
  // ruleid: raton-nextjs-commande-systeme
  await execAsync(`convert ${nom}`);
  // ruleid: raton-nextjs-commande-systeme
  await lancer("convert " + nom);
  // ruleid: raton-nextjs-commande-systeme
  await promisify(exec)(`convert ${nom}`);
  // ok: raton-nextjs-commande-systeme
  await execAsync("uptime");
  // ok: raton-nextjs-commande-systeme
  await lire(nom);
  return Response.json({});
}
