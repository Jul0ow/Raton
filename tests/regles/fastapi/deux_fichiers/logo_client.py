"""Appel sortant fait pour logo_routes.py."""

import httpx


async def recuperer(adresse: str) -> bytes:
    async with httpx.AsyncClient(timeout=5) as client:
        # ruleid: raton-fastapi-adresse-choisie
        reponse = await client.get(adresse)
    return reponse.content
