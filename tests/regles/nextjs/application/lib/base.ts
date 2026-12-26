// Requêtes appelées par app/api/fournisseurs/route.ts.
import { Pool } from "pg";

const pool = new Pool();

export async function chercherParNom(nom: string) {
  // ruleid: raton-nextjs-injection-sql
  return (await pool.query(`SELECT * FROM fournisseur WHERE nom LIKE '%${nom}%'`)).rows;
}

export const chercherParVille = async (ville: string) => {
  // ruleid: raton-nextjs-injection-sql
  const { rows } = await pool.query(`SELECT * FROM fournisseur WHERE ville = '${ville}'`);
  return rows;
};

export async function compter(etat: string) {
  // ok: raton-nextjs-injection-sql
  return pool.query(`SELECT count(*) FROM fournisseur WHERE etat = '${etat}'`);
}
