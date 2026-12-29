"""Masque ce qui ressemble à un secret dans les textes écrits par un modèle ou par opencode.

Un modèle recopie parfois la valeur qu'il signale. C'est une seconde protection : elle préfère
laisser passer un identifiant court que masquer un chemin ou un nom de fonction.
"""

from __future__ import annotations

import re

from dependances_modele import MASQUE, masquer_identifiants_url

_UUID = re.compile(r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b")
_SUITE = re.compile(r"[A-Za-z0-9+/=_\-]{20,}")
_BLOC = re.compile(r"[A-Za-z0-9]{12,}")


def _mele(texte: str, *classes: str) -> bool:
    return all(re.search(c, texte) for c in classes)


def _secret(suite: str) -> bool:
    """Un bloc d'au moins 12 caractères qui mêle lettres et chiffres, ou une suite d'au moins 32
    qui mêle minuscules, majuscules et chiffres (base64)."""
    if any(_mele(b, "[A-Za-z]", "[0-9]") for b in _BLOC.findall(suite)):
        return True
    return len(suite) >= 32 and _mele(suite, "[a-z]", "[A-Z]", "[0-9]")


def masquer(texte: str) -> str:
    texte = _UUID.sub(MASQUE, masquer_identifiants_url(texte))
    return _SUITE.sub(lambda m: MASQUE if _secret(m.group()) else m.group(), texte)
