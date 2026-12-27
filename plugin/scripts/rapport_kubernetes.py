"""Ce que les trois rapports du palier Kubernetes ont en commun : la forme des preuves, celle
d'un constat et celle du rapport."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Sequence

import constats
import dockerfiles
import rendu_helm
from convertisseur_opengrep import masquer_extrait
from convertisseur_trivy import _Lecteur, maintenant
from dependances_modele import MASQUE
from rendu_helm import Rendu, couper, nom_lisible

PREUVES_MAX = 20
TEXTE_MAX = 200  # caractères d'un « attendu » ou d'un élément du périmètre
EXTRAIT_MAX = 1000

NOM_SECRET = re.compile(r"(?i)passw|passphrase|(?:^|[_.-])pass(?:$|[_.-])|pwd|mdp|mot_?de_?passe|secret|token|jeton|api[_-]?key|cle[_-]?api|"
                        r"private[_-]?key|access[_-]?key|credential|(?:^|[_-])auth$")


def absence(attendus: Sequence[str], lieu: str | None, emplacement: str | None) -> dict | None:
    """Preuve « ce qui était attendu, et où » : autant de réglages que la place le permet."""
    fin = f" ({lieu})" if lieu else ""
    texte = couper(attendus[0], TEXTE_MAX - len(fin))
    for i, suivant in enumerate(attendus[1:], 1):
        reste = "" if i == len(attendus) - 1 else ", …"
        if len(texte) + 2 + len(suivant) + len(reste) + len(fin) > TEXTE_MAX:
            texte += ", …" if len(texte) + 3 + len(fin) <= TEXTE_MAX else ""
            break
        texte += ", " + suivant
    preuve = {"type": "absence", "attendu": texte + fin}
    return constats.preuve_au_format({**preuve, "emplacement": emplacement} if emplacement else preuve)


def _cacher(texte, nom, valeur):
    """Le texte, où la valeur donnée à ce nom est remplacée par ***."""
    i = texte.find(valeur, texte.find(nom) + len(nom)) if nom in texte else -1
    return texte if i < 0 else texte[:i] + MASQUE + texte[i + len(valeur):]


def preuve_des_lignes(lecteur: _Lecteur, fichier: str, debut, fin=None, connus: Collection[str] = (),
                      secret: tuple[str, str] | None = None) -> dict | None:
    """Lignes d'un fichier du dépôt, sans leurs secrets ; None si elles n'existent pas. `secret` :
    le nom et la valeur que l'alerte dénonce."""
    lignes = lecteur.lignes(fichier) or []
    if not isinstance(debut, int) or not 1 <= debut <= len(lignes):
        return None
    fin = min(fin if isinstance(fin, int) and fin >= debut else debut, len(lignes), debut + constats.PLAGE_MAX - 1)
    texte = "\n".join(lignes[debut - 1:fin])
    if secret:
        texte = _cacher(texte, *secret)
    texte = rendu_helm.masquer(texte, [c for c in connus if len(c) >= rendu_helm.SECRET_MIN])
    extrait = masquer_extrait(texte, secret is not None, connus)[:EXTRAIT_MAX].strip()
    extrait = re.sub(r"(?<!\*)\*{1,2}$", "", extrait)
    if len("".join(extrait.replace(MASQUE, "").split())) < constats.EXTRAIT_MIN or extrait.count(MASQUE) > constats.MASQUES_MAX:
        return None
    return constats.preuve_au_format({"type": "code", "fichier": fichier, "lignes": [debut, fin], "extrait": extrait})


def valeurs_secretes(instructions: Iterable[dockerfiles.Instruction]) -> set[str]:
    """Valeurs qu'un ARG ou un ENV donne à un nom de secret : à ne citer nulle part."""
    return {v for i in instructions if i.nom in ("ARG", "ENV") for nom, v in dockerfiles.affectations(i.texte) if v and NOM_SECRET.search(nom)}


def constat(regle: str, categorie: str, severite: str, titre: str, description: str, preuves: Iterable[dict | None],
            cwe: str | None = None) -> dict | None:
    """Constat sans identifiant, avec vingt preuves au plus ; None s'il n'y en a aucune."""
    preuves = list({repr(p): p for p in preuves if p}.values())
    if not preuves:
        return None
    suite = f" Vu à {len(preuves)} endroits, dont {PREUVES_MAX} cités." if len(preuves) > PREUVES_MAX else ""
    return {"regle": regle, "categorie": categorie, "severite": severite, "confiance": "elevee", "titre": titre,
            "description": description + suite, **({"cwe": cwe} if cwe else {}), "preuves": preuves[:PREUVES_MAX]}


def rapport(outil: tuple[str, str], commit: str, prefixe: str, trouves: Iterable[dict], verifie: Sequence[str],
            non_verifie: Iterable[tuple[str, str]], rendu: Rendu | None, date: str | None = None) -> dict:
    """Rapport `raton/rapport/v0`. `outil` : (nom, version) ; `verifie` : les fichiers examinés."""
    verifie = [*verifie]
    if rendu:
        n = len(rendu.objets)
        verifie.append(f"chart « {nom_lisible(rendu.chart, 120)} » rendu par Helm : {n} objet{'s' if n > 1 else ''}")
    doc = {
        "format": "raton/rapport/v0",
        "controle": "palier_kubernetes",
        "producteur": {"type": "outil", "nom": outil[0], "version": str(outil[1])[:100]},
        "commit": commit,
        "date": date or maintenant(),
        "perimetre": {
            "verifie": [couper(v, TEXTE_MAX) for v in verifie],
            "non_verifie": [{"element": couper(e, TEXTE_MAX), "motif": couper(m, TEXTE_MAX)} for e, m in non_verifie],
        },
        "constats": [{"id": f"{prefixe}{i:02d}", **c} for i, c in enumerate(trouves, 1)],
    }
    return rendu_helm.masquer_rapport(doc, rendu.secrets if rendu else ())
