// Ancien routeur (pages/api), en JavaScript. Jamais exécuté.
import { exec } from "child_process";
import { pool } from "../../lib/base";

export default async function handler(req, res) {
  const { nom, suite } = req.query;
  // ruleid: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur WHERE nom = '${nom}'`);
  // ok: raton-nextjs-injection-sql
  await pool.query("SELECT * FROM fournisseur WHERE nom = $1", [nom]);
  // ruleid: raton-nextjs-commande-systeme
  exec("convert " + req.body.fichier);
  // ruleid: raton-nextjs-redirection-ouverte
  res.redirect(307, suite);
}
