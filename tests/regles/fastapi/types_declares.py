"""Exemples de plusieurs règles FastAPI : types qui portent, ou non, un texte libre. Jamais exécutés."""

import datetime
from decimal import Decimal
from typing import Annotated, Any, List, Literal, Optional, Union
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, Path, Query
from pydantic import BaseModel
from sqlalchemy import text

from .base import CurrentUser, DbSession, SessionDep, session_bdd

app = FastAPI()


class TestConnection(BaseModel):
    url: str


class CreateSession(BaseModel):
    nom: str


class CurrentAddress(BaseModel):
    ville: str


@app.get("/a")
def a(cle: Union[int, str], session=Depends(session_bdd)):
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur WHERE cle = '{cle}'"))


@app.get("/b")
def b(cle: Annotated[Union[int, str], Query()], session=Depends(session_bdd)):
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur WHERE cle = '{cle}'"))


@app.get("/c")
def c(paire: tuple[int, str], session=Depends(session_bdd)):
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur WHERE cle = '{paire}'"))


@app.post("/d")
def d(valeurs: list, tout: Any, session=Depends(session_bdd)):
    # ruleid: raton-fastapi-injection-sql
    session.execute(text(f"SELECT * FROM fournisseur WHERE cle = '{valeurs}'"))
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur WHERE cle = '{tout}'"))


@app.post("/e")
def e(connexion: TestConnection):
    # ruleid: raton-fastapi-adresse-choisie
    return httpx.get(connexion.url).status_code


@app.post("/f")
def f(nouvelle: CreateSession, adresse: CurrentAddress, session=Depends(session_bdd)):
    # ruleid: raton-fastapi-injection-sql
    session.execute(text(f"INSERT INTO session (nom) VALUES ('{nouvelle.nom}')"))
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur WHERE ville = '{adresse.ville}'"))


@app.get("/g/{numero}")
def g(
    numero: Annotated[int, Path(ge=1)],
    session: DbSession,
    page: Annotated[Optional[int], Query(description="un texte, str")] = None,
    ids: Annotated[list[int] | None, Query()] = None,
    autres: Optional[List[int]] = None,
    jour: datetime.date | None = None,
    prix: Union[Decimal, float, None] = None,
    sens: Literal["asc", "desc"] = "asc",
    cles: Annotated[list[Union[int, UUID]], Query()] = [],
):
    # ok: raton-fastapi-injection-sql
    session.execute(text(f"SELECT * FROM fournisseur WHERE id = {numero} OFFSET {page}"))
    # ok: raton-fastapi-injection-sql
    session.execute(text(f"SELECT * FROM fournisseur WHERE id IN ({ids}) OR id IN ({autres}) OR cle IN ({cles})"))
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur WHERE jour = '{jour}' AND prix < {prix} ORDER BY nom {sens}"))


@app.get("/h")
def h(utilisateur: CurrentUser, session: SessionDep):
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM note WHERE auteur = '{utilisateur.id}'"))
