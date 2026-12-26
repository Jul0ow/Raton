// Exemples de raton-nextjs-injection-sql. Jamais exécutés.
import { NextRequest, NextResponse } from "next/server";
import { cookies, headers } from "next/headers";
import { eq, sql } from "drizzle-orm";
import { base, pool, prisma } from "./base";
import { fournisseurs } from "./schema";

export async function GET(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const q = request.nextUrl.searchParams.get("q");
  const { id } = await params;
  // ruleid: raton-nextjs-injection-sql
  await prisma.$queryRawUnsafe(`SELECT * FROM fournisseur WHERE nom = '${q}'`);
  // ruleid: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur WHERE nom = '${q}'`);
  // ruleid: raton-nextjs-injection-sql
  await pool.query("SELECT * FROM fournisseur WHERE id = " + id);
  // ruleid: raton-nextjs-injection-sql
  await base.execute(sql.raw(`SELECT * FROM fournisseur ORDER BY ${q}`));

  // ok: raton-nextjs-injection-sql
  await prisma.$queryRaw`SELECT * FROM fournisseur WHERE nom = ${q}`;
  // ok: raton-nextjs-injection-sql
  await prisma.$queryRawUnsafe("SELECT * FROM fournisseur WHERE nom = $1", q);
  // ok: raton-nextjs-injection-sql
  await pool.query("SELECT * FROM fournisseur WHERE nom = $1", [q]);
  // ok: raton-nextjs-injection-sql
  await pool.query({ text: "SELECT * FROM fournisseur WHERE nom = $1", values: [q] });
  // ok: raton-nextjs-injection-sql
  await base.execute(sql`SELECT * FROM fournisseur WHERE nom = ${q}`);
  // ok: raton-nextjs-injection-sql
  await base.select().from(fournisseurs).where(eq(fournisseurs.nom, q ?? ""));
  // ok: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur LIMIT ${Number(request.nextUrl.searchParams.get("n"))}`);
  return NextResponse.json({});
}

export async function POST(request: Request) {
  const { nom, tri } = await request.json();
  const requete = "SELECT * FROM fournisseur WHERE nom = '" + nom + "'";
  // ruleid: raton-nextjs-injection-sql
  await pool.query(requete);
  // ruleid: raton-nextjs-injection-sql
  await pool.query({ text: `SELECT * FROM fournisseur WHERE nom = '${nom}'` });
  if (!["nom", "ville"].includes(tri)) {
    return NextResponse.json({}, { status: 400 });
  }
  // ok: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur ORDER BY ${tri}`);
  return NextResponse.json({});
}

const COLONNES: Record<string, string> = { nom: "nom", ville: "ville" };

export const PUT = async (request: NextRequest) => {
  const { searchParams } = new URL(request.url);
  const langue = (await headers()).get("accept-language");
  const equipe = (await cookies()).get("equipe")?.value;
  // ruleid: raton-nextjs-injection-sql
  await pool.query(`UPDATE fournisseur SET nom = '${searchParams.get("nom")}'`);
  // ruleid: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur WHERE langue = '${langue}'`);
  // ruleid: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur WHERE equipe = '${equipe}'`);
  // ok: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur ORDER BY ${COLONNES[searchParams.get("tri") ?? "nom"]}`);
  return NextResponse.json({});
};

function chercher(nom: string | null) {
  // ruleid: raton-nextjs-injection-sql
  return pool.query(`SELECT * FROM fournisseur WHERE nom = '${nom}'`);
}

export async function DELETE(request: NextRequest) {
  const { searchParams } = request.nextUrl;
  return NextResponse.json(await chercher(searchParams.get("nom")));
}

export async function tacheInterne(nom: string) {
  // ok: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur WHERE nom = '${nom}'`);
}
