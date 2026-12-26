"""Exemples de plusieurs règles FastAPI : la valeur est-elle vraiment contrôlée ? Jamais exécutés."""

import logging

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import text

from .base import session_bdd

app = FastAPI()
journal = logging.getLogger(__name__)
cache = {}
TRIS = ("nom", "ville")
COLONNES = {"nom": "nom", "ville": "ville"}
PAGES = {"fiches": "/fiches"}
TRI_PAR_DEFAUT = "nom"


@app.get("/a")
def a(tri: str, session=Depends(session_bdd)):
    if tri not in cache:
        # ruleid: raton-fastapi-injection-sql
        cache[tri] = session.execute(text(f"SELECT * FROM fournisseur ORDER BY {tri}")).all()
    return cache[tri]


@app.get("/b")
def b(tri: str, session=Depends(session_bdd)):
    if tri not in TRIS:
        journal.warning("tri inconnu")
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur ORDER BY {tri}"))


@app.get("/c")
def c(tri: str, session=Depends(session_bdd)):
    if tri not in TRIS:
        journal.warning("tri inconnu")
        raise HTTPException(status_code=400)
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur ORDER BY {tri}"))


@app.get("/d")
def d(tri: str, session=Depends(session_bdd)):
    if tri not in TRIS:
        return []
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur ORDER BY {tri}"))


@app.get("/e")
def e(tri: str, session=Depends(session_bdd)):
    if tri not in TRIS:
        tri = "nom"
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur ORDER BY {tri}"))


@app.get("/f")
def f(tri: str, session=Depends(session_bdd)):
    if tri not in TRIS:
        tri = TRI_PAR_DEFAUT
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur ORDER BY {tri}"))


@app.get("/g")
def g(tris: str, session=Depends(session_bdd)):
    lignes = []
    for tri in tris.split(","):
        if tri not in TRIS:
            continue
        # ok: raton-fastapi-injection-sql
        lignes += session.execute(text(f"SELECT * FROM fournisseur ORDER BY {tri}")).all()
    return lignes


@app.get("/h")
def h(tri: str, session=Depends(session_bdd)):
    colonne = COLONNES.get(tri, tri)
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur ORDER BY {colonne}"))


@app.get("/i")
def i(tri: str, session=Depends(session_bdd)):
    colonne = COLONNES.get(tri)
    # ok: raton-fastapi-injection-sql
    session.execute(text(f"SELECT * FROM fournisseur ORDER BY {colonne}"))
    colonne = COLONNES.get(tri, "nom")
    # ok: raton-fastapi-injection-sql
    session.execute(text(f"SELECT * FROM fournisseur ORDER BY {colonne}"))
    colonne = COLONNES.get(tri, TRI_PAR_DEFAUT)
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur ORDER BY {colonne}"))


@app.get("/j")
def j(suite: str = "/"):
    # ruleid: raton-fastapi-redirection-ouverte
    return RedirectResponse(PAGES.get(suite, suite))


@app.get("/k")
def k(suite: str | None = None):
    # ruleid: raton-fastapi-redirection-ouverte
    return RedirectResponse("/accueil" if not suite else suite)


@app.get("/l")
def l(suite: str | None = None):
    # ok: raton-fastapi-redirection-ouverte
    return RedirectResponse("/accueil" if not suite else f"/fiches/{suite}")


@app.get("/m")
def m(url: str | None = None):
    # ruleid: raton-fastapi-adresse-choisie
    return httpx.get("https://logos.example.com/defaut" if url is None else url).content


@app.get("/n")
def n(numero: str):
    # ok: raton-fastapi-adresse-choisie
    return httpx.get("https://logos.example.com/defaut" if not numero else f"https://logos.example.com/{numero}").content
