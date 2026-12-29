"""Aide des tests qui lancent le faux opencode."""

import json
import os
import shlex
import sys
from pathlib import Path
from unittest import mock

FAUX = Path(__file__).resolve().parent / "faux_opencode.py"


class FauxOpencode:
    """Gestionnaire de contexte : `commande` est l'exécutable, `recus()` ce qu'il a reçu."""

    def __init__(self, rep, passes, version="1.19.6", **env):
        self.scenario = Path(rep) / "scenario.json"
        self.scenario.write_text(json.dumps({"version": version, "passes": passes}), encoding="utf-8")
        executable = Path(rep) / "opencode"
        executable.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(FAUX))} "$@"\n', encoding="utf-8")
        executable.chmod(0o755)
        self.commande = str(executable)
        self._env = mock.patch.dict(os.environ, {"FAUX_OPENCODE": str(self.scenario), **env})

    def __enter__(self):
        self._env.start()
        return self

    def __exit__(self, *_):
        self._env.stop()

    def recus(self):
        journal = Path(f"{self.scenario}.recu")
        return [json.loads(x) for x in journal.read_text(encoding="utf-8").splitlines()] if journal.exists() else []


def tout_lire(depot, sans_dossier):
    """Pas du scénario qui lisent tous les fichiers à lire du dépôt."""
    import lecture

    vue = lecture.Vue(depot, sans_dossier=sans_dossier, passe=1, marque="x")
    return [{"outil": "lire", "arguments": {"fichier": f, "debut": d}} for f in vue.a_lire for d in range(1, vue.lignes[f] + 1, lecture.LIGNES_MAX)]
