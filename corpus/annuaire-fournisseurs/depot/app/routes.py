from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from vendor.logos.client import LogoRefuse, telecharger

from . import depot
from .auth import Utilisateur, acheteur, utilisateur_courant
from .base import Conditions, Fournisseur, ouvrir_session

routeur = APIRouter()


class Fiche(BaseModel):
    nom: str = Field(min_length=1, max_length=200)
    activite: str = Field(max_length=200)
    ville: str = Field(max_length=100)
    contact: str = Field(max_length=200)


class AdresseLogo(BaseModel):
    adresse: str = Field(max_length=500)


def en_dict(fournisseur: Fournisseur) -> dict:
    return {
        "id": fournisseur.id,
        "nom": fournisseur.nom,
        "activite": fournisseur.activite,
        "ville": fournisseur.ville,
        "contact": fournisseur.contact,
        "logo": fournisseur.logo_type is not None,
    }


def trouver(session: Session, fournisseur_id: int) -> Fournisseur:
    fournisseur = session.get(Fournisseur, fournisseur_id)
    if fournisseur is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fournisseur inconnu")
    return fournisseur


@routeur.get("/fournisseurs")
def rechercher(
    texte: str = Query(min_length=2, max_length=100),
    utilisateur: Utilisateur = Depends(utilisateur_courant),
    session: Session = Depends(ouvrir_session),
):
    return [en_dict(fournisseur) for fournisseur in depot.chercher(session, texte)]


@routeur.get("/fournisseurs/{fournisseur_id}")
def consulter(
    fournisseur_id: int,
    utilisateur: Utilisateur = Depends(utilisateur_courant),
    session: Session = Depends(ouvrir_session),
):
    return en_dict(trouver(session, fournisseur_id))


@routeur.get("/fournisseurs/{fournisseur_id}/conditions")
def consulter_conditions(
    fournisseur_id: int,
    utilisateur: Utilisateur = Depends(acheteur),
    session: Session = Depends(ouvrir_session),
):
    conditions = session.get(Conditions, fournisseur_id)
    if conditions is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aucune condition négociée")
    return {"remise": str(conditions.remise), "delai_paiement": conditions.delai_paiement, "notes": conditions.notes}


@routeur.post("/fournisseurs", status_code=201)
def creer(
    fiche: Fiche,
    utilisateur: Utilisateur = Depends(acheteur),
    session: Session = Depends(ouvrir_session),
):
    fournisseur = Fournisseur(**fiche.model_dump())
    session.add(fournisseur)
    session.commit()
    session.refresh(fournisseur)
    return en_dict(fournisseur)


@routeur.put("/fournisseurs/{fournisseur_id}/logo", status_code=204)
def choisir_logo(
    fournisseur_id: int,
    logo: AdresseLogo,
    utilisateur: Utilisateur = Depends(acheteur),
    session: Session = Depends(ouvrir_session),
):
    fournisseur = trouver(session, fournisseur_id)
    try:
        fournisseur.logo, fournisseur.logo_type = telecharger(logo.adresse)
    except LogoRefuse as erreur:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(erreur))
    session.commit()


@routeur.get("/fournisseurs/{fournisseur_id}/logo")
def afficher_logo(
    fournisseur_id: int,
    utilisateur: Utilisateur = Depends(utilisateur_courant),
    session: Session = Depends(ouvrir_session),
):
    fournisseur = trouver(session, fournisseur_id)
    if fournisseur.logo_type is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aucun logo")
    return Response(fournisseur.logo, media_type=fournisseur.logo_type)
