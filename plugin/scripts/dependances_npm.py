#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Lecture des fichiers de dépendances JavaScript et TypeScript, sans rien exécuter :
npm (`package.json`, `package-lock.json`, `npm-shrinkwrap.json`, `.npmrc`), pnpm
(`pnpm-lock.yaml`, `pnpm-workspace.yaml`, `.pnpmfile.cjs`) et Yarn (`yarn.lock` v1 et
Berry, `.yarnrc`, `.yarnrc.yml`).

Les fichiers YAML sont lus avec `yaml.safe_load`, qui ne construit aucun objet Python
arbitraire.
"""

from __future__ import annotations

import json
import posixpath
import re
from urllib.parse import unquote, urlsplit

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
_RACCOURCI_GITHUB = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:#.*)?$")


def reconnait(chemin: str) -> bool:
    return posixpath.basename(chemin) in NOMS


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
    elif nom == "pnpm-lock.yaml":
        _pnpm_lock(fichier, lignes, _table(_yaml(texte), nom), ajout)
    elif nom == "yarn.lock":
        _yarn_lock(fichier, texte, lignes, ajout)
    elif nom == ".npmrc":
        _npmrc(fichier, lignes, ajout)
    elif nom == ".yarnrc":
        _yarnrc(fichier, lignes, ajout)
    elif nom == ".yarnrc.yml":
        _yarnrc_yml(fichier, lignes, _table(_yaml(texte), nom), ajout)
    elif nom == ".pnpmfile.cjs":
        premiere = premiere_ligne_citable(lignes)
        if premiere is not None:
            ajout.scripts.append(citer(fichier, lignes, premiere))
    elif nom == "pnpm-workspace.yaml":
        paquets = _table(_yaml(texte), nom).get("packages")
        if paquets is not None and not isinstance(paquets, list):
            raise ErreurLecture("packages : liste attendue")
        ajout.espace = bool(paquets)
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
        self.verrous: list[Verrou] = []
        self.registres: list[Registre] = []

    def verser(self, inv: Inventaire, fichier_manifeste: str):
        inv.verrous += self.verrous
        inv.registres += self.registres
        if self.declarations is None and not self.scripts and not self.espace:
            return
        manifeste = next((m for m in inv.manifestes if m.ecosysteme == ECO and m.fichier == fichier_manifeste), None)
        if manifeste is None:
            manifeste = Manifeste(ECO, fichier_manifeste, [], [], False)
            inv.manifestes.append(manifeste)
        manifeste.declarations += self.declarations or []
        manifeste.nom = manifeste.nom or self.nom
        manifeste.scripts += self.scripts
        manifeste.espace_de_travail = manifeste.espace_de_travail or self.espace


# --- Outils communs -------------------------------------------------------------------


def _json(texte):
    try:
        return json.loads(texte)
    except json.JSONDecodeError as e:
        raise ErreurLecture(f"JSON invalide : {e}") from None
    except RecursionError:
        raise ErreurLecture("JSON trop imbriqué") from None


def _yaml(texte):
    try:
        return yaml.safe_load(texte)
    except yaml.YAMLError as e:
        raise ErreurLecture(f"YAML invalide : {str(e).splitlines()[0] if str(e) else 'erreur'}") from None
    except RecursionError:
        raise ErreurLecture("YAML trop imbriqué") from None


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


# --- package-lock.json et npm-shrinkwrap.json -----------------------------------------

VERROUS_NPM = ("package-lock.json", "npm-shrinkwrap.json")
_HTTP = re.compile(r"(?i)^https?:")
_ARCHIVE = re.compile(r"(?i)\.(?:tgz|tar|tar\.gz)$")
# …/<paquet>/-/<paquet>-<version>.tgz ; Artifactory répète la portée dans le nom du fichier.
_ADRESSE_REGISTRE = re.compile(r"(?:^|/)((?:@[^/]+/)?([^/]+))/-/(?:@[^/]+/)?([^/]+)\.tgz$")
_CHAMPS_NPM = {"name", "version", "resolved", "link"}


def paquet_de_l_adresse(url):
    """(nom, version) du paquet qu'une adresse de registre npm désigne ; None si elle a une autre
    forme. npm la lit selon WHATWG : « \\ » y vaut « / », et « https:hôte » « https://hôte »."""
    try:
        chemin = posixpath.normpath(unquote(urlsplit(re.sub(r"(?i)^(https?:)/*", r"\1//", url.replace("\\", "/"))).path))
    except ValueError:
        return None
    m = _ADRESSE_REGISTRE.search(chemin)
    if m is None or not m.group(3).startswith(m.group(2) + "-"):
        return None
    return m.group(1), m.group(3)[len(m.group(2)) + 1:]


def _nom_et_version(spec):
    """`nom@version` ; l'arobase d'une portée ne sépare rien."""
    i = spec.rfind("@")
    return (spec[:i], spec[i + 1:]) if i > 0 else (spec, "")


def _version_fixee(version):
    """La version si elle est exacte, sans les « = » et « v » que npm ignore ; vide sinon."""
    version = version.strip().lstrip("= ")
    return version.removeprefix("v") if _EXACTE.match(version) else ""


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
        return [annonce], None if fixee else f"version « {version[:60]} » : la version installée n'est pas fixée"
    if _HTTP.match(resolu):
        reel = paquet_de_l_adresse(resolu)
        if reel is None:
            return [annonce], None
        if reel[0] == nom and (not version or reel[1].partition("+")[0] == fixee.partition("+")[0]):
            return [reel, annonce] if fixee else [reel], None
        return ([reel, annonce] if fixee else [reel],
                f"annonce {nom[:80]} {version[:60]}, npm installe {reel[0][:80]} {reel[1][:60]}")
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
        cle = f"clé « {cles[0]} », que npm ignore et que d'autres outils lisent"
        ecart = f"{ecart} ; {cle}" if ecart else cle
    adresse = resolu is not None and (_HTTP.match(resolu) or _SOURCE.match(resolu) or entree.get("link"))
    return Paquet(dossier, affichee, ligne, resolu if adresse else None, script,
                  installes=tuple(dict.fromkeys(installes)), ecart=ecart)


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


def _pnpm_lock(fichier, lignes, doc, ajout):
    dossier = dossier_de(fichier)
    index = _index_cles_yaml(lignes)
    recopie = {}
    importeurs = _table(doc.get("importers"), "importers")
    if not importeurs and any(k in doc for k in SECTIONS + ("specifiers",)):
        importeurs = {".": doc}  # projet seul, sans espace de travail
    for chemin, importeur in importeurs.items():
        importeur = _table(importeur, f"importers.{chemin}")
        contraintes = {}
        specifiers = _table(importeur.get("specifiers"), "specifiers")  # lockfileVersion 5
        for nom, spec in specifiers.items():
            contraintes.setdefault(normaliser_nom(ECO, nom), set()).add(_spec_recopiee(spec))
        for section in SECTIONS:
            for nom, valeur in _table(importeur.get(section), section).items():
                if isinstance(valeur, dict):  # lockfileVersion 6 et 9 : {specifier, version}
                    contraintes.setdefault(normaliser_nom(ECO, nom), set()).add(
                        _spec_recopiee(valeur.get("specifier")))
        recopie[_manifeste_couvert(dossier, str(chemin))] = contraintes
    paquets = []
    for cle, entree in _table(doc.get("packages"), "packages").items():
        entree = _table(entree, f"packages.{cle}")
        nom, version = _nom_version_pnpm(str(cle))
        if isinstance(entree.get("name"), str):
            nom = entree["name"]
        if entree.get("version") is not None:
            version = _texte(entree.get("version"))
        version = masquer_identifiants_url(version)
        resolution = _table(entree.get("resolution"), f"packages.{cle}.resolution")
        local = False
        if isinstance(resolution.get("tarball"), str):
            source = masquer_identifiants_url(resolution["tarball"])
        elif resolution.get("type") == "git" and isinstance(resolution.get("repo"), str):
            source = "git+" + resolution["repo"]
            if isinstance(resolution.get("commit"), str):
                source += "#" + resolution["commit"]
            source = masquer_identifiants_url(source)
        elif resolution.get("type") == "directory" and isinstance(resolution.get("directory"), str):
            source, local = resolution["directory"], True
        else:
            source = None
        paquets.append(Paquet(nom, version, citer(fichier, lignes, index.get(str(cle), 1)), source,
                              entree.get("requiresBuild") is True, local))
    ajout.verrous.append(Verrou(ECO, fichier, paquets, recopie))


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
    premiere = next((ligne for ligne in lignes if ligne.strip() and not ligne.lstrip().startswith("#")), "")
    if premiere.startswith("__metadata:"):
        _yarn_berry(fichier, lignes, _table(_yaml(texte), "yarn.lock"), ajout)
    else:
        _yarn_v1(fichier, lignes, ajout)


def _descripteur(descripteur):
    """Nom et plage d'un descripteur `nom@plage` ; le nom peut porter une portée (`@p/n`)."""
    descripteur = descripteur.strip().strip('"').strip("'")
    arobase = descripteur.find("@", 1)
    if arobase < 0:
        raise ErreurLecture(f"descripteur illisible : {descripteur[:80]}")
    return descripteur[:arobase], descripteur[arobase + 1:]


def _yarn_v1(fichier, lignes, ajout):
    paquets, contraintes = [], {}
    courant = None  # [nom, numéro de ligne, version, resolved]

    def clore():
        if courant:
            source = masquer_identifiants_url(courant[3]) if courant[3] else None
            paquets.append(Paquet(courant[0], masquer_identifiants_url(courant[2]), citer(fichier, lignes, courant[1]), source, False))

    for i, ligne in enumerate(lignes):
        if not ligne.strip() or ligne.lstrip().startswith("#"):
            continue
        if not ligne[0].isspace():
            if not ligne.rstrip().endswith(":"):
                raise ErreurLecture(f"en-tête illisible ligne {i + 1}")
            clore()
            descripteurs = [_descripteur(d) for d in ligne.rstrip()[:-1].split(",") if d.strip()]
            if not descripteurs:
                raise ErreurLecture(f"en-tête illisible ligne {i + 1}")
            for nom, plage in descripteurs:
                contraintes.setdefault(normaliser_nom(ECO, nom), set()).add(_spec_recopiee(plage))
            courant = [descripteurs[0][0], i + 1, "", None]
        elif courant is not None and len(ligne) - len(ligne.lstrip()) == 2:
            m = re.match(r'^\s+(version|resolved)\s+"?([^"]*)"?\s*$', ligne)
            if m:
                courant[2 if m.group(1) == "version" else 3] = m.group(2)
    clore()
    ajout.verrous.append(Verrou(ECO, fichier, paquets, {"*": contraintes}))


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
            contraintes.setdefault(normaliser_nom(ECO, nom), set()).add(_spec_recopiee(plage))
        resolution = _texte(entree.get("resolution"))
        source = None
        if resolution:
            nom_resolu, reference = _descripteur(resolution)
            if not reference.startswith(("npm:", "workspace:", "patch:")):
                source = masquer_identifiants_url(reference)
        paquets.append(Paquet(descripteurs[0][0], masquer_identifiants_url(_texte(entree.get("version"))),
                              citer(fichier, lignes, index.get(str(cle), 1)), source, False))
    ajout.verrous.append(Verrou(ECO, fichier, paquets, {"*": contraintes}))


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
