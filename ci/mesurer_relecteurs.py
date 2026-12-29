#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Mesure vos modèles : fait relire des cas du corpus par les relecteurs, et compare au corrigé.

    mesurer_relecteurs.py --relecteurs relecteurs.yaml corpus/*/

À lancer sur un poste DevOps, là où opencode joint les modèles : ni l'environnement de
développement ni GitHub Actions ne les joignent. Compter jusqu'à cinq sessions d'opencode par cas.

Pour chaque constat attendu des agents : quelles passes l'ont trouvé, et à quelle sévérité si elle
diffère. Puis ce qui est en trop, et le compte de chaque passe. Le résultat est aussi écrit dans
<sortie>/mesure.txt, pour comparer deux modèles ou deux consignes.

Sort avec le code 1 si une passe ou le juge a échoué, jamais pour un constat manqué : aucun seuil
n'est fixé.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugin" / "scripts"))

import constats  # noqa: E402
import note  # noqa: E402
import revue  # noqa: E402
from essayer_corpus import depot_du_cas  # noqa: E402
from lecture import visible  # noqa: E402
from raton_formats import ErreurFormat, charger  # noqa: E402

AGENTS = {"revue_informee", "revue_aveugle", "juge"}


def _preparer(cas: Path, travail: Path) -> tuple[Path, str]:
    """Copie le dépôt du cas loin de son corrigé, et lui donne le commit de son dossier : un cas
    versionné dans Raton n'a pas de .git."""
    depot = depot_du_cas(cas, travail)
    commit = constats.commit_du_depot(depot)
    if commit is None:
        depot = Path(shutil.copytree(depot, travail / "depot"))
        commit = charger(depot / ".raton" / "technique.yaml")["source"]["commit"]
        (depot / ".git").mkdir()
        (depot / ".git" / "HEAD").write_text(commit + "\n", encoding="utf-8")
    return depot, commit


def _compte(trouves: int, attendus: int, en_trop: int) -> str:
    return f"{trouves} {'trouvés' if trouves > 1 else 'trouvé'} sur {attendus}, {en_trop} en trop"


def _lieu(constat: dict) -> str:
    code = next((p for p in constat["preuves"] if p["type"] == "code"), None)
    return f"{visible(code['fichier'])}:{code['lignes'][0]}" if code else "sans ligne de code"


def comparer(nom: str, attendu: dict, manifeste: dict, rapports: list[dict]) -> tuple[list[str], tuple[int, int, int]]:
    """Les lignes du compte rendu d'un cas, et (trouvés, attendus, en trop)."""
    controles = {c["controle"] for c in manifeste["controles"]}
    attendus = {c["id"]: c for c in attendu["constats"] if set(c["detecte_par"]) & controles}
    par_passe = {p: (r, constats.comparer(attendu, [r])) for p, r in zip(note.prefixes(rapports), rapports)}
    trouves = {i: [] for i in attendus}
    lignes, en_trop = [], []
    for passe, (r, mesure) in par_passe.items():
        for d in mesure["detectes"]:
            if d["attendu"] in trouves:
                trouves[d["attendu"]].append((passe, "/".join(d["severites"])))
        connus = {ref.split(" ")[0].partition(":")[2] for ref in mesure["supplementaires"]}
        en_trop += [(passe, c) for c in r["constats"] if c["id"] in connus]
    for i, c in attendus.items():
        memes = all(s == c["severite"] for _, s in trouves[i])
        vus = ", ".join(p if memes else f"{p} ({s})" for p, s in trouves[i])
        lignes.append(f"  {i} {c['categorie']} ({c['severite']}) : {vus or 'manqué, attendu de ' + ', '.join(x for x in c['detecte_par'] if x in controles)}")
    lignes += ["  En trop :"] if en_trop else []
    lignes += [f"    {p}:{c['id']} {c['categorie']} ({c['severite']}, confiance {c['confiance']}) {_lieu(c)} : {visible(c['titre'])}" for p, c in en_trop]
    lignes.append("  Par passe :")
    for c in manifeste["controles"]:
        passe = f"{c['controle']}#{c['agent']['passe']}"
        siens = [i for i, a in attendus.items() if c["controle"] in a["detecte_par"]]
        detail = _compte(sum(any(p == passe for p, _ in trouves[i]) for i in siens), len(siens), sum(p == passe for p, _ in en_trop))
        lignes.append(f"    {passe} ({c['agent']['modele']}) : " + (detail if c["statut"] == "fait" else f"échec, {c['motif']} ({detail})"))
    total = (sum(bool(t) for t in trouves.values()), len(attendus), len(en_trop))
    return [f"{nom} : {_compte(*total)}", *lignes], total


def _mesurer(args) -> int:
    for cas in args.cas:
        for fichier in ("attendu.yaml", "qualification.yaml"):
            if not (cas / fichier).is_file():
                raise ErreurFormat(f"{cas} n'est pas un cas du corpus : {fichier} est absent")
    sortie = args.sortie or Path(tempfile.mkdtemp(prefix="raton-mesure-"))
    if sortie.exists() and any(sortie.iterdir()):
        raise ErreurFormat(f"{sortie} n'est pas vide : donne un dossier neuf, pour ne pas mêler deux mesures")
    texte, totaux, echec = [], [], False
    for cas in (c.resolve() for c in args.cas):
        print(f"\n{cas.name}", flush=True)
        with tempfile.TemporaryDirectory(prefix="raton-cas-") as travail:
            depot, commit = _preparer(cas, Path(travail))
            manifeste = revue.relire(depot, commit, cas / "qualification.yaml", args.relecteurs, sortie / cas.name, args.delai, args.paralleles, revue.montrer)
        rapports = [charger(sortie / cas.name / c["rapport"]) for c in manifeste["controles"] if "rapport" in c]
        lignes, total = comparer(cas.name, charger(cas / "attendu.yaml"), manifeste, rapports)
        texte += [*lignes, ""]
        totaux.append(total)
        echec = echec or any(c["statut"] != "fait" for c in manifeste["controles"])
        (sortie / "mesure.txt").write_text("\n".join(texte) + "\n", encoding="utf-8")  # une mesure est longue : rien n'est perdu si elle s'arrête
    texte.append("Total : " + _compte(*(sum(t[i] for t in totaux) for i in range(3))))
    (sortie / "mesure.txt").write_text("\n".join(texte) + "\n", encoding="utf-8")
    print("\n" + "\n".join(texte) + f"\nÉcrit dans {sortie}")
    return int(echec)


def main(argv=None):
    parseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parseur.add_argument("cas", type=Path, nargs="+", metavar="CAS", help="dossier d'un cas du corpus")
    parseur.add_argument("--relecteurs", type=Path, required=True, help="les modèles à mesurer")
    parseur.add_argument("--sortie", type=Path, help="dossier neuf où garder les rapports ; temporaire par défaut")
    revue.ajouter_options(parseur)
    args = parseur.parse_args(argv)
    return revue.proteger(lambda: _mesurer(args))


if __name__ == "__main__":
    sys.exit(main())
