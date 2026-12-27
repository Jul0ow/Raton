// Exemples de raton-nextjs-injection-sql : page sans nom. Jamais exécutés.
import { pool } from "./base";

export default async ({ searchParams }: { searchParams: Promise<{ tri: string }> }) => {
  const { tri } = await searchParams;
  // ruleid: raton-nextjs-injection-sql
  const { rows } = await pool.query(`SELECT * FROM fournisseur ORDER BY ${tri}`);
  return <p>{rows.length}</p>;
};
