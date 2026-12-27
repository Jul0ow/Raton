"""Exemples de raton-fastapi-page-piegee. Jamais exécutés."""

import html

import jinja2
from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

app = FastAPI()
gabarits = Jinja2Templates(directory="gabarits")


@app.get("/a")
def a(nom: str):
    # ruleid: raton-fastapi-page-piegee
    return HTMLResponse(f"<p>Bonjour {nom}</p>")


@app.get("/b")
def b(nom: str):
    # ruleid: raton-fastapi-page-piegee
    return HTMLResponse(content="<p>" + nom + "</p>", status_code=200)


@app.get("/c")
def c(modele: str):
    # ruleid: raton-fastapi-page-piegee
    jinja2.Template(modele).render()
    # ruleid: raton-fastapi-page-piegee
    return jinja2.Environment(autoescape=True).from_string(modele).render()


@app.get("/d")
def d(nom: str):
    # ruleid: raton-fastapi-page-piegee
    return Response(f"<p>{nom}</p>", media_type="text/html")


@app.get("/g", response_class=HTMLResponse)
def g(nom: str):
    # ruleid: raton-fastapi-page-piegee
    return f"<p>{nom}</p>"


@app.get("/h", response_class=HTMLResponse)
def h(request: Request, nom: str):
    # ok: raton-fastapi-page-piegee
    return gabarits.TemplateResponse(request, "page.html", {"nom": nom})


def page(titre):
    # ruleid: raton-fastapi-page-piegee
    return HTMLResponse(f"<h1>{titre}</h1>")


@app.get("/e")
def e(titre: str):
    return page(titre)


@app.get("/f")
def f(request: Request, nom: str, numero: int):
    # ok: raton-fastapi-page-piegee
    HTMLResponse(f"<p>Bonjour {html.escape(nom)}</p>")
    # ok: raton-fastapi-page-piegee
    HTMLResponse(f"<p>Fiche {numero}</p>")
    # ok: raton-fastapi-page-piegee
    Response(nom, media_type="text/plain")
    # ok: raton-fastapi-page-piegee
    return gabarits.TemplateResponse(request, "page.html", {"nom": nom})
