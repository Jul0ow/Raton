"use server";
// Actions du serveur : tout paramètre vient de l'appelant. Jamais exécuté.
import { exec, execFile } from "node:child_process";
import { redirect } from "next/navigation";
import { pool } from "./base";

export async function chercher(etat: unknown, formulaire: FormData) {
  const nom = formulaire.get("nom");
  // ruleid: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur WHERE nom = '${nom}'`);
  // ok: raton-nextjs-injection-sql
  await pool.query("SELECT * FROM fournisseur WHERE nom = $1", [nom]);
}

export async function convertir(nom: string) {
  // ruleid: raton-nextjs-commande-systeme
  exec(`convert ${nom} sortie.png`);
  // ok: raton-nextjs-commande-systeme
  execFile("convert", [nom, "sortie.png"]);
}

export const suivre = async (suite: string) => {
  // ruleid: raton-nextjs-redirection-ouverte
  redirect(suite);
};
