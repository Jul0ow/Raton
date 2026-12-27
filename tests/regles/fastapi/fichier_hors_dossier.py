"""Exemples de raton-fastapi-fichier-hors-dossier. Jamais exécutés."""

import os
import shutil
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse
from werkzeug.utils import secure_filename

app = FastAPI()
DOSSIER = Path("documents")


@app.get("/a/{nom:path}")
def a(nom: str):
    # ruleid: raton-fastapi-fichier-hors-dossier
    open(f"documents/{nom}").read()
    # ruleid: raton-fastapi-fichier-hors-dossier
    (DOSSIER / nom).read_text()
    # ruleid: raton-fastapi-fichier-hors-dossier
    os.remove(os.path.join("documents", nom))
    # ruleid: raton-fastapi-fichier-hors-dossier
    return FileResponse(DOSSIER / nom)


@app.post("/b")
async def b(fichier: UploadFile):
    # ruleid: raton-fastapi-fichier-hors-dossier
    with open(f"documents/{fichier.filename}", "wb") as sortie:
        shutil.copyfileobj(fichier.file, sortie)


def lire(nom):
    # ruleid: raton-fastapi-fichier-hors-dossier
    return Path("documents", nom).read_bytes()


@app.get("/c")
def c(nom: str):
    return lire(nom)


@app.get("/d")
def d(nom: str, cle: UUID, page: int = 1):
    # ok: raton-fastapi-fichier-hors-dossier
    open(DOSSIER / Path(nom).name).read()
    # ok: raton-fastapi-fichier-hors-dossier
    open(os.path.join("documents", secure_filename(nom))).read()
    # ok: raton-fastapi-fichier-hors-dossier
    open("documents/" + os.path.basename(nom)).read()
    # ok: raton-fastapi-fichier-hors-dossier
    open(f"documents/{page}.txt").read()
    # ok: raton-fastapi-fichier-hors-dossier
    return FileResponse(f"documents/{cle}.pdf")


@app.get("/f")
def f(nom: str):
    chemin = (DOSSIER / nom).resolve()
    if not chemin.is_relative_to(DOSSIER.resolve()):
        raise HTTPException(status_code=404)
    # ok: raton-fastapi-fichier-hors-dossier
    return FileResponse(chemin)


@app.get("/g")
def g(nom: str):
    chemin = DOSSIER / nom
    if not chemin.is_relative_to(DOSSIER):  # sans resolve(), ../ passe
        raise HTTPException(status_code=404)
    # ruleid: raton-fastapi-fichier-hors-dossier
    return FileResponse(chemin)


@app.post("/e")
async def e(contenu: str):
    # ok: raton-fastapi-fichier-hors-dossier
    Path("documents/note.txt").write_text(contenu)
