"""Carnet d'un relecteur : le poste que `serveur_mcp.py` sert à l'aveugle et à l'informé.

Le modèle lit le dépôt par la vue bornée et note ses éléments un par un. Chacun est vérifié à
l'arrivée : une preuve introuvable est refusée tout de suite, et le modèle peut se corriger. Le
carnet est écrit sur le disque après chaque appel : opencode relance le serveur à chaque reprise.

Le rapport vient du carnet, pas du modèle : le périmètre est ce que la vue a montré.
"""

from __future__ import annotations

import collections
import ipaddress
import json
import re
import unicodedata
from collections.abc import Callable
from pathlib import Path

from jsonschema import Draft202012Validator

import constats
import flux
from lecture import Refus, Vue, visible
from masquage import masquer
from raton_formats import conforme, definition, maintenant
from serveur_mcp import ecrire_etat, lire_etat

ROLES = {"aveugle": ("revue_aveugle", "relecteur-aveugle"), "informe": ("revue_informee", "relecteur-informe")}
PAR_LES_OUTILS = ("dependance_vulnerable", "version_non_epinglee", "licence", "deploiement")
PAR_LE_DOSSIER = (
    "flux_non_declare", "donnees_non_declarees", "fonction_non_decrite", "exclusion_violee", "declaration_non_realisee", "dossier_inexact", "dossier_incomplet",
)
SANS_CODE = ("declaration_non_realisee", "dossier_incomplet")  # ce qui manque ne se cite pas dans le code
NUMERO_MAX = 99
PREFIXES = {"constat": "K", "composant": "C", "stockage": "S", "service": "T", "flux": "R", "fonction": "F"}
MONTRES = 20  # fichiers nommés dans une réponse
LISTES = {"non_lus": 50, "ecartes": 30, "coupees": 10}  # entrées détaillées dans le périmètre
LANGAGES = {
    "py": "python", "js": "javascript", "mjs": "javascript", "cjs": "javascript", "jsx": "javascript", "ts": "typescript", "tsx": "typescript",
    "java": "java", "kt": "kotlin", "go": "go", "rs": "rust", "rb": "ruby", "php": "php", "cs": "csharp", "c": "c", "cpp": "cpp", "cc": "cpp",
    "scala": "scala", "swift": "swift", "sh": "shell", "ps1": "powershell", "pl": "perl", "r": "r", "lua": "lua", "ex": "elixir", "sql": "sql",
}


# --- Outils offerts au modèle --------------------------------------------------


def champ_texte(description):
    return {"type": "string", "minLength": 1, "description": description}


def _choix(ref, description, sans=()):
    return {"type": "string", "enum": [v for v in definition(ref)["enum"] if v not in sans], "description": description}


def _technique(chemin, description):
    return _choix(f"urn:raton:schema:technique:v0#/properties/{chemin}", description)


def outil_mcp(nom, description, proprietes=None, facultatifs=()):
    proprietes = proprietes or {}
    return {"name": nom, "description": description, "inputSchema": {
        "type": "object", "properties": proprietes, "required": [p for p in proprietes if p not in facultatifs], "additionalProperties": False}}


def _preuves(maximum, minimum=1):
    return {
        "type": "array", "minItems": minimum, "maxItems": maximum,
        "description": "Lignes de code que tu as lues et qui le montrent.",
        "items": {
            "type": "object", "additionalProperties": False, "required": ["fichier", "debut", "fin", "extrait"],
            "properties": {
                "fichier": champ_texte("Nom exact du fichier, comme dans la liste."),
                "debut": {"type": "integer", "description": "Première ligne."},
                "fin": {"type": "integer", "description": "Dernière ligne."},
                "extrait": champ_texte("Copie exacte de ces lignes, ou d'une partie. Remplace la valeur d'un secret par ***."),
            },
        },
    }


def _outils(role) -> list[dict]:
    aveugle = role == "aveugle"
    constat, technique = "urn:raton:schema:constat:v0#/$defs", "urn:raton:schema:technique:v0#"
    champs = {
        "categorie": _choix(f"{constat}/categorie", "Catégorie la plus précise.", PAR_LES_OUTILS + (PAR_LE_DOSSIER if aveugle else ())),
        "severite": _choix(f"{constat}/champs/properties/severite", "Gravité, dans le contexte de l'application."),
        "confiance": _choix(f"{constat}/champs/properties/confiance", "elevee : la preuve suffit ; moyenne : probable ; faible : soupçon."),
        "titre": champ_texte("Le problème en une phrase courte, en français."),
        "description": champ_texte("Ce que fait le code, pourquoi c'est un problème et ce qui le montre. 2000 caractères au plus."),
        "preuves": _preuves(10, 1 if aveugle else 0),
        "cwe": champ_texte("Classe de faiblesse si tu la connais, par exemple CWE-89."),
    }
    if not aveugle:
        champs["elements"] = {"type": "array", "maxItems": 10, "items": {"type": "string"}, "description": "Éléments du dossier concernés, par exemple X01 ou E02."}
    outils = [
        outil_mcp("lister", "Liste les fichiers du dépôt relu.", {"debut": {"type": "integer", "description": "Rang du premier fichier voulu ; 1 par défaut."}}, ("debut",)),
        outil_mcp("lire", "Lit un fichier, 300 lignes à la fois.", {
            "fichier": champ_texte("Nom exact du fichier, comme dans la liste."), "debut": {"type": "integer", "description": "Première ligne voulue ; 1 par défaut."}}, ("debut",)),
        outil_mcp("chercher", "Cherche un texte exact, sans tenir compte des majuscules, dans tous les fichiers à lire.", {"texte": champ_texte("Texte cherché, pas une expression régulière.")}),
        outil_mcp("signaler", "Note un problème. Un seul par appel, avec les lignes qui le prouvent.", champs, ("cwe", "elements")),
        outil_mcp("retirer", "Retire un élément que tu as noté par erreur.", {"id": champ_texte("Son identifiant, par exemple K02.")}),
    ]
    if aveugle:
        commun = {"preuves": _preuves(5)}
        outils += [
            outil_mcp("decrire_composant", "Décrit un programme que l'application fait tourner : site, API, worker, tâche planifiée.", {
                "nom": champ_texte("Nom court en minuscules, chiffres et tirets, par exemple api."), "libelle": champ_texte("Ce que c'est."),
                "role": _technique("composants/items/properties/role", "Son rôle."), "technologie": champ_texte("Langage et framework, par exemple python / fastapi."),
                "expose": _technique("composants/items/properties/expose", "D'où il est joignable. externe : depuis Internet ou chez un partenaire ; interne : réseau de l'entreprise ; aucune : par personne."),
                **commun}),
            outil_mcp("decrire_stockage", "Décrit un endroit où l'application garde des données : base, cache, fichiers, file de messages.", {
                "type": _technique("stockages/items/properties/type", "Son type."), "technologie": champ_texte("Par exemple postgresql."),
                "nom": champ_texte("Seulement s'il est déployé avec l'application : nom court en minuscules, par exemple postgres."), **commun}, ("nom",)),
            outil_mcp("decrire_service", "Décrit un service extérieur que le code appelle : API, SDK, télémétrie, remontée d'erreurs, IA.", {
                "libelle": champ_texte("Son nom."), "usage": champ_texte("À quoi il sert."), "donnees": champ_texte("Ce que le code lui envoie, en clair ; « rien » s'il ne reçoit aucune donnée."), **commun}),
            outil_mcp("decrire_flux", "Décrit une connexion réseau que l'application ouvre ou reçoit. Décris d'abord les éléments qu'elle relie.", {
                "de": champ_texte(f"Qui ouvre la connexion : C01, T01, ou {', '.join(sorted(flux.SEULEMENT_ORIGINE))}."),
                "vers": champ_texte(f"Qui la reçoit : C01, S01, T01, ou {', '.join(p for p in flux.PLATEFORME if p not in flux.SEULEMENT_ORIGINE)}."),
                "port": {"type": "integer", "minimum": 1, "maximum": 65535, "description": "Port de destination."},
                "protocole": _choix("urn:raton:schema:flux:v0#/properties/flux/items/properties/protocole", "Protocole."),
                "motif": champ_texte("À quoi elle sert."), "hote": champ_texte("Adresse écrite dans le code, par exemple api.exemple.com, ou adresse IP."),
                "variable": champ_texte("Variable de configuration qui porte l'adresse, par exemple DATABASE_URL."), **commun}, ("hote", "variable")),
            outil_mcp("decrire_fonction", "Décrit une chose que l'application sait faire, vue par ses utilisateurs ou par son exploitant.", {
                "libelle": champ_texte("Ce qu'elle fait, en une phrase courte."), "declencheur": champ_texte("Ce qui la lance : une page, un horaire, un message."), **commun}, ("declencheur",)),
            outil_mcp("decrire_authentification", "Décrit comment les utilisateurs se connectent. Un nouvel appel remplace le précédent.", {
                "mecanisme": _technique("authentification/properties/mecanisme", "Mécanisme."),
                "protocole": _technique("authentification/properties/protocole", "Protocole du SSO."),
                "roles": {"type": "array", "maxItems": 30, "items": {"type": "string", "minLength": 1}, "description": "Noms des rôles, tels que le code les écrit."}, **commun}, ("protocole", "roles")),
        ]
    return outils + [
        outil_mcp("bilan", "Rappelle ce que tu as noté et les fichiers qui restent à lire."),
        outil_mcp("terminer", "Termine la passe, une fois tous les fichiers lus et tout noté."),
    ]


# --- Arguments -------------------------------------------------------------------


def _convertir(valeur, schema):
    """Des modèles écrivent un nombre ou une liste sous forme de texte."""
    if schema.get("type") == "integer" and isinstance(valeur, str) and re.fullmatch(r"\s*\d{1,9}\s*", valeur):
        return int(valeur)
    if schema.get("type") == "integer" and isinstance(valeur, float) and valeur.is_integer():
        return int(valeur)
    if schema.get("type") == "array":
        if isinstance(valeur, str):
            try:
                valeur = json.loads(valeur)
            except ValueError:
                pass
        if isinstance(valeur, dict) or (isinstance(valeur, str) and schema["items"].get("type") == "string"):
            valeur = [valeur]
        if isinstance(valeur, list):
            return [_convertir(v, schema["items"]) for v in valeur]
    if schema.get("type") == "object" and isinstance(valeur, dict):
        return {k: _convertir(v, schema["properties"][k]) for k, v in valeur.items() if k in schema["properties"]}
    return valeur


def lire_arguments(outil, recus) -> dict:
    schema = outil["inputSchema"]
    donnes = {k: v for k, v in recus.items() if v is not None and not (v == "" and k not in schema["required"])}
    donnes = _convertir(donnes, schema)
    manquants = [k for k in schema["required"] if k not in donnes]
    if manquants:
        raise Refus("argument manquant", f" : {', '.join(manquants)}")
    for erreur in Draft202012Validator(schema).iter_errors(donnes):
        champ = "/".join(str(p) for p in erreur.absolute_path)
        attendu = f"une de ces valeurs : {', '.join(erreur.validator_value)}" if erreur.validator == "enum" else {
            "type": f"type attendu, {erreur.validator_value}", "required": f"champs attendus, {', '.join(erreur.validator_value)}" if erreur.validator == "required" else "",
            "minItems": "il en faut au moins un", "maxItems": f"{erreur.validator_value} au plus", "minLength": "il est vide",
            "minimum": f"{erreur.validator_value} au moins", "maximum": f"{erreur.validator_value} au plus"}.get(erreur.validator, "valeur refusée")
        raise Refus("argument invalide", f" : {champ} ; {attendu}")
    return donnes


def court(texte: str, maximum: int = 200) -> str:
    """Texte du modèle, masqué, sur une ligne, à la longueur du format."""
    texte = visible(" ".join(masquer(texte).split())) or "(vide)"
    return texte if len(texte) <= maximum else texte[: maximum - 1] + "…"


def paragraphe(texte: str, maximum: int = 2000) -> str:
    texte = "\n".join(visible(ligne.rstrip()) for ligne in masquer(texte).strip().splitlines()) or "(vide)"
    return texte if len(texte) <= maximum else texte[: maximum - 1] + "…"


def cle(texte: str) -> str:
    sans_accent = "".join(c for c in unicodedata.normalize("NFKD", texte.casefold()) if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", sans_accent))


def _adresse(hote: str) -> dict:
    """Une URL, un nom ou une adresse IP recopiés du code, au format de la matrice de flux."""
    hote = hote.strip().strip("'\"").lower()
    try:
        return {"cidr": str(ipaddress.ip_network(hote, strict=False))}
    except ValueError:
        pass
    hote = re.sub(r"^[a-z][a-z0-9+.-]*://", "", hote)
    hote = re.split(r"[/?#]", hote, maxsplit=1)[0].rpartition("@")[2]
    hote = re.sub(r":\d+$", "", hote).strip("[]").rstrip(".")
    try:
        return {"cidr": str(ipaddress.ip_network(hote))}
    except ValueError:
        pass
    if not conforme("urn:raton:schema:flux:v0#/$defs/hote", hote):
        raise Refus("adresse inutilisable", " : hote attend un nom complet comme api.exemple.com ou une adresse IP ; sinon, laisse-le vide et donne variable")
    return {"hote": hote}


def pluriel(n, mot):
    return f"{n} {mot}" + ("s" if n > 1 else "")


# --- Carnet ----------------------------------------------------------------------


class Carnet:
    def __init__(self, ouvrir_vue: Callable[[dict], Vue], role: str, passe: Path, dossier: dict[str, dict] | None = None):
        self.role, self._passe = role, Path(passe)
        etat = lire_etat(self._passe / "etat.json")
        self.vue = ouvrir_vue(etat.get("lus") or {})
        self.termine: bool = etat.get("termine", False)
        self.elements: dict[str, list[dict]] = etat.get("elements") or {s: [] for s in PREFIXES}
        self.sources: dict[str, list[dict]] = etat.get("sources") or {}
        self._numeros: dict[str, int] = etat.get("numeros") or dict.fromkeys(PREFIXES, 0)
        self.authentification: dict | None = etat.get("authentification")
        self.refus = collections.Counter(etat.get("refus") or {})
        # Identifiant du dossier → fichier qui le porte.
        self._dossier = {i: f".raton/{nom}.yaml" for nom, doc in (dossier or {}).items() for i in constats._ids_du_fichier(doc)}
        self._outils = {o["name"]: o for o in _outils(role)}
        self._noter()

    @property
    def progres(self) -> int:
        """Ne fait que croître : lignes montrées, éléments notés, fin."""
        lues = sum(f - d + 1 for plages in self.vue.lus.values() for d, f in plages)
        return lues + sum(self._numeros.values()) + bool(self.authentification) + self.termine

    def _noter(self):
        ecrire_etat(self._passe / "etat.json", {
            "termine": self.termine, "progres": self.progres, "bilan": self.bilan(), "lus": self.vue.lus, "elements": self.elements, "sources": self.sources,
            "numeros": self._numeros, "authentification": self.authentification, "refus": dict(self.refus),
        })

    def _journal(self, **entree):
        """Jamais de contenu du dépôt ni de texte du modèle : le journal se relit et se partage."""
        with (self._passe / "journal.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"heure": maintenant(), **entree}, ensure_ascii=False) + "\n")

    # --- Poste ---

    def outils(self):
        return list(self._outils.values())

    def executer(self, nom, arguments):
        outil, entree = self._outils.get(nom), {}
        try:
            if self.termine:
                raise Refus("passe terminée", " : il n'y a plus rien à faire, arrête-toi")
            if outil is None:
                raise Refus("outil inconnu", f" : ceux de Raton sont {', '.join(f'raton_{n}' for n in self._outils)}")
            self._refuser_la_categorie(nom, arguments)
            donnes = lire_arguments(outil, arguments)
            texte = getattr(self, f"_{nom}")(**donnes)
            accepte = True
            if nom == "lire":
                entree = {"fichier": visible(donnes["fichier"]), "debut": donnes.get("debut", 1)}
        except Refus as refus:
            texte, accepte, entree = str(refus), False, {"raison": refus.raison}
            if nom == "signaler" or nom.startswith("decrire_"):
                if refus.raison not in ("déjà noté", "passe terminée", "outil inconnu"):
                    self.refus[refus.raison] += 1
        self._journal(outil=nom if outil else "inconnu", accepte=accepte, **entree)
        self._noter()
        return texte, accepte

    def _lister(self, debut=1):
        return self.vue.lister(debut)

    def _lire(self, fichier, debut=1):
        return self.vue.lire(fichier, debut)

    def _chercher(self, texte):
        return self.vue.chercher(texte)

    def _bilan(self):
        return self.bilan()

    # --- Éléments ---

    def _refuser_la_categorie(self, nom, arguments):
        categorie = arguments.get("categorie") if nom == "signaler" else None
        if categorie in PAR_LES_OUTILS:
            raise Refus("catégorie des outils", " : les dépendances, les licences et le déploiement sont vérifiés par des outils, ne les signale pas")
        if categorie in PAR_LE_DOSSIER and self.role == "aveugle":
            raise Refus("catégorie du dossier", " : tu relis sans le dossier de l'auteur ; décris ce que tu vois avec les outils raton_decrire_*, la comparaison se fait après toi")

    def _numero(self, section) -> str:
        if self._numeros[section] >= NUMERO_MAX:
            raise Refus("trop d'éléments", f" : {NUMERO_MAX} au plus de cette sorte ; regroupe ceux qui restent")
        return f"{PREFIXES[section]}{self._numeros[section] + 1:02}"

    def _ajouter(self, section, ident, element, preuves):
        self._numeros[section] += 1
        self.elements[section].append({"id": ident, **element})
        self.sources[ident] = preuves
        return f"{ident} noté."

    def _verifier_preuves(self, preuves, secret=False) -> list[dict]:
        verifiees = []
        for p in preuves:
            preuve = self.vue.preuve(p["fichier"], p["debut"], p["fin"], p["extrait"])
            masque = masquer(preuve["extrait"])
            if masque != preuve["extrait"] and len("".join(masque.replace(constats.MASQUE, "").split())) < constats.EXTRAIT_MIN:
                raise Refus("extrait trop court", " une fois le secret masqué : cite aussi le nom de la variable")
            if secret and constats.MASQUE not in masque:
                raise Refus("secret non masqué", " : remplace sa valeur par *** dans l'extrait, le titre et la description")
            preuve["extrait"] = masque
            if preuve not in verifiees:
                verifiees.append(preuve)
        return verifiees

    def _signaler(self, categorie, severite, confiance, titre, description, preuves, cwe=None, elements=()):
        inconnus = [e for e in elements if e not in self._dossier]
        if inconnus:
            raise Refus("élément du dossier inconnu", f" : {visible(', '.join(inconnus))[:100]}")
        if not preuves and not (elements and categorie in SANS_CODE):
            raise Refus("preuve absente", " : cite les lignes de code qui le montrent" + (
                "" if categorie not in SANS_CODE else ", ou au moins l'élément du dossier concerné"))
        verifiees = self._verifier_preuves(preuves, categorie == "secret_expose")
        verifiees += [{"type": "dossier", "fichier": self._dossier[e], "element": e} for e in dict.fromkeys(elements)]
        numero = re.search(r"\d{1,5}", cwe or "")
        constat = {"categorie": categorie, "severite": severite, "confiance": confiance, "titre": court(titre), "description": paragraphe(description),
                   **({"cwe": f"CWE-{numero.group()}"} if numero else {}), "preuves": verifiees}
        lieux = [{k: v for k, v in p.items() if k != "extrait"} for p in verifiees]
        for ancien in self.elements["constat"]:
            memes = [{k: v for k, v in p.items() if k != "extrait"} for p in ancien["preuves"]] == lieux
            if memes and ancien["categorie"] == categorie and ancien.get("cwe") == constat.get("cwe"):
                raise Refus("déjà noté", f" : {ancien['id']} a la même catégorie et les mêmes lignes ; retire-le pour le remplacer, ou donne un autre cwe si c'est un autre défaut")
        ident = self._numero("constat")
        constat = {"id": ident, **constat}
        if not conforme(constats.CONSTAT, constat):
            raise Refus("constat hors du format", " : vérifie chaque champ")
        self._numeros["constat"] += 1
        self.elements["constat"].append(constat)
        return f"{ident} noté."

    def _retirer(self, id):
        for section, liste in self.elements.items():
            for element in liste:
                if element["id"] != id:
                    continue
                flux_lies = [f["id"] for f in self.elements["flux"] if id in (*f["de"].values(), *f["vers"].values())]
                if flux_lies:
                    raise Refus("élément employé", f" : {id} figure dans {', '.join(flux_lies)}, à retirer d'abord")
                liste.remove(element)
                self.sources.pop(id, None)
                return f"{id} retiré."
        raise Refus("identifiant inconnu", f" : tu n'as pas noté de {visible(id)[:20]}")

    def _deja(self, section, memes, conseil):
        for ancien in self.elements[section]:
            if memes(ancien):
                raise Refus("déjà noté", f" : c'est {ancien['id']} ; {conseil}")

    @staticmethod
    def _nom(nom):
        if not conforme("urn:raton:schema:technique:v0#/$defs/nom_cluster", nom):
            raise Refus("nom invalide", " : nom attend des minuscules, des chiffres et des tirets, par exemple api ou worker-mail")
        return nom

    def _decrire_composant(self, nom, libelle, role, technologie, expose, preuves):
        self._nom_libre(self._nom(nom))
        return self._ajouter("composant", self._numero("composant"), {
            "nom": nom, "libelle": court(libelle), "role": role, "technologie": court(technologie), "expose": expose}, self._verifier_preuves(preuves))

    def _nom_libre(self, nom):
        for section in ("composant", "stockage"):
            self._deja(section, lambda e: e.get("nom") == nom, "donne un autre nom si c'est autre chose")

    def _decrire_stockage(self, type, technologie, preuves, nom=None):
        element = {**({"nom": self._nom(nom)} if nom else {}), "type": type, "technologie": court(technologie)}
        if nom:
            self._nom_libre(nom)
        self._deja("stockage", lambda e: (e["type"], cle(e["technologie"]), e.get("nom")) == (type, cle(element["technologie"]), nom),
                   "précise la technologie si c'en est un autre, par exemple « postgresql, archives »")
        return self._ajouter("stockage", self._numero("stockage"), element, self._verifier_preuves(preuves))

    def _decrire_service(self, libelle, usage, donnees, preuves):
        element = {"libelle": court(libelle), "usage": court(usage), "donnees": court(donnees)}
        self._deja("service", lambda e: cle(e["libelle"]) == cle(element["libelle"]), "précise le nom si c'en est un autre")
        return self._ajouter("service", self._numero("service"), element, self._verifier_preuves(preuves))

    def _decrire_fonction(self, libelle, preuves, declencheur=None):
        element = {"libelle": court(libelle), **({"declencheur": court(declencheur)} if declencheur else {})}
        self._deja("fonction", lambda e: cle(e["libelle"]) == cle(element["libelle"]), "précise le libellé si c'en est une autre")
        return self._ajouter("fonction", self._numero("fonction"), element, self._verifier_preuves(preuves))

    def _decrire_authentification(self, mecanisme, preuves, protocole=None, roles=()):
        verifiees = self._verifier_preuves(preuves)
        self.authentification = {"mecanisme": mecanisme, **({"protocole": protocole} if protocole else {}),
                                 **({"roles": [{"role": r} for r in dict.fromkeys(map(court, roles))]} if roles else {})}
        self.sources["authentification"] = verifiees
        return "Authentification notée."

    def _extremite(self, nom) -> dict:
        nom = nom.strip()
        if nom in flux.PLATEFORME:
            return {"plateforme": nom}
        for nature in ("composant", "stockage", "service"):
            if any(e["id"] == nom for e in self.elements[nature]):
                return {nature: nom}
        raise Refus("extrémité inconnue", f" : {visible(nom)[:40]} n'est ni un élément que tu as décrit, ni l'un de {', '.join(flux.PLATEFORME)}")

    def _decrire_flux(self, de, vers, port, protocole, motif, preuves, hote=None, variable=None):
        cotes = {"de": self._extremite(de), "vers": self._extremite(vers)}
        lieu = _adresse(hote) if hote else {}
        if variable:
            if not conforme("urn:raton:schema:flux:v0#/$defs/nom_variable", variable):
                raise Refus("variable invalide", " : variable attend un nom en majuscules, par exemple DATABASE_URL")
            lieu["variable"] = variable
        dehors = next((e for e in (cotes["vers"], cotes["de"]) if "service" in e or "stockage" in e), None)
        if dehors is not None:
            sans_nom = "stockage" in dehors and not any(e["id"] == dehors["stockage"] and "nom" in e for e in self.elements["stockage"])
            if not lieu and ("service" in dehors or sans_nom):
                raise Refus("adresse absente", " : donne hote, l'adresse écrite dans le code, ou variable, le nom de la variable qui la porte")
            dehors.update(lieu)
        erreurs = flux.coherence({"flux": [{"id": "", **cotes}]})[0]
        if erreurs:
            raise Refus("flux impossible", erreurs[0].removeprefix("flux "))
        element = {**cotes, "port": port, "protocole": protocole, "motif": court(motif)}
        self._deja("flux", lambda e: (e["de"], e["vers"], e["port"]) == (cotes["de"], cotes["vers"], port), "une connexion se décrit une seule fois")
        return self._ajouter("flux", self._numero("flux"), element, self._verifier_preuves(preuves))

    # --- Fin et bilan ---

    def _reste(self) -> list[str]:
        """Fichiers à finir, avec la ligne où reprendre."""
        res = []
        for fichier in self.vue.non_lus():
            plages = self.vue.lus.get(fichier) or []
            reprise = plages[0][1] + 1 if plages and plages[0][0] == 1 else 1
            res.append(visible(fichier) + (f" (à partir de la ligne {reprise})" if reprise > 1 else ""))
        return res

    def _montrer_reste(self) -> str:
        reste = self._reste()
        suite = f"\net {pluriel(len(reste) - MONTRES, 'autre')}" if len(reste) > MONTRES else ""
        return f"Il reste {pluriel(len(reste), 'fichier')} à lire en entier :\n" + "\n".join(reste[:MONTRES]) + suite

    def _manques(self) -> list[str]:
        if self.role != "aveugle":
            return []
        return [texte for absent, texte in (
            (not self.elements["composant"], "décris au moins un composant avec raton_decrire_composant"),
            (not self.authentification, "décris l'authentification avec raton_decrire_authentification (mecanisme aucune s'il n'y en a pas)"),
        ) if absent]

    def bilan(self) -> str:
        notes = [f"{e['id']} {e.get('titre') or e.get('libelle') or e.get('nom') or e.get('technologie') or self._resumer_flux(e)}" for liste in self.elements.values() for e in liste]
        if self.authentification:
            notes.append(f"authentification : {self.authentification['mecanisme']}")
        lignes = ["Déjà noté :", *notes] if notes else ["Rien n'est encore noté."]
        lignes.append(self._montrer_reste() if self.vue.non_lus() else "Tous les fichiers sont lus.")
        suite = "Appelle raton_terminer quand tout est lu et noté." if not self._manques() else f"Avant de terminer : {' ; '.join(self._manques())}."
        return self.vue.encadrer("bilan", "\n".join(self.vue.remplir(lignes)), suite)

    @staticmethod
    def _resumer_flux(f):
        return f"{flux.court(f['de'])} vers {flux.court(f['vers'])}, port {f['port']}"

    def _terminer(self):
        if self.vue.non_lus():
            raise Refus("lecture incomplète", "\n" + self.vue.encadrer("fichiers à finir", self._montrer_reste(), "Lis-les avec raton_lire, puis rappelle raton_terminer."))
        if self._manques():
            raise Refus("reconstruction incomplète", f" : {' ; '.join(self._manques())}")
        self.termine = True
        return "La passe est terminée, tu peux t'arrêter."

    # --- Documents ---

    def _perimetre(self) -> dict:
        non_lus, total = self.vue.non_lus(), len(self.vue.a_lire)
        lus = total - len(non_lus)
        verifie = [f"{pluriel(lus, 'fichier')} {'lus' if lus > 1 else 'lu'} en entier sur {total}",
                   "code relu sans le dossier de l'auteur" if self.role == "aveugle" else "code confronté au dossier de l'auteur"]

        def lignes_lues(fichier):
            return sum(f - d + 1 for d, f in self.vue.lus.get(fichier, []))

        listes = {
            "non_lus": [(f, f"{lignes_lues(f)} lignes lues sur {self.vue.lignes[f]}" if lignes_lues(f) else "non lu") for f in sorted(non_lus)],
            "ecartes": self.vue.ecartes, "coupees": self.vue.coupees(),
        }
        autres = {"non_lus": "fichiers non lus", "ecartes": "éléments écartés", "coupees": "lignes montrées en partie"}
        non_verifie = [{"element": ".raton/", "motif": "caché au relecteur aveugle"}] if self.role == "aveugle" else []
        for nom, entrees in listes.items():
            montres = entrees if len(entrees) <= LISTES[nom] else entrees[: LISTES[nom]]
            non_verifie += [{"element": _tronquer(e), "motif": _tronquer(m)} for e, m in montres]
            if len(montres) < len(entrees):
                non_verifie.append({"element": f"{len(entrees) - len(montres)} autres {autres[nom]}", "motif": "liste coupée par Raton"})
        if self.refus:
            total_refus = sum(self.refus.values())
            motifs = ", ".join(f"{raison} ({n})" for raison, n in sorted(self.refus.items(), key=lambda x: (-x[1], x[0])))
            non_verifie.append({"element": f"{pluriel(total_refus, 'élément')} {'refusés' if total_refus > 1 else 'refusé'} au relecteur", "motif": _tronquer(motifs)})
        non_verifie += [{"element": "comportement à l'exécution", "motif": "revue du code seul"},
                        {"element": "code des dépendances", "motif": "vérifiées par la chaîne d'approvisionnement"}]
        return {"verifie": verifie, "non_verifie": non_verifie}

    def rapport(self, commit: str, modele: str, passe: int, date: str) -> dict:
        controle, nom = ROLES[self.role]
        return {
            "format": "raton/rapport/v0", "controle": controle, "producteur": {"type": "agent", "nom": nom, "modele": modele, "passe": passe},
            "commit": commit, "date": date, "perimetre": self._perimetre(), "constats": self.elements["constat"],
        }

    def reconstruction(self, commit: str, application: str, passe: int) -> dict | None:
        if self.role != "aveugle":
            return None
        e = self.elements
        extensions = {f.rpartition(".")[2].lower() for f in self.vue.a_lire}
        variables = sorted({cote["variable"] for f in e["flux"] for cote in (f["de"], f["vers"]) if "variable" in cote})
        technique = {
            "format": "raton/technique/v0", "source": {"depot": application, "commit": commit, "langages": sorted({LANGAGES[x] for x in extensions if x in LANGAGES})},
            "composants": e["composant"], "stockages": e["stockage"], "services_tiers": [{k: v for k, v in t.items() if k != "donnees"} for t in e["service"]],
            "authentification": self.authentification or {"mecanisme": "autre"}, "configuration": {"variables": variables, "secrets": []},
        }
        return {
            "format": "raton/reconstruction/v0", "commit": commit, "passe": passe, "technique": technique,
            "flux": {"format": flux.FORMAT, "application": application, "commit": commit, "flux": e["flux"]},
            "fonctions": e["fonction"], "donnees": [{"service": t["id"], "libelle": t["donnees"]} for t in e["service"]],
            "sources": [{"element": i, "preuves": p} for i, p in self.sources.items()],
        }


def _tronquer(texte: str) -> str:
    return texte if len(texte) <= 200 else texte[:199] + "…"
