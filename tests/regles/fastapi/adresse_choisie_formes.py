"""Exemples de raton-fastapi-adresse-choisie : formes de l'appel et de l'adresse. Jamais exécutés."""

import urllib.request

import aiohttp
import httpx
import requests
from fastapi import FastAPI

from .reglages import lire_adresse

app = FastAPI()
HOTE = "sirh.example.com"
PORT = 8443


@app.get("/a")
async def a(url: str):
    async with httpx.AsyncClient() as client:
        # ruleid: raton-fastapi-adresse-choisie
        await client.get(url=url)
        # ruleid: raton-fastapi-adresse-choisie
        await client.request("GET", url=url)
        # ruleid: raton-fastapi-adresse-choisie
        await client.request(method="GET", url=url)
    async with aiohttp.ClientSession() as session:
        # ruleid: raton-fastapi-adresse-choisie
        await session.get(url=url)


@app.get("/b")
def b(url: str):
    # ruleid: raton-fastapi-adresse-choisie
    requests.request("GET", url=url)
    # ruleid: raton-fastapi-adresse-choisie
    httpx.request(method="GET", url=url)
    # ruleid: raton-fastapi-adresse-choisie
    httpx.stream("GET", url=url)
    # ruleid: raton-fastapi-adresse-choisie
    urllib.request.urlopen(url=url)
    # ruleid: raton-fastapi-adresse-choisie
    return urllib.request.Request(url=url)


@app.get("/c/{matricule}")
def c(matricule: str, chemin: str = ""):
    base_url = lire_adresse()
    # ok: raton-fastapi-adresse-choisie
    httpx.get(f"https://{HOTE}/salaries/{matricule}")
    # ok: raton-fastapi-adresse-choisie
    httpx.get(f"https://{HOTE}:{PORT}/salaries/{matricule}")
    # ok: raton-fastapi-adresse-choisie
    httpx.get(f"{base_url}/salaries/{matricule}")
    # ok: raton-fastapi-adresse-choisie
    httpx.get(f"https://{base_url}/salaries/{matricule}?chemin={chemin}")
    # ok: raton-fastapi-adresse-choisie
    httpx.get(base_url + "/salaries/" + matricule)
    # ruleid: raton-fastapi-adresse-choisie
    httpx.get(f"{base_url}{chemin}")
    # ruleid: raton-fastapi-adresse-choisie
    return httpx.get(base_url + chemin + "/salaries")


@app.get("/d")
def d(serveur: str, matricule: str):
    # ruleid: raton-fastapi-adresse-choisie
    httpx.get(f"https://{serveur}/salaries/{matricule}")
    # ruleid: raton-fastapi-adresse-choisie
    httpx.get(f"{serveur}/salaries/{matricule}")
    # ruleid: raton-fastapi-adresse-choisie
    httpx.get(f"https://{serveur}.example.com/salaries")
    # ruleid: raton-fastapi-adresse-choisie
    httpx.get(f"https://{HOTE}:{serveur}/salaries/12")
    # ruleid: raton-fastapi-adresse-choisie
    httpx.get(f"https://{lire_adresse()}:{serveur}/salaries/12")
    # ruleid: raton-fastapi-adresse-choisie
    return httpx.get(serveur + "/salaries/" + matricule)
