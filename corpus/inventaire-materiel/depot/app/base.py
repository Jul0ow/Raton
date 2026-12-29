from datetime import date

from sqlalchemy import ForeignKey, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import reglages

moteur = create_engine(reglages.database_url, pool_pre_ping=True)
Sessions = sessionmaker(bind=moteur)


class Base(DeclarativeBase):
    pass


class Materiel(Base):
    __tablename__ = "materiels"

    id: Mapped[int] = mapped_column(primary_key=True)
    numero_serie: Mapped[str] = mapped_column(String(100), unique=True)
    modele: Mapped[str] = mapped_column(String(200))
    achete_le: Mapped[date]


class Affectation(Base):
    """Qui a quel matériel, et depuis quand. `rendu_le` est vide tant que le salarié le garde."""

    __tablename__ = "affectations"

    id: Mapped[int] = mapped_column(primary_key=True)
    materiel_id: Mapped[int] = mapped_column(ForeignKey("materiels.id"), index=True)
    nom: Mapped[str] = mapped_column(String(200))
    courriel: Mapped[str] = mapped_column(String(200), index=True)
    remis_le: Mapped[date]
    rendu_le: Mapped[date | None]
    materiel: Mapped[Materiel] = relationship()


def ouvrir_session():
    session = Sessions()
    try:
        yield session
    finally:
        session.close()
