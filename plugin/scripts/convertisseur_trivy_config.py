"""Réglages dangereux vus par Trivy dans les Dockerfiles et le chart rendu : du fichier donné à
Trivy jusqu'au rapport `raton/rapport/v0`.

Trivy a une centaine de règles sur ces fichiers, et un seul oubli en déclenche souvent six.
Chaque règle est donc rangée sous une exigence de Raton, d'où vient la sévérité : un constat par
exigence, une preuve par conteneur ou par fichier.

Un objet du chart n'existe pas dans le dépôt : sa preuve est le modèle et ce qui y était
attendu, sauf si le réglage en cause s'y lit tel quel.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml

import dockerfiles
import rendu_helm
from convertisseur_trivy import _Lecteur, _masquer
from dependances_modele import MASQUE
from rapport_kubernetes import NOM_SECRET, absence, constat, preuve_des_lignes, rapport, valeurs_secretes
from raton_formats import ErreurFormat
from rendu_helm import Objet, Rendu, designer, nom_lisible, table

# Types que Trivy examine et que l'application peut avoir : l'absence de l'un d'eux dans sa
# réponse est un échec. Les autres sont signalés par les règles de Raton.
EXAMINES = {
    "Pod", "Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "ReplicationController", "Job", "CronJob", "Service", "Ingress",
    "ConfigMap", "Role", "RoleBinding", "ClusterRole", "ClusterRoleBinding",
}


@dataclass(frozen=True)
class Exigence:
    severite: str
    titre: str
    description: str
    attendus: dict[str, str]  # règle de Trivy → ce qui était attendu
    categorie: str = "deploiement"
    cwe: str | None = None


_SECCOMP, _CAPACITES, _HOSTPATH = "`seccompProfile.type: RuntimeDefault`", "`capabilities.drop: [ALL]`", "aucun volume `hostPath`"
EXIGENCES = {
    "trivy:conteneur-isole": Exigence("haute", "Conteneur mal isolé du cluster", (
        "Un pod n'applique pas le profil « restricted » de Kubernetes, ou une image tourne en root. Si l'application est attaquée, "
        "l'attaquant peut obtenir des droits dans le conteneur, puis sur la machine que partagent les autres applications. "
        "Compléter le securityContext des conteneurs cités, et finir le Dockerfile par un USER autre que root."), {
            "KSV-0001": "`allowPrivilegeEscalation: false`", "KSV-0003": _CAPACITES, "KSV-0004": _CAPACITES, "KSV-0106": _CAPACITES,
            "KSV-0005": "pas de capacité `SYS_ADMIN`", "KSV-0119": "pas de capacité `NET_RAW`", "KSV-0120": "pas de capacité `SYS_MODULE`",
            "KSV-0006": "aucun accès à `docker.sock`", "KSV-0008": "`hostIPC: false`", "KSV-0009": "`hostNetwork: false`", "KSV-0010": "`hostPID: false`",
            "KSV-0012": "`runAsNonRoot: true`", "KSV-0105": "`runAsUser` autre que 0", "KSV-0017": "`privileged: false`",
            "KSV-0023": _HOSTPATH, "KSV-0121": _HOSTPATH, "KSV-0024": "aucun `hostPort`", "KSV-0025": "aucun `seLinuxOptions` particulier",
            "KSV-0026": "aucun `sysctls` dangereux", "KSV-0027": "`procMount` par défaut", "KSV-0028": "volumes d'un type admis par le profil « restricted »",
            "KSV-0030": _SECCOMP, "KSV-0104": _SECCOMP, "KSV-0103": "`hostProcess: false`", "DS-0002": "`USER` autre que root"}),
    "trivy:droits-larges": Exigence("haute", "Droits trop larges sur l'API du cluster", (
        "Un rôle donne à l'application le droit de lire des secrets, de modifier des objets du cluster ou de se donner d'autres droits. "
        "Une application en a rarement besoin : retirer le droit, ou le limiter aux objets nommés dont elle se sert."), {
            "KSV-0041": "aucun droit sur les secrets du cluster", "KSV-0113": "aucun droit sur les secrets du namespace",
            "KSV-0042": "aucun droit d'effacer des journaux", "KSV-0043": "aucun droit de se faire passer pour un autre compte",
            "KSV-0044": "ni droit ni ressource « * »", "KSV-0045": "des droits nommés, pas « * »", "KSV-0046": "des ressources nommées, pas « * »",
            "KSV-0112": "des ressources nommées, pas « * »", "KSV-0047": "aucun accès à `nodes/proxy`", "KSV-0048": "aucun droit de créer ou de modifier des pods",
            "KSV-0049": "aucun droit de modifier des ConfigMaps", "KSV-0050": "aucun droit de modifier des rôles",
            "KSV-0051": "aucun droit de lier des rôles", "KSV-0052": "aucun droit de lier des rôles du cluster", "KSV-0053": "aucun accès à `pods/exec`",
            "KSV-0054": "aucun accès à `pods/attach`", "KSV-0055": "aucun droit d'ajouter des comptes à une liaison", "KSV-0056": "aucun droit sur le réseau du cluster",
            "KSV-0111": "aucun lien vers un rôle d'administration", "KSV-0114": "aucun droit sur les webhooks d'admission", "KSV-0115": "aucun droit sur `aws-auth`",
            "KSV-0122": "aucun lien vers le compte anonyme", "KSV-0123": "aucun lien vers `system:masters`", "KSV-01011": "aucun lien vers tous les comptes du cluster"}),
    "trivy:exposition": Exigence("haute", "Service lié à une adresse extérieure", (
        "Le Service reçoit ou renvoie du trafic par une adresse que ni l'entrée du cluster ni les politiques réseau ne contrôlent. "
        "Retirer externalIPs et externalName : une application se publie par un Ingress ou une HTTPRoute."), {
            "KSV-0108": "ni `externalIPs` ni `externalName`"}),
    "trivy:secret-en-clair": Exigence("haute", "Secret en clair dans l'image ou dans une ConfigMap", (
        "Quiconque peut lire l'image ou la ConfigMap lit aussi ce secret, même effacé par une instruction suivante. Le tenir pour connu "
        "et le changer. L'application le recevra par un objet Secret, et la construction de l'image par RUN --mount=type=secret."), {
            "DS-0031": "aucun secret dans l'image", "KSV-0109": "aucun secret en clair", "KSV-01010": "aucun secret en clair"}, "secret_expose", "CWE-798"),
    "trivy:ressources-absentes": Exigence("moyenne", "Conteneur sans demande ou sans plafond de ressources", (
        "Un conteneur sans plafond peut prendre la mémoire des autres applications ; sans demande, Kubernetes peut le placer sur une machine déjà pleine. "
        "Donner requests et limits, pour le processeur et la mémoire, à chaque conteneur, même s'il ne sert qu'au démarrage."), {
            "KSV-0011": "`limits.cpu`", "KSV-0015": "`requests.cpu`", "KSV-0016": "`requests.memory`", "KSV-0018": "`limits.memory`"}),
    "trivy:bonnes-pratiques": Exigence("basse", "Bonnes pratiques non suivies dans le Dockerfile ou le chart", (
        "Ces réglages ne mettent pas le cluster en danger à eux seuls, mais ils limitent ce qu'un attaquant peut faire ou évitent une panne."), {
            "KSV-0002": "`appArmorProfile.type: RuntimeDefault`", "KSV-0007": "aucun `hostAliases`", "KSV-0014": "`readOnlyRootFilesystem: true`",
            "KSV-0020": "`runAsUser` au-dessus de 10000", "KSV-0021": "`runAsGroup` au-dessus de 10000", "KSV-0036": "`automountServiceAccountToken: false`",
            "KSV-0102": "pas de Tiller", "KSV-0107": "un `apiVersion` à jour", "KSV-0116": "aucun groupe 0", "KSV-0117": "`containerPort` à partir de 1024",
            "DS-0004": "aucun `EXPOSE 22`", "DS-0017": "mise à jour et installation dans le même `RUN`",
            "DS-0030": "`WORKDIR` hors des dossiers du système"}),
}
INCONNUE = "trivy:regle-inconnue"
_INCONNUE = Exigence("basse", "Réglage signalé par une règle de Trivy que Raton ne connaît pas", (
    "Une mise à jour de Trivy a apporté cette règle. L'équipe DevOps doit la ranger sous une exigence de Raton, ou l'écarter."), {})

_IMAGES, _OBJETS, _HADOLINT = ("images vérifiées par Raton", "objets et namespace vérifiés par Raton", "vérifié par hadolint, ou sans effet sur la sécurité")
ECARTEES = {
    **dict.fromkeys(("KSV-0013", "KSV-0032", "KSV-0033", "KSV-0034", "KSV-0035", "KSV-0125", "DS-0001"), _IMAGES),
    **dict.fromkeys(("KSV-0037", "KSV-0038", "KSV-0039", "KSV-0040", "KSV-0110", "KSV-0124"), _OBJETS),
    "KSV-0022": "couverte par KSV-0106, qui admet NET_BIND_SERVICE comme Kubernetes",
    "KSV-0118": "securityContext absent : chaque réglage qui manque a déjà sa règle",
    **dict.fromkeys((f"DS-{n:04d}" for n in (*range(5, 17), *range(19, 26), 27, 29)), _HADOLINT),
    "DS-0026": "Kubernetes n'utilise pas HEALTHCHECK",
}


def ecartee(regle: str) -> str | None:
    """Raison pour laquelle Raton laisse cette règle de côté ; None s'il la retient."""
    return "nœuds du cluster, hors de l'application" if regle.startswith("KCV-") else ECARTEES.get(regle)


# --- Fichiers donnés à Trivy -----------------------------------------------------------


@dataclass(frozen=True)
class Composition:
    """Fichiers donnés à Trivy, sous des noms choisis par Raton, et leur origine."""
    dossier: Path
    dockerfiles: dict[str, str]
    objets: dict[str, Objet]


class _Ecrivain(yaml.SafeDumper):
    """Tout texte est entre guillemets : aucun ne sera relu comme un booléen ou un nombre."""

    def ignore_aliases(self, data):
        return True


_Ecrivain.add_representer(str, lambda e, s: e.represent_scalar("tag:yaml.org,2002:str", s, style='"'))


def _sans_nul(valeur):
    """L'objet sans ses clés sans valeur : Kubernetes n'y voit aucun réglage, Trivy en verrait un."""
    if isinstance(valeur, dict):
        return {k: _sans_nul(v) for k, v in valeur.items() if v is not None}
    return [_sans_nul(v) for v in valeur] if isinstance(valeur, list) else valeur


def composer(depot: Path, fichiers: Sequence[str], rendu: Rendu | None, dossier: Path) -> Composition:
    """Écrit dans `dossier` une copie des Dockerfiles et un fichier par objet du chart, sans les
    demandes d'ignorer. Un document qui n'est pas un objet Kubernetes n'y entre pas : Raton le signale."""
    def ecrire(relatif, texte):
        (dossier / relatif).parent.mkdir(parents=True, exist_ok=True)
        (dossier / relatif).write_text(dockerfiles.neutraliser(texte), encoding="utf-8")
        return relatif

    dossier.mkdir(parents=True, exist_ok=True)
    copies = {ecrire(f"dockerfiles/{n}/Dockerfile", dockerfiles.lire_texte(depot, f)): f for n, f in enumerate(fichiers)}
    complets = [o for o in (rendu.objets if rendu else ()) if isinstance(o.doc.get("apiVersion"), str) and isinstance(o.doc.get("kind"), str)
                and isinstance(o.doc.get("metadata"), dict)]
    objets = {ecrire(f"objets/{n}.yaml", yaml.dump(_sans_nul(o.doc), Dumper=_Ecrivain, sort_keys=False, allow_unicode=True, width=1_000_000)): o
              for n, o in enumerate(complets)}
    return Composition(dossier, copies, objets)


def _resultats(sortie):
    """Entrées de la sortie de Trivy, vérifiées."""
    resultats = sortie.get("Results", [])
    if not isinstance(resultats, list) or not all(isinstance(r, dict) and isinstance(r.get("Target"), str) for r in resultats):
        raise ErreurFormat("sortie de Trivy inattendue : Results")
    for r in resultats:
        alertes = r.get("Misconfigurations", [])
        if not isinstance(alertes, list) or not all(isinstance(a, dict) and isinstance(a.get("ID"), str) for a in alertes):
            raise ErreurFormat("sortie de Trivy inattendue : Misconfigurations")
    return resultats


def manquants(sortie: dict, composition: Composition) -> list[str]:
    """Dockerfiles et objets que Trivy n'a pas examinés, sous leur nom d'origine."""
    vus = {r["Target"] for r in _resultats(sortie)}
    return [f for c, f in composition.dockerfiles.items() if c not in vus] + [
        designer(o) for c, o in composition.objets.items() if c not in vus and o.doc["kind"] in EXAMINES]


def brut_trivy_config(sortie: dict) -> dict:
    """Sortie de Trivy sans ce qui recopie les fichiers : extraits et messages, qui peuvent citer un secret."""
    def alleger(valeur):
        if isinstance(valeur, dict):
            return {k: alleger(v) for k, v in valeur.items() if k not in ("Code", "RenderedCause", "Occurrences", "Message")}
        return [alleger(v) for v in valeur] if isinstance(valeur, list) else valeur
    return _masquer(alleger(sortie))


# --- Secrets : nom et valeur -------------------------------------------------------------

_NOM_CLE = re.compile(r"(?i)(?:^|[_-])key(?:$|[_-])")
_NOM_ANNEXE = re.compile(r"(?i)(?:name|nom|file|fichier|path|chemin|dir|url|uri|endpoint|type|algorithm|algo|header|length|size|issuer|audience|scope|scopes)$")
_VALEUR_ANODINE = re.compile(r"(?i)(?:true|false|yes|no|on|off|null|none|[\d.]{1,5}[smhd]?|/[\w./-]*|[a-z][a-z0-9+.-]*://[^@\s]*|"
                             r"\{\{.*|\$\(.*|\$\{(?!\w+(?::?[-=]|:)[^}$+?=-]).*)$")  # une référence, sauf si elle donne une valeur par défaut


def secret_plausible(nom: str, valeur: str | None) -> bool:
    """Trivy s'alarme du seul nom : TOKEN_URL ou TOKEN_EXPIRE_MINUTES ne sont pas des secrets.
    `valeur` vaut None pour un ARG sans valeur, donnée à la construction."""
    if _NOM_ANNEXE.search(nom):
        return False
    if valeur is None:
        return bool(NOM_SECRET.search(nom))
    valeur = valeur.strip().strip("'\"").strip()
    if not valeur or _VALEUR_ANODINE.match(valeur):
        return False
    return bool(NOM_SECRET.search(nom) or _NOM_CLE.search(nom) and len(valeur) >= 16 and re.search(r"\d", valeur) and re.search(r"[a-zA-Z]", valeur))


_AFFECTATION = re.compile(r"(?<![\w.-])(?<!\$\{)([\w.-]+)[\"']?\s*[:=]\s*")
_VALEUR = re.compile(r"\"[^\"]{0,200}|'[^']{0,200}|[^\s,;&}\])\"']{0,200}")


def _affectations(ligne):
    """(nom, valeur) de ce que donne une ligne : YAML, JSON, export, option d'une commande ou adresse."""
    commentaire = ligne.lstrip().startswith(("#", "//", ";"))
    for m in _AFFECTATION.finditer(ligne):
        valeur = _VALEUR.match(ligne, m.end())
        phrase = commentaire and ligne[valeur.end():].strip(" \t\"'")  # « # password: voir l'équipe »
        yield m[1].strip("-."), "" if phrase else valeur[0].strip("\"'")


def _citee(texte):
    """Une clé, telle que Trivy l'écrit entre guillemets."""
    try:
        return json.loads(texte).strip()
    except ValueError:
        return texte[1:-1].strip()


def _cles_secretes(doc, message):
    """Noms, dans une ConfigMap, dont la valeur peut être un secret, parmi ce que Trivy a cité : une
    clé, ou le début d'une ligne jusqu'à « : » ou « = ». None si rien de ce qu'il cite ne s'y retrouve."""
    _, _, liste = message.partition(" value(s) '")
    citees = {_citee(c) for c in re.findall(r'"(?:\\.|[^"\\])*"', liste)}
    couples = []
    for cle, valeur in table(doc.get("data")).items():
        valeur = "" if valeur is None else str(valeur).lower() if isinstance(valeur, bool) else str(valeur)
        if cle.strip() in citees:
            couples.append((cle, valeur))
        for ligne in valeur.splitlines():
            if citees & {ligne.partition(":")[0].strip(), ligne.partition("=")[0].strip(), re.split("[:=]", ligne, maxsplit=1)[0].strip()}:
                couples += _affectations(ligne)
    return list(dict.fromkeys(c for c, v in couples if secret_plausible(c, v))) if couples else None


# --- Preuves ---------------------------------------------------------------------------------

_VRAI = r"[\"']?\s*:\s*[\"']?(?:true|yes|on|y)\b"
# Réglages qui se lisent tels quels dans le modèle : c'est cette ligne qu'il faut montrer.
_DANGEREUX = {regle: re.compile(motif, re.I) for regle, motif in {
    "KSV-0001": r"\ballowPrivilegeEscalation" + _VRAI, "KSV-0008": r"\bhostIPC" + _VRAI, "KSV-0009": r"\bhostNetwork" + _VRAI,
    "KSV-0010": r"\bhostPID" + _VRAI, "KSV-0017": r"\bprivileged" + _VRAI, "KSV-0103": r"\bhostProcess" + _VRAI,
    "KSV-0105": r"\brunAsUser[\"']?\s*:\s*[\"']?0\b", "KSV-0006": r"docker\.sock\b", "KSV-0023": r"\bhostPath\b[\"']?\s*:", "KSV-0121": r"\bhostPath\b[\"']?\s*:",
    "KSV-0024": r"\bhostPort\b[\"']?\s*:", "KSV-0104": r"\bUnconfined\b", "KSV-0027": r"\bprocMount\b[\"']?\s*:", "KSV-0005": r"\bSYS_ADMIN\b",
    "KSV-0119": r"\bNET_RAW\b", "KSV-0120": r"\bSYS_MODULE\b", "KSV-0108": r"\bexternal(?:IPs|Name)\b", "KSV-0111": r"\bcluster-admin\b",
    "KSV-0122": r"\bsystem:anonymous\b", "KSV-0123": r"\bsystem:masters\b",
}.items()}


def _champ(noeud, *cles):
    """Nœud YAML au bout de ce chemin de clés, ou None."""
    for cle in cles:
        noeud = next((v for k, v in noeud.value if k.value == cle), None) if isinstance(noeud, yaml.MappingNode) else None
    return noeud


def _spec_du_pod(doc):
    """Chemin de la description du pod dans l'objet."""
    return {"Pod": ("spec",), "CronJob": ("spec", "jobTemplate", "spec", "template", "spec")}.get(doc["kind"], ("spec", "template", "spec"))


class _Objets:
    """Retrouve, dans l'objet que Raton a écrit, le conteneur que Trivy désigne par ses lignes."""

    def __init__(self, composition):
        self.composition, self.cache = composition, {}

    def _conteneurs(self, cible):
        if cible not in self.cache:
            doc, res = self.composition.objets[cible].doc, []
            racine = yaml.compose((self.composition.dossier / cible).read_text(encoding="utf-8"), Loader=yaml.SafeLoader)
            spec = doc
            for cle in _spec_du_pod(doc):
                spec = table(spec.get(cle))
            for champ in ("initContainers", "containers"):
                noeuds = _champ(racine, *_spec_du_pod(doc), champ)
                if isinstance(noeuds, yaml.SequenceNode):
                    res += [(n.start_mark.line + 1, max(n.end_mark.line, n.start_mark.line + 1), table(c)) for n, c in zip(noeuds.value, spec[champ])]
            self.cache[cible] = (spec, res)
        return self.cache[cible]

    def situer(self, cible, ligne):
        """(description du pod, conteneur désigné ou None)."""
        spec, conteneurs = self._conteneurs(cible)
        return spec, next((c for debut, fin, c in conteneurs if isinstance(ligne, int) and debut <= ligne <= fin), None)


def _seccomp(spec, conteneur):
    """Profil seccomp du conteneur : le sien, sinon celui du pod."""
    for source in (conteneur or {}, spec):
        if isinstance(type_ := table(table(source.get("securityContext")).get("seccompProfile")).get("type"), str):
            return type_
    return ""


def _ligne_du_modele(regle, objet, textes, lecteur, connus):
    """Preuve par la ligne du modèle de l'objet, sinon de values.yaml, si le réglage dangereux ne
    s'y trouve qu'une fois. Dans un autre modèle, il concernerait un autre objet."""
    motif = _DANGEREUX.get(regle)
    if not motif:
        return None
    trouves = [(fichier, n) for fichier, texte in textes.items() for n, ligne in enumerate(texte.splitlines(), 1)
               if (m := motif.search(ligne)) and "#" not in ligne[:m.start()]]
    candidats = [t for t in trouves if t[0] == objet.modele] or [t for t in trouves if Path(t[0]).name == rendu_helm.VALEURS]
    return preuve_des_lignes(lecteur, *candidats[0], connus=connus) if len(candidats) == 1 else None


# --- Constats ----------------------------------------------------------------------------------


@dataclass
class _Alerte:
    exigence: str
    attendu: str
    regle: str
    message: str
    debut: int | None
    fin: int | None


def _alertes(resultat):
    """Alertes retenues d'un fichier, rangées sous leur exigence."""
    for a in resultat.get("Misconfigurations", []):
        regle, message = a["ID"], str(a.get("Message", ""))
        if a.get("Status", "FAIL") != "FAIL" or ecartee(regle):
            continue
        cause = table(a.get("CauseMetadata"))
        exigence = next((nom for nom, e in EXIGENCES.items() if regle in e.attendus), INCONNUE)
        attendu = EXIGENCES[exigence].attendus[regle] if exigence in EXIGENCES else f"{nom_lisible(regle, 30)} : {nom_lisible(a.get('Title', ''), 100)}"
        if regle == "KSV-0106" and "not add" in message:
            attendu = "`capabilities.add` : NET_BIND_SERVICE au plus"
        yield _Alerte(exigence, attendu, regle, message, cause.get("StartLine"), cause.get("EndLine"))


def _preuves_d_un_objet(resultat, objets, rendu, lecteur, connus):
    """(exigence, preuve) des alertes d'un objet du chart, réunies par conteneur."""
    cible = resultat["Target"]
    objet = objets.composition.objets[cible]
    groupes, res = {}, []
    for a in _alertes(resultat):
        spec, conteneur = objets.situer(cible, a.debut)
        lieu = designer(objet) + (f", conteneur {nom_lisible(conteneur.get('name'), 40)}" if conteneur is not None else "")
        attendu = a.attendu
        contexte = table(table(conteneur).get("securityContext"))
        explicite = True
        if a.regle in ("KSV-0030", "KSV-0104"):
            profil = _seccomp(spec, conteneur)
            if profil in ("RuntimeDefault", "Localhost"):
                continue  # réglé sur le pod, ce que Trivy ne lit pas toujours
            explicite = profil.lower() == "unconfined"
        elif a.regle == "KSV-0001":
            explicite = contexte.get("allowPrivilegeEscalation") is True
        elif a.exigence == "trivy:secret-en-clair":
            cles = _cles_secretes(objet.doc, a.message)
            if cles == []:
                continue
            lieu += f" : {nom_lisible(', '.join(cles), 80)}" if cles else ""
        if explicite and (preuve := _ligne_du_modele(a.regle, objet, rendu.textes, lecteur, connus)):
            res.append((a.exigence, preuve))
        else:
            groupes.setdefault((a.exigence, lieu), {})[attendu] = None
    return res + [(exigence, absence(list(attendus), lieu, objet.modele)) for (exigence, lieu), attendus in groupes.items()]


_NOM_CITE = re.compile(r'secret env "([^"]+)"')


def _preuves_d_un_dockerfile(resultat, fichier, lecteur, connus):
    """(exigence, preuve) des alertes d'un Dockerfile."""
    try:
        instructions = dockerfiles.lire(lecteur.depot, fichier).instructions
    except dockerfiles.ErreurDockerfile:
        instructions = ()
    valeurs = {(i.ligne, nom): valeur for i in instructions if i.nom in ("ARG", "ENV") for nom, valeur in dockerfiles.affectations(i)}
    connus = [*connus, *valeurs_secretes(instructions)]
    absents, res = {}, []
    for a in _alertes(resultat):
        preuve = None
        if a.regle != "DS-0031":
            preuve = preuve_des_lignes(lecteur, fichier, a.debut, a.fin, connus)
        else:
            nomme = _NOM_CITE.search(a.message)
            cle = (a.debut, nomme[1]) if nomme else None
            if cle in valeurs and not secret_plausible(cle[1], valeurs[cle]):
                continue
            if valeurs.get(cle):
                preuve = preuve_des_lignes(lecteur, fichier, a.debut, a.fin, connus, (cle[1], valeurs[cle]))
                preuve = preuve if preuve and MASQUE in preuve["extrait"] else None
            if not preuve:
                detail = f"{nom_lisible(nomme[1], 60)}, " if nomme else ""
                a.attendu += f" ({detail}ligne {a.debut})" if a.debut else ""
        if preuve:
            res.append((a.exigence, preuve))
        else:
            absents.setdefault(a.exigence, {})[a.attendu] = None
    return res + [(exigence, absence(list(attendus), None, fichier)) for exigence, attendus in absents.items()]


def _constat(regle, preuves):
    e = EXIGENCES.get(regle, _INCONNUE)
    return constat(regle, e.categorie, e.severite, e.titre, e.description, preuves, e.cwe)


def rapport_trivy_config(depot: Path, commit: str, version: str, sortie: dict, composition: Composition, rendu: Rendu | None,
                         ignores: Sequence[tuple[str, str]] = (), supplementaires: Sequence[dict] = (), connus: Collection[str] = (),
                         date: str | None = None) -> dict:
    """Rapport `raton/rapport/v0` depuis la sortie JSON de `trivy config` sur les fichiers composés.
    `ignores` : (élément, motif) de ce qui n'a pas été donné à Trivy ; `supplementaires` : constats
    ajoutés à la fin ; `connus` : secrets trouvés par ailleurs, à ne pas citer."""
    objets, lecteur = _Objets(composition), _Lecteur(depot)
    par_exigence: dict[str, list] = {nom: [] for nom in (*EXIGENCES, INCONNUE)}
    for r in _resultats(sortie):
        if r["Target"] in composition.objets:
            trouvees = _preuves_d_un_objet(r, objets, rendu, lecteur, connus)
        elif r["Target"] in composition.dockerfiles:
            trouvees = _preuves_d_un_dockerfile(r, composition.dockerfiles[r["Target"]], lecteur, connus)
        else:
            continue
        for exigence, preuve in trouvees:
            par_exigence[exigence].append(preuve)
    trouves = [c for nom, preuves in par_exigence.items() if (c := _constat(nom, preuves))] + [dict(c) for c in supplementaires]
    verifie = list(composition.dockerfiles.values()) or ([] if rendu else ["aucun Dockerfile ni chart dans le dépôt"])
    non_verifie = [*ignores, *(rendu_helm.non_verifies(rendu) if rendu else ()),
                   ("contenu des images", "ni l'image de base ni l'image construite ne sont analysées")]
    return rapport(("trivy", version), commit, "T", trouves, verifie, non_verifie, rendu, date)
