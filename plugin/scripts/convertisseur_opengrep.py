#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4.18"]
# ///
"""Conversion de la sortie JSON d'Opengrep 2.1.0 en rapport d'analyse du code : un constat
par règle, une preuve par endroit (décision 33 de docs/controles.md).

Les champs lus ont été vérifiés sur le code d'Opengrep 2.1.0 (semgrep_output_v1.atd) :
`results[].{check_id, path, start, end, extra}`, `extra.{message, severity, metadata, lines,
metavars, dataflow_trace}`, `errors[].{level, type, rule_id, path, message}` et `paths.scanned`.

La sortie cite le code d'un dépôt non fiable, secrets compris. Les extraits du rapport sont
relus dans le dépôt, puis masqués ; la copie conservée (`brut_opengrep`) l'est aussi. Le
masquage lit chaque texte une seule fois : une ligne piégée de 20 Mo ne doit pas le bloquer.
"""

from __future__ import annotations

import re
import textwrap
from collections import Counter
from collections.abc import Collection, Sequence
from pathlib import Path, PurePosixPath

import constats
from convertisseur_trivy import RANG_RATON, _chemin_du_depot, maintenant
from dependances_modele import _IDENTIFIANTS, JETON_LONG, MASQUE

SEVERITES = {"CRITICAL": "haute", "ERROR": "haute", "HIGH": "haute", "WARNING": "moyenne", "MEDIUM": "moyenne"}
CONFIANCES = {"HIGH": "elevee", "MEDIUM": "moyenne"}

# D'après lang.json d'Opengrep 2.1.0.
EXTENSIONS: dict[str, tuple[str, ...]] = {
    "Python": (".py", ".pyi"),
    "JavaScript": (".js", ".jsx", ".cjs", ".mjs"),
    "TypeScript": (".ts", ".tsx", ".mts", ".cts"),
    "Java": (".java",),
    "Go": (".go",),
    "Ruby": (".rb",),
    "C#": (".cs",),
    "PHP": (".php", ".tpl", ".phtml"),
    "Kotlin": (".kt", ".kts", ".ktm"),
}
LANGAGE_DE = {e: langage for langage, extensions in EXTENSIONS.items() for e in extensions}
MAISON = {"Python", "JavaScript", "TypeScript"}
PREFIXE_MAISON = "raton-"

CWE_SECRET = {"CWE-259", "CWE-321", "CWE-798"}
CWE_ACCES = {"CWE-285", "CWE-287", "CWE-306", "CWE-862", "CWE-863"}
# Failles dont le code cité contient souvent un secret : toutes les chaînes y sont masquées.
CWE_MASQUEES = CWE_SECRET | {"CWE-256", "CWE-257", "CWE-260", "CWE-312", "CWE-522", "CWE-532", "CWE-540"}
# Numéros voisins d'une même faille : une règle publiée n'a pas toujours choisi celui de Raton.
CWE_PROCHES = [{"CWE-94", "CWE-95", "CWE-96"}, {"CWE-77", "CWE-78", "CWE-88"}, {"CWE-22", "CWE-23", "CWE-36", "CWE-73"}, CWE_SECRET]

# Titres des règles publiées, pour chaque CWE d'au moins deux des règles gardées.
TITRES_CWE = {
    "CWE-22": "Fichier lu ou écrit hors de son dossier",
    "CWE-73": "Nom de fichier choisi par l'appelant",
    "CWE-74": "Texte de l'appelant interprété par un autre composant",
    "CWE-78": "Commande du serveur construite avec une donnée variable",
    "CWE-79": "Page où l'appelant peut glisser du code",
    "CWE-89": "Requête SQL construite avec une donnée variable",
    "CWE-90": "Requête LDAP construite avec une donnée variable",
    "CWE-93": "Retour à la ligne accepté dans un en-tête ou un message",
    "CWE-94": "Donnée exécutée comme du code",
    "CWE-95": "Donnée exécutée comme du code",
    "CWE-116": "Texte affiché sans être échappé",
    "CWE-200": "Information interne montrée à l'appelant",
    "CWE-276": "Droits trop larges sur un fichier",
    "CWE-284": "Contrôle d'accès insuffisant",
    "CWE-287": "Authentification insuffisante",
    "CWE-295": "Certificat du serveur non vérifié",
    "CWE-300": "Interlocuteur non vérifié",
    "CWE-306": "Fonction sensible sans authentification",
    "CWE-310": "Chiffrement mal employé",
    "CWE-311": "Donnée sensible non chiffrée",
    "CWE-319": "Échange en clair sur le réseau",
    "CWE-326": "Chiffrement trop faible",
    "CWE-327": "Algorithme de chiffrement ou de hachage dépassé",
    "CWE-328": "Fonction de hachage dépassée",
    "CWE-329": "Vecteur d'initialisation prévisible",
    "CWE-338": "Nombre aléatoire prévisible",
    "CWE-345": "Origine d'une donnée non vérifiée",
    "CWE-352": "Action déclenchable depuis un autre site (CSRF)",
    "CWE-502": "Désérialisation d'une donnée non fiable",
    "CWE-521": "Règles de mot de passe trop faibles",
    "CWE-522": "Mot de passe ou jeton mal protégé",
    "CWE-548": "Contenu d'un dossier affiché à l'appelant",
    "CWE-601": "Redirection vers une adresse choisie par l'appelant",
    "CWE-611": "Fichier XML qui peut faire lire d'autres fichiers (XXE)",
    "CWE-614": "Cookie sensible envoyé sans chiffrement",
    "CWE-643": "Requête XPath construite avec une donnée variable",
    "CWE-668": "Service exposé trop largement",
    "CWE-704": "Conversion de type risquée",
    "CWE-706": "Fichier ou module choisi par l'appelant",
    "CWE-798": "Secret écrit dans le code",
    "CWE-918": "Adresse choisie par l'appelant et jointe par le serveur",
    "CWE-943": "Requête de base de données construite avec une donnée variable",
    "CWE-1004": "Cookie sensible lisible par le code de la page",
    "CWE-1236": "Formule acceptée dans un fichier CSV",
    "CWE-1275": "Cookie sensible envoyé depuis un autre site",
    "CWE-1333": "Expression régulière qui peut bloquer le serveur",
    "CWE-1336": "Gabarit construit avec une donnée variable",
}
TITRE_PAR_DEFAUT = "Faille signalée par Opengrep"

PREUVES_MAX = 20
TRAJETS_MAX = 5
PERDUS_DECLARES = 20
LIGNES_CITEES = 20  # au-delà, seules les premières lignes sont citées
EXTRAIT_LONG = 1500
FENETRE = (80, 200)  # caractères cités avant et après le début d'un appel, dans une très longue ligne
MESSAGE_MAX = 1200
SECRET_CONNU_MIN = 8  # en deçà, une valeur se retrouve partout
RECHERCHE_MAX = 50_000_000  # nombre de valeurs x longueur du texte : au-delà, tout le texte est masqué

FIXES = [
    ("failles de logique métier et d'autorisation propres à l'application",
     "aucune règle ne les décrit : elles reviennent à la revue par agents"),
    ("règles publiées de faible confiance", "écartées : trop de fausses alertes (décision 31)"),
    ("contenu des dépendances installées", "couvert par la chaîne d'approvisionnement, pas par l'analyse du code"),
]

# Une règle ou la configuration est en cause : l'analyse n'est pas celle qui était demandée.
ERREURS_DE_REGLE = {"Rule parse error", "PatternParseError", "Pattern parse error", "Invalid YAML", "Missing config",
                    "InvalidRuleSchemaError", "UnknownLanguageError", "Missing plugin", "IncompatibleRule",
                    "Incompatible rule"}
MOTIFS = {
    **dict.fromkeys(("Lexical error", "Syntax error", "Other syntax error", "AST builder error"), "non lu : syntaxe non reconnue"),
    **dict.fromkeys(("Fatal error", "Internal matching error"), "analyse incomplète : erreur interne d'Opengrep"),
    "PartialParsing": "lu en partie : syntaxe non reconnue",
    "Out of memory": "abandonné : mémoire insuffisante",
    "Stack overflow": "abandonné : code trop imbriqué",
    "Too many matches": "trop de résultats : aucun n'est donné",
}
# Une règle qui suit les données d'un fichier à l'autre, arrêtée : l'erreur ne désigne aucun fichier.
ARRETS = {"Timeout": "délai dépassé", "Out of memory": "mémoire insuffisante", "Stack overflow": "code trop imbriqué"}
SEUIL_DELAIS = 3  # --timeout-threshold
SUIVI = "suivi d'une donnée d'un fichier à l'autre"
_CWE = re.compile(r"CWE-[0-9]{1,5}(?![0-9])")


class ErreurOpengrep(ValueError):
    """Sortie d'Opengrep inattendue : le contrôle est en échec."""


# --- Masquage -------------------------------------------------------------------------

_GUILLEMETS = re.compile(r"\\.|'''|\"\"\"|['\"`\n]", re.S)
_PONCTUATION = re.compile(r"[()\[\]{},;\n]")
# Un nom de secret, puis ce qui annonce sa valeur : « = », « : », « != », l'ouverture d'un
# appel, la virgule de get("TOKEN", "valeur"), ou la valeur de secours (or, ||, ??). Les répétitions sont bornées : le texte vient
# de l'auteur. La valeur commence à la fin du motif.
_NOM_SECRET = re.compile(
    r"(?i)(?:passw|passphrase|\bpass\b|pwd|\bmdp|mot_?de_?passe|secret|token|jeton|api[_-]?key|cle_?api|private[_-]?key|"
    r"access[_-]?key|credential|identifiants|auth(?!or|eu)|authori|bearer|signature)[\w-]{0,40}"
    r"(?:[\"'`][\])]?\s{0,5}(?:[=:!,]|\|\||\?\?|or\b)|\s{0,5}(?:[=:!]|\|\||\?\?|or\b)|(?=\())")
_VALEUR_EN_LIGNE = re.compile(r"\s?['\"]?([^\s;&,'\"`]{1,300})")
# La valeur continue à la ligne suivante : rien encore après « = » ou « : », un opérateur en fin de
# ligne, ou un opérateur au début de la suivante.
_COMMENTAIRE_FINAL = re.compile(r"(?:#|//).*", re.S)
_ATTEND_LA_SUITE = ("=", "\\", "+", "?", "&", "|", ">")
_SUITE = re.compile(r"\s{1,200}(?:[?:.+|&]|or\b|and\b)")
_ETOILES = re.compile(r"\*{3,}")
_IDENTIFIANT = re.compile(r"[A-Za-z_$][\w$.]*")


def _chaines(texte):
    """(début, fin) du contenu de chaque chaîne. Une chaîne que rien ne ferme va jusqu'à la fin
    de sa ligne, ou du texte : mieux vaut masquer trop."""
    res, ouvert, debut = [], None, 0
    for m in _GUILLEMETS.finditer(texte):
        g = m.group(0)
        if g[0] == "\\":
            continue
        if ouvert is None:
            if g != "\n":
                ouvert, debut = g, m.end()
        elif g == ouvert or (g == "\n" and len(ouvert) == 1 and ouvert != "`"):
            res.append((debut, m.start()))
            ouvert = None
        elif len(g) == 3 and g[0] == ouvert:  # 'a''' : la chaîne se ferme au premier guillemet
            res.append((debut, m.start()))
            ouvert = None
    if ouvert is not None:
        res.append((debut, len(texte)))
    return res


def _valeurs_nommees(texte, chaines):
    """Morceaux donnés à un nom de secret : les chaînes de password=…, de auth=(…), de
    "token": …, et la valeur de « Password=… » à l'intérieur d'une chaîne. Une valeur peut
    commencer, ou continuer, à la ligne qui suit son nom."""
    evenements = [(m.start(), 1, m.group(0)) for m in _PONCTUATION.finditer(texte)]
    evenements += [(debut, 2, fin) for debut, fin in chaines]
    evenements += [(m.end(), 0, None) for m in _NOM_SECRET.finditer(texte)]
    evenements.sort(key=lambda e: e[:2])
    res, profondeur, actif, fin_chaine = [], 0, None, -1
    depart, commencee = 0, False  # début de ce que la ligne donne au nom ; la valeur a-t-elle commencé
    for position, genre, valeur in evenements:
        if genre == 2:
            fin_chaine = valeur
            if actif is not None:
                res.append((position, valeur))
                commencee = True
        elif position < fin_chaine:  # dans une chaîne
            if genre == 0 and actif is None and (m := _VALEUR_EN_LIGNE.match(texte, position, fin_chaine)):
                res.append(m.span(1))
        elif genre == 0:
            if actif is None:
                actif, depart, commencee = profondeur, position, False
        elif valeur in "([{":
            profondeur += 1
        elif valeur in ")]}":
            profondeur -= 1
            actif = None if actif is not None and profondeur < actif else actif
        elif actif is not None and profondeur <= actif:
            reste = _COMMENTAIRE_FINAL.sub("", texte[max(depart, fin_chaine + 1):position]).strip()
            commencee = commencee or bool(reste)
            if valeur != "\n" or (commencee and not reste.endswith(_ATTEND_LA_SUITE) and not _SUITE.match(texte, position)):
                actif = None
            depart = position + 1
    return res


class _Connus(tuple):
    """Secrets trouvés par ailleurs, prêts à être cherchés dans chaque texte."""


def secrets_connus(connus):
    """Les secrets assez longs pour être cherchés, et chaque ligne d'un secret qui en a plusieurs."""
    if isinstance(connus, _Connus):
        return connus
    return _Connus(sorted({l.strip() for s in connus for l in (s, *s.splitlines()) if len(l.strip()) >= SECRET_CONNU_MIN}))


def _morceaux(texte, secret, connus=(), valeurs=(), prose=False):
    """Morceaux à masquer, triés et disjoints. `valeurs` : ce que la même alerte a montré être
    peut-être un secret, à masquer où que ce soit. `prose` : un message, pas du code."""
    if len(valeurs) * len(texte) > RECHERCHE_MAX:
        return [[0, len(texte)]]
    chaines = _chaines(texte)
    res = [m.span() for m in _ETOILES.finditer(texte)]
    res += [(m.end(1), m.end() - 1) for m in _IDENTIFIANTS.finditer(texte)]
    res += _valeurs_nommees(texte, chaines)
    if secret and not prose:
        res += chaines
    i = 0
    for m in JETON_LONG.finditer(texte):
        while i < len(chaines) and chaines[i][1] <= m.start():
            i += 1
        dans_une_chaine = not prose and i < len(chaines) and chaines[i][0] <= m.start()
        if dans_une_chaine or re.search(r"[0-9]", m.group(0)):
            res.append(m.span())
    for v in {*valeurs, *secrets_connus(connus)}:
        i = texte.find(v) if v else -1
        while i >= 0:
            res.append((i, i + len(v)))
            i = texte.find(v, i + len(v))
    fusion = []
    for debut, fin in sorted(m for m in res if m[0] < m[1] and texte[m[0]:m[1]].strip()):
        # « * » collée à un masque : quatre étoiles ne se retrouveraient plus dans le fichier.
        while debut > 0 and texte[debut - 1] == "*":
            debut -= 1
        while fin < len(texte) and texte[fin] == "*":
            fin += 1
        if fusion and debut <= fusion[-1][1]:
            fusion[-1][1] = max(fusion[-1][1], fin)
        else:
            fusion.append([debut, fin])
    return fusion


def _rendre(texte, morceaux, debut=0, fin=None, masques_max=None):
    """texte[debut:fin] où chaque morceau devient *** ; coupé avant un masque de trop."""
    fin = len(texte) if fin is None else fin
    res, position, masques = [], debut, 0
    for a, b in morceaux:
        if b <= debut:
            continue
        if a >= fin:
            break
        if masques == masques_max:
            fin = a
            break
        res += [texte[position:max(a, position)], MASQUE]
        position, masques = b, masques + 1
    if position < fin:
        res.append(texte[position:fin])
    return "".join(res)


def masquer_extrait(texte: str, secret: bool, connus: Collection[str] = ()) -> str:
    """Code sans ses secrets : ceux que Betterleaks a trouvés, les identifiants d'une URL, les
    longues valeurs, celles données à un nom de secret et, si `secret`, toutes les chaînes."""
    return _rendre(texte, _morceaux(texte, secret, connus))


def _masquer_message(texte, connus, valeurs=()):
    return " ".join(_rendre(texte, _morceaux(texte, False, connus, valeurs, prose=True)).split())


def _contenus(texte, morceaux=None):
    return {texte[a:b] for a, b in (_chaines(texte) if morceaux is None else morceaux)}


def _valeurs_a_cacher(extra, secret):
    """Valeurs que la règle a recopiées dans son message : les chaînes de l'alerte, quand elles
    peuvent être un secret, citées seules ou entre guillemets. Sans la ligne, trop longue pour
    être gardée, on ne sait plus à quel nom une valeur était donnée : toutes sont cachées."""
    secret = secret or extra["lignes_coupees"]
    textes = [v for m in extra["metavars"].values() if isinstance(v := m.get("abstract_content"), str)]
    res = set()
    for t in textes:
        contenus = _contenus(t)
        res |= {g + c + g for c in contenus for g in "'\"`"}
        if secret:
            res |= contenus | (set() if _IDENTIFIANT.fullmatch(t) else {t})
    if secret:
        res |= _contenus(extra["lines"])
    else:
        res |= _contenus(extra["lines"], _valeurs_nommees(extra["lines"], _chaines(extra["lines"])))
    return {v for v in res if len(v) >= 4}


# --- Validation -----------------------------------------------------------------------


def _exiger(condition, message):
    if not condition:
        raise ErreurOpengrep(f"sortie d'Opengrep : {message}")


def _entier(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _valider(sortie):
    _exiger(isinstance(sortie, dict), "objet JSON attendu")
    for cle in ("results", "errors"):
        _exiger(isinstance(sortie.get(cle), list) and all(isinstance(x, dict) for x in sortie[cle]), f"{cle} : liste d'objets attendue")
    lus = sortie["paths"].get("scanned") if isinstance(sortie.get("paths"), dict) else None
    _exiger(isinstance(lus, list) and all(isinstance(x, str) for x in lus), "paths.scanned : liste de chemins attendue")
    for r in sortie["results"]:
        _exiger(isinstance(r.get("check_id"), str) and isinstance(r.get("path"), str), "results[] : check_id et path attendus")
        _exiger(all(isinstance(r.get(c), dict) and _entier(r[c].get("line")) for c in ("start", "end")), "results[] : lignes attendues")
        _exiger(isinstance(r.get("extra"), dict), "results[].extra : objet attendu")
    return sortie


def _extra(r):
    """Les champs lus dans extra, avec leur type attendu."""
    e = r["extra"]
    metadata = e.get("metadata") if isinstance(e.get("metadata"), dict) else {}
    cwe = metadata.get("cwe")
    numeros = [m.group(0) for c in (cwe if isinstance(cwe, list) else [cwe]) if isinstance(c, str) and (m := _CWE.match(c))]
    metavars = e.get("metavars") if isinstance(e.get("metavars"), dict) else {}
    return {
        "message": e["message"] if isinstance(e.get("message"), str) else "",
        "severite": SEVERITES.get(str(e.get("severity")).upper(), "basse"),
        "confiance": CONFIANCES.get(str(metadata.get("confidence")).upper(), "faible"),
        "titre": metadata.get("titre") if isinstance(metadata.get("titre"), str) else None,
        "metadata": metadata,
        "cwe": numeros,
        "lines": e["lines"] if isinstance(e.get("lines"), str) else "",
        "lignes_coupees": bool(e.get("lignes_coupees")),
        "metavars": {str(k): v for k, v in metavars.items() if isinstance(v, dict)},
        "trajet": e["dataflow_trace"] if isinstance(e.get("dataflow_trace"), list) else [],
    }


def _prefixes(racines):
    return [str(Path(r).resolve()) for r in racines] + [str(r) for r in racines]


def fichiers_lus(sortie: dict, racines: Sequence[str]) -> list[str]:
    """Fichiers du dépôt qu'Opengrep dit avoir lus."""
    prefixes = _prefixes(racines)
    return [f for p in _valider(sortie)["paths"]["scanned"] if (f := _chemin_du_depot(p, prefixes))]


# --- Erreurs --------------------------------------------------------------------------


def erreurs(sortie: dict, racines: Sequence[str], connus: Collection[str] = ()) -> tuple[list[str], list[tuple[str, str]]]:
    """Erreurs graves, qui mettent le contrôle en échec, puis (fichier, motif) non vérifiés.
    Une erreur est grave si elle vise une règle, ou si son niveau l'est et qu'elle ne désigne
    aucun fichier de l'application."""
    racines, connus = _prefixes(racines), secrets_connus(connus)
    graves, delais, non_verifies = [], {}, {}
    for e in _valider(sortie)["errors"]:
        type_ = e.get("type")
        type_ = str(type_[0] if isinstance(type_, list) and type_ else type_)[:60]
        message = e["message"] if isinstance(e.get("message"), str) else ""
        for r in racines:
            message = message.replace(r.rstrip("/") + "/", "").replace(r, "le dépôt")
        message = _masquer_message(message, connus)
        fichier = _chemin_du_depot(e["path"], racines) if isinstance(e.get("path"), str) else None
        if type_ in ERREURS_DE_REGLE:
            graves.append(f"{type_} ({e.get('rule_id') or 'règle inconnue'}) : {message}"[:300])
        elif type_ in ARRETS and e.get("path") is None and isinstance(e.get("rule_id"), str):
            non_verifies.setdefault((SUIVI, f"{ARRETS[type_]} : règle {e['rule_id']} non appliquée"[:200]), None)
        elif "interfile" in f"{type_} {message}".lower():
            non_verifies.setdefault((SUIVI, message[:200] or type_), None)
        elif fichier is not None and type_ == "Timeout":
            delais.setdefault(fichier, set()).add(str(e.get("rule_id")))
        elif fichier is not None:
            non_verifies.setdefault((fichier, MOTIFS.get(type_, f"analyse incomplète : {type_}")), None)
        elif e.get("level") == "error":
            graves.append(f"{type_} : {message}"[:300])
        else:
            non_verifies.setdefault(("avertissement d'Opengrep", f"{type_} : {message}"[:200]), None)
    for fichier, regles in delais.items():
        n = len(regles)
        non_verifies[fichier, "abandonné : délai dépassé par trois règles" if n >= SEUIL_DELAIS
                     else f"délai dépassé : {n} règle(s) non appliquée(s)"] = None
    return graves, list(non_verifies)


# --- Preuves --------------------------------------------------------------------------


class _Fichiers:
    """Lignes des fichiers du dépôt, lues une fois, sans en sortir. Opengrep ne compte que les
    « \\n » ; la vérification des preuves compte aussi les sauts de page et de paragraphe."""

    def __init__(self, depot, connus):
        self.depot, self.connus, self.cache, self.masques = Path(depot), connus, {}, {}

    def lignes(self, relatif):
        if relatif not in self.cache:
            chemin, err = constats._fichier_du_depot(self.depot, relatif)
            try:
                self.cache[relatif] = None if err else self._decoupees(chemin.read_bytes().decode("utf-8", errors="replace"))
            except OSError:
                self.cache[relatif] = None
        return self.cache[relatif]

    @staticmethod
    def _decoupees(texte):
        """[(numéro pour la vérification, texte)] des lignes d'Opengrep."""
        res, numero = [], 1
        for ligne in texte.split("\n"):
            res.append((numero, ligne))
            numero += len((ligne + "\n").splitlines())
            if ligne.endswith("\r"):
                res[-1] = (res[-1][0], ligne[:-1])
        return res

    def morceaux(self, relatif, debut, fin, texte, secret):
        cle = (relatif, debut, fin, secret)
        if cle not in self.masques:
            self.masques[cle] = _morceaux(texte, secret, self.connus)
        return self.masques[cle]


def _preuve(fichiers: _Fichiers, relatif, r, secret, categorie):
    """La preuve de l'endroit signalé ; None s'il est introuvable ou si rien de citable n'en reste.
    D'un endroit trop long, les premières lignes, jusqu'à ce qu'elles disent quelque chose."""
    lignes = fichiers.lignes(relatif)
    debut, fin = r["start"]["line"], r["end"]["line"]
    if lignes is None or not 1 <= debut <= fin or debut > len(lignes):
        return None

    def court(derniere):
        return sum(len(l) for _, l in lignes[debut - 1:derniere]) <= EXTRAIT_LONG

    if fin <= len(lignes) and fin - debut < LIGNES_CITEES and court(fin):
        return _citation(fichiers, relatif, r, debut, fin, secret, categorie)
    for derniere in range(debut, min(fin, len(lignes), debut + LIGNES_CITEES - 1) + 1):
        if derniere > debut and not court(derniere):
            return None
        if p := _citation(fichiers, relatif, r, debut, derniere, secret, categorie):
            return p
    return None


def _citation(fichiers, relatif, r, debut, fin, secret, categorie):
    """La preuve qui cite les lignes debut à fin ; None si rien de citable n'en reste."""
    lignes = fichiers.lignes(relatif)
    texte = "\n".join(l for _, l in lignes[debut - 1:fin])
    morceaux = fichiers.morceaux(relatif, debut, fin, texte, secret)
    a, b = 0, len(texte)
    if b > EXTRAIT_LONG:
        colonne = r["start"].get("col")
        octets = lignes[debut - 1][1].encode("utf-8")[:max(colonne - 1, 0) if _entier(colonne) else 0]
        colonne = len(octets.decode("utf-8", errors="ignore"))  # Opengrep compte les colonnes en octets
        a, b = max(0, colonne - FENETRE[0]), min(b, colonne + FENETRE[1])
    extrait = _rendre(texte, morceaux, a, b, constats.MASQUES_MAX)
    if categorie == "secret_expose" and MASQUE not in extrait:
        # Aucune chaîne à masquer : la valeur est ce qui suit le nom.
        m = re.match(r"[^=:(\n]{1,200}[=:(]+\s*", texte)
        extrait = m.group(0) + MASQUE if m else ""
    extrait = textwrap.dedent("\n".join(l.rstrip() for l in extrait.split("\n"))).strip()
    if len("".join(extrait.replace(MASQUE, "").split())) < constats.EXTRAIT_MIN:
        return None
    premiere = lignes[debut - 1][0]
    derniere = lignes[fin - 1][0] + len((lignes[fin - 1][1] + "\n").splitlines()) - 1
    if derniere - premiere >= constats.PLAGE_MAX:
        return None
    return constats.preuve_au_format({"type": "code", "fichier": relatif, "lignes": [premiere, derniere], "extrait": extrait})


def _source(trajet, racines, niveau=0):
    """« fichier:ligne » d'où vient la donnée suivie, cherchée aussi dans les appels traversés."""
    for etape in trajet if niveau < 20 else ():
        if not isinstance(etape, dict):
            continue
        lieu = etape.get("location")
        if etape.get("kind") == "source" and isinstance(lieu, dict) and isinstance(lieu.get("path"), str):
            fichier = _chemin_du_depot(lieu["path"], racines)
            ligne = lieu["start"].get("line") if isinstance(lieu.get("start"), dict) else None
            return f"{fichier}:{ligne}" if fichier and _entier(ligne) else None
        if isinstance(etape.get("children"), list) and (s := _source(etape["children"], racines, niveau + 1)):
            return s
    return None


# --- Conversion -----------------------------------------------------------------------


def _proches(a, b):
    return bool(set(a) & set(b)) or any(set(a) & famille and set(b) & famille for famille in CWE_PROCHES)


def _groupes(resultats, racines):
    """{règle: [(fichier, début, fin, résultat, extra)]}, un endroit une fois, et nombre de
    résultats hors du dépôt. Un endroit que signale une règle maison pour la même faille n'est
    pas repris par une règle publiée."""
    groupes, ignores, maison = {}, 0, {}
    for r in sorted(resultats, key=lambda r: not r["check_id"].startswith(PREFIXE_MAISON)):
        fichier = _chemin_du_depot(r["path"], racines)
        if fichier is None:
            ignores += 1
            continue
        extra, debut, fin = _extra(r), r["start"]["line"], r["end"]["line"]
        if r["check_id"].startswith(PREFIXE_MAISON):
            maison.setdefault(fichier, []).append((debut, fin, extra["cwe"]))
        elif any(debut <= f and d <= fin and _proches(extra["cwe"], cwe) for d, f, cwe in maison.get(fichier, ())):
            continue
        groupes.setdefault(r["check_id"], {}).setdefault((fichier, debut, fin), (r, extra))
    return {regle: [(*lieu, *g[lieu]) for lieu in sorted(g)] for regle, g in groupes.items()}, ignores


def _constat(regle, lieux, fichiers, racines):
    """(constat, endroits que rien ne permet de citer)."""
    extra = lieux[0][4]
    maison = regle.startswith(PREFIXE_MAISON)
    cwe = extra["cwe"][0] if extra["cwe"] else None
    categorie = "secret_expose" if cwe in CWE_SECRET else "controle_acces" if cwe in CWE_ACCES else "vulnerabilite"
    secret = bool(CWE_MASQUEES & set(extra["cwe"]))
    preuves, trajets, perdus = [], [], []
    for fichier, debut, _, r, e in lieux:
        if len(preuves) < PREUVES_MAX:
            p = _preuve(fichiers, fichier, r, secret, categorie)
            if p is None:
                perdus.append(f"{fichier}:{debut}")
                continue
            preuves.append(p)
            source = _source(e["trajet"], racines)
            if source and source != f"{fichier}:{debut}":
                trajets.append(f"{fichier}:{debut}, depuis {source}")
    n = len(lieux)
    message = _masquer_message(extra["message"], fichiers.connus, _valeurs_a_cacher(extra, secret))
    message = message[:MESSAGE_MAX - 1].rstrip("* ") + "…" if len(message) > MESSAGE_MAX else message
    description = [message or "Aucune explication fournie par la règle."]
    if not maison:
        description = [f"Règle publiée d'Opengrep, message d'origine : {description[0]}"]
    if trajets:
        autres = f" ; {len(trajets) - TRAJETS_MAX} autre(s) trajet(s)" if len(trajets) > TRAJETS_MAX else ""
        description.append(f"Trajet de la donnée : {' ; '.join(trajets[:TRAJETS_MAX])}{autres}."[:600])
    if n > len(preuves):
        autres = n - len(preuves)
        description.append(f"{autres} autres endroits ne sont pas cités." if autres > 1 else "Un autre endroit n'est pas cité.")
    titre = (extra["titre"] if maison else None) or TITRES_CWE.get(cwe, TITRE_PAR_DEFAUT)
    c = {
        "categorie": categorie,
        "severite": extra["severite"],
        "confiance": extra["confiance"],
        "titre": titre[:170] + (f" ({n} endroits)" if n > 1 else ""),
        "description": "\n".join(description),
        "regle": regle[:200],
    }
    if cwe:
        c["cwe"] = cwe
    return {**c, "preuves": preuves}, perdus


SANS_PREUVE = "endroit introuvable, ou sans rien à citer une fois masqué"


def _liste(mots):
    return " et ".join(filter(None, [", ".join(mots[:-1]), mots[-1]]))


def _perimetre(lus, ignores, ecartes, perdus, non_verifies):
    nombre = Counter(l for f in lus if (l := LANGAGE_DE.get(PurePosixPath(f).suffix.lower())))
    verifie = []
    for langages, regles in ([l for l in EXTENSIONS if l in MAISON and nombre[l]], "règles publiées et règles de Raton"), \
                            ([l for l in EXTENSIONS if l not in MAISON and nombre[l]], "règles publiées seulement"):
        if langages:
            verifie.append(f"code {_liste(langages)} : {regles}, {sum(nombre[l] for l in langages)} fichier(s) lu(s)")
    non_verifie = [{"element": e, "motif": m} for e, m in FIXES]
    non_verifie += [{"element": f"code {l}", "motif": "vérifié en partie : règles publiées seulement, jamais essayées sur "
                                                      f"une application de test ({nombre[l]} fichier(s))"}
                    for l in EXTENSIONS if l not in MAISON and nombre[l]]
    if ignores:
        non_verifie.append({"element": f"{ignores} résultat(s) d'Opengrep", "motif": "chemin hors du dépôt : ignoré(s)"})
    non_verifie += [{"element": f"constat écarté : {regle}"[:200], "motif": SANS_PREUVE} for regle in sorted(ecartes)]
    for regle, lieux in sorted(perdus.items()):
        motif = f"signalé par {regle[:100]} : {SANS_PREUVE}"
        non_verifie += [{"element": lieu[-200:], "motif": motif} for lieu in lieux[:PERDUS_DECLARES]]
        if len(lieux) > PERDUS_DECLARES:
            non_verifie.append({"element": f"{len(lieux) - PERDUS_DECLARES} autre(s) endroit(s)", "motif": motif})
    non_verifie += [{"element": e[:200], "motif": m[:200]} for e, m in non_verifies]
    return {"verifie": verifie or ["aucun fichier de code à analyser"], "non_verifie": non_verifie}


def rapport_opengrep(depot: Path, commit: str, version: str, sortie: dict, date: str | None = None,
                     racines: Sequence[str] = (), supplementaires: Sequence[dict] = (),
                     non_verifies: Sequence[tuple[str, str]] = (), connus: Collection[str] = ()) -> dict:
    """Rapport `raton/rapport/v0` d'analyse du code depuis la sortie JSON d'`opengrep scan`.
    `racines` : préfixes absolus à retirer des chemins ; `supplementaires` : constats sans
    identifiant ajoutés à la fin ; `non_verifies` : (élément, motif) qu'Opengrep n'a pas vus ;
    `connus` : secrets trouvés par ailleurs, à masquer."""
    _valider(sortie)
    prefixes, connus = _prefixes(racines), secrets_connus(connus)
    groupes, ignores = _groupes(sortie["results"], prefixes)
    fichiers = _Fichiers(depot, connus)
    trouves, ecartes, perdus = [], [], {}
    for regle, lieux in groupes.items():
        c, sans_preuve = _constat(regle, lieux, fichiers, prefixes)
        if sans_preuve:
            perdus[_masquer_message(regle, connus)] = sans_preuve
        if c["preuves"] and constats.constat_au_format(c):
            trouves.append(c)
        else:
            ecartes.append(_masquer_message(regle, connus))
    trouves.sort(key=lambda c: (-RANG_RATON[c["severite"]], not c["regle"].startswith(PREFIXE_MAISON), c["regle"]))
    for c in supplementaires:  # bâtis sur des chemins et des extraits du dépôt
        if constats.constat_au_format(c):
            trouves.append(dict(c))
        else:
            ecartes.append(c["regle"])
    lus = fichiers_lus(sortie, racines)
    declares = [*erreurs(sortie, racines, connus)[1], *non_verifies]
    return {
        "format": "raton/rapport/v0",
        "controle": "sast",
        "producteur": {"type": "outil", "nom": "opengrep", "version": str(version)[:100]},
        "commit": commit,
        "date": date or maintenant(),
        "perimetre": _perimetre(lus, ignores, ecartes, perdus, declares),
        "constats": [{"id": f"S{i:02d}", **{k: v for k, v in c.items() if k != "id"}} for i, c in enumerate(trouves, 1)],
    }


# --- Sortie conservée -----------------------------------------------------------------


def brut_opengrep(sortie: dict, racines: Sequence[str], connus: Collection[str] = ()) -> dict:
    """Copie de la sortie sans secret ni chemin du job. Les textes des variables d'une règle ne
    disent pas à quel nom ils étaient donnés : toutes leurs chaînes sont masquées."""
    _valider(sortie)
    prefixes, connus = _prefixes(racines), secrets_connus(connus)

    def chemin(p):
        return _chemin_du_depot(p, prefixes) or "(hors du dépôt)"

    def position(x):
        return {k: v for k, v in x.items() if k in ("line", "col", "offset") and _entier(v)} if isinstance(x, dict) else {}

    def trajet(etapes, secret, niveau=0):
        return [{"kind": str(e.get("kind"))[:40],
                 "location": {"path": chemin(str(lieu.get("path"))), "start": position(lieu.get("start")), "end": position(lieu.get("end"))},
                 "content": masquer_extrait(str(e.get("content") or ""), secret, connus),
                 "children": trajet(e["children"], secret, niveau + 1) if isinstance(e.get("children"), list) else []}
                for e in (etapes if niveau < 20 else ()) if isinstance(e, dict) and isinstance(lieu := e.get("location"), dict)]

    resultats = []
    for r in sortie["results"]:
        e = _extra(r)
        secret = bool(CWE_MASQUEES & set(e["cwe"]))
        valeurs = _valeurs_a_cacher(e, secret)
        variables = {}
        for nom, v in e["metavars"].items():
            texte = v["abstract_content"] if isinstance(v.get("abstract_content"), str) else ""
            nu = secret and not _IDENTIFIANT.fullmatch(texte) and not _chaines(texte)
            variables[nom] = {"start": position(v.get("start")), "end": position(v.get("end")), "abstract_content":
                              MASQUE if nu and texte else _rendre(texte, _morceaux(texte, True, connus, valeurs))}
        resultats.append({
            "check_id": r["check_id"], "path": chemin(r["path"]), "start": position(r["start"]), "end": position(r["end"]),
            "extra": {"message": _masquer_message(e["message"], connus, valeurs), "severity": r["extra"].get("severity"),
                      "metadata": e["metadata"], "lines": masquer_extrait(e["lines"], secret, connus), "metavars": variables,
                      "dataflow_trace": trajet(e["trajet"], secret)}})
    graves = []
    for x in sortie["errors"]:
        message = str(x.get("message") or "")
        for p in prefixes:
            message = message.replace(p.rstrip("/") + "/", "")
        graves.append({"code": x.get("code") if _entier(x.get("code")) else None, "level": str(x.get("level"))[:20],
                       "type": str(x["type"][0] if isinstance(x.get("type"), list) and x["type"] else x.get("type"))[:60],
                       "rule_id": x.get("rule_id") if isinstance(x.get("rule_id"), str) else None,
                       "path": chemin(x["path"]) if isinstance(x.get("path"), str) else None,
                       "message": _masquer_message(message, connus)[:2000]})
    return {"version": str(sortie.get("version"))[:100], "results": resultats, "errors": graves,
            "paths": {"scanned": [chemin(p) for p in sortie["paths"]["scanned"]]}}
