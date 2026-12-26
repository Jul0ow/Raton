// Exemples de plusieurs règles Next.js : la valeur est-elle vraiment contrôlée ? Jamais exécutés.
import { notFound } from "next/navigation";
import { NextRequest, NextResponse } from "next/server";
import { pool } from "./base";

const TRIS = ["nom", "ville"];
const EQUIPES = new Set(["paie", "achats"]);
const COLONNES: Record<string, string> = { nom: "nom", ville: "ville" };
const cache = new Map<string, unknown>();

export async function GET(request: NextRequest) {
  const tri = request.nextUrl.searchParams.get("tri")!;
  if (!cache.has(tri)) {
    // ruleid: raton-nextjs-injection-sql
    cache.set(tri, await pool.query(`SELECT * FROM fournisseur ORDER BY ${tri}`));
  }
  return NextResponse.json(cache.get(tri));
}

export async function POST(request: Request) {
  const { tri } = await request.json();
  if (!TRIS.includes(tri)) {
    console.warn("tri inconnu");
  }
  // ruleid: raton-nextjs-injection-sql
  return NextResponse.json(await pool.query(`SELECT * FROM fournisseur ORDER BY ${tri}`));
}

export async function PUT(request: Request) {
  const { tri, equipe, colonne, sens } = await request.json();
  if (!TRIS.includes(tri)) return NextResponse.json({}, { status: 400 });
  // ok: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur ORDER BY ${tri}`);
  if (!EQUIPES.has(equipe)) {
    console.warn("équipe inconnue");
    throw new Error("équipe inconnue");
  }
  // ok: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur WHERE equipe = '${equipe}'`);
  if (!(colonne in COLONNES)) {
    notFound();
  }
  // ok: raton-nextjs-injection-sql
  await pool.query(`SELECT ${colonne} FROM fournisseur`);
  if (!TRIS.includes(sens)) throw new Error("sens inconnu");
  // ok: raton-nextjs-injection-sql
  return NextResponse.json(await pool.query(`SELECT * FROM fournisseur ORDER BY ${sens}`));
}

export async function PATCH(request: Request) {
  let { tri } = await request.json();
  if (!TRIS.includes(tri)) {
    tri = "nom";
  }
  // ok: raton-nextjs-injection-sql
  return NextResponse.json(await pool.query(`SELECT * FROM fournisseur ORDER BY ${tri}`));
}
