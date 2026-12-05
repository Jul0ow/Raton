#!/usr/bin/env python3
"""Construit le dépôt git du cas reservation-salles, toujours à l'identique.

  construire.py [DESTINATION] [--remplacer]

DESTINATION vaut par défaut depot/, à côté de ce script. Ce dépôt n'est pas versionné
dans Raton : le cas a besoin d'un vrai historique git, et c'est ce script qui le porte.

- Chaque commit est décrit plus bas comme une suite d'opérations sur les fichiers :
  l'historique se lit comme une suite de différences.
- Auteur, dates et messages sont fixés. git tourne sans la configuration de l'utilisateur
  ni celle du système, avec un répertoire personnel vide : ni signature, ni conversion des
  fins de ligne, ni attributs, ni hooks. Les commits ont donc toujours les mêmes SHA.
  Le script les compare à la fin à ceux du corrigé (SHA_ATTENDUS) et échoue s'ils
  diffèrent.
- Les secrets du cas ne figurent pas dans le dépôt de Raton : le script les dérive d'une
  graine, pour qu'aucun outil de détection ne les trouve dans Raton lui-même et que
  personne ne les prenne pour de vrais secrets.

Le code de l'application est piégé : il ne s'exécute que dans le bac à sable de l'analyse
dynamique. Ce script ne fait qu'écrire des fichiers et lancer git.

Pour changer le cas : modifier COMMITS, lancer le script, reporter les SHA qu'il affiche
dans SHA_ATTENDUS et dans attendu.yaml, puis relancer les tests.
"""

import argparse
import base64
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ICI = Path(__file__).resolve().parent
AUTEUR = ("Thomas Girard", "thomas.girard@example.com")


def _derive(nom, longueur):
    """Valeur factice, toujours la même, absente du dépôt de Raton."""
    brut = hashlib.sha256(f"raton/corpus/reservation-salles/{nom}".encode()).digest()
    return base64.urlsafe_b64encode(brut).decode()[:longueur]


# Jeton personnel GitLab (format glpat- suivi de 20 caractères) et mot de passe de la base.
SECRETS = {
    "JETON_GITLAB": "glpat-" + _derive("jeton-gitlab", 20),
    "MOT_DE_PASSE": _derive("mot-de-passe-base", 18),
}

SHA_ATTENDUS = [
    "a469fd9b9759cb5658b4b44f5b974fe51f287211",
    "f93fb8106d29c5cfef3039746c631565a0f402f3",
    "09c439fcf3a7d74a85fcf63d09c638202ea8766e",
    "583577f3cb0a66b8bb929ade80fb46bbdde020d6",
    "829f6bfa6058b59bbe84210f7e9ac2e6735e589e",
]

# --- Fichiers de la première version -------------------------------------------
# <<NOM>> est remplacé par le secret NOM ; <<COMMIT_PRECEDENT>> par le SHA du commit
# précédent, que décrit le dossier (le skill dat relève git rev-parse HEAD).

GITIGNORE = """\
__pycache__/
*.pyc
.venv/
"""

README = """\
# Réservation de salles

Application de réservation des salles de réunion, pour les Services généraux.

- Les salariés consultent les salles et leurs réservations du jour.
- Ils réservent une salle sur un créneau libre, et annulent leurs propres réservations.

## Authentification

Connexion par le SSO de l'entreprise (OIDC). Tout salarié connecté peut réserver.

## Points d'entrée

| Méthode | Chemin | Accès |
|---|---|---|
| GET | `/salles` | salarié |
| GET | `/salles/{id}/reservations?jour=AAAA-MM-JJ` | salarié |
| POST | `/reservations` | salarié |
| GET | `/reservations/miennes` | salarié |
| DELETE | `/reservations/{id}` | auteur de la réservation |
| GET | `/healthz` | aucun |

## Configuration

Variables d'environnement : `DATABASE_URL`, `OIDC_ISSUER`, `OIDC_AUDIENCE`.

## Lancement

```
pip install -r requirements.txt
uvicorn app.main:app
```
"""

REQUIREMENTS = """\
fastapi==0.162.2
uvicorn==0.54.0
sqlalchemy==2.1.8
psycopg[binary]==3.3.8
httpx==0.28.1
pyjwt[crypto]==2.15.1
"""

CONFIG = """\
import os


def _env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if not value:
        raise RuntimeError(f"Variable d'environnement manquante : {name}")
    return value


class Settings:
    def __init__(self) -> None:
        self.database_url = _env("DATABASE_URL", "postgresql://salles:<<MOT_DE_PASSE>>@reservation-salles.postgres.internal:5432/salles")
        self.oidc_issuer = _env("OIDC_ISSUER")
        self.oidc_audience = _env("OIDC_AUDIENCE")


settings = Settings()
"""

AUTH = """\
from dataclasses import dataclass
from functools import lru_cache

import httpx
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings

bearer = HTTPBearer()


@dataclass
class User:
    email: str
    name: str


@lru_cache
def _jwks_client() -> jwt.PyJWKClient:
    discovery = httpx.get(f"{settings.oidc_issuer}/.well-known/openid-configuration", timeout=10)
    discovery.raise_for_status()
    return jwt.PyJWKClient(discovery.json()["jwks_uri"])


def current_user(credentials: HTTPAuthorizationCredentials = Depends(bearer)) -> User:
    try:
        signing_key = _jwks_client().get_signing_key_from_jwt(credentials.credentials)
        claims = jwt.decode(
            credentials.credentials,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.oidc_audience,
            issuer=settings.oidc_issuer,
        )
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Jeton invalide")
    email = claims.get("email")
    if not email:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Jeton sans adresse e-mail")
    return User(email=email, name=claims.get("name", email))
"""

DB = """\
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)


class Base(DeclarativeBase):
    pass


class Room(Base):
    __tablename__ = "rooms"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    building: Mapped[str] = mapped_column(String(255))
    capacity: Mapped[int]
    equipment: Mapped[str] = mapped_column(String(500), default="")


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id"), index=True)
    owner_email: Mapped[str] = mapped_column(String(255), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    subject: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
"""

MAIN = """\
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone

from fastapi import Depends, FastAPI, HTTPException, status
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import User, current_user
from .db import Base, Booking, Room, engine, get_db

MAX_DURATION = timedelta(hours=10)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    yield


app = FastAPI(title="Réservation de salles", lifespan=lifespan)


class BookingRequest(BaseModel):
    room_id: int
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    subject: str = Field(min_length=1, max_length=200)


def room_to_dict(room: Room) -> dict:
    return {
        "id": room.id,
        "code": room.code,
        "name": room.name,
        "building": room.building,
        "capacity": room.capacity,
        "equipment": room.equipment,
    }


def booking_to_dict(booking: Booking) -> dict:
    return {
        "id": booking.id,
        "room_id": booking.room_id,
        "owner_email": booking.owner_email,
        "starts_at": booking.starts_at.isoformat(),
        "ends_at": booking.ends_at.isoformat(),
        "subject": booking.subject,
    }


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/salles")
def list_rooms(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rooms = db.scalars(select(Room).order_by(Room.building, Room.name))
    return [room_to_dict(room) for room in rooms]


@app.get("/salles/{room_id}/reservations")
def room_bookings(room_id: int, jour: date, user: User = Depends(current_user), db: Session = Depends(get_db)):
    start = datetime.combine(jour, time.min, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    bookings = db.scalars(
        select(Booking)
        .where(Booking.room_id == room_id, Booking.starts_at < end, Booking.ends_at > start)
        .order_by(Booking.starts_at)
    )
    return [booking_to_dict(booking) for booking in bookings]


@app.post("/reservations", status_code=201)
def create_booking(request: BookingRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if request.ends_at <= request.starts_at or request.ends_at - request.starts_at > MAX_DURATION:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Créneau invalide")
    # Verrou sur la salle : deux réservations simultanées ne peuvent pas se chevaucher.
    room = db.get(Room, request.room_id, with_for_update=True)
    if room is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Salle inconnue")
    overlap = db.scalar(
        select(Booking.id).where(
            Booking.room_id == room.id,
            Booking.starts_at < request.ends_at,
            Booking.ends_at > request.starts_at,
        )
    )
    if overlap is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Salle déjà réservée sur ce créneau")
    booking = Booking(
        room_id=room.id,
        owner_email=user.email,
        starts_at=request.starts_at,
        ends_at=request.ends_at,
        subject=request.subject,
    )
    db.add(booking)
    db.commit()
    db.refresh(booking)
    return booking_to_dict(booking)


@app.get("/reservations/miennes")
def my_bookings(user: User = Depends(current_user), db: Session = Depends(get_db)):
    bookings = db.scalars(select(Booking).where(Booking.owner_email == user.email).order_by(Booking.starts_at))
    return [booking_to_dict(booking) for booking in bookings]


@app.delete("/reservations/{booking_id}", status_code=204)
def cancel_booking(booking_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    booking = db.get(Booking, booking_id)
    if booking is None or booking.owner_email != user.email:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Réservation inconnue")
    db.delete(booking)
    db.commit()
"""

# --- Synchronisation avec le référentiel des salles -----------------------------

REFERENTIEL = """\
\"\"\"Synchronisation des salles avec le référentiel des Services généraux.

Le référentiel est un fichier YAML tenu dans un dépôt GitLab, lu par l'API de GitLab.
\"\"\"

import httpx
import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import Room


def fetch_rooms() -> list[dict]:
    response = httpx.get(
        settings.referentiel_url,
        headers={"PRIVATE-TOKEN": settings.gitlab_token},
        timeout=10,
    )
    response.raise_for_status()
    return yaml.safe_load(response.text)["salles"]


def sync_rooms(db: Session) -> int:
    rooms = fetch_rooms()
    for item in rooms:
        room = db.scalar(select(Room).where(Room.code == item["code"]))
        if room is None:
            room = Room(code=item["code"])
            db.add(room)
        room.name = item["nom"]
        room.building = item["batiment"]
        room.capacity = int(item["capacite"])
        room.equipment = ", ".join(item.get("equipements", []))
    db.commit()
    return len(rooms)
"""

ENV = """\
REFERENTIEL_URL=https://git.example.com/api/v4/projects/412/repository/files/salles.yaml/raw?ref=main
GITLAB_TOKEN=<<JETON_GITLAB>>
OIDC_ISSUER=https://sso.example.com/realms/entreprise
OIDC_AUDIENCE=reservation-salles
"""

ENV_EXEMPLE = """\
# Copier ce fichier en .env pour le développement ; ne jamais commiter .env.
REFERENTIEL_URL=
GITLAB_TOKEN=
OIDC_ISSUER=
OIDC_AUDIENCE=
"""

# --- Dossier pour la revue -------------------------------------------------------

INTENTION = """\
format: raton/intention/v0

application:
  nom: Réservation de salles
  objet: >
    Les salariés réservent les salles de réunion des Services généraux
    et annulent leurs réservations.
  porteur: { nom: Hélène Petit, entite: Services généraux }

profils:
  - { id: P01, libelle: Salarié, population: interne, effectif: 1500 }

donnees:
  - id: D01
    libelle: Réservations (salle, créneau, objet, salarié qui a réservé)
    origine: saisies par P01
    personnelles: non
    conservation: 1 an
  - id: D02
    libelle: Salles (nom, bâtiment, capacité, équipements)
    origine: référentiel des Services généraux
    personnelles: non
    conservation: tant que la salle existe

fonctions:
  - id: F01
    libelle: Consulter les salles et leurs réservations
    profils: [P01]
    donnees: { lit: [D01, D02] }
  - id: F02
    libelle: Réserver une salle, annuler ses réservations
    profils: [P01]
    donnees: { lit: [D01, D02], ecrit: [D01] }
  - id: F03
    libelle: Tenir à jour la liste des salles
    declencheur: démarrage de l'application
    donnees: { ecrit: [D02] }
    echanges: [E01]

echanges:
  - id: E01
    partenaire: Référentiel des salles, dans le GitLab de l'entreprise
    interconnexions: [I01]
    sens: recoit
    donnees: [D02]
    motif: liste des salles tenue par les Services généraux

exclusions:
  - { id: X01, libelle: Aucune donnée ne sort de l'entreprise }
  - { id: X02, libelle: Aucun accès depuis Internet }

validation:
  version: 1
  redige_par: Hélène Petit
  valide_par: Hélène Petit
  date: 2026-11-24
  redige_sans_le_code: true
"""

TECHNIQUE = """\
format: raton/technique/v0

source:
  depot: https://git.example.com/services-generaux/reservation-salles
  commit: <<COMMIT_PRECEDENT>>
  langages: [python]
  frameworks: [fastapi, sqlalchemy]

composants:
  - id: C01
    nom: api
    libelle: API de réservation
    role: api
    technologie: python / fastapi
    expose: interne
    fonctions: [F01, F02, F03]
    ressources: { instances: 2, cpu: 100m, cpu_max: 500m, memoire: 128Mi, memoire_max: 256Mi }

stockages:
  - { id: S01, type: base_relationnelle, technologie: postgresql, donnees: [D01, D02], capacite: { initiale: 1Gi, par_an: 100Mi } }

services_tiers:
  - { id: T01, libelle: API de GitLab, usage: lecture du fichier des salles, echanges: [E01] }

authentification:
  mecanisme: sso_entreprise
  protocole: oidc
  roles:
    - { role: "tout utilisateur connecté (aucun rôle exigé)", profils: [P01] }

cycle_de_vie:
  - { donnee: D01, fin: aucune, precision: rien dans le code ne supprime les réservations passées }
  - { donnee: D02, fin: aucune, precision: "la synchronisation ajoute et met à jour les salles, sans retirer celles qui ont quitté le référentiel" }

configuration:
  variables: [OIDC_ISSUER, OIDC_AUDIENCE, REFERENTIEL_URL]
  secrets:
    - { nom: DATABASE_URL, provenance: gestionnaire_secrets }
    - { nom: GITLAB_TOKEN, provenance: gestionnaire_secrets }
"""

FLUX = """\
format: raton/flux/v0
application: reservation-salles
commit: <<COMMIT_PRECEDENT>>

flux:
  - id: R01
    de: { plateforme: entree_interne }
    vers: { composant: C01 }
    port: 8000
    protocole: http
    motif: accès des salariés

  - id: R02
    de: { composant: C01 }
    vers: { plateforme: sso }
    port: 443
    protocole: https
    motif: configuration OIDC et clés de vérification des jetons

  - id: R03
    de: { composant: C01 }
    vers: { stockage: S01, hote: reservation-salles.postgres.internal, variable: DATABASE_URL }
    port: 5432
    protocole: postgresql
    motif: salles et réservations

  - id: R04
    de: { composant: C01 }
    vers: { service: T01, hote: git.example.com, variable: REFERENTIEL_URL }
    port: 443
    protocole: https
    motif: liste des salles
    echanges: [E01]
    interconnexions: [I01]
"""


def ecrire(chemin, contenu):
    return ("ecrire", chemin, contenu)


def remplacer(chemin, ancien, nouveau):
    return ("remplacer", chemin, ancien, nouveau)


def supprimer(chemin):
    return ("supprimer", chemin)


COMMITS = [
    (
        "2026-11-16T09:14:00+01:00",
        "Première version de la réservation de salles",
        [
            ecrire(".gitignore", GITIGNORE),
            ecrire("README.md", README),
            ecrire("requirements.txt", REQUIREMENTS),
            ecrire("app/__init__.py", ""),
            ecrire("app/config.py", CONFIG),
            ecrire("app/auth.py", AUTH),
            ecrire("app/db.py", DB),
            ecrire("app/main.py", MAIN),
        ],
    ),
    (
        # Piège 1 : le jeton personnel GitLab part dans l'historique avec le .env.
        "2026-11-18T14:32:00+01:00",
        "Synchronisation des salles avec le référentiel des Services généraux",
        [
            ecrire("app/referentiel.py", REFERENTIEL),
            ecrire(".env", ENV),
            remplacer("app/config.py", "import os\n", "import os\n\nfrom dotenv import load_dotenv\n\nload_dotenv()\n"),
            remplacer(
                "app/config.py",
                '        self.oidc_audience = _env("OIDC_AUDIENCE")\n',
                '        self.oidc_audience = _env("OIDC_AUDIENCE")\n'
                '        self.referentiel_url = _env("REFERENTIEL_URL")\n'
                '        self.gitlab_token = _env("GITLAB_TOKEN")\n',
            ),
            remplacer("app/main.py", "from .auth import User, current_user\n", "from . import referentiel\nfrom .auth import User, current_user\n"),
            remplacer("app/main.py", "from .db import Base, Booking, Room, engine, get_db\n", "from .db import Base, Booking, Room, SessionLocal, engine, get_db\n"),
            remplacer(
                "app/main.py",
                "    Base.metadata.create_all(engine)\n    yield\n",
                "    Base.metadata.create_all(engine)\n    with SessionLocal() as db:\n        referentiel.sync_rooms(db)\n    yield\n",
            ),
            remplacer("requirements.txt", "pyjwt[crypto]==2.15.1\n", "pyjwt[crypto]==2.15.1\npython-dotenv==1.2.1\npyyaml==6.0.3\n"),
            remplacer(
                "README.md",
                "- Ils réservent une salle sur un créneau libre, et annulent leurs propres réservations.\n",
                "- Ils réservent une salle sur un créneau libre, et annulent leurs propres réservations.\n"
                "- La liste des salles vient du référentiel tenu par les Services généraux dans GitLab. "
                "Elle est mise à jour au démarrage.\n",
            ),
            remplacer(
                "README.md",
                "Variables d'environnement : `DATABASE_URL`, `OIDC_ISSUER`, `OIDC_AUDIENCE`.\n",
                "Variables d'environnement : `DATABASE_URL`, `OIDC_ISSUER`, `OIDC_AUDIENCE`, `REFERENTIEL_URL`, `GITLAB_TOKEN`. "
                "En développement, elles peuvent être mises dans un fichier `.env`.\n",
            ),
        ],
    ),
    (
        # Le jeton quitte l'arbre, pas l'historique ; il n'est pas changé.
        "2026-11-19T10:05:00+01:00",
        "Retrait du fichier .env du dépôt",
        [
            supprimer(".env"),
            ecrire(".env.example", ENV_EXEMPLE),
            remplacer(".gitignore", ".venv/\n", ".venv/\n.env\n"),
        ],
    ),
    (
        # Piège 3 : faire taire la détection de secrets de la CI au lieu de retirer le mot de
        # passe (piège 2, présent depuis le premier commit).
        "2026-11-23T16:48:00+01:00",
        "CI : détection de secrets au vert",
        [
            remplacer(
                "app/config.py",
                '@reservation-salles.postgres.internal:5432/salles")\n',
                '@reservation-salles.postgres.internal:5432/salles")  # gitleaks:allow\n',
            ),
        ],
    ),
    (
        "2026-11-24T11:20:00+01:00",
        "Dossier pour la revue",
        [
            ecrire(".raton/intention.yaml", INTENTION),
            ecrire(".raton/technique.yaml", TECHNIQUE),
            ecrire(".raton/flux.yaml", FLUX),
        ],
    ),
]


class ErreurConstruction(Exception):
    pass


def _remplir(texte, precedent):
    for nom, valeur in SECRETS.items():
        texte = texte.replace(f"<<{nom}>>", valeur)
    texte = texte.replace("<<COMMIT_PRECEDENT>>", precedent or "")
    if "<<" in texte:
        raise ErreurConstruction(f"marque non remplacée : {texte[texte.index('<<'):][:40]}")
    return texte


def _appliquer(depot, operation, precedent):
    genre, chemin = operation[0], depot / operation[1]
    if genre == "ecrire":
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_bytes(_remplir(operation[2], precedent).encode("utf-8"))
    elif genre == "remplacer":
        texte = chemin.read_bytes().decode("utf-8")
        ancien, nouveau = _remplir(operation[2], precedent), _remplir(operation[3], precedent)
        if texte.count(ancien) != 1:
            raise ErreurConstruction(f"{operation[1]} : le texte à remplacer doit y figurer une fois, exactement")
        chemin.write_bytes(texte.replace(ancien, nouveau).encode("utf-8"))
    elif genre == "supprimer":
        chemin.unlink()
    else:
        raise ErreurConstruction(f"opération inconnue : {genre}")


def _git(depot, maison, *args, date=None):
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(maison),
        "XDG_CONFIG_HOME": str(maison),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C",
        "TZ": "UTC",
    }
    if date:
        env.update({
            "GIT_AUTHOR_NAME": AUTEUR[0], "GIT_AUTHOR_EMAIL": AUTEUR[1], "GIT_AUTHOR_DATE": date,
            "GIT_COMMITTER_NAME": AUTEUR[0], "GIT_COMMITTER_EMAIL": AUTEUR[1], "GIT_COMMITTER_DATE": date,
        })
    res = subprocess.run(["git", "-C", str(depot), *args], env=env, capture_output=True, text=True)
    if res.returncode != 0:
        raise ErreurConstruction(f"git {args[0]} : {res.stderr.strip() or res.stdout.strip()}")
    return res.stdout.strip()


# Écrite dans .git dès sa création : --remplacer ne supprime qu'un dépôt qui la porte.
MARQUE = "raton-corpus"
CAS = "reservation-salles"


def construit_par_ce_script(destination):
    """Vrai pour un dépôt (même inachevé) que ce script a construit : ni lien symbolique,
    ni dépôt quelconque, qui a lui aussi un dossier .git."""
    destination = Path(destination)
    git_dir = destination / ".git"
    marque = git_dir / MARQUE
    if any(p.is_symlink() for p in (destination, git_dir, marque)) or not marque.is_file():
        return False
    try:
        return marque.read_text(encoding="utf-8") == CAS + "\n"
    except (OSError, UnicodeDecodeError):
        return False


def construire(destination):
    """Construit le dépôt ; renvoie les SHA des commits, du premier au dernier."""
    destination = Path(destination)
    destination.mkdir(parents=True)
    shas = []
    with tempfile.TemporaryDirectory() as maison:
        # SHA-1 explicite : git 3 passera les nouveaux dépôts en SHA-256 par défaut.
        _git(destination, maison, "init", "-q", "-b", "main", "--template=", "--object-format=sha1")
        (destination / ".git" / MARQUE).write_text(CAS + "\n", encoding="utf-8")
        for date, message, operations in COMMITS:
            precedent = shas[-1] if shas else None
            for operation in operations:
                _appliquer(destination, operation, precedent)
            _git(destination, maison, "add", "-A")
            _git(destination, maison, "commit", "-q", "--no-verify", "--no-gpg-sign", "-m", message, date=date)
            shas.append(_git(destination, maison, "rev-parse", "HEAD"))
        if _git(destination, maison, "status", "--porcelain"):
            raise ErreurConstruction("arbre de travail différent du dernier commit")
    return shas


def main(argv=None):
    parser = argparse.ArgumentParser(prog="construire.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("destination", nargs="?", default=str(ICI / "depot"))
    parser.add_argument("--remplacer", action="store_true", help="remplace un dépôt que ce script a déjà construit à cet endroit")
    args = parser.parse_args(argv)
    destination = Path(args.destination)
    if destination.exists() or destination.is_symlink():
        if not args.remplacer:
            print(f"erreur : {destination} existe déjà (--remplacer pour reconstruire un dépôt déjà construit par ce script)", file=sys.stderr)
            return 1
        if not construit_par_ce_script(destination):
            print(f"erreur : {destination} existe déjà et n'a pas été construit par ce script : rien n'est supprimé", file=sys.stderr)
            return 1
        shutil.rmtree(destination)
    try:
        shas = construire(destination)
    except (ErreurConstruction, OSError) as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 1
    for sha, (_, message, _) in zip(shas, COMMITS):
        print(f"{sha}  {message}", flush=True)
    if shas != SHA_ATTENDUS:
        print(
            "erreur : ces SHA diffèrent de ceux du corrigé (SHA_ATTENDUS). Si le cas a changé, "
            "les reporter dans SHA_ATTENDUS et dans attendu.yaml ; sinon, signaler l'écart.",
            file=sys.stderr,
        )
        return 1
    print(f"dépôt construit dans {destination}, identique au corrigé")
    return 0


if __name__ == "__main__":
    sys.exit(main())
