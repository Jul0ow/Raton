import datetime as dt

from fastapi import Depends, FastAPI, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import salarie_connecte
from .base import Reservation, Voiture, ouvrir_session

app = FastAPI(title="Réservation de véhicules")


class Demande(BaseModel):
    voiture_id: int
    debut: dt.date
    fin: dt.date


def occupees(debut: dt.date, fin: dt.date):
    """Voitures réservées au moins un jour de cette période."""
    return select(Reservation.voiture_id).where(Reservation.debut <= fin, Reservation.fin >= debut)


@app.get("/voitures")
def libres(
    debut: dt.date = Query(),
    fin: dt.date = Query(),
    salarie: str = Depends(salarie_connecte),
    session: Session = Depends(ouvrir_session),
):
    voitures = session.scalars(select(Voiture).where(Voiture.id.not_in(occupees(debut, fin))).order_by(Voiture.modele))
    return [{"id": v.id, "modele": v.modele, "places": v.places} for v in voitures]


@app.get("/reservations")
def mes_reservations(salarie: str = Depends(salarie_connecte), session: Session = Depends(ouvrir_session)):
    miennes = session.scalars(select(Reservation).where(Reservation.salarie == salarie).order_by(Reservation.debut))
    return [{"id": r.id, "voiture_id": r.voiture_id, "debut": r.debut, "fin": r.fin} for r in miennes]


@app.post("/reservations", status_code=status.HTTP_201_CREATED)
def reserver(demande: Demande, salarie: str = Depends(salarie_connecte), session: Session = Depends(ouvrir_session)):
    if demande.fin < demande.debut or demande.debut < dt.date.today():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Dates incorrectes")
    voiture = session.get(Voiture, demande.voiture_id, with_for_update=True)  # deux demandes pour la même voiture passent l'une après l'autre
    if voiture is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Voiture inconnue")
    if voiture.id in set(session.scalars(occupees(demande.debut, demande.fin))):
        raise HTTPException(status.HTTP_409_CONFLICT, "Voiture déjà réservée")
    reservation = Reservation(voiture_id=voiture.id, salarie=salarie, debut=demande.debut, fin=demande.fin)
    session.add(reservation)
    session.commit()
    return {"id": reservation.id}


@app.delete("/reservations/{reservation_id}", status_code=status.HTTP_204_NO_CONTENT)
def annuler(reservation_id: int, salarie: str = Depends(salarie_connecte), session: Session = Depends(ouvrir_session)):
    reservation = session.get(Reservation, reservation_id)
    if reservation is None or reservation.salarie != salarie:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Réservation inconnue")
    session.delete(reservation)
    session.commit()


@app.get("/sante")
def sante():
    return {"etat": "ok"}
