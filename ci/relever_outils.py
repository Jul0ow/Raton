#!/usr/bin/env python3
"""Provisoire : relève les sorties des vrais Helm, Trivy et hadolint sur un cas du corpus, sous
forme d'annotations de GitHub. À retirer une fois les sorties enregistrées dans tests/exemples/."""

import base64
import gzip
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugin" / "scripts"))

import controles  # noqa: E402
import dependances  # noqa: E402

CAS = Path(__file__).resolve().parent.parent / "corpus" / "reservation-vehicules"
MORCEAU = 3500
lues = {}


def dire(titre, texte):
    texte = base64.b64encode(gzip.compress(texte.encode(), mtime=0)).decode()
    morceaux = [texte[i:i + MORCEAU] for i in range(0, len(texte), MORCEAU)]
    for i, m in enumerate(morceaux, 1):
        print(f"::notice title={titre} {i:02d}/{len(morceaux):02d}::{m}", flush=True)


vrai = controles._executer


def executer(argv, travail, *args, **options):
    res = vrai(argv, travail, *args, **options)
    argv, sortie = [str(a) for a in argv], options.get("sortie", args[1] if len(args) > 1 else None)
    if "--output" in argv:
        sortie = argv[argv.index("--output") + 1]
    if sortie and res.returncode == 0:
        nom = Path(argv[0]).name + ("-maj" if "--is-upgrade" in argv else "")
        lues[nom] = Path(sortie).read_text()
    return res


def alleger(v):
    if isinstance(v, dict):
        return {k: alleger(x) for k, x in v.items() if k not in ("Code", "Description", "References", "PrimaryURL", "Resolution", "RenderedCause")}
    return [alleger(x) for x in v] if isinstance(v, list) else v


controles._executer = executer
contexte = {"application": "reservation-vehicules", "registres": list(dependances.REGISTRES_PAR_DEFAUT), "valeurs": CAS / "valeurs-devops.yaml",
            "plateforme": CAS.parent / "plateforme.yaml"}
constats = {}
for f in controles.OUTILS["palier_kubernetes"]:
    with tempfile.TemporaryDirectory() as rep:
        r = f(CAS / "depot", "3f0c9d5b7a1e42886c5d9b0e7f3a6412d8c95b1e", Path(rep), contexte)
    constats[r.outil["nom"]] = r.motif or {"constats": r.rapport["constats"], "perimetre": r.rapport["perimetre"]}
if sys.argv[1] == "constats":
    dire("helm constats", json.dumps(constats, ensure_ascii=False))
    dire("helm rendu", lues.get("helm", ""))
    dire("helm identique", str(lues.get("helm") == lues.get("helm-maj")))
else:
    dire("trivy sortie", json.dumps(alleger(json.loads(lues.get("trivy", "{}"))), ensure_ascii=False))
    dire("hadolint sortie", lues.get("hadolint", ""))
