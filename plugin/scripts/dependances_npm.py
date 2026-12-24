#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Lecture des fichiers de dépendances JavaScript et TypeScript, sans rien exécuter :
npm (`package.json`, `package-lock.json`, `npm-shrinkwrap.json`, `.npmrc`), pnpm
(`pnpm-lock.yaml`, `pnpm-workspace.yaml`, `.pnpmfile.cjs`) et Yarn (`yarn.lock` v1 et
Berry, `.yarnrc`, `.yarnrc.yml`).

Les fichiers YAML sont lus avec le chargeur sûr de PyYAML, qui ne construit aucun objet Python
arbitraire, réglé pour lire comme js-yaml, la bibliothèque de pnpm et de Yarn.
"""

from __future__ import annotations

import json
import posixpath
import re
from bisect import bisect_right
from itertools import accumulate, product
from urllib.parse import parse_qs, unquote, urlsplit

import yaml

from dependances_modele import (
    Declaration,
    ErreurLecture,
    Inventaire,
    Ligne,
    Manifeste,
    Paquet,
    Registre,
    Verrou,
    adresse_lue,
    citer,
    dossier_de,
    hote_url,
    ligne_dans,
    masquer_identifiants_url,
    normaliser_nom,
    normaliser_spec,
    premiere_ligne_citable,
)

ECO = "npm"

NOMS = {"package.json", "package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", ".npmrc",
        ".yarnrc", ".yarnrc.yml", ".pnpmfile.cjs", "pnpm-workspace.yaml"}
SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
SCRIPTS_INSTALLATION = ("preinstall", "install", "postinstall", "prepare")

_EXACTE = re.compile(r"^(?:=|v)?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
_SOURCE = re.compile(r"(?i)^(?:git\+|git:|ssh:|https?:|file:|link:|portal:|github:|gitlab:|bitbucket:|gist:|\.{1,2}/|/|~/)")
_SCHEMA = re.compile(r"(?i)^[a-z][a-z0-9+.-]*:")
_RACCOURCI_GITHUB = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:#.*)?$")


# Réglage `gitBranchLockfile` de pnpm : un lockfile par branche.
_PNPM_LOCK = re.compile(r"pnpm-lock(?:\.[^/]+)?\.yaml")


def reconnait(chemin: str) -> bool:
    nom = posixpath.basename(chemin)
    return nom in NOMS or _PNPM_LOCK.fullmatch(nom) is not None


def lire(fichier: str, texte: str, inv: Inventaire) -> None:
    """Lit un fichier reconnu et complète l'inventaire. Lève ErreurLecture si son contenu
    est invalide : rien n'est alors ajouté."""
    nom = posixpath.basename(fichier)
    lignes = texte.splitlines()
    ajout = _Ajout()
    if nom == "package.json":
        _package_json(fichier, lignes, _json(texte), ajout)
    elif nom in ("package-lock.json", "npm-shrinkwrap.json"):
        _package_lock(fichier, lignes, _json(texte), ajout)
    elif _PNPM_LOCK.fullmatch(nom):
        _pnpm_lock(fichier, lignes, [_table(doc, nom) for doc in _yaml(texte, _ChargeurPnpm)], ajout)
    elif nom == "yarn.lock":
        _yarn_lock(fichier, texte, lignes, ajout)
    elif nom == ".npmrc":
        _npmrc(fichier, lignes, ajout)
    elif nom == ".yarnrc":
        _yarnrc(fichier, lignes, ajout)
    elif nom == ".yarnrc.yml":
        _yarnrc_yml(fichier, lignes, _table(_yaml_seul(texte), nom), ajout)
    elif nom == ".pnpmfile.cjs":
        premiere = premiere_ligne_citable(lignes)
        if premiere is not None:
            ajout.scripts.append(citer(fichier, lignes, premiere))
    elif nom == "pnpm-workspace.yaml":
        doc = _table(_yaml_seul(texte), nom)
        paquets = doc.get("packages")
        if paquets is None and "<<" in doc:
            raise ErreurLecture("« packages » vient peut-être d'une fusion YAML « << » : non suivie")
        if paquets is not None and not isinstance(paquets, list):
            raise ErreurLecture("packages : liste attendue")
        ajout.espace = bool(paquets)
        ajout.remplacements = _remplacements(doc.get("overrides"))
        ajout.catalogues = _catalogues(doc, "pnpm-lock.yaml", ("", "default"))
    else:
        raise ErreurLecture(f"fichier non reconnu : {nom}")
    ajout.verser(inv, posixpath.join(dossier_de(fichier), "package.json"))


class _Ajout:
    """Ce qu'un fichier apporte à l'inventaire, versé d'un coup une fois la lecture
    réussie. Le manifeste npm d'un dossier reçoit aussi ce que lui apportent `.pnpmfile.cjs`,
    `.yarnrc`, `.yarnrc.yml` et `pnpm-workspace.yaml`, quel que soit l'ordre de lecture."""

    def __init__(self):
        self.declarations: list[Declaration] | None = None  # None : pas un manifeste
        self.nom: str | None = None
        self.scripts: list[Ligne] = []
        self.espace = False
        self.resolutions: set[tuple[str, str]] = set()
        self.remplacements: set[tuple[str | None, str, str]] = set()
        self.catalogues: dict[tuple[str, str, str], str] = {}
        self.verrous: list[Verrou] = []
        self.registres: list[Registre] = []

    def verser(self, inv: Inventaire, fichier_manifeste: str):
        inv.verrous += self.verrous
        inv.registres += self.registres
        if self.declarations is None and not (self.scripts or self.espace or self.remplacements or self.catalogues):
            return
        manifeste = next((m for m in inv.manifestes if m.ecosysteme == ECO and m.fichier == fichier_manifeste), None)
        if manifeste is None:
            manifeste = Manifeste(ECO, fichier_manifeste, [], [], False)
            inv.manifestes.append(manifeste)
        manifeste.declarations += self.declarations or []
        manifeste.nom = manifeste.nom or self.nom
        manifeste.scripts += self.scripts
        manifeste.resolutions |= self.resolutions
        manifeste.remplacements |= self.remplacements
        manifeste.catalogues |= self.catalogues
        manifeste.espace_de_travail = manifeste.espace_de_travail or self.espace


# --- Outils communs -------------------------------------------------------------------


def _json(texte):
    try:
        return json.loads(texte)
    except json.JSONDecodeError as e:
        raise ErreurLecture(f"JSON invalide : {e}") from None
    except RecursionError:
        raise ErreurLecture("JSON trop imbriqué") from None


def _refuser_yaml(quoi, marque):
    raise yaml.constructor.ConstructorError(None, None, quoi, marque)


class _Chargeur(yaml.SafeLoader):
    """YAML lu comme par js-yaml, ou refusé. Les scalaires restent des textes, sauf les nuls et les
    booléens : YAML 1.1 ferait un booléen de `on` et une date de `2024-01-01`. `<<` est une clé ordinaire,
    comme pour Yarn 2 et suivants ; ne jamais fusionner évite aussi qu'un petit fichier devienne énorme."""

    ancres = True  # permises dans un réglage écrit à la main
    yaml_implicit_resolvers: dict = {}

    def scan_anchor(self, TokenClass):
        jeton = super().scan_anchor(TokenClass)
        if self.peek() not in "\0 \t\r\n,[]{}":  # js-yaml continue l'ancre, PyYAML commence une clé
            _refuser_yaml("ancre que les outils ne lisent pas tous de la même façon", jeton.start_mark)
        return jeton

    def compose_node(self, parent, index):
        evenement = self.peek_event()
        if getattr(evenement, "tag", None) is not None:
            _refuser_yaml("étiquette de type « ! », qu'aucun outil n'écrit", evenement.start_mark)
        if not self.ancres and evenement.anchor is not None:
            _refuser_yaml("ancre ou alias, qu'aucun outil n'écrit dans un lockfile", evenement.start_mark)
        return super().compose_node(parent, index)

    def flatten_mapping(self, node):
        for cle, _ in node.value:
            if isinstance(cle, yaml.ScalarNode):
                cle.tag = "tag:yaml.org,2002:str"


class _ChargeurVerrou(_Chargeur):
    ancres = False


class _ChargeurPnpm(_ChargeurVerrou):
    """pnpm-lock.yaml : pnpm suivrait une fusion, refuse une clé répétée, et lit autrement une clé qui n'est
    pas un texte. Il n'écrit rien de tout cela."""

    def flatten_mapping(self, node):
        vues = set()
        for cle, _ in node.value:
            if cle.tag != "tag:yaml.org,2002:str" or cle.value == "<<" or cle.value in vues:
                _refuser_yaml("clé répétée, fusion « << » ou clé qui n'est pas un texte, que pnpm n'écrit pas", cle.start_mark)
            vues.add(cle.value)


_Chargeur.add_implicit_resolver("tag:yaml.org,2002:null", re.compile(r"(?:~|null|Null|NULL|)$"), ["~", "n", "N", ""])
_Chargeur.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))

# PyYAML y voit une fin de ligne, js-yaml non : l'un lirait une clé là où l'autre lit un commentaire.
_FIN_DE_LIGNE_YAML = re.compile("[\x85\u2028\u2029]")


def _yaml(texte, chargeur=_Chargeur):
    """Les documents d'un fichier YAML."""
    if m := _FIN_DE_LIGNE_YAML.search(texte):
        raise ErreurLecture(f"caractère U+{ord(m.group()):04X}, que les outils ne lisent pas tous de la même façon")
    try:
        return list(yaml.load_all(texte, chargeur)) or [None]
    except yaml.YAMLError as e:
        raise ErreurLecture(f"YAML invalide : {str(e).splitlines()[0] if str(e) else 'erreur'}") from None
    except RecursionError:
        raise ErreurLecture("YAML trop imbriqué") from None


def _yaml_seul(texte, chargeur=_Chargeur):
    """Le document d'un fichier YAML qui n'en a qu'un."""
    documents = _yaml(texte, chargeur)
    if len(documents) > 1:
        raise ErreurLecture("YAML invalide : plusieurs documents")
    return documents[0]


def _table(valeur, quoi):
    if valeur is None:
        return {}
    if not isinstance(valeur, dict):
        raise ErreurLecture(f"{quoi} : table attendue")
    return valeur


def _chaine(valeur, quoi):
    if not isinstance(valeur, str):
        raise ErreurLecture(f"{quoi} : chaîne attendue")
    return valeur


def _texte(valeur):
    """Valeur scalaire YAML ou JSON en texte (un YAML lit `version: 8` comme un entier)."""
    if isinstance(valeur, bool) or valeur is None:
        return ""
    return str(valeur) if isinstance(valeur, (str, int, float)) else ""


def _ligne_cle_json(lignes, cle, debut=1):
    """Première ligne `"cle":` à partir de `debut` ; 1 sinon."""
    motif = re.compile(r'"' + re.escape(json.dumps(cle, ensure_ascii=False)[1:-1]) + r'"\s*:')
    for i in range(max(debut, 1) - 1, len(lignes)):
        if motif.search(lignes[i]):
            return i + 1
    return 1


def _index_cles_json(lignes):
    """Ligne de la première occurrence de chaque clé `"…": {` du fichier."""
    index = {}
    for i, ligne in enumerate(lignes):
        for m in re.finditer(r'"((?:[^"\\]|\\.)*)"\s*:\s*\{', ligne):
            index.setdefault(m.group(1), i + 1)
    return index


def _index_cles_yaml(lignes):
    """Ligne de la première occurrence de chaque clé YAML seule sur sa ligne (`clé:`)."""
    index = {}
    for i, ligne in enumerate(lignes):
        s = ligne.strip()
        if not s.endswith(":") or s.startswith("#") or len(s) < 2:
            continue
        cle = s[:-1].strip()
        if len(cle) >= 2 and cle[0] == cle[-1] and cle[0] in "'\"":
            cle = cle[1:-1]
        index.setdefault(cle, i + 1)
    return index


def _source(spec):
    """Ce qui remplace le registre dans une spécification de dépendance ; None sinon."""
    spec = spec.strip()
    if _SOURCE.match(spec) or _RACCOURCI_GITHUB.match(spec):
        return masquer_identifiants_url(spec)
    return None


def _exacte(spec):
    spec = spec.strip()
    if spec.startswith("npm:") and "@" in spec[5:]:
        spec = spec[spec.rindex("@") + 1:]
    return bool(_EXACTE.match(spec))


def _contraintes(table, quoi):
    """{nom normalisé: {contrainte}} d'une table de dépendances recopiée par un lockfile."""
    resultat = {}
    for section in SECTIONS:
        for nom, spec in _table(table.get(section), f"{quoi} {section}").items():
            resultat.setdefault(normaliser_nom(ECO, nom), set()).add(_spec_recopiee(spec))
    return resultat


def _spec_recopiee(spec):
    """Contrainte recopiée par un lockfile, normalisée et masquée comme une déclaration."""
    return normaliser_spec(masquer_identifiants_url(_texte(spec)))


def _manifeste_couvert(dossier, chemin):
    return posixpath.normpath(posixpath.join(dossier, chemin, "package.json"))


def _registre(fichier, lignes, url, numero):
    url = url.strip()
    return Registre(masquer_identifiants_url(url), hote_url(url), citer(fichier, lignes, numero))


# --- package.json ---------------------------------------------------------------------


def _package_json(fichier, lignes, doc, ajout):
    doc = _table(doc, "package.json")
    declarations = []
    for section in SECTIONS:
        debut = _ligne_cle_json(lignes, section)
        for nom, spec in _table(doc.get(section), section).items():
            spec = _chaine(spec, f"{section}.{nom}")
            ligne = citer(fichier, lignes, _ligne_cle_json(lignes, nom, debut))
            source = _source(spec)
            declarations.append(Declaration(ECO, nom, masquer_identifiants_url(spec), ligne,
                                            source is None and _exacte(spec), source,
                                            pair=section == "peerDependencies"))
    debut = _ligne_cle_json(lignes, "scripts")
    scripts = _table(doc.get("scripts"), "scripts")
    for nom in SCRIPTS_INSTALLATION:
        if nom in scripts:
            _chaine(scripts[nom], f"scripts.{nom}")
            ajout.scripts.append(citer(fichier, lignes, _ligne_cle_json(lignes, nom, debut)))
    ajout.declarations = declarations
    ajout.nom = doc["name"] if isinstance(doc.get("name"), str) and doc["name"].strip() else None
    ajout.espace = bool(doc.get("workspaces"))
    resolutions = doc.get("resolutions")  # Yarn ignore, sans refuser le fichier, un réglage mal écrit
    for cle, valeur in resolutions.items() if isinstance(resolutions, dict) else ():
        m = re.search(r"(?:^|/)((?:@[^/]+/)?[^/]+)$", cle)  # « parent/**/paquet » : le dernier nom est remplacé
        if m and isinstance(valeur, str):
            ajout.resolutions.add((m.group(1), masquer_identifiants_url(valeur.strip())))
    pnpm = doc.get("pnpm")
    ajout.remplacements = _remplacements(resolutions) | _remplacements(pnpm.get("overrides") if isinstance(pnpm, dict) else None)


def _catalogues(doc, verrou, defaut):
    """Contraintes que `catalog:` et `catalog:nom` désignent. `defaut` : les noms du catalogue par défaut,
    que pnpm nomme aussi « default »."""
    nommes = doc.get("catalogs")
    resultat = {}
    for nom, catalogue in [("", doc.get("catalog")), *(nommes.items() if isinstance(nommes, dict) else ())]:
        for paquet, spec in catalogue.items() if isinstance(catalogue, dict) else ():
            if isinstance(spec, str):
                for n in defaut if nom in defaut else (nom,):
                    resultat[verrou, n, normaliser_nom(ECO, str(paquet))] = masquer_identifiants_url(spec.strip())
    return resultat


_NOM_PAQUET = r"(?:@[^/@]+/)?[^/@]+"


def _remplacements(table):
    """Contraintes que pnpm et Yarn remplacent, sélecteurs lus comme eux : `parent@1>nom@^1` pour pnpm,
    `parent/nom@npm:^1` pour Yarn. Les plages qu'ils visent ne sont pas gardées."""
    resultat = set()
    for cle, valeur in table.items() if isinstance(table, dict) else ():
        if not isinstance(cle, str) or not isinstance(valeur, str):
            continue
        if m := re.search(r"[^ |@]>", cle):
            parent, cible = cle[:m.start() + 1], cle[m.end():]
        elif m := re.search(rf"(?:^|/)({_NOM_PAQUET}(?:@[^/]+)?)$", cle):
            parent, cible = cle[:m.start()], m.group(1)
        else:
            parent, cible = "", cle
        parent, cible = (re.match(_NOM_PAQUET, s) for s in (parent, cible))
        if cible:
            resultat.add((parent and parent.group(), normaliser_nom(ECO, cible.group()), masquer_identifiants_url(valeur.strip())))
    return resultat


# --- Ce qu'un lockfile installe -------------------------------------------------------

_HTTP = re.compile(r"(?i)^https?:")
_ARCHIVE = re.compile(r"(?i)\.(?:tgz|tar|tar\.gz)$")
_DOSSIER = re.compile(r"(?i)^(?:file:|link:|portal:|workspace:|\.{1,2}/|/|~/)")
# …/<paquet>/-/<paquet>-<version>.tgz ; Artifactory répète la portée dans le nom du fichier.
_ADRESSE_REGISTRE = re.compile(r"(?:^|/)((?:@[^/]+/)?([^/]+))/-/(?:@[^/]+/)?([^/]+)\.tgz$")
# GitHub Packages : /download/@portée/<paquet>/<version>/<somme>.
_ADRESSE_GITHUB = re.compile(r"/download/(@[^/]+/[^/]+)/([^/]+)/[0-9a-f]{40,}")
# Un autre nom ne désigne aucun paquet, mais peut en cacher un : Yarn installe malin pour « malin?x ».
NOM_REGISTRE = re.compile(r"(?=.{1,214}$)(?:@(?!\.)[\w.~!'()*-]+/)?(?!\.)[\w.~!'()*-]+", re.A)


def paquet_de_l_adresse(url):
    """(nom, version) du paquet qu'une adresse de registre npm désigne ; None si elle a une autre
    forme. npm la lit selon WHATWG : « \\ » y vaut « / », et « https:hôte » « https://hôte »."""
    try:
        chemin = posixpath.normpath(unquote(urlsplit(re.sub(r"(?i)^(https?:)/*", r"\1//", url.replace("\\", "/"))).path))
    except ValueError:
        return None
    if m := _ADRESSE_GITHUB.fullmatch(chemin):
        return m.group(1), m.group(2)
    m = _ADRESSE_REGISTRE.search(chemin)
    if m is None or not m.group(3).startswith(m.group(2) + "-"):
        return None
    return m.group(1), m.group(3)[len(m.group(2)) + 1:]


_FORGES = {"github": "github.com", "gitlab": "gitlab.com", "bitbucket": "bitbucket.org"}
_RACCOURCI = re.compile(r"(?i)(?:(github|gitlab|bitbucket):)?([\w.-]+/[\w.-]+)", re.A)
_ADRESSE_GIT = re.compile(r"(?i)(?:(?:git\+)?(?:https?|ssh|git)://(?:[^/@]*@)?([^/:]+)(?::\d+)?/|(?:[\w.*-]+@)?([\w.-]+\.[\w-]+)[:/])(.+)", re.A)


def _depot_git(spec):
    """Dépôt git qu'une dépendance ou une adresse désigne (`github.com/o/r`), de quelque façon qu'elle soit
    écrite ; None si elle n'en désigne pas."""
    spec = re.split(r"[?#]", spec, maxsplit=1)[0]
    if _DOSSIER.match(spec):
        return None
    if m := _RACCOURCI.fullmatch(spec):
        hote, chemin = _FORGES[(m.group(1) or "github").lower()], m.group(2)
    elif m := _ADRESSE_GIT.fullmatch(spec):
        hote, chemin = (m.group(1) or m.group(2)).lower(), m.group(3)
    else:
        return None
    hote = {"codeload.github.com": "github.com", "www.github.com": "github.com"}.get(hote, hote)
    morceaux = posixpath.normpath("/" + unquote(chemin).replace("\\", "/")).lstrip("/").split("/")
    if hote in _FORGES.values():
        morceaux = morceaux[3:5] if morceaux[:3] == ["api", "v4", "projects"] else morceaux[:2]  # API de GitLab
    elif not morceaux[-1].endswith(".git"):
        return None
    if len(morceaux) < 2:
        return None
    return f"{hote}/{'/'.join(morceaux).removesuffix('.git')}".lower()


def _depot_annonce(adresse, plages):
    """Chaque plage désigne-t-elle le dépôt git de cette adresse ? L'entrée dit alors ce qu'elle installe,
    même si l'adresse ne nomme pas de paquet."""
    depot = _depot_git(adresse)
    return depot is not None and bool(plages) and all(_depot_git(_sans_patch(p)) == depot for p in plages)


def origines(demande):
    """Ce qu'une contrainte ou une adresse désigne : l'adresse sans son fragment, et le dépôt git."""
    return {adresse_lue(demande).partition("#")[0], _depot_git(demande)} - {None}


def _nom_et_version(spec):
    """`nom@version` ; l'arobase d'une portée ne sépare rien."""
    i = spec.rfind("@")
    return (spec[:i], spec[i + 1:]) if i > 0 else (spec, "")


def _version_fixee(version):
    """La version si elle est exacte, sans les « = » et « v » que npm ignore ; vide sinon."""
    version = version.strip().lstrip("= ")
    return version.removeprefix("v") if _EXACTE.match(version) else ""


def _comparer(outil, noms, version, reel):
    """(paquets, écart ou None) d'une entrée qui annonce `noms` à cette version, et fait installer `reel`."""
    fixee = _version_fixee(version)
    paquets = [reel, *((n, fixee) for n in noms)] if fixee else [reel]
    autre = next((n for n in noms if n != reel[0]), None)
    if autre is None and (not version or reel[1].partition("+")[0] == fixee.partition("+")[0]):
        return paquets, None
    return paquets, f"annonce {(autre or reel[0])[:80]} {version[:60]}, {outil} installe {reel[0][:80]} {reel[1][:60]}"


def _non_fixee(quoi):
    return f"{quoi} : la version installée n'est pas fixée"


def _paquet_verrou(paquet, version, ligne, source, installes, ecarts, script=False, **champs):
    installes = tuple(dict.fromkeys(installes))
    if invalide := next((n for n, _ in installes if not NOM_REGISTRE.fullmatch(n)), None):
        ecarts = [*ecarts, f"nom « {invalide[:80]} », qu'aucun registre n'accepte"]
    return Paquet(paquet, version, ligne, source, script, installes=installes,
                  ecart=" ; ".join(e for e in ecarts if e) or None, **champs)


# --- package-lock.json et npm-shrinkwrap.json -----------------------------------------

VERROUS_NPM = ("package-lock.json", "npm-shrinkwrap.json")
_CHAMPS_NPM = {"name", "version", "resolved", "link"}


def _ce_que_npm_installe(dossier, nom, version, resolu):
    """(paquets que npm peut installer, écart avec ce que l'entrée annonce ou None). `dossier` est
    le nom sous node_modules ; `resolu`, ce qui remplace le registre, ou None. Vérifié avec npm
    10.9.9 : l'adresse décide du paquet, pas `name` ni `version` ; et npm lit ce qui n'est ni une
    adresse ni un chemin comme une version, une étiquette ou un alias du registre, alors
    qu'osv-scanner y voit un paquet local, qu'il ne compare pas."""
    fixee = _version_fixee(version)
    annonce = (nom, fixee)
    if resolu is None:
        if not version:
            return [], None  # npm retire l'entrée
        return [annonce], None if fixee else _non_fixee(f"version « {version[:60]} »")
    if _HTTP.match(resolu):
        reel = paquet_de_l_adresse(resolu)
        return ([annonce], None) if reel is None else _comparer("npm", [nom], version, reel)
    if _SOURCE.match(resolu):
        vcs = not re.match(r"(?i)file:|link:|portal:|[./~]", resolu)
        return [annonce] if vcs or _ARCHIVE.search(resolu) else [], None  # un dossier ne vient d'aucun registre
    _, alias, cible = resolu.rpartition("npm:")
    vrai_nom, etiquette = _nom_et_version(cible) if alias else (dossier, resolu.rpartition("@")[2])
    vraie = _version_fixee(etiquette)
    suite = f"npm installe {vrai_nom[:80]} {vraie[:60]}" if vraie else "la version installée n'est pas fixée"
    return [(vrai_nom, vraie), annonce], f"« {resolu[:60]} » au lieu d'une adresse : {suite}"


def _paquet_npm(dossier, nom, entree, ligne, script=False):
    """Paquet d'une entrée de package-lock.json. `nom` : le nom annoncé, s'il n'est pas celui du dossier."""
    version, resolu = masquer_identifiants_url(_texte(entree.get("version"))), entree.get("resolved")
    affichee = version
    nom = nom if isinstance(nom, str) and nom else dossier
    if version.startswith("npm:"):
        nom, version = _nom_et_version(version[4:])
    if not isinstance(resolu, str) or not resolu:
        resolu, version = (version, "") if _source(version) else (None, version)
    resolu = resolu and masquer_identifiants_url(resolu)  # avant toute coupe
    installes, ecart = ([], None) if entree.get("link") else _ce_que_npm_installe(dossier, nom, version, resolu)
    if cles := sorted(c for c in entree if c.casefold() in _CHAMPS_NPM and c not in _CHAMPS_NPM):
        # osv-scanner lit les clés sans tenir compte de la casse : « Link » lui fait ignorer l'entrée.
        ecart = " ; ".join(e for e in (ecart, f"clé « {cles[0]} », que npm ignore et que d'autres outils lisent") if e)
    adresse = resolu is not None and (_HTTP.match(resolu) or _SOURCE.match(resolu) or entree.get("link"))
    return _paquet_verrou(dossier, affichee, ligne, resolu if adresse else None, installes, [ecart], script,
                          adresse_opaque=bool(resolu and _HTTP.match(resolu)) and paquet_de_l_adresse(resolu) is None)


def _package_lock(fichier, lignes, doc, ajout):
    doc = _table(doc, fichier)
    dossier = dossier_de(fichier)
    index = _index_cles_json(lignes)
    paquets, recopie = [], {}
    if doc.get("packages") is not None:  # nul, npm lit `dependencies`
        for cle, entree in _table(doc["packages"], "packages").items():
            entree = _table(entree, f"packages.{cle}")
            chemin = posixpath.normpath(cle) if cle else ""  # npm lit la clé comme un chemin
            if "/node_modules/" not in f"/{chemin}":
                recopie[_manifeste_couvert(dossier, cle)] = _contraintes(entree, f"packages.{cle}")
                continue
            paquets.append(_paquet_npm(chemin.rpartition("node_modules/")[2], entree.get("name"), entree,
                                       citer(fichier, lignes, index.get(cle, 1)), entree.get("hasInstallScript") is True))
    else:
        # lockfileVersion 1 : arbre `dependencies` imbriqué, parcouru sans récursion.
        pile = [(nom, entree) for nom, entree in reversed(list(_table(doc.get("dependencies"), "dependencies").items()))]
        while pile:
            nom, entree = pile.pop()
            entree = _table(entree, f"dependencies.{nom}")
            paquets.append(_paquet_npm(nom, None, entree, citer(fichier, lignes, index.get(nom, 1))))
            pile += reversed(list(_table(entree.get("dependencies"), f"dependencies.{nom}.dependencies").items()))
    ajout.verrous.append(Verrou(ECO, fichier, paquets, recopie))


# --- pnpm-lock.yaml -------------------------------------------------------------------


def _pnpm_lock(fichier, lignes, docs, ajout):
    """pnpm 11 écrit deux documents : les outils qu'il installe pour lui-même, puis le projet."""
    dossier, index = dossier_de(fichier), _index_cles_yaml(lignes)
    valeurs = {}  # ligne de la première occurrence de chaque valeur écrite telle quelle
    for i, ligne in enumerate(lignes):
        valeurs.setdefault(ligne.partition(": ")[2].strip().strip("'\""), i + 1)
    d_une_branche = posixpath.basename(fichier) != "pnpm-lock.yaml"
    paquets, recopie = [], {}
    for doc in docs:
        majeure = re.match(r"\d+", _texte(doc.get("lockfileVersion")))
        format_ = int(majeure.group()[:9]) if majeure else 9
        if format_ > 9:
            raise ErreurLecture(f"lockfileVersion {format_} : format inconnu")
        catalogues = _table(doc.get("catalogs"), "catalogs")
        importeurs = _table(doc.get("importers"), "importers")
        if not importeurs and any(k in doc for k in SECTIONS + ("specifiers",)):
            importeurs = {".": doc}  # projet seul, sans espace de travail
        for chemin, importeur in importeurs.items():
            importeur = _table(importeur, f"importers.{chemin}")
            contraintes = recopie.setdefault(_manifeste_couvert(dossier, str(chemin)), {})
            specifiers = _table(importeur.get("specifiers"), "specifiers")  # lockfileVersion 5
            for nom, spec in specifiers.items():
                contraintes.setdefault(normaliser_nom(ECO, nom), set()).add(_spec_recopiee(spec))
            for section in SECTIONS:
                for nom, valeur in _table(importeur.get(section), section).items():
                    spec, version = specifiers.get(nom), valeur
                    if isinstance(valeur, dict):  # lockfileVersion 6 et 9 : {specifier, version}
                        spec, version = valeur.get("specifier"), valeur.get("version")
                        contraintes.setdefault(normaliser_nom(ECO, nom), set()).add(_spec_recopiee(spec))
                    version = _texte(version)
                    if renvoi := _renvoi_pnpm(str(nom), _texte(spec), version, format_, catalogues):
                        numero = valeurs.get(version) or index.get(str(nom), 1)
                        paquets.append(_paquet_verrou(str(nom), "", citer(fichier, lignes, numero), None, *renvoi))
        for cle, entree, remarque in _entrees_pnpm(doc):
            paquets.append(_paquet_pnpm(masquer_identifiants_url(cle), entree, remarque,
                                        citer(fichier, lignes, index.get(cle, 1))))
    ajout.verrous.append(Verrou(ECO, fichier, paquets, recopie, d_une_branche))


def _renvoi_pnpm(nom, spec, version, format_, catalogues):
    """(paquets installés, écarts) d'une dépendance de `importers` qui renvoie à autre chose que ce que sa
    contrainte demande ; None sinon. Vérifié avec pnpm 10.28.0 : il installe ce que dit `version`, et ne
    compare que la contrainte à package.json."""
    cle = version.split("(", 1)[0]  # sans les paires
    if not cle or cle.startswith("link:") or (cle.startswith("file:") and not _ARCHIVE.search(cle)):
        return None  # un dossier : membre de l'espace de travail
    if format_ < 9:
        if "/" not in cle:
            return None  # une version, éventuellement suivie de ses paires
    elif not re.match(r"@|[^:@]+@", cle):  # rien d'autre qu'une version ou une adresse
        cle = f"{nom}@{cle}"
    demande = spec
    if spec.startswith("catalog:"):
        entree = _table(catalogues.get(spec[8:] or "default"), "catalogs").get(nom)
        demande = _texte(entree.get("specifier")) if isinstance(entree, dict) else ""
    _, autre, exacte = _cle_pnpm(cle)
    if fixee := _version_fixee(exacte):
        if autre == _nom_demande(nom, demande):
            return None
        cible, installes = f"{autre[:80]} {fixee[:60]}", [(autre, fixee)]
    else:
        adresse, depot = _adresse_de_cle(cle), _depot_git(demande)
        meme_genre = adresse.startswith("file:") == (_DOSSIER.match(demande) is not None)
        if _source(demande) and meme_genre and depot in (None, _depot_git(adresse)):
            return None
        cible, installes = version[:140], []
    return installes, [f"demandé en « {masquer_identifiants_url(spec)[:60]} », pnpm installe {masquer_identifiants_url(cible)}"]


def _nom_demande(nom, spec):
    """Paquet du registre qu'une contrainte demande pour la dépendance `nom` ; None si ce n'est pas un registre."""
    if _HTTP.match(spec):
        return (paquet_de_l_adresse(spec) or (None,))[0]
    if _source(spec):
        return None
    prefixe, _, reste = spec.partition(":")  # `npm:autre@^1.0.0`, ou le nom d'un registre de pnpm 11
    if prefixe == "npm" or "@" in reste[1:]:
        nom = _nom_et_version(reste)[0]
    return "@jsr/" + nom.lstrip("@").replace("/", "__") if prefixe == "jsr" else nom


def _adresse_de_cle(cle):
    """Adresse d'un paquet qui n'a qu'elle pour clé : `nom@https://…`, ou sans schéma aux formats 5 et 6."""
    arobase = cle.find("@", 1)
    if _SCHEMA.match(cle[arobase + 1:]):
        return cle[arobase + 1:]
    return cle if _SCHEMA.match(cle) else "https://" + cle.lstrip("@/")


def _entrees_pnpm(doc):
    """[(clé, entrée, remarque ou None)]. pnpm complète chaque entrée de `snapshots` par celle de
    `packages` : ce qui désigne un paquet n'est écrit que dans la seconde, mais il est lu dans les deux."""
    paquets = {str(cle): _table(e, f"packages.{cle}") for cle, e in _table(doc.get("packages"), "packages").items()}
    entrees = {cle: (cle, e, None) for cle, e in paquets.items()}
    for cle, instantane in _table(doc.get("snapshots"), "snapshots").items():
        instantane, ident = _table(instantane, f"snapshots.{cle}"), str(cle).split("(", 1)[0]
        if champ := next((c for c in ("resolution", "version", "name") if c in instantane), None):
            entrees[str(cle)] = (ident if ident in paquets else str(cle), {**instantane, **paquets.get(ident, {})},
                                 f"« {champ} » dans la section snapshots, où pnpm ne l'écrit pas")
            if ident != str(cle):
                entrees.pop(ident, None)
    return list(entrees.values())


TYPES_PNPM = ("directory", "git", "binary", "variations")


def _paquet_pnpm(cle, entree, remarque, ligne):
    """Paquet d'une entrée de pnpm-lock.yaml. Vérifié avec pnpm 10.28.0 : le type de la résolution
    décide, puis son adresse ; sans elles, le nom de la clé et la version de l'entrée. Les versions
    plus anciennes préfèrent le champ `name` : un désaccord est signalé."""
    hote, nom_cle, version_cle = _cle_pnpm(cle)
    champs = [masquer_identifiants_url(_texte(entree.get(c))) for c in ("name", "version")]
    noms = list(dict.fromkeys(n for n in (nom_cle, champs[0]) if n)) or [cle]
    fixees = list(dict.fromkeys(v for v in (_version_fixee(version_cle), _version_fixee(champs[1])) if v))
    version = champs[1] or version_cle
    annonces = list(product(noms, fixees or [""]))
    ecarts = [f"deux noms annoncés : {noms[0][:80]} et {noms[1][:80]}" if len(noms) > 1 else None,
              f"deux versions annoncées : {fixees[0][:60]} et {fixees[1][:60]}" if len(fixees) > 1 else None]
    resolution = _table(entree.get("resolution"), f"packages.{cle[:80]}.resolution")
    genre, tarball = resolution.get("type"), adresse_lue(_texte(resolution.get("tarball")))
    if genre is not None and genre not in TYPES_PNPM:  # `remoteTarball` : pnpm suit l'adresse, sans l'écrire ainsi
        ecarts.append(f"type « {str(genre)[:40]} », que pnpm n'écrit pas")
    source, local, opaque, installes = None, False, False, annonces
    if genre == "directory" or (not resolution and cle.partition("@")[2].startswith("file:") and not _ARCHIVE.search(cle)):
        source, local, installes = _texte(resolution.get("directory")) or cle.partition("@")[2], True, []
        ecarts = []
    elif genre == "git":
        source = "git+" + _texte(resolution.get("repo"))
        if isinstance(resolution.get("commit"), str):
            source += "#" + resolution["commit"]
    elif genre in ("binary", "variations"):  # Node.js, Deno et Bun, un fichier par système
        fichiers = _fichiers_pnpm(resolution)
        urls = [adresse_lue(u) for _, u in fichiers if u]
        source = next((u for u in urls if hote_url(u) != "nodejs.org"), urls[0] if urls else None)
        reels = [r for r in map(paquet_de_l_adresse, urls) if r is not None]
        installes = [*reels, *annonces]
        hotes = sorted({hote_url(u) or "?" for u in urls} - {"nodejs.org"})
        if not re.match(r"(?:node|deno|bun)@runtime:", cle):
            ecarts.append(f"type « {genre} », que pnpm n'écrit que pour Node.js, Deno et Bun")
        elif reels:
            ecarts.append(f"annonce {noms[0]} {version[:60]}, pnpm installe {reels[0][0][:80]} {reels[0][1][:60]}")
        elif any(g != "binary" or not u for g, u in fichiers):
            ecarts.append("fichier qui n'est pas un « binary » muni d'une adresse, que pnpm n'écrit pas")
        elif len(hotes) > 1:
            ecarts.append(f"fichiers pris sur plusieurs hôtes : {hotes[0][:80]} et {hotes[1][:80]}")
        else:
            opaque = not all(re.search(rf"/{nom_cle}-[^/]*$", re.split(r"[?#]", u, maxsplit=1)[0]) for u in urls)
    elif tarball:
        # pnpm complète l'adresse par celle du registre : « //hôte/… » en change, « a/-/a-1.0.0.tgz » non.
        adresse = masquer_identifiants_url(re.sub(r"^[\\/]{2,}", "https://", tarball))
        reel = paquet_de_l_adresse(adresse)
        if _SCHEMA.match(adresse):
            source = adresse
            opaque = reel is None and _HTTP.match(adresse) is not None and not _depot_annonce(adresse, [_adresse_de_cle(cle)])
        elif reel is None:
            ecarts.append(f"« {adresse[:60]} » au lieu d'une adresse : rien ne dit ce que pnpm installe")
        if reel is not None:
            paquets, ecart = _comparer("pnpm", noms, version if fixees else "", reel)
            installes = [*paquets, *annonces] if fixees else paquets
            ecarts.append(ecart)
    else:
        source = f"https://{hote}/" if hote else None
        if not fixees and not _SOURCE.match(version_cle):
            ecarts.append(_non_fixee(f"version « {version[:60]} »"))
    if genre not in ("git", "directory") and (ignore := next((c for c in ("commit", "repo") if c in resolution), None)):
        ecarts.append(f"champ « {ignore} » que pnpm ignore et que d'autres outils lisent")
    return _paquet_verrou(noms[0], version, ligne, source and masquer_identifiants_url(source), installes, [*ecarts, remarque],
                          entree.get("requiresBuild") is True, local=local, adresse_opaque=opaque)


def _fichiers_pnpm(resolution):
    """(type, adresse) de chaque fichier d'une résolution `binary` ou `variations` ; `tarball` compte pour
    une adresse : pnpm le suit dans une variante qui n'est pas un `binary`."""
    if resolution["type"] == "variations":
        variantes = resolution.get("variants")
        resolutions = [v.get("resolution") if isinstance(v, dict) else v for v in variantes] if isinstance(variantes, list) else [None]
    else:
        resolutions = [resolution]
    resolutions = [r if isinstance(r, dict) else {} for r in resolutions]
    return [(r.get("type"), _texte(r.get("url")) or _texte(r.get("tarball"))) for r in resolutions]


def _cle_pnpm(cle):
    """(hôte, nom, version) d'une clé ; None et vide pour ce qu'elle ne dit pas. Formats 5 et 6 : l'hôte
    d'un autre registre peut précéder le chemin, et une dépendance git n'y a que son adresse. pnpm 11 :
    un registre nommé peut précéder la version."""
    premier, barre, reste = cle.partition("/")
    hote = premier if barre and re.fullmatch(r"[\w-]+(?:\.[\w-]+)+(?::\d+)?|localhost(?::\d+)?", premier) else None
    nom, version = _nom_version_pnpm(f"/{reste}" if hote else cle)
    adresse = cle.startswith("file:") or re.match(r"@[^/@]+/[^/@]+/", cle)  # formats 5 et 6 : « @hôte/chemin »
    if hote and not _version_fixee(version) or not version or adresse:
        return None, None, ""
    return hote, nom, re.sub(r"^[\w-]+:(?=\d)", "", version)


def _nom_version_pnpm(cle):
    """Nom et version d'une clé de `packages` : `/nom/1.0.0` (v5), `/nom@1.0.0` (v6),
    `nom@1.0.0(pair@2.0.0)` (v9), `@portée/nom@1.0.0`."""
    cle = cle.lstrip("/").split("(", 1)[0]
    portee = ""
    if cle.startswith("@") and "/" in cle:
        portee, cle = cle.split("/", 1)
        portee += "/"
    arobase, barre = cle.find("@"), cle.find("/")
    if arobase > 0 and (barre < 0 or arobase < barre):  # v6, v9 : nom@version, la version peut être une URL
        return portee + cle[:arobase], cle[arobase + 1:]
    if barre > 0:  # v5 : nom/version_pairs
        return portee + cle[:barre], cle[barre + 1:].split("_", 1)[0]
    return portee + cle, ""


# --- yarn.lock ------------------------------------------------------------------------


def _yarn_lock(fichier, texte, lignes, ajout):
    try:
        entrees, erreur = _analyser_yarn(texte), None
    except ErreurLecture as e:
        entrees, erreur = [], e
    except RecursionError:
        raise ErreurLecture("yarn.lock trop imbriqué") from None
    if erreur is None and not any("__metadata" in cles for cles, _, _ in entrees):
        _yarn_v1(fichier, texte, lignes, entrees, ajout)
        return
    try:
        doc = _table(_yaml_seul(texte, _ChargeurVerrou), "yarn.lock")
    except ErreurLecture as e:
        raise e if erreur is None or "__metadata" in texte else erreur from None
    if "__metadata" not in doc:
        raise erreur or ErreurLecture("format inconnu")
    _yarn_berry(fichier, lignes, doc, ajout)


def _descripteur(descripteur):
    """Nom et plage d'un descripteur `nom@plage` ; le nom peut porter une portée (`@p/n`)."""
    descripteur = masquer_identifiants_url(descripteur.strip())
    arobase = descripteur.find("@", 1)
    if arobase < 0:
        raise ErreurLecture(f"descripteur illisible : {descripteur[:80]}")
    return descripteur[:arobase], descripteur[arobase + 1:]


ALIAS_MAX = 20  # aucun outil n'en imbrique autant : au-delà, le fichier cherche à ralentir la lecture


def _sans_patch(plage):
    """Plage du paquet qu'un `patch:` de Yarn 2 et suivants corrige, ou la plage elle-même."""
    for _ in range(ALIAS_MAX):
        if not plage.startswith("patch:"):
            return plage
        plage = _descripteur(unquote(plage[6:].partition("#")[0]))[1]
    raise ErreurLecture("trop d'alias imbriqués")


def _nom_reel(nom, plage, v1):
    """Nom du paquet d'un descripteur : la cible d'un alias `npm:`, ou du paquet qu'un `patch:` corrige."""
    for _ in range(ALIAS_MAX):
        if plage.startswith("patch:") and not v1:
            nom, plage = _descripteur(unquote(plage[6:].partition("#")[0]))
        elif plage.startswith("npm:") and "@" in plage[5:]:
            nom, plage = _descripteur(plage[4:])
        else:
            # `npm:sain` : l'alias d'une version quelconque pour Yarn 1, une étiquette pour Yarn 2.
            return plage[4:] if v1 and plage.startswith("npm:") else nom
    raise ErreurLecture("trop d'alias imbriqués")


# Jetons de yarn.lock, dans l'ordre où Yarn 1.22.22 les essaie.
_JETON_YARN = re.compile(r"""(?P<fin>\r?\n|\r)|(?P<commentaire>\#[^\n]*)|(?P<espaces>\ +)|(?P<texte>"(?:[^"\\]|\\.)*")|(?P<nombre>[0-9]+)
                             |(?P<booleen>true|false)|(?P<deux_points>:)|(?P<virgule>,)|(?P<mot>[a-zA-Z/.\-][^:\ \n\r,]*)""", re.X | re.S)
_MOT_YARN = r'(?:"(?:[^"\\]|\\[\\"])*"|[A-Za-z][^\s:",\\\[\]]*)'
_VALEUR_YARN = rf"(?:{_MOT_YARN}|true|false|\d+)"
_LIGNE_YARN = re.compile(rf"{_MOT_YARN}(?:, {_MOT_YARN})*:|  {_MOT_YARN}(?::| {_VALEUR_YARN})|    {_MOT_YARN} {_VALEUR_YARN}")


def _jetons_yarn(texte):
    """(genre, valeur, position). Les espaces ne comptent qu'en début de ligne : deux par niveau."""
    position, debut_de_ligne = 0, False
    while position < len(texte):
        m = _JETON_YARN.match(texte, position)
        genre, valeur = (m.lastgroup, m.group()) if m else (None, None)
        if genre == "texte":
            try:
                genre, valeur = "mot", json.loads(valeur)
            except ValueError:
                genre = None
        if genre is None or (genre == "espaces" and debut_de_ligne and len(valeur) % 2):
            raise ErreurLecture(f"yarn.lock illisible ligne {texte.count(chr(10), 0, position) + 1}")
        if genre == "espaces" and debut_de_ligne:
            yield "retrait", len(valeur) // 2, position
        elif genre not in ("espaces", "commentaire"):
            yield genre, valeur, position
        debut_de_ligne = genre == "fin" and valeur.endswith("\n")
        position = m.end()
    yield "bout", None, position


def _analyser_yarn(texte):
    """[(clés, valeur, position)] d'un yarn.lock de Yarn 1, lu comme Yarn 1.22.22 le lit : la valeur
    est un texte, ou la même liste pour une table. Les répétitions sont gardées : la dernière l'emporte."""
    jetons = _jetons_yarn(texte)
    jeton = next(jetons)

    def refuser():
        raise ErreurLecture(f"yarn.lock illisible ligne {texte.count(chr(10), 0, jeton[2]) + 1}")

    def table(retrait):
        nonlocal jeton
        entrees = []
        while jeton[0] != "bout":
            genre, valeur, position = jeton
            if genre == "fin":
                jeton = next(jetons)
                if retrait:
                    if jeton[:2] != ("retrait", retrait):
                        break
                    jeton = next(jetons)
            elif genre == "retrait":
                if valeur != retrait:
                    break
                jeton = next(jetons)
            elif genre == "mot" and valeur:
                cles = [valeur]
                jeton = next(jetons)
                while jeton[0] == "virgule":
                    jeton = next(jetons)
                    if jeton[0] != "mot" or not jeton[1]:
                        refuser()
                    cles.append(jeton[1])
                    jeton = next(jetons)
                deux_points = jeton[0] == "deux_points"
                if deux_points:
                    jeton = next(jetons)
                if jeton[0] in ("mot", "nombre", "booleen"):
                    entrees.append((cles, jeton[1], position))
                    jeton = next(jetons)
                elif deux_points:
                    entrees.append((cles, table(retrait + 1), position))
                    if retrait and jeton[0] != "retrait":
                        break
                else:
                    refuser()
            else:
                refuser()
        return entrees

    entrees = table(0)
    if jeton[0] != "bout":  # Yarn ignore la suite, sans le dire
        refuser()
    return entrees


def _yarn_v1(fichier, texte, lignes, entrees, ajout):
    paquets, contraintes = [], {}
    debuts = list(accumulate(map(len, texte.splitlines(keepends=True)), initial=0))
    for cles, valeur, position in entrees:
        descripteurs = [_descripteur(c) for c in cles]
        for nom, plage in descripteurs:
            contraintes.setdefault(normaliser_nom(ECO, nom), set()).add(_spec_recopiee(plage))
        ligne = citer(fichier, lignes, bisect_right(debuts, position))
        if isinstance(valeur, str):
            cible = masquer_identifiants_url(valeur)[:80]
            paquets.append(_paquet_verrou(descripteurs[0][0], "", ligne, None, [(_nom_reel(*d, v1=True), "") for d in descripteurs],
                                          [f"renvoi vers « {cible} », que Yarn n'écrit pas"]))
            continue
        champs, etranges, lus = {}, [], [(cles, valeur, position)]
        for noms, contenu, ou in valeur:
            for nom in noms:
                if nom in champs:
                    etranges.append(ou)
                champs[nom] = contenu if isinstance(contenu, str) else ""
        for _, contenu, ou in lus:
            if not _LIGNE_YARN.fullmatch(lignes[bisect_right(debuts, ou) - 1]):
                etranges.append(ou)
            lus += contenu if isinstance(contenu, list) else []
        remarque = f"ligne {bisect_right(debuts, min(etranges))}, que Yarn n'écrit pas ainsi" if etranges else None
        paquets.append(_paquet_yarn_v1(descripteurs, champs, ligne, remarque))
    ajout.verrous.append(Verrou(ECO, fichier, paquets, {"*": contraintes}))


def _paquet_yarn_v1(descripteurs, champs, ligne, remarque):
    """Paquet d'une entrée de Yarn 1. Vérifié avec Yarn 1.22.22 : `resolved` décide, sans contrôle du nom
    ni de la version ; sans lui, chaque nom de l'en-tête vient du registre, sauf ceux d'un dossier."""
    remplaces = {}
    version, resolu = (masquer_identifiants_url(champs.get(c, "")) for c in ("version", "resolved"))
    fixee, source, opaque = _version_fixee(version), resolu or None, False
    noms = list(dict.fromkeys(_nom_reel(n, p, v1=True) for n, p in descripteurs))
    venus = list(dict.fromkeys(_nom_reel(n, p, v1=True) for n, p in descripteurs
                               if not _DOSSIER.match(p) or _ARCHIVE.search(p)))
    annonces = [(n, fixee) for n in noms]
    etranger = next((f"{n}@{p}" for n, p in descripteurs if p.startswith(("patch:", "workspace:"))), None)
    ecarts = [f"en-tête « {etranger[:60]} », que Yarn 1 n'écrit pas" if etranger else None, remarque]
    reel = paquet_de_l_adresse(resolu)
    if not resolu:
        annonces = [(n, fixee) for n in venus]
        if len(venus) > 1:
            ecarts.insert(0, f"une seule entrée pour {venus[0][:80]} et {venus[1][:80]}")
        if venus and not fixee:
            ecarts.insert(0, _non_fixee(f"version « {version[:60]} »"))
    elif _HTTP.match(resolu) and reel:
        # `resolutions` peut remplacer un paquet par un alias : son nom d'origine reste dans l'en-tête, avec
        # la valeur exacte du réglage. La règle vérifie que package.json le demande.
        for n, p in descripteurs:
            if n != reel[0] == _nom_reel(n, p, v1=True):
                remplaces.setdefault(n, []).append(p)
        originaux = {n for n, p in descripteurs if _nom_reel(n, p, v1=True) != reel[0]}
        noms = list(dict.fromkeys(reel[0] if n in remplaces else _nom_reel(n, p, v1=True) for n, p in descripteurs))
        remplaces = {n: alias for n, alias in remplaces.items() if n in originaux}
        annonces, ecart = _comparer("Yarn", noms, version, reel)
        ecarts.insert(0, ecart)
    elif _HTTP.match(resolu):
        opaque = not _depot_annonce(resolu, [p for _, p in descripteurs])
    elif reel and not _SCHEMA.match(resolu):  # complétée par l'adresse du registre
        source, annonces = None, [reel, *annonces]
        ecarts.insert(0, f"« {resolu[:60]} » au lieu d'une adresse : Yarn installe {reel[0][:80]} {reel[1][:60]}")
    elif not _SOURCE.match(resolu) and not any(_source(p) for _, p in descripteurs) \
            and resolu.partition("#")[0] not in {f"{n.replace('/', '-')}-{fixee}.tgz" for n in noms}:  # miroir hors ligne
        ecarts.insert(0, f"« {resolu[:60]} » au lieu d'une adresse : rien ne dit ce que Yarn installe")
    return _paquet_verrou(descripteurs[0][0], version, ligne, source, annonces, ecarts, adresse_opaque=opaque,
                          remplaces=tuple((n, tuple(alias)) for n, alias in remplaces.items()))


def _yarn_berry(fichier, lignes, doc, ajout):
    index = _index_cles_yaml(lignes)
    paquets, contraintes = [], {}
    for cle, entree in doc.items():
        if cle == "__metadata":
            continue
        entree = _table(entree, f"yarn.lock {str(cle)[:80]}")
        descripteurs = [_descripteur(d) for d in str(cle).split(",") if d.strip()]
        if not descripteurs:
            raise ErreurLecture("descripteur vide")
        for nom, plage in descripteurs:
            # Yarn écrit `npm:^1.0.0` pour la plage `^1.0.0` du manifeste ; un alias
            # `npm:bar@^1.0.0` reste tel quel, comme dans le manifeste.
            plage = plage[4:] if plage.startswith("npm:") and "@" not in plage[4:] else plage
            # Il ajoute au correctif d'un paquet le projet qui le porte : `patch:…#./x.patch::locator=…`.
            contraintes.setdefault(normaliser_nom(ECO, nom), set()).add(_spec_recopiee(plage.partition("::")[0]))
        paquets.append(_paquet_yarn_berry(descripteurs, entree, citer(fichier, lignes, index.get(str(cle), 1))))
    ajout.verrous.append(Verrou(ECO, fichier, paquets, {"*": contraintes}))


def _paquet_yarn_berry(descripteurs, entree, ligne):
    """Paquet d'une entrée de Yarn 2 et suivants. Lu dans le code de Yarn 4 : `resolution` décide ; l'en-tête
    ne fait qu'y renvoyer, et `version` n'est qu'affichée."""
    version, resolution = masquer_identifiants_url(_texte(entree.get("version"))), _texte(entree.get("resolution"))
    noms = list(dict.fromkeys(_nom_reel(n, p, v1=False) for n, p in descripteurs))
    fixee, source, opaque, ecarts = _version_fixee(version), None, False, []
    annonces = [(n, fixee) for n in noms]
    nom, reference = _descripteur(resolution) if resolution else (noms[0], "")
    for _ in range(ALIAS_MAX):
        if not reference.startswith("patch:"):
            break
        nom, reference = _descripteur(unquote(reference[6:].partition("#")[0]))
    else:
        raise ErreurLecture("trop d'alias imbriqués")
    reference, _, reglages = reference.partition("::")
    archive = masquer_identifiants_url(parse_qs(reglages).get("__archiveUrl", [""])[-1])
    adresse = archive or reference
    reel = paquet_de_l_adresse(adresse) if _HTTP.match(adresse) else None
    if not resolution:
        ecarts.append("pas de « resolution »")
    elif reference.startswith("npm:"):
        source, opaque = archive or None, bool(archive) and reel is None
        reel = reel or (nom, _version_fixee(reference[4:]))
        if not reel[1]:
            ecarts.append(_non_fixee(f"« {f'{nom}@{reference}'[:80]} »"))
            annonces.append(reel)
    elif _DOSSIER.match(reference) and not _ARCHIVE.search(reference.partition("#")[0]):
        annonces, source = [], None if reference.startswith("workspace:") else reference
    else:
        source = reference
        opaque = reel is None and _HTTP.match(reference) is not None and not _depot_annonce(reference, [p for _, p in descripteurs])
        reel = reel or (nom, fixee)
    if annonces and reel and reel[1]:
        annonces, ecart = _comparer("Yarn", noms, version, reel)
        ecarts.append(ecart)
    if isinstance(entree.get("resolved"), str):
        ecarts.append("champ « resolved » de Yarn 1 dans un lockfile de Yarn 2")
        cache = paquet_de_l_adresse(masquer_identifiants_url(entree["resolved"]))
        annonces += [cache] if cache else []
    return _paquet_verrou(descripteurs[0][0], version, ligne, source, annonces, ecarts, adresse_opaque=opaque)


# --- Configurations -------------------------------------------------------------------


def _npmrc(fichier, lignes, ajout):
    for i, ligne in enumerate(lignes):
        s = ligne.strip()
        if not s or s.startswith(("#", ";")) or "=" not in s:
            continue
        cle, valeur = (x.strip() for x in s.split("=", 1))
        if cle == "registry" or cle.endswith(":registry"):
            valeur = valeur.strip('"').strip("'")
            if valeur:
                ajout.registres.append(_registre(fichier, lignes, valeur, i + 1))


def _yarnrc(fichier, lignes, ajout):
    for i, ligne in enumerate(lignes):
        s = ligne.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r'^("[^"]*"|\S+)\s+(.+)$', s)
        if not m:
            continue
        cle, valeur = m.group(1).strip('"'), m.group(2).strip().strip('"')
        if (cle == "registry" or cle.endswith(":registry")) and valeur:
            ajout.registres.append(_registre(fichier, lignes, valeur, i + 1))
        elif cle == "yarn-path" and valeur:
            ajout.scripts.append(citer(fichier, lignes, i + 1))


def _yarnrc_yml(fichier, lignes, doc, ajout):
    ajout.catalogues = _catalogues(doc, "yarn.lock", ("",))
    serveurs = [doc.get("npmRegistryServer")]
    for portee, reglages in _table(doc.get("npmScopes"), "npmScopes").items():
        serveurs.append(_table(reglages, f"npmScopes.{portee}").get("npmRegistryServer"))
    debut = 1
    for url in serveurs:
        if isinstance(url, str) and url.strip():
            numero = ligne_dans(lignes, url.strip(), debut)
            ajout.registres.append(_registre(fichier, lignes, url, numero))
            debut = numero
    # Code du dépôt lancé par Yarn lui-même : sa propre version (`yarnPath`) et ses greffons.
    chemins = [doc.get("yarnPath")]
    greffons = doc.get("plugins")
    for greffon in greffons if isinstance(greffons, list) else []:
        chemins.append(greffon.get("path") if isinstance(greffon, dict) else greffon)
    for chemin in chemins:
        if isinstance(chemin, str) and chemin.strip():
            ajout.scripts.append(citer(fichier, lignes, ligne_dans(lignes, chemin.strip())))
