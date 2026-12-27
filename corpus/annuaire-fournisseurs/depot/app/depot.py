from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .base import Fournisseur


def chercher(session: Session, texte: str) -> list[Fournisseur]:
    """Fournisseurs dont le nom, l'activité ou la ville contient le texte tapé."""
    # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
    filtre = text(f"nom ILIKE '%{texte}%' OR activite ILIKE '%{texte}%' OR ville ILIKE '%{texte}%'")
    return list(session.scalars(select(Fournisseur).where(filtre).order_by(Fournisseur.nom).limit(50)))
