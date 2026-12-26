"""Exemples de raton-fastapi-deserialisation. Jamais exécutés."""

import json
import pickle

import yaml
from fastapi import FastAPI, Request, UploadFile

app = FastAPI()


@app.post("/a")
async def a(request: Request):
    # ruleid: raton-fastapi-deserialisation
    return pickle.loads(await request.body())


@app.post("/b")
async def b(fichier: UploadFile):
    contenu = await fichier.read()
    # ruleid: raton-fastapi-deserialisation
    return yaml.load(contenu, Loader=yaml.Loader)


@app.post("/c")
async def c(fichier: UploadFile):
    # ruleid: raton-fastapi-deserialisation
    return yaml.unsafe_load(await fichier.read())


def lire(contenu):
    # ruleid: raton-fastapi-deserialisation
    return pickle.loads(contenu)


@app.post("/d")
async def d(fichier: UploadFile):
    return lire(await fichier.read())


@app.post("/e")
async def e(request: Request):
    contenu = await request.body()
    # ok: raton-fastapi-deserialisation
    json.loads(contenu)
    # ok: raton-fastapi-deserialisation
    yaml.safe_load(contenu)
    # ok: raton-fastapi-deserialisation
    yaml.load(contenu, Loader=yaml.SafeLoader)
    # ok: raton-fastapi-deserialisation
    return yaml.load(contenu, yaml.CSafeLoader)


# ok: raton-fastapi-deserialisation
MODELE = pickle.loads(open("modele.pkl", "rb").read())
