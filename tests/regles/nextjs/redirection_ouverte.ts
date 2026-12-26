// Exemples de raton-nextjs-redirection-ouverte. Jamais exécutés.
import { redirect } from "next/navigation";
import { NextRequest, NextResponse } from "next/server";

const PAGES: Record<string, string> = { fiches: "/fiches" };

export async function GET(request: NextRequest) {
  const suite = request.nextUrl.searchParams.get("suite") ?? "/";
  if (suite === "a") {
    // ruleid: raton-nextjs-redirection-ouverte
    redirect(suite);
  }
  if (suite === "b") {
    // ruleid: raton-nextjs-redirection-ouverte
    return NextResponse.redirect(suite);
  }
  if (suite === "c") {
    // ruleid: raton-nextjs-redirection-ouverte
    return NextResponse.redirect(new URL(suite, request.url));
  }
  if (suite === "d") {
    return suivre(suite);
  }
  if (suite === "e") {
    // ok: raton-nextjs-redirection-ouverte
    redirect("/");
  }
  if (suite === "f") {
    // ok: raton-nextjs-redirection-ouverte
    redirect(PAGES[suite] ?? "/");
  }
  if (suite === "g") {
    // ok: raton-nextjs-redirection-ouverte
    redirect(`/fiches/${suite}`);
  }
  const adresse = request.nextUrl.clone();
  adresse.pathname = "/connexion";
  if (suite === "h") {
    // ok: raton-nextjs-redirection-ouverte
    return NextResponse.redirect(adresse);
  }
  // ok: raton-nextjs-redirection-ouverte
  return NextResponse.redirect(new URL("/connexion", request.url));
}

function suivre(adresse: string) {
  // ruleid: raton-nextjs-redirection-ouverte
  return NextResponse.redirect(adresse);
}
