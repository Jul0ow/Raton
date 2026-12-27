"""Règles de Raton sur le déploiement : ce que ni Trivy ni hadolint ne vérifient.

Le chart rendu et les Dockerfiles sont comparés à ce que l'équipe DevOps admet (types d'objets,
registres) et à ce que l'auteur a déclaré (composants, exposition, ressources). Tout vient de
l'auteur : rien n'est supposé bien formé, et rien n'est exécuté.
"""

from __future__ import annotations

import bisect
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import rendu_helm
from convertisseur_trivy import _Lecteur
from dependances import VERSION_RATON, fichiers_dependances
from dockerfiles import Dockerfile, Instruction
from rapport_kubernetes import absence, constat, preuve_des_lignes, rapport, valeurs_secretes
from rendu_helm import Objet, Pod, Rendu, designer, nom_lisible, table

TECHNIQUE = ".raton/technique.yaml"
ECARTE = "développement, essai ou modèle, d'après son nom : à ne pas construire en production"  # d'un Dockerfile
# Ce que l'application peut déployer : type → groupe d'API. Une liste de ce qui est permis, pour
# qu'un type inconnu soit signalé au lieu de passer inaperçu.
ADMIS = {
    "Pod": "", "Service": "", "ConfigMap": "", "Secret": "", "ServiceAccount": "", "PersistentVolumeClaim": "",
    "Deployment": "apps", "StatefulSet": "apps", "Job": "batch", "CronJob": "batch", "Ingress": "networking.k8s.io", "HTTPRoute": "gateway.networking.k8s.io",
    "Role": "rbac.authorization.k8s.io", "RoleBinding": "rbac.authorization.k8s.io", "HorizontalPodAutoscaler": "autoscaling", "PodDisruptionBudget": "policy",
}
PERMANENTS = ("Deployment", "StatefulSet", "ReplicaSet", "ReplicationController", "DaemonSet")


@dataclass(frozen=True)
class Entree:
    depot: Path
    application: str
    dockerfiles: tuple[Dockerfile, ...]
    ecartes: tuple[str, ...]  # Dockerfiles de développement
    rendu: Rendu | None
    technique: dict | None  # dossier de l'auteur, valide
    etiquette: str | None  # celle qui porte le nom du composant
    registres: tuple[str, ...]
    connus: tuple[str, ...] = ()  # secrets trouvés par ailleurs, à ne pas citer


# --- Lecture des objets --------------------------------------------------------------


def _liste(valeur) -> list:
    return valeur if isinstance(valeur, list) else []


def _tables(valeur) -> list[dict]:
    return [v for v in _liste(valeur) if isinstance(v, dict)]


def _nom(objet: Objet):
    return table(objet.doc.get("metadata")).get("name")


def permanents(pod: Pod) -> list[dict]:
    """Conteneurs qui tournent aussi longtemps que le pod, annexes comprises."""
    return _tables(pod.spec.get("containers")) + [c for c in _tables(pod.spec.get("initContainers")) if c.get("restartPolicy") == "Always"]


_UNITES = {"": 1, "n": Fraction(1, 10**9), "u": Fraction(1, 10**6), "m": Fraction(1, 1000), "k": 10**3, "M": 10**6, "G": 10**9, "T": 10**12,
           "P": 10**15, "E": 10**18, "Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40, "Pi": 2**50, "Ei": 2**60}
_QUANTITE = re.compile(r"(\d{1,30}(?:\.\d{0,30})?|\.\d{1,30})(?:([numkMGTPE]|[KMGTPE]i)|[eE]([+-]?\d{1,2}))?$")


def quantite(valeur) -> Fraction | None:
    """Quantité de Kubernetes (250m, 0.25, 1Gi, 500M, 1e3) ; None si elle ne se lit pas."""
    if isinstance(valeur, bool) or not isinstance(valeur, (str, int, float)):
        return None
    m = _QUANTITE.match(str(valeur))
    if not m:
        return None
    return Fraction(m[1] if m[1][0] != "." else "0" + m[1]) * (Fraction(10) ** int(m[3]) if m[3] else _UNITES[m[2] or ""])


# --- Objets ----------------------------------------------------------------------------


def _manquants(e: Entree):
    dev = " Ceux de développement ne comptent pas." if e.ecartes else ""
    if not e.dockerfiles:
        yield constat("raton:dockerfile-absent", "deploiement", "haute", "Aucun Dockerfile dans le dépôt", (
            "L'équipe DevOps ne peut pas construire l'image de l'application, et ce contrôle n'a rien à vérifier. Ajouter un Dockerfile "
            f"qui construit l'image telle qu'elle tournera en production.{dev}"), [absence(["un Dockerfile de production"], None, None)])
    if not e.rendu:
        yield constat("raton:chart-absent", "deploiement", "haute", "Aucun chart Helm dans le dépôt", (
            "L'équipe DevOps ne peut pas déployer l'application, et ce contrôle n'a rien à vérifier. Ajouter un chart Helm : un dossier "
            "avec Chart.yaml, values.yaml et templates/."), [absence(["un chart Helm"], None, None)])


def _objets_non_admis(e: Entree):
    preuves = []
    for o in e.rendu.objets:
        type_, api, meta = o.doc.get("kind"), o.doc.get("apiVersion"), o.doc.get("metadata")
        if not (isinstance(type_, str) and type_ and isinstance(api, str) and api and isinstance(meta, dict)):
            preuves.append(absence(["un objet Kubernetes complet : apiVersion, kind et metadata"], designer(o), o.modele))
        elif ADMIS.get(type_) != api.rpartition("/")[0]:
            precision = f", {nom_lisible(api)}" if type_ in ADMIS else ""
            preuves.append(absence(["aucun objet de ce type"], designer(o) + precision, o.modele))
        elif meta.get("namespace") not in (None, "", e.application):
            preuves.append(absence([f"namespace « {e.application} », et non « {nom_lisible(meta['namespace'])} »"], designer(o), o.modele))
    yield constat("raton:objet-non-admis", "deploiement", "haute", "Objet que l'application n'a pas à déployer", (
        "Une application ne déploie que ce qui la fait tourner, dans son propre namespace. Le reste appartient à l'équipe DevOps, en particulier "
        "les politiques réseau : Kubernetes les additionne, et une politique permissive élargirait celles que Raton tire de la matrice de flux. "
        f"Types admis : {', '.join(ADMIS)}."), preuves)


def _isolation_annulee(e: Entree, pods):
    """Trivy s'arrête au réglage du pod : il ne voit pas un conteneur qui l'annule."""
    preuves = [absence(["`runAsNonRoot: true`, comme le pod"], f"{designer(p.objet)}, conteneur {nom_lisible(c.get('name'), 40)}", p.objet.modele)
               for p in pods if table(p.spec.get("securityContext")).get("runAsNonRoot") is True
               for c in _tables(p.spec.get("containers")) + _tables(p.spec.get("initContainers"))
               if table(c.get("securityContext")).get("runAsNonRoot") is False]
    yield constat("raton:isolation-annulee", "deploiement", "haute", "Conteneur qui annule l'isolation de son pod", (
        "Le pod interdit de tourner en root, mais ce conteneur revient sur l'interdiction pour lui-même. Retirer le réglage du conteneur."), preuves)


# --- Exposition --------------------------------------------------------------------------


def _cibles(objet: Objet) -> Iterator[tuple[str, str | None]]:
    """(cible telle qu'on la nomme, nom du Service visé ou None) de chaque entrée d'un objet."""
    spec = table(objet.doc.get("spec"))
    if objet.doc.get("kind") == "Ingress":
        chemins = [table(c.get("backend")) for r in _tables(spec.get("rules")) for c in _tables(table(r.get("http")).get("paths"))]
        for b in [table(spec.get("defaultBackend")), table(spec.get("backend")), *chemins]:
            nom = table(b.get("service")).get("name") or b.get("serviceName")
            if nom:
                yield str(nom), str(nom)
            elif isinstance(b.get("resource"), dict):
                yield f"{b['resource'].get('kind')} {b['resource'].get('name')}", None
    elif objet.doc.get("kind") == "HTTPRoute":
        for r in _tables(spec.get("rules")):
            filtres = _tables(r.get("filters")) + [f for b in _tables(r.get("backendRefs")) for f in _tables(b.get("filters"))]
            for b in _tables(r.get("backendRefs")) + [m for f in filtres if (m := table(table(f.get("requestMirror")).get("backendRef")))]:
                if b.get("kind", "Service") != "Service":
                    yield f"{b.get('kind')} {b.get('name')}", None
                elif b.get("namespace"):
                    yield f"{b['namespace']}/{b.get('name')}", None
                else:
                    yield str(b.get("name")), str(b.get("name"))


def pods_du_service(service: Objet, pods: Iterable[Pod]) -> list[Pod]:
    """Pods que le Service désigne. Sans sélecteur, il n'en désigne aucun du chart."""
    spec = table(service.doc.get("spec"))
    selecteur = table(spec.get("selector"))
    if not selecteur or spec.get("type") == "ExternalName":
        return []
    return [p for p in pods if all(p.etiquettes.get(k) == v for k, v in selecteur.items())]


def _exposition(e: Entree, pods):
    services = [o for o in e.rendu.objets if o.doc.get("kind") == "Service"]
    exposes = {c["nom"]: c["expose"] != "aucune" for c in e.technique["composants"]} if e.technique and e.etiquette else {}
    exposes.update({s["nom"]: False for s in e.technique["stockages"] if "nom" in s} if exposes else {})
    preuves = [absence([f"`type: ClusterIP`, et non {s.doc['spec']['type']}"], designer(s), s.modele)
               for s in services if table(s.doc.get("spec")).get("type") in ("NodePort", "LoadBalancer")]
    for o in e.rendu.objets:
        for cible, nom in _cibles(o):
            vises = [(s, p) for s in services if nom and str(_nom(s)) == nom for p in pods_du_service(s, pods)]
            if not vises:
                preuves.append(absence([f"un Service qui mène à un pod du chart, et non « {nom_lisible(cible)} »"], designer(o), o.modele))
            for s, p in vises:
                composant = p.etiquettes.get(e.etiquette)
                if isinstance(composant, str) and exposes.get(composant) is False:
                    preuves.append(absence([f"aucune entrée vers « {composant} », que le dossier dit non exposé"], f"{designer(o)}, {designer(s)}", o.modele))
    yield constat("raton:exposition-non-declaree", "deploiement", "haute", "Entrée que le dossier ne prévoit pas", (
        "Le chart rend joignable un composant que le dossier dit non exposé, envoie des requêtes hors du chart, ou ouvre un port sur les machines "
        "du cluster sans passer par l'entrée. Corriger l'entrée, ou le dossier si l'exposition est voulue."), preuves)


# --- Conformité au dossier -----------------------------------------------------------------

_MESURES = (("requests", "cpu", "cpu", None), ("requests", "memory", "memoire", None), ("limits", "cpu", "cpu", "cpu_max"), ("limits", "memory", "memoire", "memoire_max"))


def _valeur(ressources, groupe, champ):
    """Quantité demandée ou plafond ; sans demande, Kubernetes prend le plafond."""
    valeur = table(ressources.get(groupe)).get(champ)
    if valeur is None and groupe == "requests":
        valeur = table(ressources.get("limits")).get(champ)
    return quantite(valeur)


def _ecarts_de_ressources(pod: Pod, declarees: dict | None):
    """(ce qui était attendu, lieu) : ce qui manque, conteneur par conteneur, sinon ce qui diffère."""
    ensemble = table(pod.spec.get("resources"))
    sommes, res = {}, []
    lots = permanents(pod)
    manque_quelque_part = False
    for c in lots:
        absents = []
        for groupe, champ, _, _ in _MESURES:
            if _valeur(ensemble, groupe, champ) is not None:
                sommes[groupe, champ] = _valeur(ensemble, groupe, champ)
            elif (v := _valeur(table(c.get("resources")), groupe, champ)) is None:
                absents.append(f"`{groupe}.{champ}`")
            else:
                sommes[groupe, champ] = sommes.get((groupe, champ), 0) + v
        if absents:
            manque_quelque_part = True
            res.append((absents, f"{designer(pod.objet)}, conteneur {nom_lisible(c.get('name'), 40)}"))
    if manque_quelque_part or not declarees or not lots:
        return res
    differents = []
    for groupe, champ, cle, plafond in _MESURES:
        attendu = declarees.get(plafond, declarees[cle]) if plafond else declarees[cle]
        if quantite(attendu) != sommes[groupe, champ]:
            differents.append(f"`{groupe}.{champ}` {attendu} et non {_ecrire(sommes[groupe, champ], champ)}")
    return [(differents, designer(pod.objet))] if differents else []


def _ecrire(valeur: Fraction, champ: str) -> str:
    """Quantité sous sa forme habituelle : 250m, 512Mi."""
    if champ == "cpu":
        milli = valeur * 1000
        return f"{int(valeur)}" if valeur.denominator == 1 else f"{int(milli)}m" if milli.denominator == 1 else f"{float(valeur):g}"
    unite = next((u for u in ("Ti", "Gi", "Mi", "Ki") if valeur >= _UNITES[u] and (valeur / _UNITES[u]).denominator == 1), "")
    return f"{valeur / _UNITES[unite]}{unite}" if valeur.denominator == 1 else f"{float(valeur):g}"


def _instances(pods: list[Pod], minimums: dict) -> list[int | None]:
    """Nombre d'instances à l'installation, puis après une mise à jour s'il en diffère. Un même
    objet rendu deux fois compte une fois."""
    def total(retenus):
        nombres = [minimums.get(cle, p.instances) for cle, p in retenus.items()]
        return None if None in nombres else sum(nombres)

    def cle(p):
        return p.objet.doc.get("kind"), str(_nom(p.objet))
    installation = {cle(p): p for p in pods if not p.objet.mise_a_jour_seule}
    ensuite = {**installation, **{cle(p): p for p in pods if p.objet.mise_a_jour_seule}}
    return list(dict.fromkeys([total(installation), total(ensuite)] if installation else [total(ensuite)]))


def _conformite(e: Entree, pods, limites):
    """Pods, instances et ressources, comparés au dossier."""
    composants = {c["nom"]: c for c in e.technique["composants"]}
    connus = {*composants, *(s["nom"] for s in e.technique["stockages"] if "nom" in s)}
    minimums = {}
    for o in e.rendu.objets:
        if o.doc.get("kind") == "HorizontalPodAutoscaler":
            spec = table(o.doc.get("spec"))
            cible, minimum = table(spec.get("scaleTargetRef")), spec.get("minReplicas", 1)
            if isinstance(minimum, int):
                minimums[str(cible.get("kind")), str(cible.get("name"))] = minimum
    par_composant: dict[str, list[Pod]] = {}
    hors, ecarts = [], []
    for p in pods:
        nom = p.etiquettes.get(e.etiquette)
        if isinstance(nom, str) and nom in connus:
            par_composant.setdefault(nom, []).append(p)
        elif nom is None:
            hors.append(absence([f"`{e.etiquette}` : le nom d'un composant ou d'un stockage du dossier"], designer(p.objet), p.objet.modele))
        else:
            hors.append(absence([f"`{e.etiquette}` : un composant ou un stockage du dossier, et non « {nom_lisible(nom)} »"], designer(p.objet), p.objet.modele))
    for nom, siens in par_composant.items():
        declarees = composants[nom].get("ressources") if nom in composants else None
        types = next((t for t in (PERMANENTS, ("CronJob",)) if any(p.objet.doc["kind"] in t for p in siens)), ("Job", "Pod"))
        principaux = [p for p in siens if p.objet.doc["kind"] in types]
        for p in siens:  # une tâche à côté du composant, comme une migration, doit être bornée sans être égale
            ecarts += [absence(attendus, lieu, p.objet.modele) for attendus, lieu in _ecarts_de_ressources(p, declarees if p in principaux else None)]
        if nom in composants and not declarees:
            limites.append((f"ressources du composant {nom}", "le dossier ne les déclare pas"))
        elif declarees:
            ecarts += [absence([f"{declarees['instances']} instance{'s' if declarees['instances'] > 1 else ''} et non {'un nombre illisible ou variable' if n is None else n}"],
                               f"composant {nom}", principaux[0].objet.modele)
                       for n in _instances(principaux, minimums) if n != declarees["instances"]]
    yield constat("raton:pod-hors-dossier", "dossier_inexact", "moyenne", "Pod que le dossier ne connaît pas", (
        "Chaque pod porte le nom de son composant : c'est par lui que les politiques réseau le reconnaissent. Sans ce nom, tous ses échanges "
        "seront bloqués en production. Ajouter l'étiquette, ou déclarer le composant dans le dossier."), hors)
    yield constat("raton:composant-sans-pod", "dossier_inexact", "moyenne", "Composant du dossier que le chart ne déploie pas", (
        "Le dossier annonce un composant qu'aucun pod du chart ne porte. L'ajouter au chart, ou le retirer du dossier."),
        [{"type": "dossier", "fichier": TECHNIQUE, "element": c["id"]} for nom, c in composants.items() if nom not in par_composant])
    yield constat("raton:ressources-differentes", "dossier_inexact", "moyenne", "Instances ou ressources différentes du dossier", (
        "L'équipe DevOps dimensionne le cluster d'après le dossier. Un conteneur sans plafond peut prendre la mémoire des autres applications ; un "
        "écart avec le dossier fausse la capacité prévue. Donner requests et limits à chaque conteneur, égaux au total déclaré dans le dossier."), ecarts)


# --- Images --------------------------------------------------------------------------------------

_DIGEST = re.compile(r"sha256:[0-9a-f]{64}$|sha512:[0-9a-f]{128}$")


def _segments(reference: str) -> tuple[str, list[str]]:
    """(hôte, segments du chemin) d'une image, sans étiquette ni digest."""
    premier, *suite = reference.partition("@")[0].split("/")
    if suite and ("." in premier or ":" in premier or premier == "localhost"):
        hote_ = re.sub(r":\d*$", "", premier).lower()
    else:
        hote_, suite = "docker.io", [premier, *suite]
    return hote_, [*suite[:-1], suite[-1].partition(":")[0]]


def hote(reference: str) -> str:
    """Registre d'une image, sans son port. Sans hôte, c'est Docker Hub."""
    return _segments(reference)[0]


def _complete(reference) -> bool:
    if not isinstance(reference, str) or not reference or re.search(r"[\s$]", reference):
        return False
    nom = reference.partition("@")[0]
    return all(_segments(reference)[1]) and "" not in nom.split("/") and not nom.endswith(":")


def _images_du_chart(pods):
    """(pod, référence, lieu) de chaque image que le chart fait tourner ou monte."""
    for p in pods:
        for c in _tables(p.spec.get("containers")) + _tables(p.spec.get("initContainers")):
            yield p, c.get("image"), f"{designer(p.objet)}, conteneur {nom_lisible(c.get('name'), 40)}"
        for v in _tables(p.spec.get("volumes")):
            if isinstance(v.get("image"), dict):
                yield p, v["image"].get("reference"), f"{designer(p.objet)}, volume {nom_lisible(v.get('name'), 40)}"


def _citer(lecteur, d: Dockerfile, ligne: int, sinon: str, connus):
    """Preuve par l'instruction du Dockerfile qui contient cette ligne."""
    derniere = next((i.derniere for i in d.instructions if i.ligne <= ligne <= i.derniere), ligne)
    return preuve_des_lignes(lecteur, d.fichier, ligne, derniere, [*connus, *valeurs_secretes(d.instructions)]) or absence([f"{sinon} (ligne {ligne})"], None, d.fichier)


def _images(e: Entree, pods, lecteur, limites):
    admis, hors, sans_digest, de_l_application = set(e.registres), [], [], False
    for d in e.dockerfiles:
        for i in d.images:
            complete = _complete(i.reference)
            if not complete or hote(i.reference) not in admis:
                hors.append(_citer(lecteur, d, i.ligne, "une image d'un registre admis", e.connus))
            if complete and not _DIGEST.match(i.reference.partition("@")[2]):
                sans_digest.append(_citer(lecteur, d, i.ligne, "une image désignée par son digest", e.connus))
    for p, reference, lieu in _images_du_chart(pods):
        if not _complete(reference):
            hors.append(absence(["une image complète ; valeur vide ou manquante"], lieu, p.objet.modele))
            continue
        hote_, chemin = _segments(reference)
        if hote_ not in admis:
            hors.append(absence([f"une image d'un registre admis, et non « {nom_lisible(reference)} »"], lieu, p.objet.modele))
        if any(s == e.application or s.startswith(e.application + "-") for s in chemin):
            de_l_application = True
        elif not _DIGEST.match(reference.partition("@")[2]):
            sans_digest.append(absence([f"`{nom_lisible(reference.partition('@')[0], 100)}@sha256:…`"], lieu, p.objet.modele))
    if de_l_application:
        limites.append(("digest de l'image de l'application", "elle est construite après la revue : le fixer au déploiement"))
    yield constat("raton:image-hors-registre", "non_conformite_si", "moyenne", "Image prise hors des registres admis", (
        "L'entreprise ne contrôle ni le contenu ni la disponibilité de cette image. La prendre dans un registre admis, ou demander à l'équipe DevOps "
        "d'y ajouter le sien (entrée `registres` du composant). Une variable ARG sans valeur par défaut ne dit pas d'où vient l'image. "
        f"Registres admis : {', '.join(e.registres)}."[:1900]), hors)
    yield constat("raton:image-sans-digest", "version_non_epinglee", "moyenne", "Image désignée par une étiquette", (
        "Une étiquette comme 3.13 peut désigner demain un autre contenu que celui qui a été relu. Ajouter le digest après l'étiquette : "
        "image:3.13@sha256:… Renovate sait ensuite le mettre à jour."), sans_digest)


# --- Sondes -----------------------------------------------------------------------------------------

_TESTS = ("httpGet", "tcpSocket", "exec", "grpc")


def _sondes(e: Entree, pods):
    joints = [p for o in e.rendu.objets if o.doc.get("kind") == "Service" for p in pods_du_service(o, pods)]
    preuves = []
    for p in joints:
        absentes = [f"`{sonde}`" for sonde in ("readinessProbe", "livenessProbe") if not any(set(table(c.get(sonde))) & set(_TESTS) for c in permanents(p))]
        if absentes:
            preuves.append(absence(absentes, designer(p.objet), p.objet.modele))
    yield constat("raton:sonde-absente", "deploiement", "moyenne", "Pod sans sonde", (
        "Sans readinessProbe, Kubernetes envoie des requêtes à un pod qui n'est pas prêt ; sans livenessProbe, il ne redémarre pas un pod bloqué. "
        "Ajouter les deux, vers une page qui répond vite et sans authentification."), preuves)


# --- Serveur de développement -------------------------------------------------------------------------

_NEXT = ("dev", "start", "build", "export", "info", "lint", "telemetry", "typegen", "upgrade")
_PROFONDEUR_MAX = 3


def commande_de_developpement(texte: str, scripts: dict[str, str], profondeur: int = 0) -> str | None:
    """Ce qui, dans cette commande ou dans le script npm qu'elle appelle, lance un serveur de
    développement ; None sinon."""
    mots = [m for m in re.split(r"[\s;&|()'\"`,\[\]]+", texte) if m]
    noms = [m.rsplit("/", 1)[-1] for m in mots]
    if any(m == "--reload" or m.startswith("--reload=") for m in mots):
        return "--reload"
    for i, nom in enumerate(noms):
        suite = [m for m in mots[i + 1:] if not m.startswith("-")]
        if nom == "fastapi" and suite[:1] == ["dev"]:
            return "fastapi dev"
        if nom == "next" and (sous := next((m for m in suite if m in _NEXT), None)) in ("dev", None):
            return "next dev" if sous else "next"
        if nom in ("npm", "pnpm", "yarn", "bun") and suite and profondeur < _PROFONDEUR_MAX:
            lance = next((k for k in ("run", "run-script") if k in suite), None)
            script = next(iter(suite[suite.index(lance) + 1:]), None) if lance else suite[0]
            if script in scripts and (lance or nom != "npm" or script in ("start", "restart", "stop", "test")):
                if trouve := commande_de_developpement(scripts[script], scripts, profondeur + 1):
                    return f"{nom} {'run ' if lance else ''}{script} → {trouve}"
    return None


def _scripts(lecteur, fichier):
    """Scripts d'un package.json du dépôt ; vide s'il manque ou ne se lit pas."""
    try:
        contenu = json.loads("\n".join(lecteur.lignes(fichier) or []))
    except (ValueError, RecursionError):
        return {}
    return {k: v for k, v in table(table(contenu).get("scripts")).items() if isinstance(v, str)}


def _scripts_du_dockerfile(lecteur, fichier):
    """Ceux du package.json le plus proche, dans le dossier du Dockerfile ou au-dessus."""
    for dossier in Path(fichier).parents:
        candidat = (dossier / "package.json").as_posix()
        if lecteur.lignes(candidat) is not None:
            return _scripts(lecteur, candidat)
    return {}


def _commandes(d: Dockerfile) -> list[Instruction]:
    """ENTRYPOINT et CMD de l'image finale, ceux d'une étape dont elle part compris."""
    noms, departs = {}, []
    for i in d.instructions:
        if i.nom == "FROM":
            arguments = [m for m in i.texte.split() if not m.startswith("--")]
            departs.append(noms.get(arguments[0].lower()))
            if len(arguments) >= 3 and arguments[1].lower() == "as":
                noms[arguments[2].lower()] = i.etape
    res: dict[str, Instruction] = {}
    etape = d.etapes - 1
    while etape is not None:
        for nom in ("ENTRYPOINT", "CMD"):
            derniere = next((i for i in reversed(d.instructions) if i.etape == etape and i.nom == nom), None)
            if derniere:
                res.setdefault(nom, derniere)
        etape = departs[etape]
    return [res[nom] for nom in ("ENTRYPOINT", "CMD") if nom in res]


def _serveur(e: Entree, pods, lecteur):
    preuves = []
    for d in e.dockerfiles:
        scripts, commandes = _scripts_du_dockerfile(lecteur, d.fichier), _commandes(d)
        fautives = [c for c in commandes if commande_de_developpement(c.texte, scripts)]
        if not fautives and commande_de_developpement(" ".join(c.texte for c in commandes), scripts):
            fautives = commandes[-1:]
        preuves += [_citer(lecteur, d, c.ligne, "une commande de production", e.connus) for c in fautives]
    avec_npm = [s for f in fichiers_dependances(e.depot) if Path(f).name == "package.json" and (s := _scripts(lecteur, f))] if pods else []
    for p in pods:
        for c in _tables(p.spec.get("containers")) + _tables(p.spec.get("initContainers")):
            texte = " ".join(str(m) for m in _liste(c.get("command")) + _liste(c.get("args")))
            trouve = next((t for s in avec_npm or [{}] if (t := commande_de_developpement(texte, s))), None)
            if trouve:
                preuves.append(absence([f"une commande de production, et non `{nom_lisible(trouve, 80)}`"],
                                       f"{designer(p.objet)}, conteneur {nom_lisible(c.get('name'), 40)}", p.objet.modele))
    yield constat("raton:serveur-de-developpement", "deploiement", "moyenne", "Serveur de développement en production", (
        "Ce serveur recharge le code à chaque modification, affiche le détail des erreurs et tient mal la charge. Lancer celui de production : "
        "`fastapi run` ou `uvicorn` sans --reload, `next build` puis `next start`."), preuves)


# --- Chart changeant --------------------------------------------------------------------------------------

_JETON = re.compile(r"\"(?:\\.|[^\"\\\n])*\"|`[^`]*`|'(?:\\.|[^'\\\n])*'|\}\}|[$.\w]+|[^\s\w$.\"`'}]+|.", re.S)
_COMMENTAIRE = re.compile(r"\{\{-?\s{0,20}/\*")
_FONCTION = re.compile(r"(?:lookup|now|ago|uuidv4|genPrivateKey|genCA\w*|genSelfSigned\w*|genSigned\w*|rand[A-Z]\w*|shuffle|bcrypt|htpasswd|encryptAES|getHostByName)$")
_OBJET = re.compile(r"(?:\$\w*)?(?!\.Values\b)(?:\.\w+)*?(\.Capabilities|\.Release\.Revision)\b")


def appels_changeants(modele: str) -> list[tuple[int, str]]:
    """(ligne, appel) de ce qui, dans un modèle, dépend du cluster, du moment ou du hasard. Seul
    ce qui est entre {{ et }} compte, hors des textes et des commentaires."""
    fins = [m.start() for m in re.finditer("\n", modele)]
    res, i = [], modele.find("{{")
    while i >= 0:
        if m := _COMMENTAIRE.match(modele, i):
            i = modele.find("*/", m.end())
        else:
            i, trouves = i + 2, []
            while (m := _JETON.match(modele, i)) and m[0] != "}}":
                if _FONCTION.match(m[0]):
                    trouves.append((m.start(), m[0]))
                elif o := _OBJET.match(m[0]):
                    trouves.append((m.start(), o[1]))
                i = m.end()
            if not m:
                break  # jamais refermé : Helm aurait refusé le modèle
            res += [(bisect.bisect_left(fins, position) + 1, appel) for position, appel in trouves]
        i = modele.find("{{", i) if i >= 0 else -1
    return res


def _chart_changeant(e: Entree, lecteur):
    preuves = []
    for fichier, texte in e.rendu.textes.items():
        if Path(fichier).name == "NOTES.txt":  # affiché à l'installation, jamais déployé
            continue
        for ligne in dict.fromkeys(ligne for ligne, _ in appels_changeants(texte)):
            preuves.append(preuve_des_lignes(lecteur, fichier, ligne, connus=e.connus) or absence([f"un modèle au résultat constant (ligne {ligne})"], None, fichier))
    yield constat("raton:chart-changeant", "deploiement", "moyenne", "Chart dont le résultat change", (
        "Ce modèle dépend du cluster, de la date ou du hasard : ce qui sera déployé peut différer de ce qui a été relu. Remplacer l'appel par une valeur "
        "donnée dans values.yaml ; un mot de passe tiré au hasard se crée dans un objet Secret géré à part."), preuves)


# --- Rapport ---------------------------------------------------------------------------------


def regles(e: Entree) -> tuple[list[dict], list[tuple[str, str]]]:
    """(constats, ce qui n'est pas vérifié)."""
    limites: list[tuple[str, str]] = []
    lecteur = _Lecteur(e.depot)
    pods = rendu_helm.pods(e.rendu.objets) if e.rendu else []
    trouves = [*_manquants(e), *_images(e, pods, lecteur, limites), *_serveur(e, pods, lecteur)]
    if e.rendu:
        trouves += [*_objets_non_admis(e), *_isolation_annulee(e, pods), *_exposition(e, pods), *_sondes(e, pods), *_chart_changeant(e, lecteur)]
        if e.technique and e.etiquette:
            trouves += _conformite(e, pods, limites)
            if any(o.doc.get("kind") in ("Ingress", "HTTPRoute") for o in e.rendu.objets):
                limites.append(("entrée interne ou externe des composants exposés", "le chart ne dit pas laquelle : à vérifier au déploiement"))
        else:
            motif = f"{TECHNIQUE} manque ou n'est pas valide" if not e.technique else "la plateforme ne donne pas l'étiquette des composants"
            limites.append(("comparaison du chart au dossier", motif))
    return [c for c in trouves if c], limites


def rapport_raton(e: Entree, commit: str, date: str | None = None) -> dict:
    """Rapport `raton/rapport/v0` des règles de Raton."""
    trouves, limites = regles(e)
    verifie = [d.fichier for d in e.dockerfiles] or ([] if e.rendu else ["présence d'un Dockerfile et d'un chart"])
    non_verifie = [*((f, ECARTE) for f in e.ecartes), *limites,
                   *(rendu_helm.non_verifies(e.rendu) if e.rendu else ()), ("contenu des images", "ni l'image de base ni l'image construite ne sont analysées")]
    return rapport(("raton", VERSION_RATON), commit, "R", trouves, verifie, non_verifie, e.rendu, date)
