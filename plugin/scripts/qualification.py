#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Fiche de qualification : validation, calcul du palier d'exigence, rendu lisible.

  qualification.py valider FICHE     schéma et règles
  qualification.py calculer FICHE    palier calculé et contrôles obligatoires
  qualification.py rendre FICHE      rendu Markdown, pour le métier et l'équipe DevOps
  qualification.py confronter FICHE --dossier REP
                                     ce que dit le métier en face de ce que le code fait,
                                     d'après la partie technique et la matrice de REP (.raton)

La fiche a deux parties : le besoin, écrit et attesté par le métier sans partir du code,
puis les décisions de l'équipe DevOps, qui valide.

Le palier ne se décide pas : il se calcule par la règle ci-dessous, publique et
déterministe. L'équipe DevOps peut le relever, jamais l'abaisser. La fiche est une
donnée non fiable : le script ne fait que l'analyser.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from raton_formats import ErreurFormat, charger, doublons, erreurs_schema, ids, md_inerte, non_conforme, refs_inconnues

FORMAT = "raton/qualification/v1"

# --- Politique ---------------------------------------------------------------
# Règle par défaut, à aligner sur la PSSI de l'entreprise : voir
# docs/formats/qualification.md. Toute modification change le palier exigé.

PALIER_UTILISATEURS = {"interne": 1, "externe": 2, "public": 3}
PALIER_DONNEES = {"non": 1, "oui": 2, "sensibles": 3}
PALIER_DICP = {1: 1, 2: 1, 3: 2, 4: 3}
# Interconnexions : seuls comptent les droits, la sensibilité du système cible et la
# zone ; le nombre de systèmes n'intervient pas. Une zone externe compte comme une
# exposition externe. Ce qui reste à vérifier compte au plus haut.
PALIER_ACCES = {  # (accès, système sensible) → palier
    ("lecture", False): 1,
    ("lecture", True): 2,
    ("ecriture", False): 2,
    ("ecriture", True): 3,
    ("administration", False): 3,
    ("administration", True): 3,
}
PALIER_MAX = 3
NOMS_PALIERS = {1: "socle", 2: "renforcé", 3: "élevé"}

# (contrôle, palier à partir duquel il est obligatoire, libellé), dans l'ordre du pipeline
CONTROLES = (
    ("dat", 1, "Cohérence du DAT avec la fiche de qualification"),
    ("matrice_flux", 1, "Matrice de flux"),
    ("exploitation", 1, "Dossier d'exploitation"),
    ("palier_kubernetes", 1, "Palier de déployabilité Kubernetes"),
    ("chaine_approvisionnement", 1, "Chaîne d'approvisionnement"),
    ("secrets", 1, "Secrets et configuration"),
    ("identite_acces", 1, "Identité et accès"),
    ("sast", 1, "Analyse statique du code (SAST)"),
    ("revue_informee", 1, "Revue informée par agents, en plusieurs passes"),
    ("juge", 1, "Juge : comparaison des passes et des relecteurs"),
    ("revue_aveugle", 2, "Revue aveugle par agents"),
    ("analyse_dynamique", 3, "Analyse dynamique en bac à sable"),
)

AXES = (
    ("disponibilite", "Disponibilité"),
    ("integrite", "Intégrité"),
    ("confidentialite", "Confidentialité"),
    ("preuve", "Preuve"),
)
ECHELLE = {
    "disponibilite": {
        1: "plusieurs jours d'arrêt supportables",
        2: "une journée d'arrêt au plus",
        3: "quelques heures d'arrêt au plus",
        4: "moins d'une heure d'arrêt",
    },
    "integrite": {
        1: "erreur sans conséquence",
        2: "erreur gênante, vite corrigée",
        3: "erreur aux conséquences importantes",
        4: "erreur aux conséquences graves",
    },
    "confidentialite": {
        1: "informations publiques",
        2: "usage interne",
        3: "confidentiel, accès restreint",
        4: "secret",
    },
    "preuve": {
        1: "aucun besoin de traces",
        2: "traces utiles au diagnostic",
        3: "traces exigées pour un contrôle",
        4: "traces à valeur probante",
    },
}


def controles_obligatoires(palier):
    return [c for c, p, _ in CONTROLES if p <= palier]


CHAMPS_DECIDES = ("zone", "acces", "sensible")


def decisions(fiche):
    """Décisions de l'équipe DevOps sur les interconnexions, par identifiant."""
    return {d["id"]: d for d in fiche.get("decisions", {}).get("interconnexions", [])}


def retenue(fiche, i):
    """Zone, accès et sensibilité à prendre en compte pour une interconnexion : ce que
    l'équipe DevOps a tranché ; à défaut, ce que le métier a dit, la sensibilité du système
    restant à vérifier."""
    d = decisions(fiche).get(i["id"])
    return {c: d[c] if d else i.get(c, "a_verifier") for c in CHAMPS_DECIDES}


def palier_interconnexion(retenu):
    acces = "administration" if retenu["acces"] == "a_verifier" else retenu["acces"]
    return PALIER_ACCES[(acces, retenu["sensible"] != "non")]


def zone_externe(retenu):
    return retenu["zone"] != "interne"


def a_trancher(retenu):
    return [c for c in CHAMPS_DECIDES if retenu[c] == "a_verifier"]


def populations(fiche):
    """Populations des profils, de la mieux connue à la moins connue, sans répétition."""
    return sorted({p["population"] for p in fiche["profils"]}, key=PALIER_UTILISATEURS.get)


def niveau_personnel(fiche):
    """Niveau des données personnelles de l'application : le plus élevé de ses données."""
    return max((d["personnelles"] for d in fiche["donnees"]), key=PALIER_DONNEES.get)


@dataclass
class Calcul:
    palier: int
    base: int  # avant l'exposition externe
    criteres: list  # (critère, réponse, palier)
    causes_externes: list  # « exposition » et identifiants des interconnexions externes

    @property
    def externe(self):
        return bool(self.causes_externes)


def calculer(fiche):
    """Palier calculé : le plus élevé des critères, plus un en cas d'exposition externe
    (accès depuis un réseau extérieur ou interconnexion avec un tel réseau), sans
    dépasser le palier maximal."""
    pop, niveau = populations(fiche), niveau_personnel(fiche)
    criteres = [
        ("Utilisateurs", ", ".join(pop), max(PALIER_UTILISATEURS[p] for p in pop)),
        ("Données personnelles", niveau, PALIER_DONNEES[niveau]),
    ]
    inter = {i["id"]: retenue(fiche, i) for i in fiche["interconnexions"]}
    p_inter = max((palier_interconnexion(x) for x in inter.values()), default=1)
    determinantes = [i for i, x in inter.items() if palier_interconnexion(x) == p_inter]
    criteres.append(("Interconnexions", ", ".join(determinantes) or "aucune", p_inter))
    for axe, libelle in AXES:
        n = fiche["dicp"][axe]["niveau"]
        criteres.append((libelle, n, PALIER_DICP[n]))
    base = max(p for *_, p in criteres)
    causes = (["exposition"] if fiche["exposition"] == "externe" else []) + [i for i, x in inter.items() if zone_externe(x)]
    return Calcul(min(PALIER_MAX, base + 1) if causes else base, base, criteres, causes)


# --- Validation --------------------------------------------------------------


def _meme_nom(a, b):
    def norm(s):
        return " ".join(s.split()).casefold()

    return norm(a) == norm(b)


def _besoin(fiche):
    """Références internes de la partie du métier. Renvoie (erreurs, avertissements)."""
    erreurs, avert = [], []
    for section in ("profils", "donnees", "fonctions", "interconnexions", "exclusions"):
        erreurs += doublons(section, fiche[section])
    profils, donnees, inter = (set(ids(fiche[s])) for s in ("profils", "donnees", "interconnexions"))

    profils_utiles, donnees_utiles, inter_utiles = set(), set(), set()
    for f in fiche["fonctions"]:
        nom, lues = f"fonction {f['id']}", f["donnees"].get("lit", []) + f["donnees"].get("ecrit", [])
        erreurs += refs_inconnues(nom, f.get("profils"), profils)
        erreurs += refs_inconnues(nom, lues, donnees)
        erreurs += refs_inconnues(nom, f.get("interconnexions"), inter)
        profils_utiles.update(f.get("profils", []))
        donnees_utiles.update(lues)
        inter_utiles.update(f.get("interconnexions", []))
    for i in fiche["interconnexions"]:
        erreurs += refs_inconnues(f"interconnexion {i['id']}", i["donnees"], donnees)
        donnees_utiles.update(i["donnees"])

    for p in sorted(profils - profils_utiles):
        avert.append(f"profil {p} : aucune fonction ne lui est ouverte")
    for d in sorted(donnees - donnees_utiles):
        avert.append(f"donnée {d} : utilisée par aucune fonction ni aucune interconnexion")
    for i in fiche["interconnexions"]:
        if i["id"] not in inter_utiles:
            avert.append(
                f"interconnexion {i['id']} ({i['systeme']}) : aucune fonction ne s'en sert ; "
                "si elle ne sert pas, elle ne doit pas recevoir de droits"
            )
    if not fiche["exclusions"]:
        avert.append("exclusions : aucune ; dire ce que l'application ne fait pas aide la revue")

    if "public" in populations(fiche) and fiche["exposition"] != "externe":
        erreurs.append("profils : un public sans compte suppose une exposition externe")

    personnelles = [d["id"] for d in fiche["donnees"] if d["personnelles"] != "non"]
    if personnelles and "donnees_personnelles" not in fiche:
        erreurs.append(f"donnees_personnelles : absent, alors que {', '.join(personnelles)} portent sur des personnes ; dire lesquelles, et combien")
    if not personnelles and "donnees_personnelles" in fiche:
        erreurs.append("donnees_personnelles : présent, alors qu'aucune donnée n'est déclarée personnelle")
    return erreurs, avert


def _decisions_coherentes(fiche):
    """Décisions sur les interconnexions, comparées à ce que dit le métier. Renvoie
    (erreurs, avertissements)."""
    liste = fiche.get("decisions", {}).get("interconnexions", [])
    erreurs, avert = doublons("décisions", liste), []
    decidees, dites = decisions(fiche), {i["id"]: i for i in fiche["interconnexions"]}
    erreurs += [f"décision {d['id']} : interconnexion absente de la fiche" for d in liste if d["id"] not in dites]
    for id_, i in dites.items():
        retenu = retenue(fiche, i)
        d = decidees.get(id_)
        if d is None and "validation" in fiche:
            erreurs.append(f"interconnexion {id_} : aucune décision de l'équipe DevOps ; une fiche validée ne peut pas laisser ce point ouvert")
        elif d is None:
            avert.append(f"interconnexion {id_} : {', '.join(a_trancher(retenu))} à trancher par l'équipe DevOps ; compté au plus haut en attendant")
        else:
            contraires = [c for c in ("zone", "acces") if i[c] not in ("a_verifier", d[c])]
            if contraires and "motif" not in d:
                erreurs += [f"décision {id_} : {c} « {valeur(d[c])} », alors que le métier dit « {valeur(i[c])} » ; un motif est obligatoire" for c in contraires]
        if i["sens"] != "recoit" and retenu["acces"] == "lecture":
            erreurs.append(f"interconnexion {id_} ({i['systeme']}) : l'application y envoie des données, alors que l'accès retenu est la lecture seule")
    return erreurs, avert


def rappels_aipd(fiche):
    """Ce qui reste à faire pour l'analyse d'impact. Raton ne décide pas si elle est requise :
    il relit la décision notée, et ne reparle que de ce qu'elle ne couvre pas."""
    personnelles = {d["id"]: d["personnelles"] for d in fiche["donnees"] if d["personnelles"] != "non"}
    d = fiche.get("decisions", {}).get("aipd")
    if d is None:
        if "sensibles" in personnelles.values():
            return ["AIPD : données sensibles, aucune décision notée ; à demander au DPO"]
        return []

    rappels = []
    if d["decision"] == "requise" and "reference" not in d:
        rappels.append("AIPD requise : document non indiqué")
    if d["decision"] == "en_attente":
        rappels.append(f"AIPD : décision demandée le {d['date']} à {d['par']['nom']} ({d['par']['entite']})")
    nouvelles = [i for i, niveau in personnelles.items() if d["donnees"].get(i) not in ("sensibles", niveau)]
    if nouvelles:
        rappels.append(f"AIPD : décision du {d['date']} à revoir, {', '.join(nouvelles)} ajoutées ou devenues sensibles")
    disparues = sorted(set(d["donnees"]) - set(ids(fiche["donnees"])))
    if disparues:
        rappels.append(f"AIPD : {', '.join(disparues)} citées par la décision, absentes de la fiche")
    return rappels


def coherence(fiche):
    """Règles que le schéma ne peut pas porter. Renvoie (erreurs, avertissements)."""
    validee = "validation" in fiche
    erreurs, avert = _besoin(fiche)
    err_d, av_d = _decisions_coherentes(fiche)
    erreurs, avert = erreurs + err_d, avert + av_d

    niveau, conf = niveau_personnel(fiche), fiche["dicp"]["confidentialite"]["niveau"]
    if niveau == "oui" and conf < 2:
        avert.append("confidentialité 1 (informations publiques) alors que l'application traite des données personnelles : à confirmer")
    if niveau == "sensibles" and conf < 3:
        avert.append("confidentialité inférieure à 3 alors que l'application traite des données sensibles : à confirmer")
    avert += rappels_aipd(fiche)

    calc = calculer(fiche)
    ex = fiche.get("exigences")
    if ex is None:
        avert.append(f"exigences absentes : palier provisoire {calc.palier}, fixé par l'équipe DevOps à la validation")
    else:
        if ex["palier"] < calc.palier:
            erreurs.append(f"exigences : palier {ex['palier']} inférieur au palier calculé {calc.palier}")
        requis = controles_obligatoires(max(ex["palier"], calc.palier))
        manquants = [c for c in requis if c not in ex["controles"]]
        if manquants:
            erreurs.append(f"exigences : contrôles obligatoires absents : {', '.join(manquants)}")
        au_dela = ex["palier"] > calc.palier or set(ex["controles"]) - set(requis)
        if au_dela and "justification" not in ex:
            erreurs.append("exigences : au-delà du minimum calculé, une justification est obligatoire")

    if validee:
        v, a = fiche["validation"], fiche["attestation"]
        noms_metier = (a["par"]["nom"], fiche["application"]["porteur"]["nom"])
        if any(_meme_nom(v["valide_par"]["nom"], n) for n in noms_metier):
            erreurs.append("validation : la fiche est validée par l'équipe DevOps, pas par le métier qui l'a attestée")
        if v["date"] < a["date"]:
            erreurs.append(
                f"validation du {v['date']}, antérieure à l'attestation du {a['date']} : le métier a changé sa partie "
                "depuis, l'équipe DevOps doit valider à nouveau"
            )
        return erreurs, avert
    if "attestation" not in fiche:
        avert.append("brouillon : le métier ne l'a pas attesté, il ne sert de référence ni à la partie technique ni à la revue")
    avert.append("pas encore validée par l'équipe DevOps : le pipeline ne peut pas s'appuyer sur cette fiche")
    if "decisions" in fiche or ex is not None:
        avert.append("décisions ou exigences écrites avant la validation : à confirmer par l'équipe DevOps")
    return erreurs, avert


def valider_document(fiche):
    """Renvoie (erreurs, avertissements)."""
    _, erreurs = erreurs_schema(fiche, (FORMAT,))
    if erreurs:  # les règles supposent une fiche conforme au schéma
        return erreurs, []
    return coherence(fiche)


def charger_fiche(chemin):
    """Fiche conforme au schéma ; None sans chemin. Un ancien format dit quoi relancer."""
    if chemin is None:
        return None
    fiche = charger(Path(chemin))
    _, erreurs = erreurs_schema(fiche, (FORMAT,))
    if erreurs:
        raise non_conforme(chemin, fiche, "non conforme au schéma, lancer d'abord « qualification.py valider »")
    return fiche


# --- Rendu lisible -----------------------------------------------------------


_EXPOSITION = {"interne": "depuis le réseau de l'entreprise seulement", "externe": "depuis un réseau extérieur à l'entreprise"}
_POPULATIONS = {"interne": "salariés", "externe": "personnes extérieures identifiées", "public": "public sans compte"}
_PERSONNELLES = {"non": "non", "oui": "oui", "sensibles": "oui, sensibles"}
_AIPD = {"requise": "Requise", "non_requise": "Non requise"}
_SENS = {"recoit": "reçoit", "envoie": "envoie", "les_deux": "envoie et reçoit"}
_VALEURS = {"a_verifier": "à trancher", "ecriture": "écriture"}


def valeur(v):
    return _VALEURS.get(v, v)


def _causes_externes(calc):
    causes = ["accès depuis l'extérieur" if c == "exposition" else f"interconnexion {c}" for c in calc.causes_externes]
    return ", ".join(causes)


def _palier(p):
    return f"{p} ({NOMS_PALIERS[p]})"


def _personne(p):
    return f"{md_inerte(p['nom'])} ({md_inerte(p['entite'])})"


def _rendre_besoin(fiche):
    lib = {e["id"]: e.get("libelle") or e.get("systeme") for s in ("profils", "donnees", "interconnexions") for e in fiche[s]}

    def noms(refs):
        return ", ".join(f"{md_inerte(lib.get(i, i))} ({i})" for i in refs) or "—"

    lignes = ["", "## Qui utilise l'application", "", "| Profil | Population | Effectif |", "|---|---|---|"]
    for p in fiche["profils"]:
        lignes.append(f"| {md_inerte(p['libelle'])} ({p['id']}) | {_POPULATIONS[p['population']]} | {p.get('effectif', '—')} |")

    lignes += ["", "## Données manipulées", "", "| Donnée | Origine | Personnelles | Conservation |", "|---|---|---|---|"]
    for d in fiche["donnees"]:
        lignes.append(f"| {md_inerte(d['libelle'])} ({d['id']}) | {md_inerte(d['origine'])} | {_PERSONNELLES[d['personnelles']]} | {md_inerte(d['conservation'])} |")
    if "donnees_personnelles" in fiche:
        dp = fiche["donnees_personnelles"]
        lignes += ["", f"Personnes concernées : {', '.join(md_inerte(p) for p in dp['personnes'])}, environ {dp['volume']}."]

    lignes += ["", "## Ce que l'application permet de faire", ""]
    for f in fiche["fonctions"]:
        qui = noms(f["profils"]) if f.get("profils") else f"automatique, {md_inerte(f['declencheur'])}"
        lignes.append(f"- **{md_inerte(f['libelle'])}** ({f['id']}) — {qui}")
        for titre, refs in (("lit", f["donnees"].get("lit")), ("écrit", f["donnees"].get("ecrit")), ("systèmes joints", f.get("interconnexions"))):
            if refs:
                lignes.append(f"  - {titre} : {noms(refs)}")

    lignes += ["", "## Avec quels systèmes elle échange", ""]
    if fiche["interconnexions"]:
        lignes += _rendre_interconnexions(fiche, noms)
    else:
        lignes.append("Aucun échange avec un autre système.")

    lignes += ["", "## Ce que l'application ne fait pas", ""]
    lignes += [f"- {md_inerte(x['libelle'])} ({x['id']})" for x in fiche["exclusions"]] or ["Rien n'est précisé."]
    return lignes


def _rendre_interconnexions(fiche, noms):
    lignes = [
        "| Système | Usage | L'application | Zone | Accès | Système sensible | Palier |",
        "|---|---|---|---|---|---|---|",
    ]
    motifs, reste = [], False
    for i in fiche["interconnexions"]:
        retenu, d = retenue(fiche, i), decisions(fiche).get(i["id"], {})

        def cellule(champ):
            texte = valeur(retenu[champ])
            dit = i.get(champ, "a_verifier")
            return texte if dit in ("a_verifier", retenu[champ]) else f"{texte} (le métier dit : {valeur(dit)})"

        zone = cellule("zone") + (" : un palier de plus" if zone_externe(retenu) else "")
        lignes.append(
            f"| {md_inerte(i['systeme'])} ({i['id']}) | {md_inerte(i['usage'])} | {_SENS[i['sens']]} : {noms(i['donnees'])} "
            f"| {zone} | {cellule('acces')} | {valeur(retenu['sensible'])} | {palier_interconnexion(retenu)} |"
        )
        if "motif" in d:
            motifs.append(f"- {i['id']} : {md_inerte(d['motif'])}")
        reste = reste or bool(a_trancher(retenu))
    if motifs:
        lignes += ["", "Motifs de l'équipe DevOps :", "", *motifs]
    if reste:
        lignes += ["", "Ce qui reste à trancher compte au plus haut : zone externe, administration, système sensible."]
    return lignes


def _rendre_aipd(fiche):
    d, rappels = fiche.get("decisions", {}).get("aipd"), [f"- {md_inerte(x)}" for x in rappels_aipd(fiche)]
    if d is None:
        return ["", "## Analyse d'impact (AIPD)", "", *rappels] if rappels else []
    if d["decision"] == "en_attente":
        lignes = [*rappels, f"- Motif : {md_inerte(d['motif'])}"]
    else:
        lignes = [f"- {_AIPD[d['decision']]}, selon {_personne(d['par'])} le {d['date']} : {md_inerte(d['motif'])}", *rappels]
    if "reference" in d:
        lignes.append(f"- Document : {md_inerte(d['reference'])}")
    lignes.append(f"- Données examinées : {', '.join(f'{i} ({_PERSONNELLES[n]})' for i, n in d['donnees'].items())}")
    return ["", "## Analyse d'impact (AIPD)", "", *lignes]


def rendre(fiche):
    app, att, val, ex = (fiche.get(c) for c in ("application", "attestation", "validation", "exigences"))
    calc = calculer(fiche)
    paliers = {critere: p for critere, _, p in calc.criteres}

    lignes = [f"# {md_inerte(app['nom'])} — fiche de qualification", ""]
    if att is None:
        lignes += ["> **Brouillon, non attesté par le métier.**", ""]
    elif val is None:
        lignes += ["> **Attestée par le métier, pas encore validée par l'équipe DevOps.**", ""]
    lignes += [
        md_inerte(app["objet"]),
        "",
        f"- Code : {app['code']}",
        f"- Porteur métier : {_personne(app['porteur'])}",
        f"- Accès : {_EXPOSITION[fiche['exposition']]}",
    ]
    if "depot" in app:
        lignes.append(f"- Dépôt : {md_inerte(app['depot'])}")
    lignes += _rendre_besoin(fiche)

    lignes += ["", "## Besoins de sécurité (DICP)", "", "| Axe | Niveau | Motif | Palier |", "|---|---|---|---|"]
    for axe, libelle in AXES:
        b = fiche["dicp"][axe]
        lignes.append(f"| {libelle} | {b['niveau']} : {ECHELLE[axe][b['niveau']]} | {md_inerte(b['motif'])} | {paliers[libelle]} |")

    lignes += ["", "## Palier d'exigence", "", "| Critère | Réponse | Palier |", "|---|---|---|"]
    lignes.append(f"| Exposition | {fiche['exposition']} | {'un palier de plus' if fiche['exposition'] == 'externe' else '—'} |")
    lignes += [f"| {critere} | {reponse} | {p} |" for critere, reponse, p in calc.criteres]
    regle = "le plus élevé des critères"
    if calc.externe:
        regle += f", plus un pour l'exposition externe ({_causes_externes(calc)})"
    lignes += ["", f"- Palier {'calculé' if val else 'provisoire'} : {_palier(calc.palier)}, {regle}."]
    if ex is None:
        controles = controles_obligatoires(calc.palier)
    else:
        lignes.append(f"- Palier retenu : {_palier(ex['palier'])}.")
        if "justification" in ex:
            lignes.append(f"- Justification : {md_inerte(ex['justification'])}")
        controles = ex["controles"]

    minimum = set(controles_obligatoires(calc.palier))
    lignes += ["", "## Contrôles obligatoires", ""]
    for c, _, libelle in CONTROLES:
        if c in controles:
            lignes.append(f"- {libelle}" + ("" if c in minimum else " (au-delà du minimum)"))

    lignes += _rendre_aipd(fiche)

    lignes += ["", "## Signatures", ""]
    if att is None:
        lignes.append("- Pas encore attestée par le métier.")
    else:
        lignes.append(f"- Attestée par {_personne(att['par'])} le {att['date']}, sans partir du code.")
    if val is None:
        lignes.append("- Pas encore validée par l'équipe DevOps.")
    else:
        lignes.append(f"- Version {val['version']} validée par {_personne(val['valide_par'])} le {val['date']}.")
    return "\n".join(lignes) + "\n"


# --- Ligne de commande -------------------------------------------------------


def _cmd_valider(args):
    erreurs, avert = valider_document(charger(Path(args.fiche)))
    print(f"{'✗' if erreurs else '✓'} {args.fiche}")
    for e in erreurs:
        print(f"  erreur : {e}")
    for a in avert:
        print(f"  avertissement : {a}")
    return 1 if erreurs else 0


def _cmd_calculer(args):
    calc = calculer(charger_fiche(args.fiche))
    for critere, reponse, palier in calc.criteres:
        print(f"{critere} : {reponse} → palier {palier}")
    if calc.externe:
        print(f"Exposition externe : {_causes_externes(calc)} → un palier de plus")
    else:
        print("Exposition interne, aucune interconnexion externe → aucun palier de plus")
    print(f"Palier calculé : {_palier(calc.palier)}")
    print()
    print("exigences:")
    print(f"  palier: {calc.palier}")
    print(f"  controles: [{', '.join(controles_obligatoires(calc.palier))}]")
    return 0


def _cmd_rendre(args):
    sys.stdout.write(rendre(charger_fiche(args.fiche)))
    return 0


def _cmd_confronter(args):
    import confrontation  # dossier.py et flux.py importent eux-mêmes ce module

    fiche, technique, matrice = confrontation.lire(args.fiche, args.dossier)
    sys.stdout.write(confrontation.rendre(confrontation.confronter(fiche, technique, matrice), fiche, technique))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="qualification.py", description=__doc__.split("\n\n")[0])
    sous = parser.add_subparsers(dest="commande", required=True)
    p = sous.add_parser("valider", help="valider une fiche")
    p.add_argument("fiche")
    p.set_defaults(func=_cmd_valider)
    p = sous.add_parser("calculer", help="palier calculé et contrôles obligatoires")
    p.add_argument("fiche")
    p.set_defaults(func=_cmd_calculer)
    p = sous.add_parser("rendre", help="rendre la fiche en Markdown")
    p.add_argument("fiche")
    p.set_defaults(func=_cmd_rendre)
    p = sous.add_parser("confronter", help="ce que dit le métier en face de ce que le code fait")
    p.add_argument("fiche")
    p.add_argument("--dossier", required=True, help="répertoire .raton de l'application")
    p.set_defaults(func=_cmd_confronter)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ErreurFormat, OSError) as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
