// Exemples de raton-nextjs-page-piegee : route. Jamais exécutés.
import { NextRequest, NextResponse } from "next/server";

export async function GET(request: NextRequest) {
  const nom = request.nextUrl.searchParams.get("nom");
  if (nom === "a") {
    // ruleid: raton-nextjs-page-piegee
    return new Response(`<p>${nom}</p>`, { headers: { "Content-Type": "text/html" } });
  }
  if (nom === "b") {
    // ruleid: raton-nextjs-page-piegee
    return new NextResponse("<p>" + nom + "</p>", { status: 200, headers: { "content-type": "text/html; charset=utf-8" } });
  }
  if (nom === "c") {
    return page(nom);
  }
  if (nom === "d") {
    // ok: raton-nextjs-page-piegee
    return new Response(nom, { headers: { "Content-Type": "text/plain" } });
  }
  // ok: raton-nextjs-page-piegee
  return Response.json({ nom });
}

function page(titre: string) {
  // ruleid: raton-nextjs-page-piegee
  return new Response(`<h1>${titre}</h1>`, { headers: { "Content-Type": "text/html" } });
}
