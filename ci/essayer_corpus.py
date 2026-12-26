#!/usr/bin/env python3
"""Fait relire des cas du corpus par le vrai Opengrep, et compare au corrigé.

    essayer_corpus.py --publiees publiees.yaml corpus/annuaire-fournisseurs…

Lancé dans GitHub Actions (--github écrit les écarts sous forme d'annotations), avec opengrep
dans le PATH : aucun outil téléchargé ne s'exécute dans l'environnement de développement.
C'est l'analyse du pipeline, controles.code_opengrep, qui tourne : copie, options, conversion
et recherche des demandes d'ignorer comprises.

Sort avec le code 1 si un constat attendu de l'analyse statique manque ou n'a pas la bonne
sévérité, si un constat est en trop, si une preuve ne se vérifie pas, ou si un fichier de code
n'a pas été lu.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugin" / "scripts"
sys.path.insert(0, str(PLUGIN))

import constats  # noqa: E402
import controles  # noqa: E402
import raton_formats  # noqa: E402

COMMIT_SANS_DOSSIER = "0" * 40


def _depot(cas: Path, travail: Path) -> Path:
    """Le dépôt du cas ; s'il se construit par un script, construit dans le dossier de travail."""
    if not (cas / "construire.py").is_file():
        return cas / "depot"
    depot = travail / "depot"
    subprocess.run([sys.executable, str(cas / "construire.py"), str(depot)], check=True, stdout=subprocess.DEVNULL)
    return depot


def _lieu(constat):
    p = constat["preuves"][0]
    return p.get("fichier") or p.get("emplacement") or "?", (p.get("lignes") or [1])[0]


def essayer(cas: Path) -> tuple[list[str], list[str], float]:
    """(écarts, constats attendus trouvés, durée en secondes) de l'analyse statique d'un cas."""
    attendu = raton_formats.charger(cas / "attendu.yaml")
    with tempfile.TemporaryDirectory() as rep:
        travail = Path(rep) / "travail"
        travail.mkdir()
        depot = _depot(cas, Path(rep))
        technique = depot / ".raton" / "technique.yaml"
        commit = raton_formats.charger(technique)["source"]["commit"] if technique.is_file() else COMMIT_SANS_DOSSIER
        debut = time.monotonic()
        resultat = controles.code_opengrep(depot, commit, travail, {})
        duree = time.monotonic() - debut
        if resultat.statut != "fait":
            return [f"analyse en échec : {resultat.motif}"], [], duree
        rapport = resultat.rapport
        ecarts = [f"rapport invalide : {e}" for e in constats.valider_document(rapport)[1]]
        ecarts += [f"{i} : preuve réfutée : {' ; '.join(details)}"
                   for i, statut, details in constats.verifier(rapport, depot) if statut == "refute"]
        ecarts += [f"{n['element']} : {n['motif']}" for n in rapport["perimetre"]["non_verifie"]
                   if "non lu par opengrep" in n["motif"]]
    res = constats.comparer(attendu, [rapport])
    ecarts += [f"{m['attendu']} n'est pas trouvé" for m in res["manques"]]
    ecarts += [f"{d['attendu']} : sévérité {', '.join(d['severites'])}, {d['severite_attendue']} attendue"
               for d in res["detectes"] if d["severites"] != [d["severite_attendue"]]]
    en_trop = {s.split(":", 1)[1].split(" ", 1)[0] for s in res["supplementaires"]}
    for c in rapport["constats"]:
        if c["id"] in en_trop:
            fichier, ligne = _lieu(c)
            ecarts.append(f"en trop : {c['regle']} ({c['severite']}) dans {fichier}:{ligne}")
    return ecarts, sorted(d["attendu"] for d in res["detectes"]), duree


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="essayer_corpus.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("cas", nargs="+", type=Path, help="dossier d'un cas du corpus")
    parser.add_argument("--publiees", type=Path, required=True, help="règles publiées, triées par regles_publiees.py")
    parser.add_argument("--github", action="store_true", help="écrit les écarts sous forme d'annotations de GitHub")
    args = parser.parse_args(argv)
    controles.REGLES_PUBLIEES = args.publiees.resolve()
    code = 0
    for cas in args.cas:
        nom = cas.resolve().name
        ecarts, trouves, duree = essayer(cas)
        for ecart in ecarts:
            print(f"{'::error::' if args.github else ''}{nom} : {ecart}")
            code = 1
        noms = f" ({', '.join(trouves)})" if trouves else ""
        print(f"{nom} : {len(trouves)} constat(s) attendu(s) trouvé(s){noms}, "
              f"{f'{len(ecarts)} écart(s)' if ecarts else 'aucun écart'}, en {f'{duree:.1f}'.replace('.', ',')} s")
    return code


if __name__ == "__main__":
    sys.exit(main())
