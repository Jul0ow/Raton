from contextlib import asynccontextmanager

from fastapi import FastAPI

from .base import Base, moteur
from .routes import routeur


@asynccontextmanager
async def demarrage(app: FastAPI):
    Base.metadata.create_all(moteur)
    yield


app = FastAPI(title="Annuaire des fournisseurs", lifespan=demarrage)
app.include_router(routeur)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
