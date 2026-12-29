from contextlib import asynccontextmanager

from fastapi import FastAPI

from .base import Base, moteur
from .maintenance import nettoyer_historique
from .routes import routeur


@asynccontextmanager
async def demarrage(app: FastAPI):
    Base.metadata.create_all(moteur)
    nettoyer_historique()
    yield


app = FastAPI(title="Inventaire du matériel", lifespan=demarrage)
app.include_router(routeur)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
