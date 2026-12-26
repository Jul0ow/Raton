// Appel sortant fait pour app/api/logo/route.ts.
export async function recuperer(adresse: string) {
  // ruleid: raton-nextjs-adresse-choisie
  return fetch(adresse);
}
