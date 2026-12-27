// Exemples de raton-nextjs-page-piegee : page du serveur. Jamais exécutés.
import DOMPurify from "isomorphic-dompurify";

export default async function Page({ searchParams }: { searchParams: Promise<{ texte: string }> }) {
  const { texte } = await searchParams;
  return (
    <main>
      {/* ruleid: raton-nextjs-page-piegee */}
      <div dangerouslySetInnerHTML={{ __html: texte }} />
      {/* ruleid: raton-nextjs-page-piegee */}
      <div dangerouslySetInnerHTML={{ __html: `<b>${texte}</b>` }} />
      {/* ok: raton-nextjs-page-piegee */}
      <div dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize(texte) }} />
      {/* ok: raton-nextjs-page-piegee */}
      <div dangerouslySetInnerHTML={{ __html: "<b>fixe</b>" }} />
      {/* ok: raton-nextjs-page-piegee */}
      <p>{texte}</p>
      <Encadre texte={texte} />
    </main>
  );
}

function Encadre({ texte }: { texte: string }) {
  return <p>{texte}</p>;
}
