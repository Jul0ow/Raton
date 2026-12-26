// Exemples de deux règles Next.js : serveur fixe, ou celui de l'application. Jamais exécutés.
import { NextRequest, NextResponse } from "next/server";
import { pool } from "./base";
import { lireAdresse } from "./configuration";

const HOTE = "sirh.example.com";
const PORT = 8443;

export async function GET(request: Request, contexte: { params: Promise<{ id: string }> }) {
  const { id } = await contexte.params;
  const apiUrl = lireAdresse();
  // ok: raton-nextjs-adresse-choisie
  await fetch(`https://${HOTE}/fournisseurs/${id}`);
  // ok: raton-nextjs-adresse-choisie
  await fetch(`${apiUrl}/fournisseurs/${id}`);
  // ok: raton-nextjs-adresse-choisie
  await fetch(`https://${apiUrl}/fournisseurs/${id}?a=${id}`);
  // ok: raton-nextjs-adresse-choisie
  await fetch(apiUrl + "/fournisseurs/" + id);
  // ruleid: raton-nextjs-adresse-choisie
  await fetch(`${apiUrl}${id}`);
  // ruleid: raton-nextjs-adresse-choisie
  await fetch(`https://${id}/fournisseurs`);
  // ruleid: raton-nextjs-adresse-choisie
  return fetch(id === "a" ? "https://sirh.example.com/a" : id);
}

export async function POST(request: Request) {
  const { serveur, id } = await request.json();
  // ruleid: raton-nextjs-adresse-choisie
  await fetch(`${serveur}/fournisseurs/${id}`);
  // ruleid: raton-nextjs-adresse-choisie
  await fetch(`https://${serveur}/fournisseurs/${id}`);
  // ruleid: raton-nextjs-adresse-choisie
  await fetch(`https://${HOTE}:${serveur}/fournisseurs/12`);
  // ruleid: raton-nextjs-adresse-choisie
  await fetch(`https://${lireAdresse()}:${serveur}/fournisseurs/12`);
  // ok: raton-nextjs-adresse-choisie
  await fetch(`https://${HOTE}:${PORT}/fournisseurs/${id}`);
  // ruleid: raton-nextjs-adresse-choisie
  return fetch(serveur + "/fournisseurs/" + id);
}

export async function PUT(request: NextRequest) {
  const { searchParams, origin } = new URL(request.url);
  const suite = searchParams.get("suite") ?? "/";
  if (!searchParams.get("code")) {
    // ok: raton-nextjs-redirection-ouverte
    return NextResponse.redirect(`${origin}/auth/erreur`);
  }
  // ok: raton-nextjs-adresse-choisie
  await fetch(`${origin}/api/session`);
  // ruleid: raton-nextjs-adresse-choisie
  await fetch(searchParams.get("retour")!);
  // ruleid: raton-nextjs-redirection-ouverte
  return NextResponse.redirect(suite);
}

export async function DELETE(request: Request) {
  const url = new URL(request.url);
  // ruleid: raton-nextjs-injection-sql
  await pool.query(`DELETE FROM fournisseur WHERE nom = '${url.searchParams.get("nom")}'`);
  // ruleid: raton-nextjs-injection-sql
  await pool.query(`DELETE FROM visite WHERE page = '${url.pathname}'`);
  // ruleid: raton-nextjs-injection-sql
  await pool.query(`DELETE FROM fournisseur WHERE id = ${new URL(request.url).searchParams.get("id")}`);
  // ruleid: raton-nextjs-redirection-ouverte
  if (url.searchParams.has("a")) return NextResponse.redirect(url.searchParams.get("a")!);
  url.pathname = "/connexion";
  // ok: raton-nextjs-redirection-ouverte
  return NextResponse.redirect(url);
}
