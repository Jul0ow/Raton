"""Exemples de raton-fastapi-adresse-choisie. Jamais exécutés."""

import urllib.request
from urllib.parse import urlparse

import aiohttp
import httpx
import requests
from fastapi import FastAPI, HTTPException

from .reglages import reglages

app = FastAPI()
SIRH = "https://sirh.example.com"
CLIENT = httpx.AsyncClient(timeout=5)


@app.get("/a")
def a(url: str):
    # ruleid: raton-fastapi-adresse-choisie
    httpx.get(url)
    # ruleid: raton-fastapi-adresse-choisie
    requests.post(url, json={})
    # ruleid: raton-fastapi-adresse-choisie
    requests.get(f"https://{url}/logo.png", timeout=5)
    # ruleid: raton-fastapi-adresse-choisie
    requests.request("GET", url)
    # ruleid: raton-fastapi-adresse-choisie
    return urllib.request.urlopen(url).read()


@app.get("/b")
async def b(url: str):
    async with httpx.AsyncClient() as client:
        # ruleid: raton-fastapi-adresse-choisie
        reponse = await client.get(url)
    async with aiohttp.ClientSession() as session:
        # ruleid: raton-fastapi-adresse-choisie
        await session.get(url)
    return reponse.text


@app.get("/h")
async def h(url: str):
    # ruleid: raton-fastapi-adresse-choisie
    return (await CLIENT.get(url)).text


def telecharger(adresse):
    # ruleid: raton-fastapi-adresse-choisie
    return httpx.get(adresse, follow_redirects=True).content


@app.get("/c")
def c(url: str):
    return telecharger(url)


@app.get("/d/{matricule}")
async def d(matricule: str, q: str = ""):
    # ok: raton-fastapi-adresse-choisie
    httpx.get("https://sirh.example.com/salaries", params={"q": q})
    # ok: raton-fastapi-adresse-choisie
    httpx.get(f"https://sirh.example.com/salaries/{matricule}")
    # ok: raton-fastapi-adresse-choisie
    httpx.get(f"{SIRH}/salaries/{matricule}")
    # ok: raton-fastapi-adresse-choisie
    httpx.get(f"{reglages.sirh_url}/salaries/{matricule}")
    async with httpx.AsyncClient(base_url=SIRH) as client:
        # ok: raton-fastapi-adresse-choisie
        return (await client.get(f"/salaries/{matricule}")).json()


@app.get("/f")
def f(url: str):
    serveur = urlparse(url).hostname
    if serveur not in ("sirh.example.com", "logos.example.com"):
        raise HTTPException(status_code=400)
    # ok: raton-fastapi-adresse-choisie
    return httpx.get(url).text


@app.get("/g")
def g(chemin: str):
    # ruleid: raton-fastapi-adresse-choisie
    return httpx.get(f"{SIRH}{chemin}").text


@app.get("/e/{cle}")
def e(cle: str, cache: dict):
    # ok: raton-fastapi-adresse-choisie
    return cache.get(cle)
