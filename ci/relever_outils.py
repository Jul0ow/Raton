#!/usr/bin/env python3
"""Relevé provisoire (tâche 1 du palier Kubernetes) : passe un petit chart et un petit Dockerfile
au vrai Helm, au vrai Trivy et au vrai hadolint, et écrit leurs sorties sous forme d'annotations
de GitHub. Retiré quand essayer_corpus.py les lance lui-même."""

import json
import os
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FICHIERS = {
    "chart/Chart.yaml": "apiVersion: v2\nname: essai\nversion: 0.1.0\n",
    "chart/values.yaml": "base:\n  hote: \"\"\nimage: jfrog.example.com/app/api:1\n",
    "chart/crds/objet.yaml": "apiVersion: apiextensions.k8s.io/v1\nkind: CustomResourceDefinition\nmetadata:\n  name: objets.example.com\nspec: {}\n",
    "chart/templates/api.yaml": """# trivy:ignore:KSV-0017
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ .Release.Name }}-api
  namespace: {{ .Release.Namespace }}
  annotations: { note: "{{ .Capabilities.KubeVersion.Version }} {{ .Release.IsUpgrade }}" }
spec:
  selector: { matchLabels: { app: api } }
  template:
    metadata: { labels: { app: api } }
    spec:
      containers:
        - name: api
          image: {{ .Values.image }}
          env: [{ name: BASE, value: "{{ .Values.base.hote }}" }]
          securityContext: { privileged: y }
        - name: annexe
          image: {{ .Values.absente }}
---
apiVersion: v1
kind: ConfigMap
metadata: { name: conf }
data: { a: "b" }
""",
    "chart/templates/hook.yaml": """{{- if .Release.IsUpgrade }}
apiVersion: batch/v1
kind: Job
metadata: { name: migre, annotations: { helm.sh/hook: pre-upgrade } }
spec: { template: { spec: { restartPolicy: Never, containers: [{ name: m, image: "x:1" }] } } }
{{- end }}
""",
    "chart/templates/liste.yaml": """apiVersion: v1
kind: List
items:
  - { apiVersion: v1, kind: Service, metadata: { name: s }, spec: { selector: { app: api }, ports: [{ port: 80 }] } }
""",
    "devops.yaml": "base: { hote: pg.example.com }\n",
    "scan/dockerfiles/0/Dockerfile": """# syntax=docker/dockerfile:1
# trivy:ignore:DS-0002
FROM python:3.13
ENV DB_PASSWORD=Ete2026!Prod
RUN pip install uvicorn && cd /tmp
# hadolint ignore=DL3013
RUN pip install fastapi
CMD ["uvicorn", "a:b", "--reload"]
""",
    "scan/dockerfiles/1/Dockerfile": "FROM jfrog.example.com/docker/node@sha256:" + "a" * 64 + "\nUSER 10001\nCMD [\"node\", \"server.js\"]\n",
    "scan/dockerfiles/2/Dockerfile": "FROM a\nCECI n'est pas une instruction\n",
    "scan/objets/0.yaml": """apiVersion: apps/v1
kind: Deployment
metadata:
  name: api
  namespace: essai
spec:
  template:
    metadata:
      labels:
        app: api
    spec:
      containers:
      - name: un
        image: x:1
        securityContext:
          privileged: true
      - name: deux
        image: x:1
""",
    "scan/objets/1.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: conf\n  namespace: essai\ndata:\n  a: b\n",
    "scan/objets/2.yaml": "apiVersion: cilium.io/v2\nkind: CiliumNetworkPolicy\nmetadata:\n  name: tout\nspec: {}\n",
    "scan/objets/3.yaml": "apiVersion: v1\nkind: Pod\nmetadata:\n  name: cache\n  annotations:\n    note: x trivy:ignore:*\nspec:\n  containers:\n  - name: un\n    image: x:1\n",
    "scan/objets/4.yaml": "apiVersion: v1\nkind: Service\nmetadata:\n  name: s\nspec:\n  ports:\n  - port: 80\n",
    "scan/objets/5.yaml": "apiVersion: v1\nkind: ServiceAccount\nmetadata:\n  name: sa\n",
    "scan/objets/6.yaml": "apiVersion: gateway.networking.k8s.io/v1\nkind: HTTPRoute\nmetadata:\n  name: r\nspec: {}\n",
    "dependance/Chart.yaml": "apiVersion: v2\nname: d\nversion: 0.1.0\ndependencies: [{ name: redis, version: 1.0.0, repository: \"https://charts.example.com\" }]\n",
    "dependance/templates/a.yaml": "a: b\n",
    "echec/Chart.yaml": "apiVersion: v2\nname: e\nversion: 0.1.0\n",
    "echec/templates/a.yaml": "a: {{ required \"donner base.hote\" .Values.hote }}\n",
    "nul/Chart.yaml": "apiVersion: v2\nname: n\nversion: 0.1.0\n",
    "nul/templates/a.yaml": "a: {{ .Values.base.hote }}\n",
    "gros/Chart.yaml": "apiVersion: v2\nname: g\nversion: 0.1.0\n",
    "gros/templates/a.yaml": "a: |\n{{- range until 2000000000 }}\n  ligne {{ . }}\n{{- end }}\n",
    "long/Chart.yaml": "apiVersion: v2\nname: l\nversion: 0.1.0\n",
    "long/templates/a.yaml": "a: |\n{{- range until 3000000 }}\n  ligne {{ . }}\n{{- end }}\n",
}
MORCEAU = 3500


def dire(titre, texte):
    morceaux = [texte[i:i + MORCEAU] for i in range(0, len(texte), MORCEAU)] or ["(vide)"]
    for i, m in enumerate(morceaux[:4], 1):
        m = m.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::notice title={titre} {i}/{len(morceaux)}::{m}", flush=True)


def lancer(argv, dossier, memoire=None, taille=None):
    def bornes():
        if memoire:
            resource.setrlimit(resource.RLIMIT_AS, (memoire, memoire))
        if taille:
            resource.setrlimit(resource.RLIMIT_FSIZE, (taille, taille))
    env = {"PATH": os.environ["PATH"], "HOME": str(dossier), "TMPDIR": str(dossier), "LANG": "C.UTF-8"}
    debut = time.monotonic()
    with tempfile.TemporaryFile(dir=dossier) as f:
        try:
            r = subprocess.run(argv, cwd=dossier, env=env, stdout=f, stderr=subprocess.PIPE, timeout=60, preexec_fn=bornes, check=False)
            code, err = r.returncode, r.stderr.decode(errors="replace")
        except subprocess.TimeoutExpired:
            code, err = "délai", ""
        f.seek(0)
        sortie = f.read(20000).decode(errors="replace")
    return code, sortie, err, time.monotonic() - debut


def main():
    with tempfile.TemporaryDirectory() as rep:
        rep = Path(rep)
        for nom, texte in FICHIERS.items():
            (rep / nom).parent.mkdir(parents=True, exist_ok=True)
            (rep / nom).write_text(texte)
        vide = rep / "vide"
        vide.mkdir()
        if "trivy" in sys.argv:
            return trivy_et_hadolint(rep, vide)
        versions = [lancer(a, rep)[:3] for a in (["helm", "version"], ["trivy", "version"], ["hadolint", "--version"])]
        dire("versions", repr(versions))
        rendre = ["helm", "template", "essai", str(rep / "chart"), "--namespace", "essai", "--include-crds"]
        dire("helm installation", repr(lancer([*rendre, "--values", str(rep / "devops.yaml")], vide, 4 << 30, 10_000_000)))
        dire("helm mise a jour", repr(lancer([*rendre, "--is-upgrade"], vide, 4 << 30, 10_000_000)))
        for cas in ("dependance", "echec", "nul", "gros", "long"):
            code, sortie, err, duree = lancer(["helm", "template", "essai", str(rep / cas), "--namespace", "essai"], vide, 4 << 30, 10_000_000)
            dire(f"helm {cas}", f"code {code}, {duree:.1f} s, {len(sortie)} car.\n{sortie[:200]}\n--- stderr\n{err[:1200]}")
    return 0


def trivy_et_hadolint(rep, vide):
        json_trivy = rep / "trivy.json"
        code, sortie, err, duree = lancer(
            ["trivy", "config", str(rep / "scan"), "--misconfig-scanners", "dockerfile,kubernetes", "--skip-check-update", "--cache-dir",
             str(rep / "cache"), "--skip-version-check", "--disable-telemetry", "--config", "", "--ignorefile", "", "--format", "json",
             "--output", str(json_trivy)], vide)
        dire("trivy cause", json.dumps([m for r in json.loads(json_trivy.read_text())["Results"] for m in r.get("Misconfigurations", [])
                                        if m["ID"] in ("KSV-0017", "DS-0031")], ensure_ascii=False))
        dire("trivy", f"code {code}, {duree:.1f} s\n{sortie[:300]}\n--- stderr\n{err[:2500]}")
        doc = json.loads(json_trivy.read_text())
        premier = next((m for r in doc["Results"] for m in r.get("Misconfigurations", [])), None)
        dire("trivy un resultat", json.dumps(premier, ensure_ascii=False))
        dire("trivy sommet", json.dumps({k: v for k, v in doc.items() if k != "Results"}))
        court = [{**{k: v for k, v in r.items() if k != "Misconfigurations"}, "M": [
            [m["ID"], m["Severity"], m["Status"], m["Message"][:110], m["CauseMetadata"].get("StartLine"), m["CauseMetadata"].get("EndLine")]
            for m in r.get("Misconfigurations", [])]} for r in doc["Results"]]
        dire("trivy resultats", json.dumps(court, ensure_ascii=False))
        (rep / "hadolint.yaml").write_text("failure-threshold: none\n")
        dire("hadolint", repr(lancer(
            ["hadolint", "--no-color", "--no-fail", "--format", "json", "--disable-ignore-pragma", "--config", str(rep / "hadolint.yaml"),
             *(str(p) for p in sorted((rep / "scan/dockerfiles").glob("*/Dockerfile")))], vide)))
        return 0


if __name__ == "__main__":
    sys.exit(main())
