#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Revue par agents : des modèles internes relisent l'application, dans un opencode fermé.

  revue.py essayer RELECTEURS     chaque modèle sait-il appeler un outil de Raton ?

Le dépôt relu vient de l'auteur : c'est une donnée non fiable. Il ne faut jamais ouvrir opencode
dedans. Ici, opencode part d'un dossier vide et n'a que les outils de Raton (opencode.py).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

import opencode
from raton_formats import ErreurFormat

CONSIGNE_ESSAI = "Tu vérifies qu'un outil fonctionne. Tu n'as qu'un outil, raton_repondre."
OUVERTURE_ESSAI = "Appelle l'outil raton_repondre avec le mot « raton », puis arrête-toi."
DELAI_ESSAI = 180  # secondes


def preparer(dossier: Path, **passe) -> Path:
    """Dossier d'une passe, avec ce que le serveur d'outils doit savoir."""
    dossier.mkdir(parents=True)
    (dossier / "passe.json").write_text(json.dumps(passe, ensure_ascii=False), encoding="utf-8")
    return dossier


def _cmd_essayer(args):
    relecteurs = opencode.charger_relecteurs(args.relecteurs)
    version = opencode.version(relecteurs.commande)
    print(f"opencode : {version or 'version inconnue'}")
    if version and not version.startswith("1."):
        print("Raton est écrit pour opencode 1.x : la configuration a changé dans les autres versions.")
    code = 0
    with tempfile.TemporaryDirectory(prefix="raton-") as rep:
        for i, modele in enumerate(dict.fromkeys([*relecteurs.aveugle, *relecteurs.informe, relecteurs.juge]), 1):
            passe = preparer(Path(rep) / str(i), role="essai")
            bilan = opencode.mener(relecteurs.commande, modele, CONSIGNE_ESSAI, OUVERTURE_ESSAI, passe, f"raton essai {i}", DELAI_ESSAI)
            if bilan.statut == "fait":
                print(f"{modele} : appelle les outils ({bilan.duree:.0f} s)")
            else:
                print(f"{modele} : échec, {bilan.motif}")
                code = 1
    return code


def main(argv=None):
    parseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commandes = parseur.add_subparsers(dest="commande", required=True)
    p = commandes.add_parser("essayer", help="chaque modèle sait-il appeler un outil de Raton ?")
    p.add_argument("relecteurs", type=Path, metavar="RELECTEURS")
    p.set_defaults(fonction=_cmd_essayer)
    args = parseur.parse_args(argv)
    try:
        return args.fonction(args)
    except (ErreurFormat, OSError) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
