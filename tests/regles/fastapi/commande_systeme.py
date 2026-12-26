"""Exemples de raton-fastapi-commande-systeme. Jamais exécutés."""

import asyncio
import os
import shlex
import subprocess

from fastapi import FastAPI

app = FastAPI()


@app.get("/a")
def a(hote: str):
    # ruleid: raton-fastapi-commande-systeme
    os.system(f"ping -c 1 {hote}")
    # ruleid: raton-fastapi-commande-systeme
    subprocess.run("ping -c 1 " + hote, shell=True, check=True)
    # ruleid: raton-fastapi-commande-systeme
    subprocess.run(["bash", "-c", f"ping -c 1 {hote}"], check=True)
    # ruleid: raton-fastapi-commande-systeme
    return subprocess.check_output(f"nslookup {hote}", shell=True)


@app.get("/b")
async def b(hote: str):
    # ruleid: raton-fastapi-commande-systeme
    return await asyncio.create_subprocess_shell(f"ping -c 1 {hote}")


def pinguer(hote):
    commande = "ping -c 1 %s" % hote
    # ruleid: raton-fastapi-commande-systeme
    return os.popen(commande).read()


@app.get("/c")
def c(hote: str):
    return pinguer(hote)


@app.get("/d")
def d(hote: str, nombre: int = 1):
    # ok: raton-fastapi-commande-systeme
    subprocess.run(["ping", "-c", "1", hote], check=True)
    # ok: raton-fastapi-commande-systeme
    subprocess.run(f"ping -c 1 {shlex.quote(hote)}", shell=True)
    # ok: raton-fastapi-commande-systeme
    subprocess.run(f"ping -c {nombre} sirh", shell=True)
    # ok: raton-fastapi-commande-systeme
    return os.system("uptime")
