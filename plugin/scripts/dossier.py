#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Outils déterministes sur le dossier Raton (.raton/).

  dossier.py valider CHEMIN [--fiche FICHE]     valide technique.yaml, flux.yaml, ou le répertoire
                                                .raton entier, références croisées comprises
  dossier.py ecarts REPERTOIRE --fiche FICHE    compare technique.yaml à la fiche, par références
  dossier.py rendre TECHNIQUE [--fiche FICHE]   rendu Markdown : composants, ressources, capacités,
                                                cycle de vie des données, accès aux autres systèmes

FICHE est la fiche de qualification, dans le dépôt de l'équipe DevOps : un fichier de même nom
placé dans .raton/ n'est pas lu. Les fichiers de .raton/ viennent de l'auteur : ce sont des
données non fiables. Le script ne fait que les analyser ; il n'exécute rien de ce qu'ils
contiennent.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import flux
import qualification
from raton_formats import ErreurFormat, charger, doublons, erreurs_schema, non_conforme, refs_inconnues
from raton_formats import md_inerte as _cell
from raton_formats import ids as _ids

FORMAT_TECHNIQUE = "raton/technique/v1"
FORMATS = (FORMAT_TECHNIQUE, flux.FORMAT)
NON_LUS = ("intention.yaml", "qualification.yaml")  # ne vivent pas dans le dépôt de l'application
ACCES = ("lecture", "ecriture", "administration")  # du moins au plus


# --- Validation --------------------------------------------------------------


def millicoeurs(quantite):
    """Quantité de processeur Kubernetes (250m, 0.5, 2) en millièmes de cœur."""
    if quantite.endswith("m"):
        return int(quantite[:-1])
    entier, _, decimales = quantite.partition(".")
    return int(entier) * 1000 + int((decimales + "000")[:3])


_MIO = {"Mi": 1, "Gi": 1024, "Ti": 1024 * 1024}


def mio(quantite):
    """Quantité de mémoire ou de stockage Kubernetes (512Mi, 2Gi, 1Ti) en Mio."""
    return int(quantite[:-2]) * _MIO[quantite[-2:]]


def _coherence_ressources(qui, r, erreurs):
    if millicoeurs(r["cpu"]) == 0 or mio(r["memoire"]) == 0:
        erreurs.append(f"{qui} : processeur et mémoire ne peuvent pas être nuls")
    if "cpu_max" in r and millicoeurs(r["cpu_max"]) < millicoeurs(r["cpu"]):
        erreurs.append(f"{qui} : cpu_max {r['cpu_max']} inférieur à cpu {r['cpu']}")
    if "memoire_max" in r and mio(r["memoire_max"]) < mio(r["memoire"]):
        erreurs.append(f"{qui} : memoire_max {r['memoire_max']} inférieure à memoire {r['memoire']}")


def coherence_technique(doc, fiche=None):
    """Sans la fiche, le document peut venir du relecteur aveugle : seules comptent ses
    règles internes. Avec la fiche, c'est le dossier de l'auteur : ses références sont
    vérifiées, et ses déclarations propres (ressources, capacités, cycle de vie, accès aux
    autres systèmes) exigées."""
    erreurs = []
    for section in ("composants", "stockages", "services_tiers"):
        erreurs += doublons(section, doc.get(section))
    vus = {}
    for e in doc["composants"] + doc["stockages"]:
        if "nom" in e and e["nom"] in vus:
            erreurs.append(f"{e['id']} : nom « {e['nom']} » déjà porté par {vus[e['nom']]} ; il étiquette les pods, il doit être unique")
        vus.setdefault(e.get("nom"), e["id"])
    for e in doc["composants"] + doc["stockages"]:
        if "ressources" in e:
            _coherence_ressources(e["id"], e["ressources"], erreurs)
    for s in doc["stockages"]:
        if "ressources" in s and "nom" not in s:
            erreurs.append(f"{s['id']} : des ressources sans nom ; elles ne concernent qu'un stockage déployé dans le namespace de l'application")
    cycle = doc.get("cycle_de_vie", [])
    vues = set()
    composants = set(_ids(doc["composants"]))
    for c in cycle:
        if c["donnee"] in vues:
            erreurs.append(f"cycle_de_vie : donnée {c['donnee']} décrite deux fois")
        vues.add(c["donnee"])
        erreurs += refs_inconnues(f"cycle de vie de {c['donnee']}", [c["composant"]] if "composant" in c else [], composants)
    if fiche is None:
        return erreurs, []
    fonctions, donnees, inter, profils = (set(_ids(fiche[s])) for s in ("fonctions", "donnees", "interconnexions", "profils"))
    for c in doc["composants"]:
        erreurs += refs_inconnues(f"composant {c['id']}", c.get("fonctions"), fonctions)
    for s in doc["stockages"]:
        erreurs += refs_inconnues(f"stockage {s['id']}", s.get("donnees"), donnees)
    for t in doc["services_tiers"]:
        erreurs += refs_inconnues(f"service {t['id']}", t.get("donnees_transmises"), donnees)
        erreurs += refs_inconnues(f"service {t['id']}", t.get("interconnexions"), inter)
    for r in doc["authentification"].get("roles", []):
        erreurs += refs_inconnues(f"rôle {r['role']}", r.get("profils"), profils)
    erreurs += refs_inconnues("cycle_de_vie", [c["donnee"] for c in cycle], donnees)
    erreurs += manques_auteur(doc)
    return erreurs, []


def manques_auteur(doc):
    """Déclarations que seul l'auteur peut faire, et que son dossier doit porter."""
    manques = []
    for c in doc["composants"]:
        if "ressources" not in c:
            manques.append(f"composant {c['id']} : ressources non déclarées (instances, cpu, memoire)")
    for s in doc["stockages"]:
        if "capacite" not in s:
            manques.append(f"stockage {s['id']} : capacité non déclarée (initiale, par_an)")
        if "nom" in s and "ressources" not in s:
            manques.append(f"stockage {s['id']} : déployé dans le namespace, ressources non déclarées")
    for t in doc["services_tiers"]:
        if absents := [c for c in ("nature", "acces", "preuves") if c not in t]:
            manques.append(f"service {t['id']} : {', '.join(absents)} non déclarés (ce que le code y fait, et où dans le code)")
    conservees = {d for s in doc["stockages"] for d in s.get("donnees", [])}
    decrites = {c["donnee"] for c in doc.get("cycle_de_vie", [])}
    for d in sorted(conservees - decrites):
        manques.append(f"cycle_de_vie : donnée {d} conservée dans un stockage, cycle de vie non décrit")
    for d in sorted(decrites - conservees):
        manques.append(f"cycle_de_vie : donnée {d} conservée par aucun stockage ; ajouter le stockage ou retirer l'entrée")
    return manques


def valider_document(doc, fiche=None, technique=None):
    """Renvoie (format, erreurs, avertissements). La technique ne sert qu'à vérifier les
    références de la matrice de flux."""
    format_, erreurs = erreurs_schema(doc, FORMATS)
    if erreurs:  # la cohérence suppose un document conforme au schéma
        return format_, erreurs, []
    if format_ == flux.FORMAT:
        return (format_, *flux.valider_document(doc, technique, fiche))
    return (format_, *coherence_technique(doc, fiche))


def valider_chemin(chemin: Path, fiche=None):
    """Valide un fichier, ou un répertoire .raton : partie technique, puis matrice de flux,
    avec leurs références vers la fiche. Signale les fichiers qui n'ont rien à y faire."""
    if not chemin.is_dir():
        _, err, av = valider_document(charger(chemin), fiche)
        return [(chemin, err, av)]
    resultats, valides = [], {}
    for nom, format_ in (("technique.yaml", FORMAT_TECHNIQUE), ("flux.yaml", flux.FORMAT)):
        fichier = chemin / nom
        if not fichier.exists():
            continue
        doc = charger(fichier)
        fmt, err, av = valider_document(doc, fiche, valides.get(FORMAT_TECHNIQUE))
        if fmt != format_ and not err:
            err = [f"format {fmt} inattendu dans {nom}, qui doit contenir {format_}"]
        resultats.append((fichier, err, av))
        if not err:
            valides[format_] = doc
    if not resultats:
        raise ErreurFormat(f"{chemin} : ni technique.yaml, ni flux.yaml")
    if fiche is None:
        resultats[0][2].append("sans --fiche, ni les renvois à la fiche de qualification ni les déclarations de l'auteur ne sont contrôlés")
    for nom in NON_LUS:
        if (chemin / nom).exists():
            resultats.append((chemin / nom, [], ["non lu : la fiche de qualification vit dans le dépôt de l'équipe DevOps ; retirer ce fichier"]))
    return resultats


# --- Écarts entre la fiche et la partie technique ----------------------------


_UN_ACCES = {"lecture": "la lecture", "ecriture": "l'écriture", "administration": "l'administration"}


def _acces_depasses(fiche, service):
    """Interconnexions que ce service réalise avec plus de droits que l'accès retenu, et cet
    accès. Chacune compte : un accès plus permissif accordé ailleurs ne la couvre pas."""
    retenus = {i["id"]: qualification.retenue(fiche, i)["acces"] for i in fiche["interconnexions"] if i["id"] in service.get("interconnexions", [])}
    return [(i, a) for i, a in retenus.items() if a in ACCES and "acces" in service and ACCES.index(service["acces"]) > ACCES.index(a)]


def ecarts(fiche, technique, sans_service=()):
    """Écarts constatés par simple jeu de références. Chaque écart est un couple
    (code, message). Ce sont des points à examiner, pas des erreurs de format.
    sans_service : interconnexions réalisées autrement que par un service du code."""
    res = []
    libelles = {
        e["id"]: e.get("libelle") or e.get("systeme")
        for section in ("profils", "donnees", "fonctions", "interconnexions")
        for e in fiche[section]
    }

    def nom(i):
        return f"{i} ({libelles[i]})" if i in libelles else i

    for c in technique["composants"]:
        if c["expose"] == "externe" and fiche["exposition"] != "externe":
            res.append((
                "exposition_sous_evaluee",
                f"{c['id']} ({c['libelle']}) : exposé à l'extérieur d'après la partie technique, "
                "alors que la fiche de qualification déclare une exposition interne",
            ))

    realisees = {f for c in technique["composants"] for f in c.get("fonctions", [])}
    for f in fiche["fonctions"]:
        if f["id"] not in realisees:
            res.append(("fonction_non_realisee", f"{nom(f['id'])} : réalisée par aucun composant"))

    inter = {i["id"]: i for i in fiche["interconnexions"]}
    couvertes = set(sans_service)
    for t in technique["services_tiers"]:
        qui, refs = f"{t['id']} ({t['libelle']})", t.get("interconnexions", [])
        couvertes.update(refs)
        if not refs:
            res.append(("service_sans_interconnexion", f"{qui} : ne renvoie à aucune interconnexion de la fiche"))
        for d in t.get("donnees_transmises", []):
            prevue = [i for i in refs if i in inter and d in inter[i]["donnees"]]
            autres = [i for i in refs if i not in prevue]
            if not prevue:
                res.append(("donnee_non_prevue", f"{qui} : transmet {nom(d)}, que la fiche ne prévoit pas pour ce système"))
            elif autres:
                res.append((
                    "donnee_non_prevue",
                    f"{qui} : transmet {nom(d)}, que la fiche prévoit pour {', '.join(prevue)} mais pas pour {', '.join(autres)} ; "
                    "à l'auteur de dire ce qui va à chacun",
                ))
        for i, retenu in _acces_depasses(fiche, t):
            message = f"{qui} : le code a un accès en {qualification.valeur(t['acces'])}, l'accès retenu pour {i} est {_UN_ACCES[retenu]}"
            if autres := [r for r in refs if r != i]:
                message += f" ; ce service sert aussi {', '.join(autres)} : à l'auteur de dire quel accès va à chacun"
            res.append(("acces_depasse", message))
    for i in inter:
        if i not in couvertes:
            res.append(("interconnexion_sans_service", f"{nom(i)} : aucun service du code ne la réalise"))

    roles = technique["authentification"].get("roles", [])
    for r in roles:
        if not r.get("profils"):
            res.append(("role_sans_profil", f"rôle « {r['role']} » : ne correspond à aucun profil"))
    if technique["authentification"]["mecanisme"] != "aucune":
        avec_role = {p for r in roles for p in r.get("profils", [])}
        for p in fiche["profils"]:
            if p["id"] not in avec_role:
                res.append(("profil_sans_role", f"{nom(p['id'])} : aucun rôle technique"))
    return res


# --- Rendu lisible -----------------------------------------------------------


def _cpu(m):
    return str(m // 1000) if m % 1000 == 0 else f"{m}m"


def _octets(n):
    """Mio en texte lisible : 512Mi, 2Gi, 25.1Gi."""
    for suffixe, facteur in (("Ti", 1024 * 1024), ("Gi", 1024)):
        if n >= facteur:
            return f"{n / facteur:.1f}".removesuffix(".0") + suffixe
    return f"{n}Mi" if n else "0"


def _valeur_et_plafond(valeur, plafond):
    return valeur if plafond in (None, valeur) else f"{valeur} (max {plafond})"


_FIN = {
    "suppression": "suppression",
    "anonymisation": "anonymisation",
    "archivage": "archivage",
    "aucune": "aucune",
}


_NATURES = {"api": "API", "base_de_donnees": "base de données", "fichiers": "fichiers", "courriel": "courriel", "autre": "autre"}


def nature(service):
    return _NATURES.get(service.get("nature"), "—")


def lieux(service):
    """Où le code appelle ce service."""
    return ", ".join(f"{_cell(p['fichier'])}:{p['ligne']}" for p in service.get("preuves", [])) or "—"


def rendre_technique(doc, fiche=None):
    """Rendu lisible de la partie technique, pour l'équipe DevOps, le change manager et le
    RSSI. Les libellés de la fiche, si elle est fournie, nomment les références."""
    lib = {}
    if fiche:
        lib = {e["id"]: e.get("libelle") or e.get("systeme") for s in ("profils", "donnees", "fonctions", "interconnexions") for e in fiche[s]}
    noms_c = {c["id"]: c["nom"] for c in doc["composants"]}

    def noms(ids):
        return ", ".join(f"{_cell(lib[i])} ({i})" if i in lib else i for i in ids) or "—"

    src = doc["source"]
    titre = f"{_cell(fiche['application']['nom'])} — partie technique" if fiche else "Partie technique"
    lignes = [
        f"# {titre}",
        "",
        f"Commit `{src['commit']}` du dépôt {_cell(src['depot'])}.",
        f"Langages : {', '.join(src['langages'])}" + (f" ; frameworks : {', '.join(src['frameworks'])}." if src.get("frameworks") else "."),
        "",
        "## Composants",
        "",
        "| Composant | Rôle | Exposition | Instances | Processeur | Mémoire | Fonctions |",
        "|---|---|---|---|---|---|---|",
    ]
    total_cpu = total_cpu_max = total_mem = total_mem_max = 0
    total_initial = total_an = 0
    incomplet = False

    def ressources(r):
        nonlocal total_cpu, total_cpu_max, total_mem, total_mem_max, incomplet
        if r is None:
            incomplet = True
            return ["non déclaré"] * 3
        n = r["instances"]
        total_cpu += n * millicoeurs(r["cpu"])
        total_cpu_max += n * millicoeurs(r.get("cpu_max", r["cpu"]))
        total_mem += n * mio(r["memoire"])
        total_mem_max += n * mio(r.get("memoire_max", r["memoire"]))
        return [str(n), _valeur_et_plafond(r["cpu"], r.get("cpu_max")), _valeur_et_plafond(r["memoire"], r.get("memoire_max"))]

    for c in doc["composants"]:
        cols = ressources(c.get("ressources"))
        lignes.append(
            f"| {c['nom']} ({c['id']}) : {_cell(c['libelle'])} | {c['role']} | {c['expose']} | "
            + " | ".join(cols) + f" | {noms(c.get('fonctions', []))} |"
        )
    lignes += [
        "",
        "## Stockages",
        "",
        "| Stockage | Type | Technologie | Données | Capacité initiale | Croissance par an | Pods dans le namespace |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in doc["stockages"]:
        cap = s.get("capacite")
        if cap:
            total_initial += mio(cap["initiale"])
            total_an += mio(cap["par_an"])
        else:
            incomplet = True
        pods = "non, géré hors du cluster"
        if "nom" in s:
            pods = "{} : {} instance(s), processeur {}, mémoire {}".format(s["nom"], *ressources(s.get("ressources")))
        lignes.append(
            f"| {s['id']} | {s['type'].replace('_', ' ')} | {_cell(s['technologie'])} | {noms(s.get('donnees', []))} | "
            f"{cap['initiale'] if cap else 'non déclarée'} | {cap['par_an'] if cap else 'non déclarée'} | {pods} |"
        )
    lignes += [
        "",
        "## Ressources à prévoir",
        "",
        f"- Processeur : {_cpu(total_cpu)} demandés, {_cpu(total_cpu_max)} au plus",
        f"- Mémoire : {_octets(total_mem)} demandés, {_octets(total_mem_max)} au plus",
        f"- Stockage : {_octets(total_initial)} à la mise en production, puis {_octets(total_an)} de plus par an",
    ]
    if incomplet:
        lignes += ["", "> **Incomplet** : des ressources ou des capacités ne sont pas déclarées ; ces totaux ne les comptent pas."]

    lignes += ["", "## Cycle de vie des données", ""]
    origine = {d["id"]: d for d in fiche["donnees"]} if fiche else {}
    conserve = {}
    for s in doc["stockages"]:
        for d in s.get("donnees", []):
            conserve.setdefault(d, []).append(f"{s['id']} ({_cell(s['technologie'])})")
    tiers = {}
    for t in doc["services_tiers"]:
        for d in t.get("donnees_transmises", []):
            tiers.setdefault(d, []).append(f"{t['id']} ({_cell(t['libelle'])})")
    cycle = doc.get("cycle_de_vie", [])
    if cycle:
        lignes += [
            "| Donnée | Origine | Conservée dans | Transmise à | Conservation prévue par la fiche | Conservation appliquée | Fin |",
            "|---|---|---|---|---|---|---|",
        ]
        for c in cycle:
            d = c["donnee"]
            fin = _FIN[c["fin"]]
            if c.get("mecanisme") == "composant":
                fin += f", par le composant {noms_c.get(c['composant'], c['composant'])} ({c['composant']})"
            elif c.get("mecanisme") == "regle_stockage":
                fin += ", par une règle du stockage"
            elif c.get("mecanisme") == "manuel":
                fin += ", à la main (dossier d'exploitation)"
            if c.get("precision"):
                fin += f" ; {_cell(c['precision'])}"
            lignes.append(
                f"| {noms([d])} | {_cell(origine[d]['origine']) if d in origine else '—'} | {', '.join(conserve.get(d, [])) or '—'} | "
                f"{', '.join(tiers.get(d, [])) or '—'} | {_cell(origine[d]['conservation']) if d in origine else '—'} | "
                f"{_cell(c.get('duree', 'sans limite'))} | {fin} |"
            )
    else:
        lignes.append("Non décrit.")
    non_conservees = [d for d in origine if d not in conserve]
    if non_conservees:
        lignes += ["", f"Données de la fiche qu'aucun stockage ne conserve : {noms(non_conservees)}."]

    lignes += ["", "## Services tiers", ""]
    if doc["services_tiers"]:
        lignes += ["| Service | Usage | Nature | Accès | Données transmises | Interconnexions | Dans le code |", "|---|---|---|---|---|---|---|"]
        for t in doc["services_tiers"]:
            refs = t.get("interconnexions")
            inter = noms(refs) if refs else ("—" if refs is None else "**aucune interconnexion déclarée**")
            lignes.append(
                f"| {_cell(t['libelle'])} ({t['id']}) | {_cell(t['usage'])} | {nature(t)} | {qualification.valeur(t.get('acces', '—'))} "
                f"| {noms(t.get('donnees_transmises', []))} | {inter} | {lieux(t)} |"
            )
    else:
        lignes.append("Aucun.")
    auth = doc["authentification"]
    lignes += ["", "## Authentification", "", f"Mécanisme : {auth['mecanisme']}" + (f" ({auth['protocole']})." if auth.get("protocole") else ".")]
    for r in auth.get("roles", []):
        lignes.append(f"- rôle « {_cell(r['role'])} » : {noms(r.get('profils', [])) if r.get('profils') else '**aucun profil**'}")
    conf = doc["configuration"]
    lignes += [
        "",
        "## Configuration",
        "",
        f"Variables : {', '.join(conf['variables']) or '—'}.",
        "Secrets (noms seulement) : " + (", ".join(f"{s['nom']} ({s['provenance'].replace('_', ' ')})" for s in conf["secrets"]) or "—") + ".",
    ]
    return "\n".join(lignes) + "\n"


# --- Ligne de commande -------------------------------------------------------


def _cmd_valider(args):
    code = 0
    for fichier, erreurs, avert in valider_chemin(Path(args.chemin), qualification.charger_fiche(args.fiche)):
        if erreurs:
            code = 1
            print(f"✗ {fichier}")
            for e in erreurs:
                print(f"  erreur : {e}")
        else:
            print(f"{'–' if fichier.name in NON_LUS else '✓'} {fichier}")
        for a in avert:
            print(f"  avertissement : {a}")
    return code


def charger_technique(chemin, fiche=None):
    doc = charger(Path(chemin))
    format_, erreurs, _ = valider_document(doc, fiche)
    if erreurs or format_ != FORMAT_TECHNIQUE:
        raise non_conforme(chemin, doc, "partie technique non valide, lancer d'abord « dossier.py valider »")
    return doc


def _cmd_rendre(args):
    fiche = qualification.charger_fiche(args.fiche)
    sys.stdout.write(rendre_technique(charger_technique(args.technique, fiche), fiche))
    return 0


def _cmd_ecarts(args):
    fiche = qualification.charger_fiche(args.fiche)
    liste = ecarts(fiche, charger_technique(Path(args.repertoire) / "technique.yaml", fiche))
    for code, message in liste:
        print(f"[{code}] {message}")
    print(f"{len(liste)} écart(s)")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="dossier.py", description=__doc__.split("\n\n")[0])
    sous = parser.add_subparsers(dest="commande", required=True)
    for nom, func, cible, aide in (
        ("valider", _cmd_valider, "chemin", "valider un fichier ou un répertoire .raton"),
        ("ecarts", _cmd_ecarts, "repertoire", "écarts entre la fiche et la partie technique"),
        ("rendre", _cmd_rendre, "technique", "rendre technique.yaml en Markdown"),
    ):
        p = sous.add_parser(nom, help=aide)
        p.add_argument(cible)
        p.add_argument("--fiche", required=nom == "ecarts", help="fiche de qualification, dans le dépôt de l'équipe DevOps")
        p.set_defaults(func=func)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ErreurFormat, OSError) as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
