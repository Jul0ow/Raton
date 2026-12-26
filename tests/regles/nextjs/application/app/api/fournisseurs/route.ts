// La route est ici, la requête dans lib/base.ts.
import { NextRequest, NextResponse } from "next/server";
import { chercherParNom, chercherParVille } from "../../../lib/base";

export async function GET(request: NextRequest) {
  const nom = request.nextUrl.searchParams.get("nom") ?? "";
  return NextResponse.json(await chercherParNom(nom));
}

export async function POST(request: NextRequest) {
  const { ville } = await request.json();
  return NextResponse.json(await chercherParVille(ville));
}
