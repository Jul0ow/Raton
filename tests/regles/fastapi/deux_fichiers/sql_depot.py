"""Requêtes appelées par sql_routes.py."""

from sqlalchemy import text


def chercher_par_nom(session, nom):
    # ruleid: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT * FROM fournisseur WHERE nom LIKE '%{nom}%'")).all()


class DepotFournisseurs:
    def __init__(self, session):
        self.session = session

    def par_ville(self, ville):
        # ruleid: raton-fastapi-injection-sql
        return self.session.execute(text("SELECT * FROM fournisseur WHERE ville = '" + ville + "'")).all()


def compter(session, etat):
    # ok: raton-fastapi-injection-sql
    return session.execute(text(f"SELECT count(*) FROM fournisseur WHERE etat = '{etat}'")).scalar()
