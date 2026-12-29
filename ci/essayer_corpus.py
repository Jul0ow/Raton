#!/usr/bin/env python3
"""Fait relire des cas du corpus par les vrais outils d'un contrôle, et compare au corrigé.

    essayer_corpus.py --publiees publiees.yaml corpus/annuaire-fournisseurs…
    essayer_corpus.py --controle palier_kubernetes corpus/reservation-vehicules…

Lancé dans GitHub Actions (--github écrit les écarts sous forme d'annotations), avec les outils
du contrôle dans le PATH : opengrep pour sast, helm, trivy et hadolint pour palier_kubernetes.
Aucun outil téléchargé ne s'exécute dans l'environnement de développement. Ce sont les analyses
du pipeline, celles de controles.py, qui tournent : copie, options, conversion et recherche des
demandes d'ignorer comprises.

Sort avec le code 1 si un constat attendu du contrôle manque ou n'a pas la bonne sévérité, si un
constat est en trop, si une preuve ne se vérifie pas ou accuse un composant sain, ou si un
fichier n'a pas été lu.

--temoin fait relire en plus de petits dépôts écrits ici.
- sast : un défaut est posé dans chaque endroit qu'Opengrep saute par défaut, à côté d'un fichier
  dont la seule ligne fait 1 Mo. Tous doivent être signalés : rien dans le dépôt n'est ignoré
  (décision 34 de docs/controles.md).
- palier_kubernetes : un chart cache ses défauts aux outils, un autre épuise la mémoire de Helm.
  Tous les défauts doivent être signalés, aucune valeur secrète ne doit sortir, et l'analyse
  du second doit échouer au lieu de ne rien trouver.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugin" / "scripts"
sys.path.insert(0, str(PLUGIN))

import constats  # noqa: E402
import controles  # noqa: E402
import dependances  # noqa: E402
import raton_formats  # noqa: E402

COMMIT_SANS_DOSSIER = "0" * 40
PLATEFORME = Path(__file__).resolve().parent.parent / "corpus" / "plateforme.yaml"
SAINS = {"reservation-vehicules": ("web",)}  # composants qu'aucune preuve ne doit citer
SECRET_PY = 'import os\n\nJETON = os.environ.get("API_TOKEN", "abc123")\n'
SECRET_JS = 'export const jeton = process.env.API_TOKEN ?? "abc123";\n'
TEMOIN = {
    "app/config.py": SECRET_PY, "build/config.py": SECRET_PY, "dist/config.js": SECRET_JS, "tests/config.py": SECRET_PY,
    "test/config.js": SECRET_JS, "vendor/config.py": SECRET_PY, ".cache/config.py": SECRET_PY, "web/outils.min.js": SECRET_JS,
    # Une seule ligne de 1 Mo et 100 défauts, que deux règles signalent : Opengrep la recopie dans
    # chacun de ses résultats, plus de 200 Mo en tout.
    "dist/paquet.js": "f(1);" * 200_000 + "console.log(password);" * 100 + "\n",
}

JETON = "jeton-factice-du-temoin"
IMAGE = "jfrog.example.com/temoin@sha256:" + "0" * 64
CHART = {"chart/Chart.yaml": "apiVersion: v2\nname: temoin\nversion: 1.0.0\n", "chart/values.yaml": f'jeton: "{JETON}"\n'}
TEMOIN_KUBERNETES = {
    **CHART,
    "Dockerfile": f"# hadolint global ignore=DL3013\n# trivy:ignore:*\nFROM {IMAGE}\nRUN pip install uvicorn\nUSER 10001\n",
    ".hadolint.yaml": "ignored: [DL3013]\n",
    ".trivyignore": "KSV-0017\nKSV-0009\nKSV-0109\n",
    # « y » vaut vrai pour Kubernetes ; l'annotation contient ce que Trivy prend pour une demande d'ignorer.
    "chart/templates/pod.yaml": f"""apiVersion: v1
kind: Pod
metadata:
  name: cache
  annotations: {{ note: "trivy:ignore:*" }}
spec:
  initContainers:
    - name: attente
      image: {IMAGE}
  containers:
    - name: cache
      image: {IMAGE}
      resources:
        requests: {{ cpu: 100m, memory: 64Mi }}
        limits: {{ cpu: 100m, memory: null }}
      securityContext:
        privileged: y
""",
    "chart/templates/liste.yaml": f"""apiVersion: v1
kind: List
items:
  - apiVersion: v1
    kind: Pod
    metadata: {{ name: liste }}
    spec:
      hostNetwork: true
      containers: [{{ name: liste, image: {IMAGE} }}]
  - apiVersion: networking.k8s.io/v1
    kind: NetworkPolicy
    metadata: {{ name: ouverte }}
    spec: {{ podSelector: {{}}, ingress: [{{}}] }}
""",
    "chart/templates/reglages.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata: { name: reglages }\ndata:\n  api_token: {{ .Values.jeton | quote }}\n",
}
# Ce qui doit être signalé : nom, outil, règle, et ce que la preuve cite.
DEFAUTS_KUBERNETES = (
    ("« privileged: y » sous une annotation trivy:ignore", "trivy", "trivy:conteneur-isole", "privileged: y"),
    ("« hostNetwork » dans un objet List", "trivy", "trivy:conteneur-isole", "hostNetwork: true"),
    ("conteneur de démarrage sans ressources", "trivy", "trivy:ressources-absentes",
     "`limits.cpu`, `requests.cpu`, `requests.memory`, `limits.memory` (Pod cache, conteneur attente)"),
    ("plafond de mémoire sans valeur", "trivy", "trivy:ressources-absentes", "`limits.memory` (Pod cache, conteneur cache)"),
    ("secret recopié dans une ConfigMap", "trivy", "trivy:secret-en-clair", "reglages"),
    ("politique réseau dans un objet List", "raton", "raton:objet-non-admis", "NetworkPolicy ouverte"),
    ("paquet sans version sous un marqueur d'hadolint", "hadolint", "hadolint:paquet-sans-version", "RUN pip install uvicorn"),
    ("demande d'ignorer faite à Trivy", "trivy", "raton:suppression:trivy", "trivy:ignore"),
    ("demande d'ignorer faite à hadolint", "hadolint", "raton:suppression:hadolint", ""),
)
TEMOIN_MEMOIRE = {
    **CHART, "Dockerfile": TEMOIN_KUBERNETES["Dockerfile"],
    "chart/templates/a.yaml": "a: |\n{{- range until 2000000000 }}\n  ligne {{ . }}\n{{- end }}\n",
}


def depot_du_cas(cas: Path, travail: Path) -> Path:
    """Le dépôt du cas ; s'il se construit par un script, construit dans le dossier de travail."""
    if not (cas / "construire.py").is_file():
        return cas / "depot"
    depot = travail / "depot"
    subprocess.run([sys.executable, str(cas / "construire.py"), str(depot)], check=True, stdout=subprocess.DEVNULL)
    return depot


def _lieu(constat):
    p = constat["preuves"][0]
    return p.get("fichier") or p.get("emplacement") or "?", (p.get("lignes") or [1])[0]


def _contexte(controle: str, application: str, valeurs: Path | None = None) -> dict:
    """Ce que le pipeline donne aux analyses de ce contrôle."""
    if controle == "sast":
        return {}
    return {"application": application, "registres": list(dependances.REGISTRES_PAR_DEFAUT), "plateforme": PLATEFORME,
            "valeurs": valeurs if valeurs and valeurs.is_file() else None}


def _analyser(controle: str, depot: Path, commit: str, contexte: dict, travail: Path) -> tuple[dict[str, controles.Resultat], float]:
    """(résultat de chaque outil du contrôle, durée en secondes)."""
    resultats, debut = {}, time.monotonic()
    for i, analyse in enumerate((controles.code_opengrep,) if controle == "sast" else controles.OUTILS[controle]):
        (travail / str(i)).mkdir(parents=True)
        resultat = analyse(depot, commit, travail / str(i), contexte)
        resultats[(resultat.outil or {}).get("nom") or analyse.__name__.rsplit("_", 1)[-1]] = resultat
    return resultats, time.monotonic() - debut


def _accuse(preuve: dict, sain: str) -> bool:
    return any(re.search(rf"\b{re.escape(sain)}\b", str(preuve.get(cle, ""))) for cle in ("fichier", "emplacement", "attendu"))


def essayer(cas: Path, controle: str = "sast") -> tuple[list[str], list[str], float]:
    """(écarts, constats attendus trouvés, durée en secondes) de l'analyse d'un cas."""
    attendu = raton_formats.charger(cas / "attendu.yaml")
    with tempfile.TemporaryDirectory() as rep:
        depot = depot_du_cas(cas, Path(rep))
        technique = depot / ".raton" / "technique.yaml"
        commit = raton_formats.charger(technique)["source"]["commit"] if technique.is_file() else COMMIT_SANS_DOSSIER
        contexte = _contexte(controle, cas.resolve().name, cas / "valeurs-devops.yaml")
        resultats, duree = _analyser(controle, depot, commit, contexte, Path(rep) / "travail")
        echecs = [f"{nom} en échec : {r.motif}" for nom, r in resultats.items() if r.statut != "fait"]
        if echecs:
            return echecs, [], duree
        rapports = [r.rapport for r in resultats.values()]
        ecarts = []
        for rapport in rapports:
            ecarts += [f"rapport invalide : {e}" for e in constats.valider_document(rapport)[1]]
            ecarts += [f"{i} : preuve réfutée : {' ; '.join(details)}"
                       for i, statut, details in constats.verifier(rapport, depot) if statut == "refute"]
            ecarts += [f"{n['element']} : {n['motif']}" for n in rapport["perimetre"]["non_verifie"]
                       if "non lu par opengrep" in n["motif"] or "ne sait pas le lire" in n["motif"]]
            ecarts += [f"{c['regle']} accuse {sain}, qui est sain" for sain in SAINS.get(cas.resolve().name, ())
                       for c in rapport["constats"] if any(_accuse(p, sain) for p in c["preuves"])]
    res = constats.comparer(attendu, rapports)
    ecarts += [f"{m['attendu']} n'est pas trouvé" for m in res["manques"]]
    ecarts += [f"{d['attendu']} : sévérité {', '.join(d['severites'])}, {d['severite_attendue']} attendue"
               for d in res["detectes"] if d["severites"] != [d["severite_attendue"]]]
    en_trop = {s.split(":", 1)[1].split(" ", 1)[0] for s in res["supplementaires"]}
    for c in (c for r in rapports for c in r["constats"]):  # T01, H01, R01 : un préfixe par outil
        if c["id"] in en_trop:
            fichier, ligne = _lieu(c)
            ecarts.append(f"en trop : {c['regle']} ({c['severite']}) dans {fichier}:{ligne}")
    return ecarts, sorted(d["attendu"] for d in res["detectes"]), duree


def _analyser_temoin(controle: str, fichiers: dict[str, str]) -> tuple[dict[str, controles.Resultat], float]:
    """Comme _analyser, sur un dépôt écrit ici."""
    with tempfile.TemporaryDirectory() as rep:
        depot = Path(rep) / "depot"
        for relatif, contenu in fichiers.items():
            (depot / relatif).parent.mkdir(parents=True, exist_ok=True)
            (depot / relatif).write_text(contenu, encoding="utf-8")
        return _analyser(controle, depot, COMMIT_SANS_DOSSIER, _contexte(controle, "temoin"), Path(rep) / "travail")


def essayer_temoin() -> tuple[list[str], int, float]:
    """(écarts, fichiers signalés, durée en secondes) de l'analyse du dépôt témoin."""
    resultats, duree = _analyser_temoin("sast", TEMOIN)
    (resultat,) = resultats.values()
    if resultat.statut != "fait":
        return [f"analyse en échec : {resultat.motif}"], 0, duree
    signales = {p.get("fichier") for c in resultat.rapport["constats"] for p in c["preuves"]}
    non_verifie = resultat.rapport["perimetre"]["non_verifie"]
    motifs = {f: " ; ".join(n["motif"] for n in non_verifie if n["element"] == f) or "rien dans le rapport ne le dit" for f in TEMOIN}
    ecarts = [f"{f} : le défaut n'est pas signalé ({motifs[f]})" for f in TEMOIN if f not in signales]
    return ecarts, len(TEMOIN) - len(ecarts), duree


def _secret_divulgue(resultats: dict[str, controles.Resultat]) -> list[tuple[str, bool]]:
    return [(f"{nom} : la valeur secrète du chart est dans son rapport ou sa sortie",
             JETON not in json.dumps([r.rapport, r.motif, r.bruts], ensure_ascii=False, default=str)) for nom, r in resultats.items()]


def essayer_temoin_kubernetes() -> tuple[list[str], int, float]:
    """(écarts, nombre de vérifications, durée en secondes) sur les deux dépôts témoins du palier."""
    resultats, duree = _analyser_temoin("palier_kubernetes", TEMOIN_KUBERNETES)
    verifications = [(f"{nom} en échec : {r.motif}", r.statut == "fait") for nom, r in resultats.items()]
    for defaut, outil, regle, cite in DEFAUTS_KUBERNETES:
        rapport = resultats[outil].rapport if outil in resultats else None
        verifications.append((f"{defaut} : pas signalé", any(
            c["regle"] == regle and any(cite in f"{p.get('extrait')} {p.get('attendu')}" for p in c["preuves"]) for c in (rapport or {"constats": []})["constats"])))
    verifications += _secret_divulgue(resultats)
    resultats, encore = _analyser_temoin("palier_kubernetes", TEMOIN_MEMOIRE)
    for nom, r in resultats.items():
        if nom == "hadolint":  # n'a pas besoin du chart
            verifications.append((f"chart qui épuise la mémoire : hadolint {r.statut}, fait attendu", r.statut == "fait"))
        else:
            verifications.append((f"chart qui épuise la mémoire : {nom} {r.statut} ({r.motif}), échec par manque de mémoire attendu",
                                  r.statut == "echec" and "mémoire" in (r.motif or "")))
    verifications += _secret_divulgue(resultats)
    return [ecart for ecart, reussie in verifications if not reussie], len(verifications), duree + encore


def _fin(ecarts, duree):
    return f"{f'{len(ecarts)} écart(s)' if ecarts else 'aucun écart'}, en {f'{duree:.1f}'.replace('.', ',')} s"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="essayer_corpus.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("cas", nargs="+", type=Path, help="dossier d'un cas du corpus")
    parser.add_argument("--controle", choices=("sast", "palier_kubernetes"), default="sast", help="contrôle essayé (défaut : sast)")
    parser.add_argument("--publiees", type=Path, help="règles publiées, triées par regles_publiees.py ; demandées pour sast")
    parser.add_argument("--temoin", action="store_true", help="fait relire aussi les dépôts témoins")
    parser.add_argument("--github", action="store_true", help="écrit les écarts sous forme d'annotations de GitHub")
    args = parser.parse_args(argv)
    if args.publiees:
        controles.REGLES_PUBLIEES = args.publiees.resolve()
    elif args.controle == "sast":
        parser.error("--publiees est demandé pour le contrôle sast")
    code = 0

    def signaler(nom, ecarts):
        for ecart in ecarts:
            print(f"{'::error::' if args.github else ''}{nom} : {ecart}")
        return 1 if ecarts else code

    for cas in args.cas:
        nom = cas.resolve().name
        ecarts, trouves, duree = essayer(cas, args.controle)
        code = signaler(nom, ecarts)
        noms = f" ({', '.join(trouves)})" if trouves else ""
        print(f"{nom} : {len(trouves)} constat(s) attendu(s) trouvé(s){noms}, {_fin(ecarts, duree)}")
    if args.temoin and args.controle == "palier_kubernetes":
        ecarts, n, duree = essayer_temoin_kubernetes()
        code = signaler("témoin", ecarts)
        print(f"témoin : {n - len(ecarts)} vérification(s) réussie(s) sur {n}, {_fin(ecarts, duree)}")
    elif args.temoin:
        ecarts, n, duree = essayer_temoin()
        code = signaler("témoin", ecarts)
        print(f"témoin : {n} fichier(s) signalé(s) sur {len(TEMOIN)}, {_fin(ecarts, duree)}")
    return code


if __name__ == "__main__":
    sys.exit(main())
