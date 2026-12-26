// Exemples de raton-nextjs-adresse-choisie. Jamais exécutés.
import axios from "axios";
import { NextRequest, NextResponse } from "next/server";
import { configuration } from "./configuration";

const SIRH = "https://sirh.example.com";
const HOTES = new Set(["sirh.example.com", "logos.example.com"]);

export async function GET(request: NextRequest, contexte: { params: Promise<{ id: string }> }) {
  const url = request.nextUrl.searchParams.get("url")!;
  const { id } = await contexte.params;
  // ruleid: raton-nextjs-adresse-choisie
  await fetch(url);
  // ruleid: raton-nextjs-adresse-choisie
  await axios.get(url);
  // ruleid: raton-nextjs-adresse-choisie
  await axios({ method: "get", url });
  // ruleid: raton-nextjs-adresse-choisie
  await fetch(`https://${id}.example.com/logo.png`);
  // ruleid: raton-nextjs-adresse-choisie
  await fetch(`${SIRH}${url}`);
  await telecharger(url);

  // ok: raton-nextjs-adresse-choisie
  await fetch(`https://sirh.example.com/api/salaries/${id}`);
  // ok: raton-nextjs-adresse-choisie
  await fetch(`${SIRH}/api/salaries/${id}`);
  // ok: raton-nextjs-adresse-choisie
  await fetch(`${process.env.SIRH_URL}/api/salaries/${id}`);
  // ok: raton-nextjs-adresse-choisie
  await fetch(configuration.sirhUrl + "/api/salaries/" + id);
  // ok: raton-nextjs-adresse-choisie
  await fetch("/api/recherche", { method: "POST", body: JSON.stringify({ url }) });
  return NextResponse.json({});
}

async function telecharger(adresse: string) {
  // ruleid: raton-nextjs-adresse-choisie
  return fetch(adresse, { redirect: "follow" });
}

export async function POST(request: Request) {
  const { adresse } = await request.json();
  if (!HOTES.has(new URL(adresse).hostname)) {
    return NextResponse.json({}, { status: 400 });
  }
  // ok: raton-nextjs-adresse-choisie
  return fetch(adresse);
}
