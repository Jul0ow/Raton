"""Mots d'un Dockerfile, lus comme BuildKit.

Reprend, au cas particulier près, la lecture de BuildKit : shell/lex.go (guillemets, variables,
mots), parser/split_command.go (options) et parser/line_parsers.go (ARG et ENV). Un écart
suffirait à cacher une image : là où BuildKit abandonne sa lecture, il faut l'abandonner aussi.

Le texte vient du dépôt relu : ce sont des données, jamais exécutées.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Mapping

REMPLACE_MAX = 100_000  # caractères venus des variables, dans un texte : au-delà, le fichier est piégé
IMBRICATION_MAX = 50  # variables l'une dans l'autre
# Les blancs de Go : ceux de Python en comptent quatre de plus, de \x1c à \x1f.
BLANCS = "\t\n\v\f\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
SEPARATEUR = re.compile(r"[\t\v\f\r ]+")

_ORDINAIRE = re.compile(r"[\w.,:=@+-]+")  # aucun de ces caractères n'a de sens particulier


class ErreurMots(ValueError):
    """BuildKit refuserait ce texte."""


class ErreurVariables(ErreurMots):
    """Les variables se citent en grossissant, ou sont imbriquées sans fin."""


class _Lecture:
    """Une lecture d'un texte. `bruts` garde les guillemets, `echappes` les caractères
    d'échappement. Une variable inconnue reste telle quelle ; sans `valeurs`, toutes le sont."""

    def __init__(self, texte: str, valeurs: Mapping[str, str] | None = None, bruts: bool = False, echappes: bool = False,
                 guillemets: bool = True, echappement: str = "\\"):
        self.texte, self.i = texte.removeprefix("\ufeff"), 0
        self.valeurs, self.bruts, self.echappes, self.guillemets, self.echappement = valeurs, bruts, echappes, guillemets, echappement
        self.tampon: list[str] = []  # mot en cours, commun aux lectures imbriquées, comme dans BuildKit
        self.ajoutes = self.profondeur = 0

    def _voir(self) -> str:
        return self.texte[self.i] if self.i < len(self.texte) else ""

    def _prendre(self) -> str:
        c = self._voir()
        self.i += 1
        return c

    def jusqu_a(self, fin: str = "", echappes: bool | None = None, motif: bool = False) -> tuple[str, list[str]]:
        """(texte lu, mots) jusqu'au caractère `fin`, ou jusqu'au bout."""
        avant, self.echappes = self.echappes, self.echappes if echappes is None else echappes
        self.profondeur += 1
        if self.profondeur > IMBRICATION_MAX:
            raise ErreurVariables("variables imbriquées sans fin")
        self.tampon.clear()
        res: list[str] = []
        mots: list[str] = []
        clos = not fin

        def finir():
            if mot := "".join(self.tampon):
                mots.append(mot)
                self.tampon.clear()

        def ajouter(texte):
            for morceau in re.split(f"([{BLANCS}]+)", texte):
                if morceau and morceau[0] in BLANCS:
                    finir()
                elif morceau:
                    self.tampon.append(morceau)
        while c := self._voir():
            if fin and c == fin:
                self.i += 1
                clos = True
                break
            if m := _ORDINAIRE.match(self.texte, self.i):
                self.i = m.end()
                res.append(m[0])
                self.tampon.append(m[0])
            elif c == "$":
                res.append(self._variable())
                ajouter(res[-1])
            elif c == "<" or (self.guillemets and c in "'\""):
                res.append(self._chevrons() if c == "<" else self._simples(motif) if c == "'" else self._doubles(motif))
                self.tampon.append(res[-1])
            else:
                self.i += 1
                if c != self.echappement:
                    ajouter(c)
                else:
                    if self.echappes:
                        res.append(c)
                        self.tampon.append(c)
                    if not (c := self._prendre()):
                        break
                    self.tampon.append(c)
                res.append(c)
        if not clos:
            raise ErreurMots(f"« {fin} » manque")
        finir()
        self.echappes = avant
        self.profondeur -= 1
        return "".join(res), mots

    def _chevrons(self):
        self.i += 1
        if self._voir() != "<":
            return "<"
        debut = self.i
        self.i += 1
        while self._voir() and self._voir() in "\t\r ":
            self.i += 1
        return "<" + self.texte[debut:self.i]

    def _simples(self, motif):
        fin = self.texte.find("'", self.i + 1)
        if fin < 0:
            raise ErreurMots("guillemet simple jamais fermé")
        dedans, self.i = self.texte[self.i + 1:fin], fin + 1
        dedans = dedans.replace(self.echappement, self.echappement * 2) if motif else dedans
        return f"'{dedans}'" if self.bruts else dedans

    def _doubles(self, motif):
        self.i += 1
        res = ['"'] if self.bruts else []
        while c := self._voir():
            if c == '"':
                self.i += 1
                return "".join(res) + ('"' if self.bruts else "")
            if c == "$":
                res.append(self._variable())
                continue
            self.i += 1
            if c == self.echappement:
                if not (suivant := self._voir()):
                    continue
                if suivant in ('"', "$", self.echappement):
                    if self.echappes:
                        res.append(c)
                    c = self._prendre()
                elif self.echappes and (not self.bruts or motif):
                    res.append(c)
            res.append(c)
        raise ErreurMots("guillemet double jamais fermé")

    def _nom(self):
        c = self._voir()
        if c.isdecimal():
            debut = self.i
            while self._voir().isdecimal():
                self.i += 1
            return self.texte[debut:self.i]
        if c and c in "@*#?-$!":
            self.i += 1
            return c
        debut = self.i
        while (c := self._voir()) and (c == "_" or c.isalpha() or c.isdecimal()):
            self.i += 1
        return self.texte[debut:self.i]

    def _valeur(self, nom):
        return self.valeurs.get(nom) if self.valeurs is not None else None

    def _compter(self, texte):
        self.ajoutes += len(texte)
        if self.ajoutes > REMPLACE_MAX:
            raise ErreurVariables("variables qui se citent en grossissant")
        return texte

    def _variable(self):
        self.i += 1
        if self._voir() != "{":
            nom = self._nom()
            valeur = self._valeur(nom) if nom else None
            return f"${nom}" if valeur is None else self._compter(valeur)
        self.i += 1
        if not self._voir() or self._voir() in "{}:":
            raise ErreurMots("variable mal écrite")
        nom, signe, vide_compte = self._nom(), self._prendre(), False
        valeur = self._valeur(nom)
        if signe == "}":
            return f"${{{nom}}}" if valeur is None else self._compter(valeur)
        if signe == "/":
            double = "/" if self._voir() == "/" else ""
            self.i += len(double)
            motif = self.jusqu_a("/", True, True)[0]
            return f"${{{nom}/{motif}/{self.jusqu_a('}', True)[0]}}}"  # motif : jamais calculé
        ecrit = signe
        if signe == ":":
            vide_compte, signe = True, self._prendre()
            ecrit += signe
        elif not signe or signe not in "+-?#%":
            raise ErreurMots("variable mal écrite")
        a_motif = signe in ("#", "%")
        if vide_compte and a_motif:
            raise ErreurMots("variable mal écrite")
        mot = self.jusqu_a("}", a_motif, a_motif)[0]
        manque = valeur is None or (vide_compte and valeur == "")
        if self.valeurs is not None and signe == "-":
            return mot if manque else self._compter(valeur)
        if self.valeurs is not None and signe == "+":
            return "" if manque else mot
        if signe == "?" and not manque:
            return self._compter(valeur)
        return f"${{{nom}{ecrit}{mot}}}"


def evaluer(mot: str, valeurs: Mapping[str, str], echappement: str = "\\") -> str:
    """Un mot sans ses guillemets, ses variables remplacées. Lève ErreurMots si BuildKit le refuse."""
    return _Lecture(mot, valeurs, echappement=echappement).jusqu_a()[0]


def remplacer(texte: str, valeurs: Mapping[str, str], echappement: str = "\\") -> str:
    """Tout le texte, guillemets gardés, ses variables connues remplacées."""
    if "$" not in texte:
        return texte
    try:
        return _Lecture(texte, valeurs, echappes=True, guillemets=False, echappement=echappement).jusqu_a()[0]
    except ErreurVariables:
        raise
    except ErreurMots:
        return texte


# --- Textes ouverts par « << » ------------------------------------------------------------

_CHEVRONS = re.compile(r"[0-9]*<<(-?)")


def heredocs(ligne: str) -> list[tuple[str, bool, bool]]:
    """(mot de la fin, tabulations de tête ignorées, blanc après « << ») de chaque texte que la
    ligne ouvre. Une erreur n'importe où dans la ligne, et BuildKit n'en ouvre aucun."""
    try:
        mots = _Lecture(ligne, bruts=True, echappes=True).jusqu_a()[1]
    except ErreurVariables:
        raise
    except ErreurMots:
        return []
    res = []
    for mot in mots:
        m = _CHEVRONS.match(mot)
        suite = mot[m.end():] if m else ""
        nom = suite.lstrip("\t\n\f\r ")
        if nom and "<" not in nom and len(noms := _Lecture(nom).jusqu_a()[1]) == 1:
            res.append((noms[0], bool(m[1]), nom != suite))
    return res


# --- Options et affectations ------------------------------------------------------------------


def _octets(texte):
    """BuildKit coupe les options octet par octet : un « à » finit par un blanc."""
    return texte.encode("utf-8", errors="surrogateescape").decode("latin-1")


def _texte(octets):
    return octets.encode("latin-1").decode("utf-8", errors="surrogateescape")


def options(texte: str, echappement: str = "\\") -> tuple[list[str], str]:
    """(options « --… » de tête, sans leurs guillemets, reste du texte)."""
    octets, res, i = _octets(texte), [], 0
    while True:
        while i < len(octets) and octets[i] in BLANCS:
            i += 1
        if not octets.startswith("--", i):
            return res, _texte(octets[i:])
        mot, ouvert = [], ""
        while i < len(octets) and (ouvert or octets[i] not in BLANCS):
            c = octets[i]
            i += 1
            if c == ouvert:
                ouvert = ""
            elif not ouvert and c in "'\"":
                ouvert = c
            elif c == echappement:
                mot.append(octets[i:i + 1])
                i += 1
            else:
                mot.append(c)
        if "".join(mot) == "--":
            return res, _texte(octets[i:])
        res.append(_texte("".join(mot)))


def champs_de_montage(valeur: str) -> list[tuple[str, str]]:
    """(clé en minuscules, valeur) d'une option --mount, écrite comme une ligne de CSV."""
    try:
        champs = next(csv.reader([valeur]), [])
    except csv.Error:
        champs = valeur.split(",")
    return [(cle.lower(), v) for cle, _, v in (champ.partition("=") for champ in champs)]


def couper(texte: str, echappement: str = "\\") -> list[str]:
    """Le texte coupé aux blancs hors des guillemets, guillemets gardés."""
    res, courant, ouvert, i = [], [], "", 0
    while i < len(texte):
        c = texte[i]
        i += 1
        if c == echappement and ouvert != "'":
            courant.append(texte[i - 1:i + 1] if i < len(texte) else "")
            i += 1
        elif not ouvert and c in BLANCS:
            res += ["".join(courant)] if courant else []
            courant = []
        else:
            courant.append(c)
            if ouvert:
                ouvert = "" if c == ouvert else ouvert
            elif c in "'\"":
                ouvert = c
    return res + (["".join(courant)] if courant else [])


def paires(texte: str, env: bool, echappement: str = "\\") -> list[tuple[str, str | None]]:
    """(nom, valeur telle qu'écrite ou None) de chaque élément d'un ENV, ou d'un ARG."""
    elements = couper(texte, echappement)
    if env and elements and "=" not in elements[0]:  # ancienne forme : ENV NOM valeur
        nom, *valeur = SEPARATEUR.split(texte.strip(BLANCS), maxsplit=1)
        return [(nom, valeur[0] if valeur else None)]
    return [(nom, valeur if egal else None) for nom, egal, valeur in (e.partition("=") for e in elements)]
