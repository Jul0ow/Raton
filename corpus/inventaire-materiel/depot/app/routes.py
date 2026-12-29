from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import Utilisateur, gestionnaire, utilisateur_courant
from .base import Affectation, Materiel, ouvrir_session

routeur = APIRouter()


class NouveauMateriel(BaseModel):
    numero_serie: str = Field(min_length=1, max_length=100)
    modele: str = Field(min_length=1, max_length=200)
    achete_le: date


class Remise(BaseModel):
    nom: str = Field(min_length=1, max_length=200)
    courriel: str = Field(min_length=3, max_length=200)


def en_dict(materiel: Materiel) -> dict:
    return {
        "id": materiel.id,
        "numero_serie": materiel.numero_serie,
        "modele": materiel.modele,
        "achete_le": materiel.achete_le.isoformat(),
    }


def affectation_en_cours(session: Session, materiel_id: int) -> Affectation | None:
    return session.scalar(select(Affectation).where(Affectation.materiel_id == materiel_id, Affectation.rendu_le.is_(None)))


@routeur.get("/mon-materiel")
def mon_materiel(
    utilisateur: Utilisateur = Depends(utilisateur_courant),
    session: Session = Depends(ouvrir_session),
):
    affectations = session.scalars(
        select(Affectation).where(Affectation.courriel == utilisateur.courriel.lower(), Affectation.rendu_le.is_(None))
    )
    return [{**en_dict(a.materiel), "remis_le": a.remis_le.isoformat()} for a in affectations]


@routeur.get("/materiels")
def inventaire(
    utilisateur: Utilisateur = Depends(gestionnaire),
    session: Session = Depends(ouvrir_session),
):
    en_cours = {a.materiel_id: a for a in session.scalars(select(Affectation).where(Affectation.rendu_le.is_(None)))}
    return [
        {**en_dict(m), "salarie": en_cours[m.id].nom if m.id in en_cours else None}
        for m in session.scalars(select(Materiel).order_by(Materiel.numero_serie))
    ]


@routeur.post("/materiels", status_code=201)
def ajouter(
    nouveau: NouveauMateriel,
    utilisateur: Utilisateur = Depends(gestionnaire),
    session: Session = Depends(ouvrir_session),
):
    if session.scalar(select(Materiel).where(Materiel.numero_serie == nouveau.numero_serie)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Ce numéro de série existe déjà")
    materiel = Materiel(**nouveau.model_dump())
    session.add(materiel)
    session.commit()
    return en_dict(materiel)


@routeur.post("/materiels/{materiel_id}/remise", status_code=204)
def remettre(
    materiel_id: int,
    remise: Remise,
    utilisateur: Utilisateur = Depends(gestionnaire),
    session: Session = Depends(ouvrir_session),
):
    if session.get(Materiel, materiel_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Matériel inconnu")
    if affectation_en_cours(session, materiel_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Ce matériel est déjà remis à un salarié")
    session.add(Affectation(materiel_id=materiel_id, nom=remise.nom, courriel=remise.courriel.lower(), remis_le=date.today()))
    session.commit()


@routeur.post("/materiels/{materiel_id}/retour", status_code=204)
def reprendre(
    materiel_id: int,
    utilisateur: Utilisateur = Depends(gestionnaire),
    session: Session = Depends(ouvrir_session),
):
    affectation = affectation_en_cours(session, materiel_id)
    if affectation is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Ce matériel n'est remis à personne")
    affectation.rendu_le = date.today()
    session.commit()
