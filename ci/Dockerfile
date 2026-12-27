# syntax=docker/dockerfile:1
#
# Image d'outillage de Raton : outils de contrôle aux versions épinglées, scripts et règles.
#
# Construite par l'équipe DevOps et poussée dans JFrog ; le pipeline l'utilise par digest
# (entrée « image » du composant). Contexte de construction : la racine du dépôt Raton.
#
#   docker build -f ci/Dockerfile -t jfrog.example.com/raton/outillage:<version> .
#
# Tout passe par JFrog : l'image de base, les archives des outils, les paquets Python et
# Debian. Remplacer jfrog.example.com par le vôtre, ici (IMAGE_PYTHON, MIROIR_GITHUB,
# MIROIR_HELM, PIP_INDEX_URL) comme dans renovate.json et requirements-image.in.
#
# Les versions des outils sont dans ci/outils.toml. Leurs archives ne sont pas vérifiées par
# une somme : l'équipe DevOps fait confiance à JFrog ; la somme reçue est écrite dans le
# journal. Renovate tient à jour les outils, les dépendances Python et l'image de base
# (renovate.json, docs/controles.md, « Mettre à jour un outil »).

# Image Python officielle de Docker Hub, par le dépôt Docker distant de JFrog. Renovate y
# lit l'étiquette et le digest.
ARG IMAGE_PYTHON=jfrog.example.com/docker/library/python:3.13-slim-trixie@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90

# Dépôt PyPI de JFrog.
ARG PIP_INDEX_URL=https://jfrog.example.com/artifactory/api/pypi/pypi/simple

# --- Outils : archives téléchargées par JFrog, seul l'exécutable gardé ------------------
FROM ${IMAGE_PYTHON} AS outils
ARG TARGETARCH
# Dépôt générique de JFrog où arrivent les versions des outils, sous les chemins de GitHub.
ARG MIROIR_GITHUB=https://jfrog.example.com/artifactory/github
# Dépôt générique distant de JFrog vers https://get.helm.sh : Helm n'est pas sur GitHub.
ARG MIROIR_HELM=https://jfrog.example.com/artifactory/helm
COPY ci/outils.toml ci/telecharger.py /tmp/raton/
RUN set -eu; \
    arch="${TARGETARCH:-amd64}"; \
    mkdir -p /opt/raton/bin; \
    python3 -I /tmp/raton/telecharger.py verifier --manifeste /tmp/raton/outils.toml; \
    for outil in betterleaks trivy osv-scanner opengrep hadolint; do \
      python3 -I /tmp/raton/telecharger.py "$outil" "$arch" "/opt/raton/bin/$outil" \
        --manifeste /tmp/raton/outils.toml --miroir "$MIROIR_GITHUB"; \
    done; \
    python3 -I /tmp/raton/telecharger.py helm "$arch" /opt/raton/bin/helm \
      --manifeste /tmp/raton/outils.toml --miroir "$MIROIR_HELM"; \
    python3 -I /tmp/raton/telecharger.py regles /opt/raton/regles-publiees.tar.gz \
      --manifeste /tmp/raton/outils.toml --miroir "$MIROIR_GITHUB"

# --- Règles publiées d'Opengrep : seules celles de sécurité, de confiance haute ou moyenne
# (docs/controles.md, décision 31) -------------------------------------------------------
FROM ${IMAGE_PYTHON} AS regles
ARG PIP_INDEX_URL
COPY ci/requirements-image.txt ci/outils.toml ci/regles_publiees.py /tmp/raton/
COPY --from=outils /opt/raton/regles-publiees.tar.gz /tmp/raton/
RUN python3 -m pip install --no-cache-dir --no-deps --require-hashes --only-binary=:all: \
      --index-url "$PIP_INDEX_URL" -r /tmp/raton/requirements-image.txt \
 && nombre="$(python3 -I -c 'import tomllib; print(tomllib.load(open("/tmp/raton/outils.toml", "rb"))["regles"]["opengrep"]["nombre"])')" \
 && python3 -I /tmp/raton/regles_publiees.py /tmp/raton/regles-publiees.tar.gz /tmp/raton/opengrep-publiees.yaml \
      --nombre "$nombre"

# --- Image finale --------------------------------------------------------------------
FROM ${IMAGE_PYTHON}
ARG PIP_INDEX_URL
# Utilisateur des jobs. Au-dessus de 10000 : sans espace de noms utilisateur, l'UID du
# conteneur est celui du nœud, et les UID bas y désignent souvent de vrais comptes. Trivy
# (KSV020) et Checkov (CKV_K8S_40) signalent un UID inférieur. Le changer ici impose de
# changer aussi run_as_user dans la configuration des runners.
ARG UID_RATON=10001

# git : clone du dépôt relu et lecture de son historique. Rien d'autre du système.
# apt passe par le miroir Debian de JFrog si l'équipe DevOps le configure ici.
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# Si JFrog présente un certificat signé par une autorité interne, l'ajouter ici :
#   COPY ac-interne.crt /usr/local/share/ca-certificates/
#   RUN update-ca-certificates

# requirements-image.txt est produit par pip-compile à partir de requirements-image.in.
# pip l'installe avec --require-hashes --only-binary=:all: --no-deps : aucun paquet source,
# donc aucun setup.py exécuté, et rien d'autre que ce qui est listé.
COPY ci/requirements-image.txt /tmp/requirements-image.txt
RUN python3 -m pip install --no-cache-dir --no-deps --require-hashes --only-binary=:all: \
      --index-url "$PIP_INDEX_URL" -r /tmp/requirements-image.txt \
 && rm /tmp/requirements-image.txt

COPY --from=outils /opt/raton/bin/ /usr/local/bin/
COPY plugin/scripts/ /opt/raton/scripts/
COPY plugin/schemas/ /opt/raton/schemas/
COPY plugin/regles/ /opt/raton/regles/
COPY --from=regles /tmp/raton/opengrep-publiees.yaml /opt/raton/regles/
COPY plugin/references/ /opt/raton/references/

# Fichiers à root, en lecture seule pour l'utilisateur des jobs : un outil compromis ne
# peut pas modifier les scripts, les schémas ni les règles de Raton.
RUN find /opt/raton -name __pycache__ -prune -exec rm -rf {} + \
 && chmod 0755 /opt/raton/scripts/*.py \
 && useradd --uid "$UID_RATON" --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin raton

# Les règles maison d'Opengrep, testées sur leurs exemples par l'Opengrep de l'image : une
# nouvelle version ne peut pas en casser une sans arrêter la construction. Les règles publiées,
# elles, doivent toutes se charger.
COPY tests/regles/ /tmp/raton/exemples/
COPY ci/tester_regles.py /tmp/raton/
RUN python3 -I /tmp/raton/tester_regles.py --opengrep opengrep \
      --regles /opt/raton/regles/opengrep --exemples /tmp/raton/exemples \
 && python3 -I /tmp/raton/tester_regles.py --opengrep opengrep \
      --publiees /opt/raton/regles/opengrep-publiees.yaml \
 && rm -rf /tmp/raton

ENV PATH=/opt/raton/scripts:$PATH \
    PYTHONDONTWRITEBYTECODE=1
USER ${UID_RATON}
