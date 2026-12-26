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

--temoin fait relire en plus un petit dépôt écrit ici, où un défaut est posé dans chaque endroit
qu'Opengrep saute par défaut, à côté d'un fichier dont la seule ligne fait 1 Mo. Tous doivent
être signalés : rien dans le dépôt n'est ignoré (décision 34 de docs/controles.md).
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
SECRET_PY = 'import os\n\nJETON = os.environ.get("API_TOKEN", "abc123")\n'
SECRET_JS = 'export const jeton = process.env.API_TOKEN ?? "abc123";\n'
TEMOIN = {
    "app/config.py": SECRET_PY, "build/config.py": SECRET_PY, "dist/config.js": SECRET_JS, "tests/config.py": SECRET_PY,
    "test/config.js": SECRET_JS, "vendor/config.py": SECRET_PY, ".cache/config.py": SECRET_PY, "web/outils.min.js": SECRET_JS,
    # Une seule ligne de 1 Mo et 100 défauts, que deux règles signalent : Opengrep la recopie dans
    # chacun de ses résultats, plus de 200 Mo en tout.
    "dist/paquet.js": "f(1);" * 200_000 + "console.log(password);" * 100 + "\n",
}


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


def essayer_temoin() -> tuple[list[str], int, float]:
    """(écarts, fichiers signalés, durée en secondes) de l'analyse du dépôt témoin."""
    with tempfile.TemporaryDirectory() as rep:
        depot, travail = Path(rep) / "depot", Path(rep) / "travail"
        travail.mkdir()
        for relatif, contenu in TEMOIN.items():
            (depot / relatif).parent.mkdir(parents=True, exist_ok=True)
            (depot / relatif).write_text(contenu, encoding="utf-8")
        debut = time.monotonic()
        resultat = controles.code_opengrep(depot, COMMIT_SANS_DOSSIER, travail, {})
        duree = time.monotonic() - debut
    if resultat.statut != "fait":
        return [f"analyse en échec : {resultat.motif}"], 0, duree
    signales = {p.get("fichier") for c in resultat.rapport["constats"] for p in c["preuves"]}
    non_verifie = resultat.rapport["perimetre"]["non_verifie"]
    motifs = {f: " ; ".join(n["motif"] for n in non_verifie if n["element"] == f) or "rien dans le rapport ne le dit" for f in TEMOIN}
    ecarts = [f"{f} : le défaut n'est pas signalé ({motifs[f]})" for f in TEMOIN if f not in signales]
    return ecarts, len(TEMOIN) - len(ecarts), duree


def _fin(ecarts, duree):
    return f"{f'{len(ecarts)} écart(s)' if ecarts else 'aucun écart'}, en {f'{duree:.1f}'.replace('.', ',')} s"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="essayer_corpus.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("cas", nargs="+", type=Path, help="dossier d'un cas du corpus")
    parser.add_argument("--publiees", type=Path, required=True, help="règles publiées, triées par regles_publiees.py")
    parser.add_argument("--temoin", action="store_true", help="fait relire aussi le dépôt témoin")
    parser.add_argument("--github", action="store_true", help="écrit les écarts sous forme d'annotations de GitHub")
    args = parser.parse_args(argv)
    controles.REGLES_PUBLIEES = args.publiees.resolve()
    code = 0

    def signaler(nom, ecarts):
        for ecart in ecarts:
            print(f"{'::error::' if args.github else ''}{nom} : {ecart}")
        return 1 if ecarts else code

    for cas in args.cas:
        nom = cas.resolve().name
        ecarts, trouves, duree = essayer(cas)
        code = signaler(nom, ecarts)
        noms = f" ({', '.join(trouves)})" if trouves else ""
        print(f"{nom} : {len(trouves)} constat(s) attendu(s) trouvé(s){noms}, {_fin(ecarts, duree)}")
    if args.temoin:
        ecarts, n, duree = essayer_temoin()
        code = signaler("témoin", ecarts)
        print(f"témoin : {n} fichier(s) signalé(s) sur {len(TEMOIN)}, {_fin(ecarts, duree)}")
    return code


if __name__ == "__main__":
    sys.exit(main())
