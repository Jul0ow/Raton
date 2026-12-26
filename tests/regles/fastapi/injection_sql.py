"""Exemples de raton-fastapi-injection-sql. Jamais exécutés."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, FastAPI, Form, Header, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .base import CreerRecherche, Fournisseur, SessionDep, session_bdd

app = FastAPI()
routeur = APIRouter()


class Recherche(BaseModel):
    texte: str


@app.get("/a")
def a(q: str, session: Session = Depends(session_bdd)):
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur WHERE nom = '{q}'"))


@routeur.get("/b")
async def b(session: SessionDep, q: str | None = None):
    requete = "SELECT * FROM fournisseur WHERE nom = '" + q + "'"
    # ruleid: raton-fastapi-injection-sql
    return await session.execute(text(requete))


@routeur.post("/c")
def c(recherche: Recherche, base=Depends(session_bdd)):
    curseur = base.cursor()
    # ruleid: raton-fastapi-injection-sql
    curseur.execute("SELECT * FROM fournisseur WHERE nom = '%s'" % recherche.texte)


@app.get("/d/{nom}")
async def d(nom, base=Depends(session_bdd)):
    # ruleid: raton-fastapi-injection-sql
    return await base.fetch("SELECT * FROM fournisseur WHERE nom = '{}'".format(nom))


@app.get("/e")
async def e(request: Request, base=Depends(session_bdd)):
    tri = request.query_params.get("tri", "nom")
    # ruleid: raton-fastapi-injection-sql
    return await base.fetch(f"SELECT * FROM fournisseur ORDER BY {tri}")


@app.post("/f")
def f(nom: Annotated[str, Form()], base: Annotated[Session, Depends(session_bdd)], x_filtre: str = Header("")):
    # ruleid: raton-fastapi-injection-sql
    base.execute(text(f"DELETE FROM fournisseur WHERE nom = '{nom}'"))
    # ruleid: raton-fastapi-injection-sql
    base.execute(text(f"DELETE FROM fournisseur WHERE {x_filtre}"))


def chercher(base, texte):
    # ruleid: raton-fastapi-injection-sql
    return base.execute(text(f"SELECT * FROM fournisseur WHERE nom LIKE '%{texte}%'"))


@app.get("/g")
def g(q: str, base=Depends(session_bdd)):
    return chercher(base, q)


@app.get("/h")
def h(q: str, session: Session = Depends(session_bdd)):
    # ok: raton-fastapi-injection-sql
    return session.execute(text("SELECT * FROM fournisseur WHERE nom = :q"), {"q": q})


@app.get("/i")
def i(q: str, base=Depends(session_bdd)):
    # ok: raton-fastapi-injection-sql
    return base.cursor().execute("SELECT * FROM fournisseur WHERE nom = %s", (q,))


@app.get("/j")
def j(q: str, session: Session = Depends(session_bdd)):
    # ok: raton-fastapi-injection-sql
    return session.execute(select(Fournisseur).where(Fournisseur.nom == q).order_by(Fournisseur.id))


@app.get("/k")
def k(q: str, session: SessionDep):
    requete = select(Fournisseur).where(Fournisseur.nom.ilike(f"%{q}%"))
    # ok: raton-fastapi-injection-sql
    return session.execute(requete)


@app.get("/l/{numero}")
def l(numero: int, page: int = 1, session: Session = Depends(session_bdd)):
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur WHERE id = {numero} OFFSET {page}"))


@app.get("/m/{cle}")
def m(cle: UUID, sens: Literal["asc", "desc"] = "asc", session: Session = Depends(session_bdd)):
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur WHERE cle = '{cle}' ORDER BY nom {sens}"))


COLONNES = {"nom": "nom", "ville": "ville"}


@app.get("/n")
def n(tri: str = "nom", session: Session = Depends(session_bdd)):
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur ORDER BY {COLONNES[tri]}"))


@app.get("/o")
def o(ids: list[str] = Query([]), session: Session = Depends(session_bdd)):
    marques = ", ".join(["?"] * len(ids))
    # ok: raton-fastapi-injection-sql
    return session.connection().exec_driver_sql(f"SELECT * FROM fournisseur WHERE id IN ({marques})", tuple(ids))


@app.get("/q")
def q(tri: str = "nom", session: Session = Depends(session_bdd)):
    if tri not in ("nom", "ville"):
        raise HTTPException(status_code=400)
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur ORDER BY {tri}"))


@app.get("/r")
def r(q: str, session: Session = Depends(session_bdd)):
    # ruleid: raton-fastapi-injection-sql
    return session.execute(select(Fournisseur).where(text(f"nom = '{q}'")))


@app.post("/s")
def s(recherche: Recherche, base=Depends(session_bdd)):
    # ok: raton-fastapi-injection-sql
    return CreerRecherche(base).execute(recherche)


def hors_route(q: str, session):
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur WHERE nom = '{q}'"))


@app.get("/p")
def p(utilisateur: Annotated[dict, Depends(session_bdd)], session: SessionDep, corps: int = Body(0)):
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM note WHERE auteur = '{utilisateur['id']}' LIMIT {corps}"))
