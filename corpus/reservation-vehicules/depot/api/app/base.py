import datetime as dt

from sqlalchemy import ForeignKey, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import reglages

moteur = create_engine(reglages.database_url, pool_pre_ping=True)
Sessions = sessionmaker(bind=moteur)


class Base(DeclarativeBase):
    pass


class Voiture(Base):
    __tablename__ = "voitures"

    id: Mapped[int] = mapped_column(primary_key=True)
    modele: Mapped[str] = mapped_column(String(100))
    immatriculation: Mapped[str] = mapped_column(String(20), unique=True)
    places: Mapped[int]


class Reservation(Base):
    __tablename__ = "reservations"

    id: Mapped[int] = mapped_column(primary_key=True)
    voiture_id: Mapped[int] = mapped_column(ForeignKey("voitures.id"), index=True)
    salarie: Mapped[str] = mapped_column(String(200), index=True)
    debut: Mapped[dt.date]
    fin: Mapped[dt.date]


def ouvrir_session():
    session = Sessions()
    try:
        yield session
    finally:
        session.close()
