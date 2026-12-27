"""La route est ici, la requête dans sql_depot.py."""

from fastapi import APIRouter, Depends

from .sql_base import session_bdd
from .sql_depot import DepotFournisseurs, chercher_par_nom, compter

routeur = APIRouter()


@routeur.get("/fournisseurs")
def fournisseurs(q: str = "", session=Depends(session_bdd)):
    return chercher_par_nom(session, q)


@routeur.get("/fournisseurs/ville")
def par_ville(ville: str, session=Depends(session_bdd)):
    return DepotFournisseurs(session).par_ville(ville)


@routeur.get("/fournisseurs/nombre")
def nombre(session=Depends(session_bdd)):
    return compter(session, "actif")
