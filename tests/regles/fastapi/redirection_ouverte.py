"""Exemples de raton-fastapi-redirection-ouverte. Jamais exécutés."""

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse

app = FastAPI()
PAGES = {"fiches": "/fiches", "accueil": "/"}


@app.get("/a")
def a(suite: str = "/"):
    # ruleid: raton-fastapi-redirection-ouverte
    return RedirectResponse(suite)


@app.get("/b")
def b(request: Request):
    # ruleid: raton-fastapi-redirection-ouverte
    return RedirectResponse(url=request.query_params["suite"], status_code=303)


def rediriger(adresse):
    # ruleid: raton-fastapi-redirection-ouverte
    return RedirectResponse(adresse)


@app.get("/c")
def c(suite: str):
    return rediriger(suite)


@app.get("/e")
def e(suite: str):
    # ruleid: raton-fastapi-redirection-ouverte
    return RedirectResponse(f"/{suite}")


@app.get("/f")
def f(suite: str):
    # ok: raton-fastapi-redirection-ouverte
    return RedirectResponse(PAGES.get(suite, "/"))


@app.get("/d/{matricule}")
def d(request: Request, matricule: str):
    # ok: raton-fastapi-redirection-ouverte
    RedirectResponse("/")
    # ok: raton-fastapi-redirection-ouverte
    RedirectResponse(f"/fiches/{matricule}")
    # ok: raton-fastapi-redirection-ouverte
    return RedirectResponse(request.url_for("accueil"))
