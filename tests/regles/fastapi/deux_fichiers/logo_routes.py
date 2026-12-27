"""La route est ici, l'appel sortant dans logo_client.py."""

from fastapi import APIRouter

from . import logo_client

routeur = APIRouter()


@routeur.get("/logo")
async def logo(url: str):
    return await logo_client.recuperer(url)
