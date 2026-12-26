// Exemples de raton-nextjs-injection-sql : page exportée à part. Jamais exécutés.
import { pool } from "./base";

type Recherche = { searchParams: Promise<{ tri: string }> };

const Page = async ({ searchParams }: Recherche) => {
  const { tri } = await searchParams;
  // ruleid: raton-nextjs-injection-sql
  const { rows } = await pool.query(`SELECT * FROM fournisseur ORDER BY ${tri}`);
  return <p>{rows.length}</p>;
};

const Ligne = async ({ params }: { params: { tri: string } }) => {
  // ok: raton-nextjs-injection-sql
  const { rows } = await pool.query(`SELECT * FROM fournisseur ORDER BY ${params.tri}`);
  return <p>{rows.length}</p>;
};

export default Page;
