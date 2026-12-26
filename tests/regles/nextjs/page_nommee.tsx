// Exemples de raton-nextjs-injection-sql : page exportée à part, et liens préparés. Jamais exécutés.
import { pool } from "./base";

async function Page({ params, searchParams }: { params: { id: string }; searchParams: Promise<{ tri: string }> }) {
  // ruleid: raton-nextjs-injection-sql
  await pool.query(`SELECT * FROM fournisseur WHERE id = ${params.id}`);
  const { tri } = await searchParams;
  // ruleid: raton-nextjs-injection-sql
  const { rows } = await pool.query(`SELECT * FROM fournisseur ORDER BY ${tri}`);
  return <p>{rows.length}</p>;
}

export default Page;
