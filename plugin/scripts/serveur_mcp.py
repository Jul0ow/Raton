#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Serveur d'outils de Raton, lancé par opencode pour une passe (protocole MCP, entrée et
sortie standard).

  serveur_mcp.py DOSSIER     DOSSIER/passe.json dit quel poste servir ; DOSSIER/etat.json garde
                             ce que le modèle a fait, car opencode relance ce programme à
                             chaque reprise de la session

Un poste offre des outils au modèle : `outils()`, `executer(nom, arguments)` qui rend un texte et
s'il est accepté, `termine`, `progres` (nombre d'actions utiles) et `bilan()` (où il en est). Il
écrit ces trois-là dans son état dès sa création : opencode.py les y lit.
Le serveur ne fait rien d'autre que ce que le poste permet : ni commande, ni écriture dans le
dépôt relu, ni réseau.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from raton_formats import ErreurFormat, charger

VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
VERSION = "2025-06-18"  # proposée à un client qui en demande une inconnue


def lire_etat(chemin: Path) -> dict:
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def ecrire_etat(chemin: Path, etat: dict) -> None:
    """Écriture d'un seul coup : opencode peut arrêter ce programme à tout moment."""
    provisoire = chemin.with_suffix(".tmp")
    provisoire.write_text(json.dumps(etat, ensure_ascii=False), encoding="utf-8")
    os.replace(provisoire, chemin)


class Essai:
    """Poste de `revue.py essayer` : un seul outil, pour savoir si le modèle sait en appeler un."""

    def __init__(self, etat: Path):
        self._chemin = etat
        self.termine = lire_etat(etat).get("termine", False)
        self._noter()

    def _noter(self):
        self.progres = int(self.termine)
        ecrire_etat(self._chemin, {"termine": self.termine, "progres": self.progres, "bilan": self.bilan()})

    def outils(self):
        return [{
            "name": "repondre",
            "description": "Répond à Raton par un mot.",
            "inputSchema": {"type": "object", "properties": {"mot": {"type": "string"}}, "required": ["mot"], "additionalProperties": False},
        }]

    def executer(self, nom, arguments):
        if nom != "repondre":
            return f"outil inconnu : {nom}", False
        self.termine = self.termine or str(arguments.get("mot", "")).strip().lower() == "raton"
        self._noter()
        return ("reçu, tu peux t'arrêter", True) if self.termine else ("ce n'est pas le bon mot : réponds « raton »", False)

    def bilan(self):
        return "" if self.termine else "Appelle l'outil raton_repondre avec le mot « raton »."


def _appeler(poste, params) -> dict:
    nom, arguments = params.get("name"), params.get("arguments")
    if not isinstance(nom, str) or not isinstance(arguments if arguments is not None else {}, dict):
        texte, accepte = "appel illisible : donne un nom d'outil et un objet d'arguments", False
    else:
        try:
            texte, accepte = poste.executer(nom, arguments or {})
        except Exception as e:  # le modèle peut continuer ; le message pourrait citer le dépôt
            texte, accepte = f"erreur interne de Raton ({type(e).__name__}) : essaie autrement", False
    return {"content": [{"type": "text", "text": texte}], "isError": not accepte}


def _traiter(poste, message) -> dict | None:
    """Réponse à un message, ou None pour une notification."""
    if not isinstance(message, dict) or not isinstance(message.get("method"), str):
        return {"id": None, "error": {"code": -32600, "message": "requête invalide"}}
    if "id" not in message:
        return None
    methode, params = message["method"], message.get("params")
    params = params if isinstance(params, dict) else {}
    if methode == "initialize":
        demandee = params.get("protocolVersion")
        resultat = {
            "protocolVersion": demandee if demandee in VERSIONS else VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "raton", "version": "0"},
        }
    elif methode == "tools/list":
        resultat = {"tools": poste.outils()}
    elif methode == "tools/call":
        resultat = _appeler(poste, params)
    elif methode == "ping":
        resultat = {}
    else:
        return {"id": message["id"], "error": {"code": -32601, "message": "méthode inconnue"}}
    return {"id": message["id"], "result": resultat}


def servir(poste, entree, sortie) -> None:
    """Un message JSON par ligne, dans les deux sens, jusqu'à la fin de l'entrée."""
    for ligne in entree:
        if not ligne.strip():
            continue
        try:
            message = json.loads(ligne)
        except ValueError:  # JSON ou UTF-8 invalide
            reponse = {"id": None, "error": {"code": -32700, "message": "JSON illisible"}}
        else:
            reponse = _traiter(poste, message)
        if reponse is not None:
            sortie.write(json.dumps({"jsonrpc": "2.0", **reponse}).encode("ascii") + b"\n")
            sortie.flush()


def _ouvrir_carnet(dossier: Path, passe: dict):
    from carnet import Carnet
    from lecture import Vue, fichier_du_dossier

    depot, pieces = Path(passe["depot"]), {}
    if passe["role"] == "informe":
        for nom in ("intention", "technique", "flux"):
            try:
                if (chemin := fichier_du_dossier(depot, nom)) is not None:
                    pieces[nom] = charger(chemin)
            except (ErreurFormat, OSError):  # le contrôle du dossier le dit déjà
                pass
    return Carnet(lambda lus: Vue(depot, sans_dossier=passe["role"] == "aveugle", passe=passe["passe"], marque=passe["marque"], lus=lus),
                  passe["role"], dossier, pieces)


def ouvrir_poste(dossier: Path):
    passe = json.loads((dossier / "passe.json").read_text(encoding="utf-8"))
    if passe["role"] == "essai":
        return Essai(dossier / "etat.json")
    if passe["role"] in ("aveugle", "informe"):
        return _ouvrir_carnet(dossier, passe)
    if passe["role"] == "juge":
        from questionnaire import ouvrir

        return ouvrir(dossier, passe["marque"])
    raise ValueError(f"rôle inconnu : {passe['role']}")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        sys.exit(__doc__)
    servir(ouvrir_poste(Path(argv[0])), sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
