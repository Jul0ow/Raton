"""Crée les tables qui manquent. Lancé par le chart avant chaque installation ou mise à jour."""

from .base import Base, moteur

if __name__ == "__main__":
    Base.metadata.create_all(moteur)
