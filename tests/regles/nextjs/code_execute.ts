// Exemples de raton-nextjs-code-execute. Jamais exécutés.
import vm from "node:vm";

export async function POST(request: Request) {
  const { formule } = await request.json();
  // ruleid: raton-nextjs-code-execute
  eval(formule);
  // ruleid: raton-nextjs-code-execute
  new Function("x", `return ${formule}`)(1);
  // ruleid: raton-nextjs-code-execute
  vm.runInNewContext(formule, {});
  calculer(formule);

  // ok: raton-nextjs-code-execute
  JSON.parse(formule);
  // ok: raton-nextjs-code-execute
  eval("1 + 1");
  return Response.json({});
}

function calculer(formule: string) {
  // ruleid: raton-nextjs-code-execute
  return eval("2 * (" + formule + ")");
}
