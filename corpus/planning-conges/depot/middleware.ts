import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

// oauth2-proxy, devant l'application, authentifie les salariés par le SSO de l'entreprise.
// Il transmet leur identité et leurs groupes dans les en-têtes X-Forwarded-*, après avoir
// retiré ceux que le navigateur aurait envoyés.
const GROUPE_RH = "rh";

export function middleware(request: NextRequest) {
  const groupes = (request.headers.get("x-forwarded-groups") ?? "")
    .split(",")
    .map((groupe) => groupe.trim());
  if (!groupes.includes(GROUPE_RH)) {
    return new NextResponse("Accès réservé aux ressources humaines", { status: 403 });
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/admin/:path*"],
};
