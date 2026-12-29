"""Vue bornée d'un dépôt non fiable, donnée aux relecteurs par `serveur_mcp.py`.

Un relecteur ne peut que lister, lire et chercher. La vue tient la liste des fichiers admis : un
chemin y figure tel quel, ou il est inconnu ; rien n'est résolu sur le disque à la demande du
modèle. Elle note aussi ce qui a été montré : le périmètre d'un rapport vient d'elle, pas de ce
que le modèle dit avoir lu.

Les lignes se comptent comme dans constats.py, qui vérifie ensuite les preuves.
"""

from __future__ import annotations

import bisect
import os
import posixpath
import random
import re
import stat
import unicodedata
from pathlib import Path

import constats
from dependances import dossier_de_dependances
from raton_formats import NON_CITABLE, citable, lisible

LIGNES_MAX = 300
LARGEUR_MAX = 500  # caractères montrés d'une ligne
RESULTATS_MAX = 50
REPONSE_MAX = 38_000  # octets : opencode coupe une réponse au-delà de 50 ko
TAILLE_MAX = 1_000_000  # octets
EXTRAIT_LONG = 1_500  # caractères : un extrait prouve, il ne recopie pas un fichier
DOSSIER = ".raton"
LOCKFILES = {
    "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "uv.lock", "poetry.lock", "pylock.toml", "Pipfile.lock",
}
MOTIF_LOCKFILE = "lockfile, lu par la chaîne d'approvisionnement"
LANGAGES = {
    "py": "python", "js": "javascript", "mjs": "javascript", "cjs": "javascript", "jsx": "javascript", "ts": "typescript", "tsx": "typescript",
    "java": "java", "kt": "kotlin", "go": "go", "rs": "rust", "rb": "ruby", "php": "php", "cs": "csharp", "c": "c", "cpp": "cpp", "cc": "cpp",
    "scala": "scala", "swift": "swift", "sh": "shell", "ps1": "powershell", "pl": "perl", "r": "r", "lua": "lua", "ex": "elixir", "sql": "sql",
}
CODE = {*LANGAGES, "htm", "html", "vue", "svelte"}  # lu même avec un octet nul, que JavaScript et le shell acceptent
IMAGES = {"png", "jpg", "jpeg", "gif", "webp", "ico", "woff", "woff2", "ttf"}
_INVISIBLE = re.compile(r"\\u\{([0-9a-f]{1,6})\}")
_NUMERO = re.compile(r"^\s*\d+\| ?", re.M)


class Refus(Exception):
    """Demande refusée. `raison` est courte et sans contenu du dépôt : elle va au journal et au
    rapport. Le détail n'est que pour le modèle."""

    def __init__(self, raison: str, detail: str = ""):
        super().__init__(f"{raison}{detail}")
        self.raison = raison


def visible(texte: str) -> str:
    """Les caractères qui ne se voient pas, ou qui changent l'ordre de lecture, sont écrits
    `\\u{202e}` : l'auteur peut s'en servir pour montrer autre chose que ce qui s'exécute."""
    def ecrire(c):
        cache = unicodedata.category(c) in ("Cf", "Cc", "Co", "Cs", "Zl", "Zp") or 0xFE00 <= ord(c) <= 0xFE0F or 0xE0100 <= ord(c) <= 0xE01EF
        return f"\\u{{{ord(c):x}}}" if cache and c != "\t" else c

    return texte if texte.isascii() and texte.isprintable() else "".join(map(ecrire, texte))


def _invisible(texte: str) -> str:
    """Inverse de `visible`, pour un extrait ou un chemin recopié par le modèle."""
    return _INVISIBLE.sub(lambda m: chr(int(m.group(1), 16)) if int(m.group(1), 16) <= 0x10FFFF else m.group(), texte)


def _extension(chemin: str) -> str:
    return posixpath.splitext(chemin)[1][1:].lower()


def fichier_du_dossier(depot: Path, nom: str) -> Path | None:
    """Un fichier de `.raton/`, s'il y est vraiment : un lien symbolique mène où l'auteur veut."""
    chemin = Path(depot) / DOSSIER / f"{nom}.yaml"
    return None if chemin.parent.is_symlink() or chemin.is_symlink() or not chemin.is_file() else chemin


def hors_de_vue(depot: Path) -> list[tuple[str, str]]:
    """Ce qu'aucun relecteur ne peut lire, avec son motif : du code peut s'y cacher. Les lockfiles
    n'y sont pas, un outil les lit ; les images et les polices viennent à la fin."""
    vue = Vue(depot, sans_dossier=False, passe=0, marque="")
    vue.lus = {f: [[1, vue.lignes[f]]] for f in vue.a_lire}
    res = [(visible(e)[:300], m) for e, m in (*vue.ecartes, *vue.coupees()) if m != MOTIF_LOCKFILE]
    return sorted(res, key=lambda x: (_extension(x[0]) in IMAGES, x[0]))


def _entier(valeur, defaut: int) -> int:
    return valeur if isinstance(valeur, int) and not isinstance(valeur, bool) else defaut


class Vue:
    def __init__(self, depot: Path, sans_dossier: bool, passe: int, marque: str, lus: dict | None = None):
        self.depot, self.marque = Path(depot).resolve(), marque
        self.a_lire: list[str] = []
        self.ecartes: list[tuple[str, str]] = []
        self.lus: dict[str, list[list[int]]] = lus or {}  # fichier → plages montrées
        self.lignes: dict[str, int] = {}  # fichier admis → nombre de lignes
        self._parcourir(sans_dossier)
        self._noms = {visible(f): f for f in self.lignes}
        random.Random(passe).shuffle(self.a_lire)  # deux passes du même modèle ne lisent pas pareil

    # --- Fichiers admis ---

    def _parcourir(self, sans_dossier):
        for racine, reps, fichiers in os.walk(self.depot, followlinks=False):
            rel = os.path.relpath(racine, self.depot).replace(os.sep, "/")
            rel = "" if rel == "." else rel
            gardes = []
            for nom in sorted(reps):
                chemin, relatif = os.path.join(racine, nom), posixpath.join(rel, nom)
                if (not rel and sans_dossier and nom.casefold() == DOSSIER) or nom == ".git":
                    continue
                if os.path.islink(chemin):
                    self._ecarter(relatif, "lien symbolique, non suivi")
                elif dossier_de_dependances(chemin, nom):
                    self._ecarter(relatif + "/", "dépendances installées")
                else:
                    gardes.append(nom)
            reps[:] = gardes
            for nom in sorted(fichiers):
                if not rel and (nom == ".git" or (sans_dossier and nom.casefold() == DOSSIER)):
                    continue
                self._admettre(os.path.join(racine, nom), posixpath.join(rel, nom))
        self.ecartes.sort()

    def _ecarter(self, relatif, motif):
        self.ecartes.append((lisible(relatif), motif))

    def _admettre(self, chemin, relatif):
        try:
            mode, taille = (st := os.lstat(chemin)).st_mode, st.st_size
            if stat.S_ISLNK(mode):
                return self._ecarter(relatif, "lien symbolique, non suivi")
            if not stat.S_ISREG(mode):
                return self._ecarter(relatif, "fichier spécial")
            if not citable(relatif):
                return self._ecarter(relatif, NON_CITABLE)
            if taille > TAILLE_MAX:
                return self._ecarter(relatif, "fichier de plus de 1 Mo")
            with open(chemin, "rb") as f:
                if b"\0" in f.read(8192) and _extension(relatif) not in CODE:
                    return self._ecarter(relatif, "fichier binaire")
            self.lignes[relatif] = len(constats._lignes(Path(chemin)))
        except OSError:
            return self._ecarter(relatif, "illisible")
        if posixpath.basename(relatif) in LOCKFILES:
            return self._ecarter(relatif, MOTIF_LOCKFILE)
        self.a_lire.append(relatif)

    def _fichier(self, chemin) -> tuple[str, list[str]]:
        relatif = self._noms.get(chemin) if isinstance(chemin, str) else None
        if relatif is None:
            raise Refus("fichier inconnu", f" : {visible(str(chemin))[:200]} ; les noms exacts sont dans la liste des fichiers")
        return relatif, constats._lignes(self.depot / relatif)

    # --- Outils de lecture ---

    def encadrer(self, titre: str, corps: str, suite: str) -> str:
        return f"<<<{self.marque} {titre}\n{corps}\n{self.marque}>>>\n{suite}"

    @staticmethod
    def remplir(lignes) -> list[str]:
        """Autant de lignes qu'une réponse peut en porter."""
        gardees, taille = [], 0
        for ligne in lignes:
            taille += len(ligne.encode("utf-8", errors="replace")) + 1
            if taille > REPONSE_MAX and gardees:
                break
            gardees.append(ligne)
        return gardees

    def lister(self, debut: int = 1) -> str:
        def nombre(f):
            return "1 ligne" if self.lignes[f] == 1 else f"{self.lignes[f]} lignes"

        entrees = [f"{visible(f)} ({nombre(f)})" for f in self.a_lire]
        entrees += [f"{visible(e)[:300]} (pas à lire : {motif})" for e, motif in self.ecartes]
        debut = max(_entier(debut, 1), 1)
        montrees = self.remplir(entrees[debut - 1 :])
        fin = debut - 1 + len(montrees)
        suite = f"Liste incomplète : reprends à partir de {fin + 1}." if fin < len(entrees) else f"Fin de la liste : {len(self.a_lire)} fichiers à lire."
        return self.encadrer("liste des fichiers", "\n".join(montrees), suite)

    def _montrer(self, ligne: str) -> str:
        texte = visible(ligne[:LARGEUR_MAX])
        return texte if len(ligne) <= LARGEUR_MAX else f"{texte} [ligne coupée : {len(ligne)} caractères]"

    def lire(self, fichier: str, debut: int = 1) -> str:
        relatif, lignes = self._fichier(fichier)
        nom, total = visible(relatif), len(lignes)
        if not total:
            return "Ce fichier est vide."
        debut = _entier(debut, 1)
        if not 1 <= debut <= total:
            raise Refus("ligne hors du fichier", f" : il a {total} ligne{'s' if total > 1 else ''}")
        largeur = len(str(total))
        montrees = self.remplir(f"{i:>{largeur}}| {self._montrer(lignes[i - 1])}" for i in range(debut, min(debut + LIGNES_MAX, total + 1)))
        fin = debut + len(montrees) - 1
        self._noter_lecture(relatif, debut, fin)
        suite = f"Suite : raton_lire, même fichier, à partir de la ligne {fin + 1}." if fin < total else f"C'est la fin du fichier ({total} lignes)."
        return self.encadrer(f"{nom}, lignes {debut} à {fin}", "\n".join(montrees), suite)

    def chercher(self, texte: str) -> str:
        cherche = _invisible(texte).casefold() if isinstance(texte, str) else ""
        if len(cherche.strip()) < 2:
            raise Refus("recherche trop courte", " : donne au moins 2 caractères")
        trouves, total = [], 0
        for relatif in sorted(self.a_lire):
            for i, ligne in enumerate(constats._lignes(self.depot / relatif), 1):
                position = ligne.casefold().find(cherche)
                if position < 0:
                    continue
                total += 1
                if len(trouves) < RESULTATS_MAX:
                    debut = max(position - 80, 0)
                    trouves.append(f"{visible(relatif)}:{i}: {visible(ligne[debut : debut + 240].strip())}")
        if not total:
            return "aucune ligne ne contient ce texte dans les fichiers à lire"
        suite = f"{total} ligne(s) trouvée(s)" + (f", dont les {len(trouves)} premières ci-dessus." if total > len(trouves) else ".")
        return self.encadrer("résultats de la recherche", "\n".join(trouves), suite)

    # --- Ce qui a été lu ---

    def _noter_lecture(self, relatif, debut, fin):
        plages = sorted([*self.lus.get(relatif, []), [debut, fin]])
        fusion = [plages[0]]
        for d, f in plages[1:]:
            if d <= fusion[-1][1] + 1:
                fusion[-1] = [fusion[-1][0], max(f, fusion[-1][1])]
            else:
                fusion.append([d, f])
        self.lus[relatif] = fusion

    def non_lus(self) -> list[str]:
        """Fichiers à lire dont une ligne au moins n'a pas été montrée."""
        return [f for f in self.a_lire if self.lignes[f] and self.lus.get(f) != [[1, self.lignes[f]]]]

    def coupees(self) -> list[tuple[str, str]]:
        """Lignes montrées en partie seulement, dans les fichiers ouverts."""
        res = []
        for relatif in sorted(self.lus):
            lignes = constats._lignes(self.depot / relatif) if relatif in self.lignes else []
            for debut, fin in self.lus[relatif]:
                res += [(f"{lisible(relatif)}, ligne {i}", f"ligne de {len(lignes[i - 1])} caractères, montrée en partie")
                        for i in range(debut, min(fin, len(lignes)) + 1) if len(lignes[i - 1]) > LARGEUR_MAX]
        return res

    # --- Preuves ---

    def preuve(self, fichier: str, debut: int, fin: int, extrait: str) -> dict:
        """Preuve `code` au format des constats. Un modèle cite souvent le bon texte avec de mauvais
        numéros de ligne : ils sont recalés si le texte n'est qu'à un endroit du fichier."""
        relatif, lignes = self._fichier(fichier)
        extrait = _invisible(_NUMERO.sub("", extrait)).strip() if isinstance(extrait, str) else ""
        if len("".join(extrait.replace(constats.MASQUE, "").split())) < constats.EXTRAIT_MIN:
            raise Refus("extrait trop court", f" : recopie au moins {constats.EXTRAIT_MIN} caractères du code")
        if len(extrait) > EXTRAIT_LONG or extrait.count(constats.MASQUE) > constats.MASQUES_MAX:
            raise Refus("extrait trop long", " : recopie seulement les lignes qui prouvent le constat")
        debut, fin = _entier(debut, 0), _entier(fin, 0)
        dans_le_fichier = 1 <= debut <= fin <= len(lignes) and fin - debut < constats.PLAGE_MAX
        if not (dans_le_fichier and constats.extrait_present(extrait, "\n".join(lignes[debut - 1 : fin]))):
            debut, fin = self._recaler(lignes, extrait)
        return {"type": "code", "fichier": relatif, "lignes": [debut, fin], "extrait": extrait}

    @staticmethod
    def _recaler(lignes, extrait) -> tuple[int, int]:
        """Lignes de l'extrait, aux espaces près, s'il n'est qu'à un endroit. Une valeur masquée y
        vaut 200 caractères au plus, et le morceau qui suit est pris au plus tôt, sans retour en
        arrière : la recherche reste rapide sur un gros fichier."""
        premier, *autres = (re.escape(m).replace("\\ ", r"\s+") for m in constats.normaliser(extrait).split(constats.MASQUE))
        motif = premier + "".join(f"(?>.{{1,200}}?{m})" for m in autres)
        debuts, position = [], 0
        for ligne in lignes:
            debuts.append(position)
            position += len(ligne) + 1
        endroits = []
        for m in re.finditer(motif, "\n".join(lignes), re.S):
            endroits.append((bisect.bisect_right(debuts, m.start()), bisect.bisect_right(debuts, max(m.end() - 1, m.start()))))
            if len(endroits) > 10:
                break
        if not endroits or endroits[0][1] - endroits[0][0] >= constats.PLAGE_MAX:
            raise Refus("extrait introuvable", " dans ce fichier : recopie exactement le code que tu as lu")
        if len(endroits) > 1:
            raise Refus("extrait à plusieurs endroits", f" du fichier, aux lignes {', '.join(str(d) for d, _ in endroits[:10])} : donne la bonne")
        return endroits[0]
