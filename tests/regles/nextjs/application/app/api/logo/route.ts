// La route est ici, l'appel sortant dans lib/logo.ts, importé par l'alias « @/ ».
import { NextRequest } from "next/server";
import { recuperer } from "@/lib/logo";

export async function GET(request: NextRequest) {
  return recuperer(request.nextUrl.searchParams.get("url")!);
}
