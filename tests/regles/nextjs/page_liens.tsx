// Exemples de raton-nextjs-injection-sql : une variable params à soi. Jamais exécutés.
import { pool } from "./base";

export default async function Page({ searchParams }: { searchParams: Promise<{ tri: string }> }) {
  const params = new URLSearchParams({ page: "2" });
  const { tri } = await searchParams;
  // ruleid: raton-nextjs-injection-sql
  const { rows } = await pool.query(`SELECT * FROM fournisseur ORDER BY ${tri}`);
  // ok: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur OFFSET ${params.get("page")}`);
  return <a href={`?${params}`}>{rows.length}</a>;
}
