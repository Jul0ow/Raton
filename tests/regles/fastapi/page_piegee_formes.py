"""Exemples de raton-fastapi-page-piegee : formes de la page renvoyée. Jamais exécutés."""

import html

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

app = FastAPI()
gabarits = Jinja2Templates(directory="gabarits")


@app.get("/a", response_class=HTMLResponse)
def a(nom: str):
    # ruleid: raton-fastapi-page-piegee
    return "<h1>{}</h1>".format(nom)


@app.get("/b", response_class=HTMLResponse)
def b(nom: str):
    # ruleid: raton-fastapi-page-piegee
    return "".join(["<p>", nom, "</p>"])


@app.get("/c", response_class=HTMLResponse)
def c(nom: str):
    # ok: raton-fastapi-page-piegee
    return "<h1>{}</h1>".format(html.escape(nom))


@app.get("/d", response_class=HTMLResponse)
def d(request: Request, nom: str):
    if not nom:
        # ok: raton-fastapi-page-piegee
        return HTMLResponse("<p>Aucun nom</p>", headers={"x-nom": nom})
    # ok: raton-fastapi-page-piegee
    return gabarits.get_template("page.html").render(request=request, nom=nom)
