"""Exemples de raton-fastapi-injection-sql : formes de la donnée et de la requête. Jamais exécutés."""

from fastapi import APIRouter, Depends
from sqlalchemy import text

from .base import SessionDep, session_bdd

routeur = APIRouter()


@routeur.get("/a")
def a(q: str, session=Depends(session_bdd)):
    requete = "SELECT * FROM fournisseur WHERE nom = '" + q + "'"
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(requete))


@routeur.get("/b")
def b(q: str | None = None, session=Depends(session_bdd)):
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur WHERE nom = '{q}'"))


@routeur.get("/c")
async def c(session: SessionDep, q: str):
    # ruleid: raton-fastapi-injection-sql
    return await session.execute(text(f"SELECT * FROM fournisseur WHERE nom = '{q}'"))


@routeur.get("/d")
def d(q: str, session=Depends(session_bdd)):
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text("SELECT * FROM fournisseur WHERE nom = '" + q + "'"))


@routeur.get("/e")
def e(q: str, session=Depends(session_bdd)):
    requete = f"SELECT * FROM fournisseur WHERE nom = '{q}'"
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(requete))


@routeur.get("/f")
def f(q: str, session=Depends(session_bdd)):
    requete = "SELECT * FROM fournisseur"
    if q:
        requete += f" WHERE nom = '{q}'"
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(requete))


class Depot:
    def __init__(self, session):
        self.session = session

    def par_ville(self, ville):
        # ruleid: raton-fastapi-injection-sql
        return self.session.execute(text(f"SELECT * FROM fournisseur WHERE ville = '{ville}'"))

    def par_pays(self, pays):
        # ruleid: raton-fastapi-injection-sql
        return self.session.execute(text(f"SELECT * FROM fournisseur WHERE pays = '{pays}'"))

    def par_nom(self, nom):
        # ruleid: raton-fastapi-injection-sql
        return self.session.execute(text(f"SELECT * FROM fournisseur WHERE nom = '{nom}'"))


@routeur.get("/g")
def g(ville: str, session=Depends(session_bdd)):
    return Depot(session).par_ville(ville)


@routeur.get("/h")
def h(pays: str, session=Depends(session_bdd)):
    depot = Depot(session)
    return depot.par_pays(pays)


@routeur.get("/i")
def i(nom: str, depot: Depot = Depends()):
    return depot.par_nom(nom)
