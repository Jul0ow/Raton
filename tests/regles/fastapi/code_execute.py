"""Exemples de raton-fastapi-code-execute. Jamais exécutés."""

import ast

from fastapi import Body, FastAPI

app = FastAPI()


@app.get("/a")
def a(formule: str):
    # ruleid: raton-fastapi-code-execute
    return eval(formule)


@app.post("/b")
def b(code: str = Body(...)):
    # ruleid: raton-fastapi-code-execute
    exec(code, {})


def calculer(formule):
    # ruleid: raton-fastapi-code-execute
    return eval("2 * (" + formule + ")", {"__builtins__": {}})


@app.get("/c")
def c(formule: str):
    return calculer(formule)


@app.get("/d")
def d(formule: str):
    # ok: raton-fastapi-code-execute
    return ast.literal_eval(formule)


@app.get("/e")
def e(x: str):
    # ok: raton-fastapi-code-execute
    return eval("1 + 1")
