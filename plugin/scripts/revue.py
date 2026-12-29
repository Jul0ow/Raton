#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Revue par agents : des modèles internes relisent l'application, dans un opencode fermé.

  revue.py essayer RELECTEURS     chaque modèle sait-il appeler un outil de Raton ?
  revue.py relire DEPOT --commit SHA --fiche FICHE --relecteurs RELECTEURS --sortie DOSSIER
                                  mène les passes que la fiche exige et écrit leurs rapports ;
                                  code 0 si toutes sont faites, 1 si l'une est en échec

Le dépôt relu vient de l'auteur : c'est une donnée non fiable. Il ne faut jamais ouvrir opencode
dedans. Ici, opencode part d'un dossier vide et n'a que les outils de Raton (opencode.py).
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import tempfile
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import constats
import controles
import opencode
import passe
from carnet import ROLES
from raton_formats import ErreurFormat, maintenant

CONSIGNE_ESSAI = "Tu vérifies qu'un outil fonctionne. Tu n'as qu'un outil, raton_repondre."
OUVERTURE_ESSAI = "Appelle l'outil raton_repondre avec le mot « raton », puis arrête-toi."
DELAI_ESSAI = 180  # secondes
DELAI = 120  # minutes par passe
PARALLELES = 2
DOSSIER_ABSENT = "le dépôt n'a pas de .raton/intention.yaml : le relecteur informé n'a rien à confronter au code"


# --- Relire ------------------------------------------------------------------------


def _verifier_sortie(sortie: Path, depot: Path) -> None:
    if sortie.resolve().is_relative_to(depot.resolve()):
        raise ErreurFormat(f"{sortie} est dans le dépôt relu : ses rapports y seraient relus à leur tour")
    if sortie.exists() and (not sortie.is_dir() or any(sortie.iterdir())):
        raise ErreurFormat(f"{sortie} n'est pas vide : donne un dossier neuf, pour ne pas mêler deux revues")


def _entree(role: str, numero: int, modele: str, statut: str, motif: str | None = None, **plus) -> dict:
    controle, nom = ROLES[role]
    return {"controle": controle, "agent": {"nom": nom, "modele": modele, "passe": numero}, "statut": statut,
            **({"motif": controles.motif(motif)} if motif else {}), **plus}


def _ecrire(issue: passe.Issue, depot: Path, sortie: Path) -> dict:
    """Écrit ce que rend une passe, faite ou non, et rend son entrée du manifeste."""
    nom = f"{ROLES[issue.role][0]}-{issue.numero}"
    journal = sortie / "journaux" / f"{nom}.jsonl"
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in issue.journal), encoding="utf-8")
    statut, motif = issue.bilan.statut, issue.bilan.motif
    if erreurs := constats.valider_document(issue.rapport)[1]:
        return _entree(issue.role, issue.numero, issue.modele, "echec", "rapport invalide : " + " ; ".join(erreurs[:3]))
    controles.ecrire_yaml(sortie / "rapports" / f"{nom}.yaml", issue.rapport)
    if issue.reconstruction is not None:
        controles.ecrire_yaml(sortie / "reconstructions" / f"{issue.role}-{issue.numero}.yaml", issue.reconstruction)
    return _entree(issue.role, issue.numero, issue.modele, statut, motif, rapport=f"rapports/{nom}.yaml", **controles.verification(issue.rapport, depot))


def relire(depot: Path, commit: str, fiche: Path, relecteurs: Path, sortie: Path, delai: int = DELAI, paralleles: int = PARALLELES,
           suivre: Callable[[dict], None] = lambda entree: None) -> dict:
    """Mène les passes que la fiche exige et écrit les rapports et execution.yaml dans `sortie`.
    `suivre` reçoit l'entrée de chaque passe dès qu'elle est finie. Rend le manifeste."""
    depot, sortie = Path(depot), Path(sortie)
    lu = constats.commit_du_depot(depot)
    if lu != commit:
        raise ErreurFormat(f"{depot} n'est pas au commit {commit} (HEAD : {lu or 'introuvable'})")
    contenu, exigences = controles.fiche_validee(Path(fiche))
    choix = opencode.charger_relecteurs(Path(relecteurs))
    _verifier_sortie(sortie, depot)
    version = opencode.version(choix.commande)
    if version is None:
        raise ErreurFormat(f"« {choix.commande} --version » ne répond pas : vérifie l'installation d'opencode, ou la commande de {relecteurs}")
    code = contenu["application"]["code"]
    passes = [(role, i, modele) for role, modeles in (("informe", choix.informe), ("aveugle", choix.aveugle))
              if ROLES[role][0] in exigences["controles"] for i, modele in enumerate(modeles, 1)]
    entrees = {}
    if not (depot / ".raton" / "intention.yaml").is_file():
        entrees = {p: _entree(*p, "echec", DOSSIER_ABSENT) for p in passes if p[0] == "informe"}
    with tempfile.TemporaryDirectory(prefix="raton-") as travail, ThreadPoolExecutor(paralleles) as lanceur:
        try:
            futures = {lanceur.submit(passe.relire, *p, choix.commande, depot, commit, code, contenu, delai * 60, Path(travail)): p
                       for p in passes if p not in entrees}
            for future in as_completed(futures):
                p = futures[future]
                try:
                    entrees[p] = _ecrire(future.result(), depot, sortie)
                except Exception as e:  # ni le message ni les valeurs : ils pourraient citer un secret
                    print(f"{' '.join(map(str, p[:2]))} : {type(e).__name__}\n{''.join(traceback.format_tb(e.__traceback__))}", file=sys.stderr)
                    entrees[p] = _entree(*p, "echec", f"erreur inattendue de Raton : {type(e).__name__}")
                suivre(entrees[p])
        except BaseException:  # interruption : les passes ne doivent pas continuer seules
            opencode.arreter()
            raise
    manifeste = {
        "format": controles.FORMAT, "application": code, "commit": commit, "date": maintenant(),
        "fiche": {"empreinte": controles.empreinte(fiche), "palier": exigences["palier"]}, "opencode": version,
        "controles": [entrees[p] for p in passes],
    }
    if erreurs := controles.valider_execution(manifeste):
        raise ErreurFormat("manifeste invalide : " + " ; ".join(erreurs))
    controles.ecrire_yaml(sortie / "execution.yaml", manifeste)
    return manifeste


# --- Ligne de commande ---------------------------------------------------------------


def _montrer(entree: dict) -> None:
    agent = entree["agent"]
    nombre = f"{entree['constats']} constat{'s' if entree['constats'] > 1 else ''}" if "constats" in entree else "aucun rapport"
    etat = f"fait, {nombre}" if entree["statut"] == "fait" else f"échec, {entree['motif']} ({nombre})"
    print(f"{entree['controle']} {agent['passe']} ({agent['modele']}) : {etat}", flush=True)


def _cmd_relire(args):
    if args.delai < 1 or args.paralleles < 1:
        raise ErreurFormat("--delai et --paralleles attendent un nombre supérieur à zéro")
    manifeste = relire(args.depot, args.commit, args.fiche, args.relecteurs, args.sortie, args.delai, args.paralleles, _montrer)
    print(f"Écrit dans {args.sortie}")
    return int(any(c["statut"] != "fait" for c in manifeste["controles"]))


def _cmd_essayer(args):
    relecteurs = opencode.charger_relecteurs(args.relecteurs)
    version = opencode.version(relecteurs.commande)
    print(f"opencode : {version or 'version inconnue'}")
    if version and not version.startswith("1."):
        print("Raton est écrit pour opencode 1.x : la configuration a changé dans les autres versions.")
    code = 0
    with tempfile.TemporaryDirectory(prefix="raton-") as rep:
        for i, modele in enumerate(dict.fromkeys([*relecteurs.aveugle, *relecteurs.informe, relecteurs.juge]), 1):
            dossier = passe.preparer(Path(rep) / str(i), role="essai")
            bilan = opencode.mener(relecteurs.commande, modele, CONSIGNE_ESSAI, OUVERTURE_ESSAI, dossier, f"raton essai {i}", DELAI_ESSAI)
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
    p = commandes.add_parser("relire", help="mène les passes que la fiche exige et écrit leurs rapports")
    p.add_argument("depot", type=Path, metavar="DEPOT", help="clone du dépôt relu, au commit relu")
    p.add_argument("--commit", required=True, help="SHA complet du commit relu")
    p.add_argument("--fiche", type=Path, required=True, help="fiche de qualification validée")
    p.add_argument("--relecteurs", type=Path, required=True, help="les modèles, tenus par l'équipe DevOps")
    p.add_argument("--sortie", type=Path, required=True, help="dossier neuf, hors du dépôt relu")
    p.add_argument("--delai", type=int, default=DELAI, help=f"minutes par passe ({DELAI} par défaut)")
    p.add_argument("--paralleles", type=int, default=PARALLELES, help=f"passes menées en même temps ({PARALLELES} par défaut)")
    p.set_defaults(fonction=_cmd_relire)
    args = parseur.parse_args(argv)

    def interrompre(*_):
        raise KeyboardInterrupt

    for nom in ("SIGTERM", "SIGHUP"):  # délai de l'outil shell, terminal fermé
        signal.signal(getattr(signal, nom), interrompre)
    try:
        return args.fonction(args)
    except KeyboardInterrupt:
        opencode.arreter()
        print("Interrompu : les passes en cours sont arrêtées.", file=sys.stderr)
        return 130
    except (ErreurFormat, OSError) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
