#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Lecture des fichiers de dépendances Python, sans rien exécuter : pip (`requirements`,
`pip.conf`), setuptools (`setup.py`, `setup.cfg`), `pyproject.toml`, uv (`uv.lock`,
`uv.toml`), Poetry (`poetry.lock`, `poetry.toml`) et `pylock.toml` (PEP 751).

`setup.py` est lu avec `ast` : seules les listes de chaînes écrites en toutes lettres sont
retenues ; le reste est déclaré non vérifié.
"""

from __future__ import annotations

import ast
import configparser
import posixpath
import re
import shlex
import tomllib
from urllib.parse import unquote, urlsplit

from dependances_modele import (
    LOCALE,
    Declaration,
    ErreurLecture,
    Inclusion,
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

ECO = "pypi"

_NOM = r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
NOM_REGISTRE = re.compile(_NOM, re.A)
_EXIGENCE = re.compile(rf"^(?P<nom>{_NOM})\s*(?:\[(?P<extras>[^\]]*)\])?\s*(?P<reste>.*)$", re.S)
_CLAUSE = r"\s*(?:~=|===|==|!=|<=|>=|<|>)\s*[A-Za-z0-9.*+!_-]+\s*"
_SPEC = re.compile(rf"^(?:{_CLAUSE}(?:,{_CLAUSE})*)?$")
_EXACTE = re.compile(r"^===?[^,*;<>=!~]+$")
_URL_NOMMEE = re.compile(rf"^{_NOM}\s*(?:\[[^\]]*\])?\s*@")
_SCHEMA = re.compile(r"(?i)^[a-z][a-z0-9+.-]*:")
_ARCHIVE = re.compile(r"(?i)\.(whl|tar\.gz|tar\.bz2|tar\.xz|zip|tgz)$")
_OPTION = re.compile(r"\s(--?[A-Za-z][\w-]*)")
_COMMENTAIRE = re.compile(r"(^|\s)#.*$")

# Hôte qui sert les fichiers d'un index, quand ce n'est pas l'index lui-même.
HOTES_FICHIERS = {"pypi.org": {"files.pythonhosted.org"}}

# Options d'un fichier requirements, telles que pip 26.3.1 les déclare
# (pip/_internal/req/req_file.py, cli/cmdoptions.py), plus --global-option des versions
# antérieures : option longue → (sens pour Raton, prend une valeur). pip les lit avec
# optparse, qui admet un préfixe non ambigu d'une option longue (`--extra-index`) et une
# valeur collée à une option courte (`-ihttps://…`).
OPTIONS_PIP = {
    "--index-url": ("index", True), "--pypi-url": ("index", True), "--extra-index-url": ("index", True),
    "--find-links": ("index", True), "--editable": ("editable", True), "--requirement": ("inclusion", True),
    "--constraint": ("inclusion", True), "--no-index": (None, False), "--no-binary": (None, True),
    "--only-binary": (None, True), "--prefer-binary": (None, False), "--require-hashes": (None, False),
    "--no-require-hashes": (None, False), "--pre": (None, False), "--all-releases": (None, True),
    "--only-final": (None, True), "--trusted-host": (None, True), "--use-feature": (None, True),
    "--hash": (None, True), "--config-settings": (None, True), "--global-option": (None, True),
}
COURTES_PIP = {"-i": "--index-url", "-f": "--find-links", "-e": "--editable", "-r": "--requirement",
               "-c": "--constraint", "-C": "--config-settings"}


def _format_pip(chemin: str) -> bool:
    """Fichier au format pip d'après son chemin : un nom qui contient `requirements`, comme pour
    osv-scanner, ou un fichier d'un dossier `requirements/` (`requirements/base.txt`)."""
    *dossiers, nom = chemin.split("/")
    return nom.endswith((".txt", ".in")) and ("requirements" in nom or "requirements" in dossiers)


def reconnait(chemin: str) -> bool:
    nom = posixpath.basename(chemin)
    return bool(
        _format_pip(chemin)
        or nom in {"pyproject.toml", "setup.py", "setup.cfg", "uv.lock", "poetry.lock", "pylock.toml",
                   "pip.conf", "uv.toml", "poetry.toml"}
        or re.fullmatch(r"pylock\.[^/]+\.toml", nom)
    )


def lire(fichier: str, texte: str, inv: Inventaire, requirements: bool = False) -> None:
    """Lit un fichier reconnu et complète l'inventaire. Lève ErreurLecture si son contenu
    est invalide : rien n'est alors ajouté. `requirements` force la lecture au format pip,
    pour un fichier inclus par `-r` ou `-c` quel que soit son nom."""
    nom = posixpath.basename(fichier)
    lignes = texte.splitlines()
    partiel = Inventaire()
    if requirements or _format_pip(fichier):
        _requirements(fichier, lignes, partiel)
    elif nom == "pyproject.toml":
        _pyproject(fichier, lignes, _toml(texte), partiel)
    elif nom == "setup.py":
        _setup_py(fichier, texte, lignes, partiel)
    elif nom == "setup.cfg":
        _setup_cfg(fichier, texte, lignes, partiel)
    elif nom == "uv.lock":
        _uv_lock(fichier, lignes, _toml(texte), partiel)
    elif nom == "poetry.lock":
        _poetry_lock(fichier, lignes, _toml(texte), partiel)
    elif nom.startswith("pylock."):
        _pylock(fichier, lignes, _toml(texte), partiel)
    elif nom == "pip.conf":
        _pip_conf(fichier, texte, lignes, partiel)
    elif nom == "uv.toml":
        _registres_uv(fichier, lignes, _toml(texte), "", partiel)
    elif nom == "poetry.toml":
        _poetry_toml(fichier, lignes, _toml(texte), partiel)
    else:
        raise ErreurLecture(f"fichier non reconnu : {nom}")
    inv.manifestes += partiel.manifestes
    inv.verrous += partiel.verrous
    inv.registres += partiel.registres
    inv.non_verifies += partiel.non_verifies
    inv.inclusions += partiel.inclusions


# --- Outils communs -------------------------------------------------------------------


def _toml(texte):
    try:
        return tomllib.loads(texte)
    except tomllib.TOMLDecodeError as e:
        raise ErreurLecture(f"TOML invalide : {e}") from None
    except RecursionError:
        raise ErreurLecture("TOML trop imbriqué") from None


def _table(valeur, quoi):
    if valeur is None:
        return {}
    if not isinstance(valeur, dict):
        raise ErreurLecture(f"{quoi} : table attendue")
    return valeur


def _liste(valeur, quoi):
    if valeur is None:
        return []
    if not isinstance(valeur, list):
        raise ErreurLecture(f"{quoi} : liste attendue")
    return valeur


def _chaine(valeur, quoi):
    if not isinstance(valeur, str):
        raise ErreurLecture(f"{quoi} : chaîne attendue")
    return valeur


def _ligne_entete(lignes, table):
    """Ligne de l'en-tête `[table]` ou `[[table]]` ; 1 si absent (table en ligne)."""
    motif = re.compile(r"^\s*\[\[?\s*" + r"\s*\.\s*".join(re.escape(p) for p in table.split(".")) + r"\s*\]\]?\s*(#.*)?$")
    for i, ligne in enumerate(lignes):
        if motif.match(ligne):
            return i + 1
    return 1


def _ligne_cle(lignes, cle, debut):
    """Première ligne `cle = …` (clé nue ou entre guillemets) à partir de `debut`."""
    motif = re.compile(r"^\s*(?:" + re.escape(cle) + r"|\"" + re.escape(cle) + r"\"|'" + re.escape(cle) + r"')\s*=")
    for i in range(max(debut, 1) - 1, len(lignes)):
        if motif.match(lignes[i]):
            return i + 1
    return ligne_dans(lignes, cle, debut)


def _ligne_chaine(lignes, chaine, debut=1):
    """Ligne où figure la chaîne TOML ou INI `chaine`, entre guillemets de préférence."""
    for aiguille in (f'"{chaine}"', f"'{chaine}'", chaine):
        n = ligne_dans(lignes, aiguille, debut)
        if n != 1 or (lignes and aiguille in lignes[0]):
            return n
    return ligne_dans(lignes, chaine)


def _exacte(spec):
    return bool(_EXACTE.match(re.sub(r"\s+", "", spec)))


def _source_git(url):
    url = url.strip()
    return url if url.startswith(("git+", "git:", "ssh:")) else "git+" + url


def _source_fichiers(index, urls):
    """Source d'un paquet tiré d'un index : l'index, sauf si un de ses fichiers est servi
    par un autre hôte que lui ; c'est alors l'URL de ce fichier, celle qu'on téléchargera."""
    hote = hote_url(index) if index else None
    admis = {hote} | HOTES_FICHIERS.get(hote, set()) if hote else set()
    for url in urls:
        h = hote_url(url)
        if h and h not in admis:
            return masquer_identifiants_url(adresse_lue(url))
    if index:
        return masquer_identifiants_url(adresse_lue(index))
    return masquer_identifiants_url(adresse_lue(urls[0])) if urls else None


def _nom_depuis_url(valeur):
    """Nom d'une dépendance donnée par URL ou chemin : `#egg=`, nom de l'archive, sinon
    dernier segment du chemin."""
    m = re.search(r"[#&]egg=([A-Za-z0-9._-]+)", valeur)
    if m:
        return m.group(1)
    chemin = re.split(r"[?#]", valeur, maxsplit=1)[0].rstrip("/")
    chemin = re.sub(r"@[^/@]*$", "", chemin) if _SCHEMA.match(chemin) and chemin.count("@") else chemin
    segment = posixpath.basename(chemin.replace("\\", "/")) or chemin
    if segment.endswith(".whl"):
        return segment.split("-")[0]
    m = _ARCHIVE.search(segment)
    if m:
        base = segment[: m.start()]
        return base.rsplit("-", 1)[0] if "-" in base else base
    return re.sub(r"\.git$", "", segment) or valeur


def _declaration_pep508(fichier, exigence, ligne):
    """Déclaration tirée d'une exigence PEP 508 : `nom[extras] spec ; marqueur` ou
    `nom @ url ; marqueur`. Lève ErreurLecture si elle ne se lit pas."""
    m = _EXIGENCE.match(exigence.strip())
    if not m:
        raise ErreurLecture(f"exigence illisible ligne {ligne.ligne}")
    nom, reste = m.group("nom"), m.group("reste").strip()
    if reste.startswith("@"):
        url = reste[1:].strip().split()[0] if reste[1:].strip() else ""
        url = url.rstrip(";")
        if not url:
            raise ErreurLecture(f"exigence illisible ligne {ligne.ligne}")
        source = masquer_identifiants_url(url)
        return Declaration(ECO, nom, source, ligne, False, source)
    spec = reste.split(";", 1)[0].strip()
    if spec.startswith("(") and spec.endswith(")"):
        spec = spec[1:-1].strip()
    if not _SPEC.match(spec):
        raise ErreurLecture(f"exigence illisible ligne {ligne.ligne}")
    return Declaration(ECO, nom, spec, ligne, _exacte(spec), None, conditionnelle=";" in reste)


def _declaration_directe(fichier, valeur, ligne):
    """Dépendance donnée par une URL ou un chemin, sans nom devant."""
    source = masquer_identifiants_url(valeur.strip())
    return Declaration(ECO, _nom_depuis_url(valeur.strip()), "", ligne, False, source)


def _registre(fichier, lignes, url, numero):
    url = url.strip()
    masquee = masquer_identifiants_url(url)
    return Registre(masquee, hote_url(url), citer(fichier, lignes, numero))


# --- requirements ---------------------------------------------------------------------


def _lignes_logiques(lignes):
    """(numéro de la première ligne, ligne logique) : les lignes continuées par « \\ »
    sont jointes, comme pip le fait."""
    i = 0
    while i < len(lignes):
        debut, courant = i, lignes[i]
        while courant.rstrip().endswith("\\") and i + 1 < len(lignes):
            i += 1
            courant = courant.rstrip()[:-1] + " " + lignes[i]
        if courant.rstrip().endswith("\\"):
            courant = courant.rstrip()[:-1]
        yield debut + 1, courant
        i += 1


def _option_longue(nom):
    """Option longue de pip désignée par `nom`, entière ou abrégée sans ambiguïté, comme
    optparse la résout ; None si elle est inconnue ou ambiguë."""
    if nom in OPTIONS_PIP:
        return nom
    candidates = [o for o in OPTIONS_PIP if o.startswith(nom)]
    return candidates[0] if len(candidates) == 1 else None


def _options_pip(jetons):
    """[(option longue, valeur)] d'une ligne d'options, lue comme optparse la lit ; lève
    ValueError pour une option inconnue, ambiguë, ou dont la valeur manque : pip refuserait
    le fichier."""
    resultat, i = [], 0
    while i < len(jetons):
        jeton = jetons[i]
        i += 1
        if jeton == "--":
            break
        if jeton.startswith("--"):
            nom, egal, valeur = jeton.partition("=")
            longue = _option_longue(nom)
            if longue is None:
                raise ValueError(nom)
            if not OPTIONS_PIP[longue][1]:
                if egal:
                    raise ValueError(nom)
                resultat.append((longue, ""))
                continue
        elif jeton.startswith("-") and len(jeton) > 1:
            longue, valeur, egal = COURTES_PIP.get(jeton[:2]), jeton[2:], bool(jeton[2:])
            if longue is None:
                raise ValueError(jeton[:2])
        else:
            continue  # argument : pip l'ignore sur une ligne d'options
        if not egal:
            if i >= len(jetons):
                raise ValueError(longue)
            valeur = jetons[i]
            i += 1
        resultat.append((longue, valeur))
    return resultat


def _requirements(fichier, lignes, inv):
    declarations, paquets, tout_fige = [], [], True
    for numero, logique in _lignes_logiques(lignes):
        texte = _COMMENTAIRE.sub("", logique).strip()
        if not texte:
            continue
        ligne = citer(fichier, lignes, numero)
        if texte.startswith("-"):
            try:
                options = _options_pip(shlex.split(texte))
            except ValueError:
                inv.non_verifies.append((f"{fichier}, ligne {numero}", "option inconnue, ambiguë ou sans valeur : pip "
                                                                       "refuserait le fichier ; ligne non lue"))
                continue
            for option, valeur in options:
                sens = OPTIONS_PIP[option][0]
                if sens == "index" and valeur:
                    inv.registres.append(_registre(fichier, lignes, valeur, numero))
                elif sens == "editable":
                    if not valeur.strip():
                        raise ErreurLecture(f"option {option} sans valeur ligne {numero}")
                    declarations.append(_declaration_directe(fichier, valeur, ligne))
                    tout_fige = False
                elif sens == "inclusion":
                    _inclusion(fichier, lignes, valeur, numero, ligne, inv)
            continue
        m = _OPTION.search(texte)
        exigence, options = (texte[: m.start()], texte[m.start():]) if m else (texte, "")
        exigence = exigence.strip()
        if _URL_NOMMEE.match(exigence):
            d = _declaration_pep508(fichier, exigence, ligne)
        elif (_SCHEMA.match(exigence) or exigence.startswith((".", "/", "~")) or "/" in exigence
              or "\\" in exigence or _ARCHIVE.search(exigence)):
            d = _declaration_directe(fichier, exigence, ligne)
        else:
            d = _declaration_pep508(fichier, exigence, ligne)
        declarations.append(d)
        somme = "--hash" in options
        fige = somme and (d.exacte or (d.source is not None and not d.source.startswith(("git+", "git:", "ssh:"))
                                       and _SCHEMA.match(d.source) is not None))
        tout_fige = tout_fige and fige
        if fige:
            version = re.sub(r"^===?", "", re.sub(r"\s+", "", d.spec)) if d.exacte else ""
            paquets.append(Paquet(d.paquet, version, ligne, d.source, False))
    inv.manifestes.append(Manifeste(ECO, fichier, declarations, [], False))
    if declarations and tout_fige:
        inv.verrous.append(Verrou(ECO, fichier, paquets, {}))


def _inclusion(fichier, lignes, valeur, numero, ligne, inv):
    """`-r` ou `-c` : un fichier du dépôt est lu ensuite par l'inventaire ; un fichier
    distant est une source de dépendances, citée comme un registre et non lue."""
    valeur = valeur.strip()
    if not valeur:
        return
    if _SCHEMA.match(valeur) and not valeur.lower().startswith("file:"):
        inv.registres.append(_registre(fichier, lignes, valeur, numero))
        inv.non_verifies.append((masquer_identifiants_url(valeur)[:200], f"inclus par {fichier}, ligne {numero} : "
                                                                          "fichier distant, non lu"))
    else:
        inv.inclusions.append(Inclusion(valeur, ligne))


# --- pyproject.toml -------------------------------------------------------------------


def _pyproject(fichier, lignes, doc, inv):
    declarations: list[Declaration] = []
    scripts: list[Ligne] = []
    projet = _table(doc.get("project"), "[project]")
    outils = _table(doc.get("tool"), "[tool]")
    uv = _table(outils.get("uv"), "[tool.uv]")
    poetry = _table(outils.get("poetry"), "[tool.poetry]")

    def ajouter_pep508(chaines, table, quoi):
        debut = _ligne_entete(lignes, table)
        for chaine in _liste(chaines, quoi):
            if isinstance(chaine, dict):  # {include-group = "…"} des groupes de dépendances
                continue
            chaine = _chaine(chaine, quoi)
            numero = _ligne_chaine(lignes, chaine, debut)
            declarations.append(_declaration_pep508(fichier, chaine, citer(fichier, lignes, numero)))

    ajouter_pep508(projet.get("dependencies"), "project", "[project] dependencies")
    for extra, chaines in _table(projet.get("optional-dependencies"), "[project.optional-dependencies]").items():
        ajouter_pep508(chaines, "project.optional-dependencies", f"optional-dependencies.{extra}")
    for groupe, chaines in _table(doc.get("dependency-groups"), "[dependency-groups]").items():
        ajouter_pep508(chaines, "dependency-groups", f"dependency-groups.{groupe}")
    ajouter_pep508(uv.get("dev-dependencies"), "tool.uv", "[tool.uv] dev-dependencies")

    # Sources de uv : elles remplacent le registre pour les dépendances déjà déclarées.
    membres = set()
    debut_sources = _ligne_entete(lignes, "tool.uv.sources")
    for nom, valeur in _table(uv.get("sources"), "[tool.uv.sources]").items():
        for entree in valeur if isinstance(valeur, list) else [valeur]:
            if _table(entree, f"[tool.uv.sources] {nom}").get("workspace"):
                membres.add(normaliser_nom(ECO, nom))
            source = _source_table(entree)
            if source is not None:
                numero = _ligne_cle(lignes, nom, debut_sources)
                declarations = _avec_source(declarations, nom, source, citer(fichier, lignes, numero))

    # Poetry : dépendances, groupes et sources.
    tables_poetry = [("tool.poetry.dependencies", poetry.get("dependencies")),
                     ("tool.poetry.dev-dependencies", poetry.get("dev-dependencies"))]
    for groupe, contenu in _table(poetry.get("group"), "[tool.poetry.group]").items():
        tables_poetry.append((f"tool.poetry.group.{groupe}.dependencies",
                              _table(contenu, f"[tool.poetry.group.{groupe}]").get("dependencies")))
    deja = {normaliser_nom(ECO, d.paquet) for d in declarations}
    for table, contenu in tables_poetry:
        debut = _ligne_entete(lignes, table)
        for nom, valeur in _table(contenu, f"[{table}]").items():
            if nom.lower() == "python":
                continue
            ligne = citer(fichier, lignes, _ligne_cle(lignes, nom, debut))
            for entree in valeur if isinstance(valeur, list) else [valeur]:
                if isinstance(entree, str):
                    spec, source = entree, None
                else:
                    entree = _table(entree, f"[{table}] {nom}")
                    spec, source = str(entree.get("version", "")), _source_table(entree)
                if normaliser_nom(ECO, nom) in deja:  # [project] déjà lu : Poetry n'y ajoute que la source
                    if source is not None:
                        declarations = _avec_source(declarations, nom, source, ligne)
                    continue
                exacte = source is None and bool(re.fullmatch(r"(===?)?\s*\d[A-Za-z0-9.+!_-]*", spec.strip()))
                declarations.append(Declaration(ECO, nom, masquer_identifiants_url(spec), ligne, exacte, source))

    # Registres : index de uv et sources de Poetry.
    _registres_uv(fichier, lignes, uv, "tool.uv", inv)
    debut = _ligne_entete(lignes, "tool.poetry.source")
    for i, source in enumerate(_liste(poetry.get("source"), "[[tool.poetry.source]]")):
        url = _table(source, "[[tool.poetry.source]]").get("url")
        if isinstance(url, str) and url:
            inv.registres.append(_registre(fichier, lignes, url, _ligne_chaine(lignes, url, debut)))

    # Backend de construction placé dans le dépôt : son code s'exécute à l'installation.
    construction = _table(doc.get("build-system"), "[build-system]")
    if construction.get("backend-path"):
        numero = _ligne_cle(lignes, "backend-path", _ligne_entete(lignes, "build-system"))
        scripts.append(citer(fichier, lignes, numero))

    espace = "workspace" in uv
    inv.manifestes.append(Manifeste(ECO, fichier, declarations, scripts, espace, membres=membres,
                                    remplacements=_remplacements_uv(uv)))


def _remplacements_uv(uv):
    """`override-dependencies` et `exclude-dependencies`, sauf ce qui ne vise qu'un paquet parent."""
    resultat = set()
    for cle in ("override-dependencies", "exclude-dependencies"):
        valeurs = uv.get(cle)
        for valeur in valeurs if isinstance(valeurs, list) else ():
            m = _EXIGENCE.match(valeur.strip()) if isinstance(valeur, str) else None
            if m:
                spec = "-" if cle.startswith("exclude") else m.group("reste").split(";", 1)[0].strip()
                resultat.add((None, normaliser_nom(ECO, m.group("nom")), spec))
    return resultat


def _source_table(entree):
    """Source d'une table `{ git = … }`, `{ url = … }`, `{ path = … }` de uv ou Poetry ;
    None pour un index nommé ou un membre d'espace de travail."""
    if isinstance(entree.get("git"), str):
        source = _source_git(entree["git"])
        for cle in ("rev", "tag", "branch"):
            if isinstance(entree.get(cle), str):
                source += "@" + entree[cle]
                break
        return masquer_identifiants_url(source)
    for cle in ("url", "path"):
        if isinstance(entree.get(cle), str):
            return masquer_identifiants_url(entree[cle])
    return None


def _avec_source(declarations, nom, source, ligne):
    """Les déclarations, celle(s) de `nom` portant désormais `source` et citant la ligne
    qui la déclare."""
    cle = normaliser_nom(ECO, nom)
    trouve, resultat = False, []
    for d in declarations:
        if normaliser_nom(ECO, d.paquet) == cle:
            trouve = True
            d = Declaration(d.ecosysteme, d.paquet, d.spec, ligne, False, source)
        resultat.append(d)
    if not trouve:
        resultat.append(Declaration(ECO, nom, "", ligne, False, source))
    return resultat


def _registres_uv(fichier, lignes, uv, prefixe, inv):
    """Index de uv : `index-url`, `extra-index-url`, `find-links`, `[[index]]`, et les
    mêmes clés sous `[pip]` ; `prefixe` vaut "" pour `uv.toml`, "tool.uv" pour
    `pyproject.toml`."""
    def table(nom):
        return f"{prefixe}.{nom}" if prefixe else nom

    for contenu, nom_table in ((uv, prefixe), (_table(uv.get("pip"), "[pip]"), table("pip"))):
        debut = _ligne_entete(lignes, nom_table) if nom_table else 1
        for cle in ("index-url", "extra-index-url", "find-links"):
            valeur = contenu.get(cle)
            for url in [valeur] if isinstance(valeur, str) else _liste(valeur, cle):
                if isinstance(url, str) and url:
                    inv.registres.append(_registre(fichier, lignes, url, _ligne_chaine(lignes, url, debut)))
    debut = _ligne_entete(lignes, table("index"))
    for index in _liste(uv.get("index"), "[[index]]"):
        url = _table(index, "[[index]]").get("url")
        if isinstance(url, str) and url:
            inv.registres.append(_registre(fichier, lignes, url, _ligne_chaine(lignes, url, debut)))


# --- setup.py et setup.cfg ------------------------------------------------------------


CLES_SETUP = ("install_requires", "setup_requires", "extras_require")


def _setup_py(fichier, texte, lignes, inv):
    try:
        arbre = ast.parse(texte, filename=fichier)
    except (SyntaxError, ValueError) as e:
        raise ErreurLecture(f"Python illisible : {e}") from None
    except (RecursionError, MemoryError):
        raise ErreurLecture("Python trop imbriqué") from None
    declarations, scripts = [], []
    appels = [n for n in ast.walk(arbre) if isinstance(n, ast.Call) and _est_setup(n.func)]
    for appel in sorted(appels, key=lambda n: (n.lineno, n.col_offset)):
        scripts.append(citer(fichier, lignes, appel.lineno))
        if any(k.arg is None for k in appel.keywords):
            inv.non_verifies.append((f"{fichier} : arguments de setup()", "passés par **, non lus"))
        for mot in appel.keywords:
            if mot.arg not in CLES_SETUP:
                continue
            valeurs = _litteral_setup(mot.arg, mot.value)
            if valeurs is None:
                inv.non_verifies.append((f"{fichier} : {mot.arg}", "calculé à l'installation, non lu"))
                continue
            for noeud in valeurs:
                ligne = citer(fichier, lignes, noeud.lineno)
                declarations.append(_declaration_pep508(fichier, noeud.value, ligne))
    if not appels:
        scripts.append(citer(fichier, lignes, premiere_ligne_citable(lignes) or 1))
        inv.non_verifies.append((f"{fichier} : dépendances", "aucun appel à setup() lisible"))
    inv.manifestes.append(Manifeste(ECO, fichier, declarations, scripts, False))


def _est_setup(fonction):
    return (isinstance(fonction, ast.Name) and fonction.id == "setup") or (
        isinstance(fonction, ast.Attribute) and fonction.attr == "setup")


def _chaines_litterales(noeud):
    if isinstance(noeud, (ast.List, ast.Tuple)) and all(
            isinstance(e, ast.Constant) and isinstance(e.value, str) for e in noeud.elts):
        return list(noeud.elts)
    return None


def _litteral_setup(cle, noeud):
    """Nœuds des chaînes d'un argument de setup() écrit en toutes lettres ; None sinon."""
    if cle != "extras_require":
        return _chaines_litterales(noeud)
    if not isinstance(noeud, ast.Dict) or any(k is None for k in noeud.keys):
        return None
    resultat = []
    for valeur in noeud.values:
        chaines = _chaines_litterales(valeur)
        if chaines is None:
            return None
        resultat += chaines
    return resultat


def _setup_cfg(fichier, texte, lignes, inv):
    config = _ini(texte)
    declarations = []
    for section, cles in (("options", ("install_requires", "setup_requires")), ("options.extras_require", None)):
        if not config.has_section(section):
            continue
        debut = _ligne_entete(lignes, section)
        for cle in cles or config.options(section):
            for chaine in _valeurs_ini(config.get(section, cle, fallback="")):
                numero = ligne_dans(lignes, chaine, debut)
                declarations.append(_declaration_pep508(fichier, chaine, citer(fichier, lignes, numero)))
    inv.manifestes.append(Manifeste(ECO, fichier, declarations, [], False))


def _ini(texte):
    config = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        config.read_string(texte)
    except configparser.Error as e:
        raise ErreurLecture(f"configuration illisible : {e}") from None
    return config


def _valeurs_ini(valeur):
    return [v.strip() for v in valeur.splitlines() if v.strip() and not v.strip().startswith(("#", ";"))]


# --- Lockfiles ------------------------------------------------------------------------


def _lignes_des_paquets(lignes, table):
    """Ligne du `name = "…"` de chaque bloc `[[table]]`, dans l'ordre du fichier."""
    entete = re.compile(r"^\s*\[\[\s*" + re.escape(table) + r"\s*\]\]\s*(#.*)?$")
    nom = re.compile(r"""^\s*name\s*=\s*["']([^"']*)["']""")
    resultat, dans_bloc = [], False
    for i, ligne in enumerate(lignes):
        if entete.match(ligne):
            dans_bloc = True
        elif dans_bloc and re.match(r"^\s*\[", ligne):
            dans_bloc = False
        elif dans_bloc:
            m = nom.match(ligne)
            if m:
                resultat.append((m.group(1), i + 1))
                dans_bloc = False
    return resultat


def _paquets_du_lockfile(lignes, table, entrees):
    """(entrée, numéro de ligne) pour chaque paquet du lockfile."""
    reperes = _lignes_des_paquets(lignes, table)
    resultat = []
    for i, entree in enumerate(entrees):
        entree = _table(entree, f"[[{table}]]")
        nom = _chaine(entree.get("name"), f"[[{table}]] name")
        if i < len(reperes) and reperes[i][0] == nom:
            numero = reperes[i][1]
        else:
            numero = ligne_dans(lignes, f'name = "{nom}"')
        resultat.append((entree, numero))
    return resultat


def _segment(adresse):
    """Nom du fichier que donne une adresse ou un chemin."""
    lue = adresse_lue(adresse)
    if not _SCHEMA.match(lue):
        return posixpath.basename(adresse.replace("\\", "/"))
    try:
        return unquote(posixpath.basename(urlsplit(lue.replace("\\", "/")).path))
    except ValueError:
        return ""


_SYNONYMES = {"alpha": "a", "beta": "b", "c": "rc", "pre": "rc", "preview": "rc", "rev": "post", "r": "post"}


def _version_normale(version):
    """Assez de la normalisation de PEP 440 pour reconnaître une version écrite de deux façons."""
    publique, _, locale = version.strip().lower().partition("+")
    publique = re.sub(r"-(\d+)$", r".post\1", publique.removeprefix("v"))
    m = re.match(r"(?:\d+!)?\d+(?:\.\d+)*", publique)
    fin = m.end() if m else 0
    numeros = [n.lstrip("0") for n in re.split(r"([.!])", publique[:fin])]
    suite = [_SYNONYMES.get(s, s.lstrip("0")) for s in re.findall(r"[0-9]+|[a-z]+", publique[fin:])]
    return re.sub(r"\.+$", "", "".join(numeros)), [s for s in suite if s], re.sub(r"[-_.]+", ".", locale)


def _designe(fichier, nom, version):
    """(nom, version, même paquet que l'annonce ?) lus dans un nom de roue ou d'archive ; None s'il n'en
    dit rien. Un nom de fichier ne dépasse pas 255 caractères : plus long, il ralentirait la lecture."""
    m = _ARCHIVE.search(fichier) if len(fichier) <= 255 else None
    morceaux = fichier[:m.start()].split("-") if m else []
    if m and m.group(1).lower() == "whl":
        candidats = [(morceaux[0], morceaux[1])] if len(morceaux) in (5, 6) else []
    else:  # le nom comme la version peuvent contenir un tiret
        candidats = [("-".join(morceaux[:i]), "-".join(morceaux[i:])) for i in range(len(morceaux) - 1, 0, -1)]
        candidats = [(n, v) for n, v in candidats if re.match(r"v?\d", v)]
    for n, v in candidats:
        if normaliser_nom(ECO, n) == normaliser_nom(ECO, nom) and (not version or _version_normale(v) == _version_normale(version)):
            return nom, v, True
    return (*candidats[0], False) if candidats else None


def _paquet_verrou(outil, entree, ligne, source, fichiers, script, local=False, direct=False, ecarts=()):
    """Paquet d'une entrée d'un lockfile Python. Vérifié avec uv 0.11.32 et Poetry 2.4.3 : le fichier
    désigné décide, pas le nom annoncé. `fichiers` : les adresses, chemins et noms qui le donnent ;
    `direct` : ce n'est pas un index qui les sert, et une archive de sources peut y porter n'importe
    quel nom."""
    nom, version = (masquer_identifiants_url(str(entree.get(c, ""))) for c in ("name", "version"))
    ecarts, reels, opaque = list(ecarts), [], False
    for fichier in dict.fromkeys(_segment(f) for f in fichiers if isinstance(f, str)):
        designe = _designe(masquer_identifiants_url(fichier), nom, version)
        if designe is None:
            opaque = True
        elif not designe[2] or not version:
            reels.append(designe[:2])
        if designe is not None and not designe[2]:
            if direct and not fichier.lower().endswith(".whl"):
                opaque = True
            elif not any(e.startswith("annonce ") for e in ecarts):
                ecarts.append(f"annonce {nom[:80]} {version[:60]}, {outil} installe {designe[0][:80]} {designe[1][:60]}")
    if not NOM_REGISTRE.fullmatch(nom):
        ecarts.append(f"nom « {nom[:80]} », qu'aucun registre n'accepte")
    installes = [] if local else [*reels, (nom, version)] if version or not reels else reels
    return Paquet(nom, version, ligne, source, script, local, tuple(dict.fromkeys(installes)), " ; ".join(ecarts) or None, opaque)


_SOURCES_UV = ("registry", "git", "url", "path", "directory", "editable", "virtual")


def _uv_lock(fichier, lignes, doc, inv):
    dossier = dossier_de(fichier)
    paquets, recopie, sans_contraintes = [], {}, {}
    options = doc.get("requires-preview-features")
    peut_omettre = isinstance(options, list) and "lock-without-metadata" in options
    for entree, numero in _paquets_du_lockfile(lignes, "package", _liste(doc.get("package"), "[[package]]")):
        source = _table(entree.get("source"), "source")
        sdist = _table(entree.get("sdist"), "sdist")
        roues = [_table(r, "wheels") for r in _liste(entree.get("wheels"), "wheels")]
        urls = [u for u in [sdist.get("url")] + [r.get("url") for r in roues] if isinstance(u, str)]
        membre = next((source[c] for c in ("editable", "virtual") if isinstance(source.get(c), str)), None)
        if isinstance(source.get("registry"), str):
            origine = _source_fichiers(source["registry"], urls)
        elif isinstance(source.get("git"), str):
            origine = masquer_identifiants_url(_source_git(source["git"]))
        else:
            origine = next((masquer_identifiants_url(source[c]) for c in ("url", "path", "directory", "editable", "virtual")
                            if isinstance(source.get(c), str)), None)
        # uv retient la première source qu'il reconnaît, dans cet ordre : une clé de trop ne fait
        # pas d'un paquet du registre un paquet local.
        local = (not any(c in source for c in ("registry", "git", "url", "path"))
                 and any(isinstance(source.get(c), str) for c in ("directory", "editable", "virtual")))
        cles = sorted(c for c in _SOURCES_UV if c in source)
        paquets.append(_paquet_verrou(
            "uv", entree, citer(fichier, lignes, numero), origine,
            [source.get("url"), source.get("path"), *(f.get(c) for f in (sdist, *roues) for c in ("url", "path", "filename"))],
            bool(sdist) and not roues, local, direct="registry" not in source,
            ecarts=[f"source à plusieurs clés : {', '.join(cles)}"] if len(cles) > 1 else []))
        if membre is not None:
            manifeste = posixpath.normpath(posixpath.join(dossier, membre, "pyproject.toml"))
            contraintes = recopie.setdefault(manifeste, {})
            meta = _table(entree.get("metadata"), "metadata")
            if peut_omettre and not any(meta.values()):
                sans_contraintes[manifeste] = _dependances_uv(entree)
            exigences = list(_liste(meta.get("requires-dist"), "requires-dist"))
            for groupe in _table(meta.get("requires-dev"), "requires-dev").values():
                exigences += _liste(groupe, "requires-dev")
            for exigence in exigences:
                exigence = _table(exigence, "requires-dist")
                nom = _chaine(exigence.get("name"), "requires-dist name")
                spec = exigence.get("specifier", "")
                recopiees = contraintes.setdefault(normaliser_nom(ECO, nom), set())
                recopiees.add(normaliser_spec(spec if isinstance(spec, str) else ""))
                if any(c in exigence for c in ("editable", "virtual", "directory")):
                    recopiees.add(LOCALE)
    inv.verrous.append(Verrou(ECO, fichier, paquets, recopie, sans_contraintes=sans_contraintes))


def _dependances_uv(entree):
    """{dépendance d'un membre: versions}, extras et groupes compris ; uv ne note une version que si le
    lockfile en a plusieurs."""
    listes = [entree.get("dependencies")]
    for cle in ("optional-dependencies", "dev-dependencies"):
        listes += _table(entree.get(cle), cle).values()
    resultat = {}
    for d in (d for liste in listes for d in _liste(liste, "dependencies")):
        d = _table(d, "dependencies")
        versions = resultat.setdefault(normaliser_nom(ECO, _chaine(d.get("name"), "dependencies name")), set())
        if isinstance(d.get("version"), str):
            versions.add(d["version"])
    return resultat


def _poetry_lock(fichier, lignes, doc, inv):
    fichiers_meta = _table(_table(doc.get("metadata"), "[metadata]").get("files"), "[metadata.files]")
    paquets = []
    for entree, numero in _paquets_du_lockfile(lignes, "package", _liste(doc.get("package"), "[[package]]")):
        nom = entree["name"]
        fichiers = entree.get("files", fichiers_meta.get(nom, []))
        noms = [f.get("file", "") for f in _liste(fichiers, "files") if isinstance(f, dict)]
        source = _table(entree.get("source"), "[package.source]")
        url = source.get("url") if isinstance(source.get("url"), str) else None
        if url is None:
            origine = None
        elif source.get("type") == "git":
            origine = _source_git(url)
            if isinstance(source.get("resolved_reference"), str):
                origine += "@" + source["resolved_reference"]
            origine = masquer_identifiants_url(origine)
        else:
            origine = masquer_identifiants_url(url)
        script = bool(noms) and not any(n.endswith(".whl") for n in noms)
        paquets.append(_paquet_verrou(
            "Poetry", entree, citer(fichier, lignes, numero), origine, [url] if source.get("type") in ("url", "file") else [],
            script, url is not None and source.get("type") == "directory", direct=True))
    inv.verrous.append(Verrou(ECO, fichier, paquets, {}))


def _premiere_chaine(table, *cles):
    return next((table[c] for c in cles if isinstance(table.get(c), str) and table[c]), None)


def _pylock(fichier, lignes, doc, inv):
    paquets = []
    for entree, numero in _paquets_du_lockfile(lignes, "packages", _liste(doc.get("packages"), "[[packages]]")):
        vcs = _table(entree.get("vcs"), "vcs")
        repertoire = _table(entree.get("directory"), "directory")
        archive = _table(entree.get("archive"), "archive")
        sdist = _table(entree.get("sdist"), "sdist")
        roues = [_table(r, "wheels") for r in _liste(entree.get("wheels"), "wheels")]
        cible_vcs = _premiere_chaine(vcs, "url", "path")
        cible_archive = _premiere_chaine(archive, "url", "path")
        if cible_vcs is not None:
            genre = vcs.get("type", "git")
            origine = masquer_identifiants_url(_source_git(cible_vcs) if genre == "git" else f"{genre}+{cible_vcs}")
        elif isinstance(repertoire.get("path"), str):
            origine = repertoire["path"]
        elif cible_archive is not None:
            origine = masquer_identifiants_url(cible_archive)
        else:
            urls = [u for u in [sdist.get("url")] + [r.get("url") for r in roues] if isinstance(u, str)]
            index = entree.get("index") if isinstance(entree.get("index"), str) else None
            origine = _source_fichiers(index, urls)
        script = bool(sdist) and not roues
        paquets.append(_paquet_verrou(
            "l'installateur", entree, citer(fichier, lignes, numero), origine,
            [f.get(c) for f in (archive, sdist, *roues) for c in ("name", "url", "path")], script,
            isinstance(repertoire.get("path"), str) and not any(c in entree for c in ("vcs", "archive", "sdist", "wheels")),
            direct="archive" in entree))
    inv.verrous.append(Verrou(ECO, fichier, paquets, {}))


# --- Configurations -------------------------------------------------------------------


def _pip_conf(fichier, texte, lignes, inv):
    config = _ini(texte)
    for section in config.sections():
        debut = _ligne_entete(lignes, section)
        for cle in ("index-url", "extra-index-url", "find-links"):
            for url in _valeurs_ini(config.get(section, cle, fallback="").replace(" ", "\n")):
                inv.registres.append(_registre(fichier, lignes, url, ligne_dans(lignes, url, debut)))


def _poetry_toml(fichier, lignes, doc, inv):
    for nom, depot in _table(doc.get("repositories"), "[repositories]").items():
        url = _table(depot, f"[repositories.{nom}]").get("url")
        if isinstance(url, str) and url:
            debut = _ligne_entete(lignes, f"repositories.{nom}")
            inv.registres.append(_registre(fichier, lignes, url, _ligne_chaine(lignes, url, debut)))
