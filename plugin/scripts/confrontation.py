"""Tableau de l'équipe DevOps : ce que dit le métier en face de ce que le code fait.

La fiche de qualification vient du métier. La partie technique et la matrice de flux
viennent de l'auteur : ce sont des données non fiables, rendues inertes ici. Le tableau
compare ces deux déclarations, il ne lit pas le code. Il sert à trancher la zone, les
droits et la sensibilité de chaque système : voir « qualification.py confronter ».
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import dossier
import flux
import qualification
from raton_formats import ErreurFormat, charger, ids, md_inerte, non_conforme

PREUVES_MAX = 5
ECARTS = ("acces_depasse", "donnee_non_prevue", "interconnexion_sans_service", "exposition_sous_evaluee")
LIMITE = "Ce tableau compare deux déclarations ; il ne montre pas ce que ni l'une ni l'autre ne dit."

_DIT_ACCES = {"lecture": "consulte", "ecriture": "modifie", "administration": "administre", "a_verifier": "accès : ne sait pas"}
_DIT_ZONE = {"interne": "dans l'entreprise", "externe": "hors de l'entreprise", "a_verifier": "où : ne sait pas"}
_A_TRANCHER = {"zone": "zone", "acces": "droits", "sensible": "sensibilité"}
_ABSENT = "**absent de la fiche** : le métier en a-t-il besoin ?"


@dataclass
class Ligne:
    """Un système : une interconnexion de la fiche, ou un système que seul le code connaît."""

    systeme: str
    interconnexion: dict | None = None
    services: list = field(default_factory=list)  # services de la partie technique qui le joignent
    flux: list = field(default_factory=list)  # leurs flux, et ceux d'un système que la matrice nomme elle-même


@dataclass
class Confrontation:
    lignes: list
    ecarts: list  # (code, message), utiles à la décision


def _joint(f, service):
    return service["id"] in (f["de"].get("service"), f["vers"].get("service"))


def _systeme(f):
    """Système nommé par la matrice, quand il n'est pas un service de la partie technique."""
    return f["de"].get("systeme") or f["vers"].get("systeme")


def confronter(fiche, technique, matrice):
    """Une ligne par interconnexion, dans l'ordre de la fiche, puis une par système du code
    qui n'en cite aucune. Un renvoi compte, qu'il soit dans la partie technique ou dans la
    matrice. Les trois documents sont supposés valides."""
    tous = sorted(matrice["flux"], key=lambda f: f["id"])
    services = technique["services_tiers"]
    lignes, places = [], set()
    for i in fiche["interconnexions"]:
        cites = [f for f in tous if i["id"] in f.get("interconnexions", [])]
        siens = [t for t in services if i["id"] in t.get("interconnexions", []) or any(_joint(f, t) for f in cites)]
        places.update(ids(siens))
        siens_flux = [f for f in cites if _systeme(f)]
        for t in siens:  # à défaut d'un flux qui cite l'interconnexion, tous ceux du service
            siens_flux += [f for f in cites if _joint(f, t)] or [f for f in tous if _joint(f, t)]
        lignes.append(Ligne(i["systeme"], i, siens, siens_flux))
    for t in services:
        if t["id"] not in places:
            lignes.append(Ligne(t["libelle"], None, [t], [f for f in tous if _joint(f, t)]))
    inconnus = {}
    for f in tous:
        if _systeme(f) and not f.get("interconnexions"):
            inconnus.setdefault(_systeme(f), []).append(f)
    lignes += [Ligne(nom, None, [], ses_flux) for nom, ses_flux in inconnus.items()]

    ecarts = [e for e in dossier.ecarts(fiche, technique) + flux.ecarts(matrice, technique, fiche) if e[0] in ECARTS]
    return Confrontation(lignes, ecarts)


# --- Rendu -------------------------------------------------------------------


def _adresse(ext):
    adresse, variable = flux.adresse(ext), ext.get("variable")
    if adresse:
        return md_inerte(adresse) + (f" ({md_inerte(variable)})" if variable else "")
    return f"adresse dans {md_inerte(variable)}"


def _sans_repetition(textes):
    return list(dict.fromkeys(textes))


def _le_code_fait(ligne, partages):
    parties = []
    services = sorted(ligne.services, key=lambda t: -dossier.ACCES.index(t["acces"]))
    if services:
        natures = " et ".join(_sans_repetition(dossier.nature(t) for t in ligne.services))
        adresses = _sans_repetition(_adresse(f["vers" if "service" in f["vers"] else "de"]) for f in ligne.flux if not _systeme(f)) or ["adresse non décrite"]
        preuves = _sans_repetition(f"{md_inerte(p['fichier'])}:{p['ligne']}" for t in services for p in t["preuves"])
        reste = len(preuves) - PREUVES_MAX
        lieux = ", ".join(preuves[:PREUVES_MAX]) + (f" et {reste} autre{'s' if reste > 1 else ''}" if reste > 0 else "")
        ailleurs = sorted({i for t in services for i in partages.get(t["id"], ())} - {ligne.interconnexion["id"] if ligne.interconnexion else None})
        commun = f" (même service que {', '.join(ailleurs)})" if ailleurs else ""
        parties.append(", ".join([natures, qualification.valeur(services[0]["acces"]), *adresses]) + f" ; {lieux}{commun}")
    for f in ligne.flux:
        if "systeme" in f["de"]:
            parties.append(f"appelle l'application, depuis {_adresse(f['de'])}")
        elif "systeme" in f["vers"]:
            parties.append(f"connexion {f['protocole']} vers {_adresse(f['vers'])}, sans service décrit dans la partie technique")
    return " ; ".join(_sans_repetition(parties)) or "rien"


def _a_trancher(fiche, i):
    retenu = qualification.retenue(fiche, i)
    reste = [_A_TRANCHER[c] for c in qualification.a_trancher(retenu)]
    if reste:
        return f"**{', '.join(reste)}**"
    sensible = "sensible" if retenu["sensible"] == "oui" else "non sensible"
    return f"tranché : {retenu['zone']}, {qualification.valeur(retenu['acces'])}, {sensible}"


def rendre(confrontation, fiche, technique):
    partages = {}  # service → interconnexions en face desquelles il figure
    for ligne in confrontation.lignes:
        if ligne.interconnexion:
            for t in ligne.services:
                partages.setdefault(t["id"], []).append(ligne.interconnexion["id"])
    lignes = [
        f"# {md_inerte(fiche['application']['nom'])} — la fiche et le code décrit",
        "",
        f"Commit décrit : {technique['source']['commit']}",
        "",
        "| Système | Le métier dit | Le code fait | À trancher |",
        "|---|---|---|---|",
    ]
    for ligne in confrontation.lignes:
        i = ligne.interconnexion
        code = _le_code_fait(ligne, partages)
        if i is None:
            nom = md_inerte(ligne.systeme) + "".join(f" ({t['id']})" for t in ligne.services)
            lignes.append(f"| {nom} | rien | {code} | {_ABSENT} |")
        else:
            lignes.append(f"| {md_inerte(ligne.systeme)} ({i['id']}) | {_DIT_ACCES[i['acces']]} ; {_DIT_ZONE[i['zone']]} | {code} | {_a_trancher(fiche, i)} |")
    if not confrontation.lignes:
        lignes[-2:] = ["Aucun autre système, ni dans la fiche ni dans le code décrit."]

    absents = any(ligne.interconnexion is None for ligne in confrontation.lignes)
    aucun = "Aucun autre écart que les systèmes absents de la fiche." if absents else "Aucun écart entre la fiche et le code décrit."
    lignes += ["", "## Écarts", "", *([f"- {md_inerte(message)}" for _, message in confrontation.ecarts] or [aucun])]
    if rappels := qualification.rappels_aipd(fiche):
        lignes += ["", "## Analyse d'impact (AIPD)", "", *(f"- {md_inerte(r)}" for r in rappels)]
    lignes += ["", LIMITE]
    return "\n".join(lignes) + "\n"


# --- Lecture des trois fichiers ----------------------------------------------
# Les messages ne reprennent rien des fichiers de l'auteur : le skill qualification les lit.


def _lire(chemin, skill):
    if not chemin.is_file():
        raise ErreurFormat(f"{chemin} absent, lancer le skill {skill}")
    try:
        return charger(chemin)
    except ErreurFormat:  # son message peut citer une clé ou une ancre du fichier
        raise ErreurFormat(f"{chemin} : illisible, relancer le skill {skill}") from None


def _refus(chemin, doc, skill, option):
    return non_conforme(chemin, doc, f"non valide, relancer le skill {skill} ; « {option} » dit pourquoi")


def lire(chemin_fiche, raton):
    """(fiche, partie technique, matrice de flux), valides et du même commit."""
    fiche = qualification.charger_fiche(chemin_fiche)
    if qualification.valider_document(fiche)[0]:
        raise ErreurFormat(f"{chemin_fiche} : non valide, lancer d'abord « qualification.py valider »")
    chemin_technique, chemin_flux = Path(raton) / "technique.yaml", Path(raton) / "flux.yaml"
    technique = _lire(chemin_technique, "dat")
    matrice = _lire(chemin_flux, "matrice-flux")
    format_, erreurs, _ = dossier.valider_document(technique, fiche)
    if erreurs or format_ != dossier.FORMAT_TECHNIQUE:
        raise _refus(chemin_technique, technique, "dat", "dossier.py valider --fiche")
    if flux.valider_document(matrice)[0]:
        raise _refus(chemin_flux, matrice, "matrice-flux", "flux.py valider")
    if matrice["commit"] != technique["source"]["commit"]:
        raise ErreurFormat(
            f"flux.yaml décrit le commit {matrice['commit']}, technique.yaml le commit {technique['source']['commit']} : "
            "relancer le skill dat, puis matrice-flux"
        )
    if flux.references(matrice, technique, fiche):
        raise _refus(chemin_flux, matrice, "matrice-flux", "flux.py valider --dossier --fiche")
    return fiche, technique, matrice
