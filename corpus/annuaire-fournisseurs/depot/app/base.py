from decimal import Decimal

from sqlalchemy import ForeignKey, LargeBinary, Numeric, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import reglages

moteur = create_engine(reglages.database_url, pool_pre_ping=True)
Sessions = sessionmaker(bind=moteur)


class Base(DeclarativeBase):
    pass


class Fournisseur(Base):
    __tablename__ = "fournisseurs"

    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(200), index=True)
    activite: Mapped[str] = mapped_column(String(200))
    ville: Mapped[str] = mapped_column(String(100))
    contact: Mapped[str] = mapped_column(String(200))
    logo: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    logo_type: Mapped[str | None] = mapped_column(String(50))


class Conditions(Base):
    """Conditions négociées, visibles des seuls acheteurs."""

    __tablename__ = "conditions"

    fournisseur_id: Mapped[int] = mapped_column(ForeignKey("fournisseurs.id"), primary_key=True)
    remise: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    delai_paiement: Mapped[int]
    notes: Mapped[str] = mapped_column(Text, default="")


def ouvrir_session():
    session = Sessions()
    try:
        yield session
    finally:
        session.close()
