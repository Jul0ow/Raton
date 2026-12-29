"""Le juge : compare les passes entre elles, puis ce que l'aveugle a vu à ce que l'auteur déclare.

Un script d'abord. Il rapproche ce qui peut l'être par une adresse, une variable, un nom. Le reste
devient des questions fermées, posées à un modèle (`questionnaire.py`) : répondre à l'une peut en
faire naître d'autres. Le juge ne lit pas le code, seulement les documents et leurs preuves.

Le script ne conclut seul qu'un élément n'est pas déclaré que si le dossier ne laisse aucun doute.
Un élément déclaré que personne n'a vu dans le code n'est jamais un constat : c'est à une personne
de regarder.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from dataclasses import dataclass, field

import constats
import flux
import note
from carnet import cle as normaliser
from carnet import court, paragraphe

AUCUN, IMPOSSIBLE = "aucun", "impossible"
RIEN = {"rien", "aucune", "aucune donnee", "neant", "none"}
LIGNES_PRECISES = 20  # une preuve plus longue ne suffit pas à reconnaître un élément
PREUVES_CODE = 6  # par constat
SECTIONS = {"service": "services_tiers", "stockage": "stockages", "composant": "composants"}


# --- Entre deux passes du même relecteur -------------------------------------------


def entre_passes(rapports: list[dict]) -> list[dict]:
    """Divergences entre les passes de chaque relecteur : un constat trouvé par une partie d'entre
    elles, ou jugé autrement. `rapports` : ceux des passes faites."""
    res = []
    for controle in dict.fromkeys(r["controle"] for r in rapports):
        passes = [r for r in rapports if r["controle"] == controle]
        if len(passes) < 2:
            continue
        par_ref = {f"{p}:{c['id']}": (i, c) for i, (p, r) in enumerate(zip(note.prefixes(passes), passes)) for c in r["constats"]}
        partiels = []
        for groupe in note.regrouper(passes):
            refs = sorted([groupe["ref"], *groupe["aussi"]])
            if len(refs) < len(passes):
                partiels.append(refs)
            elif len({par_ref[r][1]["severite"] for r in refs}) > 1:
                detail = ", ".join(f"{r} : {par_ref[r][1]['severite']}" for r in refs)
                res.append(_divergence("severite", f"« {groupe['titre']} » : les passes ne lui donnent pas la même sévérité ({detail}).", refs))
        while partiels:
            refs = partiels.pop(0)
            autre = next((a for a in partiels if _juge_autrement(par_ref, refs, a)), None)
            if autre is not None:
                partiels.remove(autre)
                refs = sorted(refs + autre)
                detail = ", ".join(f"{r} : {par_ref[r][1]['categorie']}" for r in refs)
                res.append(_divergence("categorie", f"« {par_ref[refs[0]][1]['titre']} » : les passes ne voient pas le même problème au même endroit ({detail}).", refs))
            else:
                c = par_ref[refs[0]][1]
                res.append(_divergence("passe_unique", f"« {c['titre']} » ({c['categorie']}, {c['severite']}) : trouvé par {len(refs)} passe sur {len(passes)}.", refs))
    return res


def _juge_autrement(par_ref, a, b) -> bool:
    """Deux constats de passes différentes, au même endroit, sous deux catégories."""
    return not {par_ref[r][0] for r in a} & {par_ref[r][0] for r in b} and any(
        constats.meme_emplacement(par_ref[x][1], par_ref[y][1]) for x in a for y in b)


def _divergence(type_, description, refs=(), elements=()) -> dict:
    return {"type": type_, "description": paragraphe(description), "constats": list(refs), "elements": list(elements)}


# --- Entre les reconstructions et le dossier ------------------------------------------


@dataclass(frozen=True)
class Question:
    cle: str
    sujet: str  # pour le jugement
    texte: str
    choix: dict[str, str]  # réponse admise → ce qu'elle veut dire


@dataclass(eq=False)
class _Element:
    """Un élément vu par une passe de l'aveugle."""

    passe: int
    id: str
    nature: str
    doc: dict
    preuves: list[dict]
    adresses: list[dict] = field(default_factory=list)  # extrémités de ses flux
    donnees: str = ""

    @property
    def libelle(self) -> str:
        return self.doc.get("libelle") or self.doc.get("nom") or self.doc.get("technologie") or self.id


@dataclass
class _Ecart:
    elements: list[_Element]
    par: str
    constats: list[dict]


def _precises(element):
    return [p for p in element.preuves if p["lignes"][1] - p["lignes"][0] < LIGNES_PRECISES]


def _memes_lignes(a: _Element, b: _Element) -> bool:
    return any(p["fichier"] == q["fichier"] and p["lignes"][0] <= q["lignes"][1] and q["lignes"][0] <= p["lignes"][1] for p in _precises(a) for q in _precises(b))


def _connue(ext: dict) -> bool:
    return "hote" in ext or "cidr" in ext


def _couvre(declaree: dict, vue: dict) -> bool:
    """L'adresse déclarée est-elle celle du code ? Un joker déclaré couvre un niveau. La même
    variable suffit tant qu'une des deux adresses est inconnue."""
    if not (_connue(vue) and _connue(declaree)):
        return "variable" in vue and vue["variable"] == declaree.get("variable")
    if "hote" in vue and "hote" in declaree:
        joker = declaree["hote"].startswith("*.") and vue["hote"].partition(".")[2] == declaree["hote"][2:]
        return joker or vue["hote"] == declaree["hote"]
    if "cidr" in vue and "cidr" in declaree:
        v, d = ipaddress.ip_network(vue["cidr"], strict=False), ipaddress.ip_network(declaree["cidr"], strict=False)
        return v.version == d.version and v.subnet_of(d)
    return False


def _situer(ext: dict) -> list[str]:
    return [*([f"adresse : {flux.adresse(ext)}"] if _connue(ext) else []), *([f"variable : {ext['variable']}"] if "variable" in ext else [])]


class Comparaison:
    """`reponses` : ce que le modèle a déjà répondu. Tout est recalculé à chaque réponse : mêmes
    documents et mêmes réponses, même résultat."""

    def __init__(self, reconstructions: list[dict], dossier: dict[str, dict], reponses: dict[str, dict] | None = None):
        self._recs = sorted(reconstructions, key=lambda r: r["passe"])
        self._intention, self._technique, self._flux = dossier["intention"], dossier["technique"], dossier["flux"]["flux"]
        self._lire()
        self.reponses = dict(reponses or {})
        self._evaluer()

    # --- Questions ---

    def en_attente(self) -> list[Question]:
        return list(self._attente)

    def repondre(self, cle: str, reponse: str, motif: str) -> None:
        question = next((q for q in self._attente if q.cle == cle), None)
        if question is None:
            raise ValueError(f"aucune question en attente ne s'appelle {cle}")
        if reponse not in question.choix:
            raise ValueError(f"réponse attendue : {', '.join(question.choix)}")
        self.reponses[cle] = {"reponse": reponse, "motif": court(motif, 500)}
        self._evaluer()

    def _demander(self, cle, sujet, texte, choix) -> tuple[str | None, str]:
        """(réponse, motif) ; None si elle manque encore, ou si le modèle ne sait pas."""
        question = Question(cle, court(sujet, 500), texte, {k: court(v, 300) for k, v in choix.items()} | {IMPOSSIBLE: "impossible à dire avec ce qui est donné"})
        recue = self.reponses.get(cle)
        if recue is not None and recue["reponse"] in question.choix:
            self._posees.append(question)
            if recue["reponse"] != IMPOSSIBLE:
                return recue["reponse"], recue["motif"]
            self._indecis.append(question)
        else:
            self._attente.append(question)
        return None, ""

    # --- Lecture ---

    def _lire(self):
        self._elements: dict[str, list[_Element]] = {n: [] for n in ("composant", "stockage", "service", "fonction")}
        self._flux_vus: list[tuple[int, dict, list[dict]]] = []
        for r in self._recs:
            preuves = {s["element"]: s["preuves"] for s in r["sources"]}
            donnees = {d["service"]: d["libelle"] for d in r["donnees"]}
            sections = {"composant": r["technique"]["composants"], "stockage": r["technique"]["stockages"],
                        "service": r["technique"]["services_tiers"], "fonction": r["fonctions"]}
            for nature, liste in sections.items():
                for e in liste:
                    adresses = [cote for f in r["flux"]["flux"] for cote in (f["de"], f["vers"]) if cote.get(nature) == e["id"]]
                    self._elements[nature].append(_Element(r["passe"], e["id"], nature, e, preuves.get(e["id"], []), adresses, donnees.get(e["id"], "")))
            self._flux_vus += [(r["passe"], f, preuves.get(f["id"], [])) for f in r["flux"]["flux"]]
        self._auth = [(r["passe"], r["technique"]["authentification"], next((s["preuves"] for s in r["sources"] if s["element"] == "authentification"), [])) for r in self._recs]
        # Extrémités du dossier hors du namespace, avec ce qu'elles désignent.
        self._dehors = [(ext, ext.get("service") or ext.get("stockage") or f["id"]) for f in self._flux for ext in (f["de"], f["vers"]) if flux.hors_namespace(ext)]
        cites = {e for t in self._technique["services_tiers"] for e in t.get("echanges", [])} | {e for f in self._flux for e in f.get("echanges", [])}
        self._echanges_oublies = [e for e in self._intention["echanges"] if e["id"] not in cites]

    # --- Évaluation ---

    def _evaluer(self):
        self._attente: list[Question] = []
        self._posees: list[Question] = []
        self._indecis: list[Question] = []
        self._ecarts: list[_Ecart] = []
        self._rapprochements: list[dict] = []
        # (passe, identifiant) → (élément du dossier ou None, par, motif) ; absent tant qu'indécis
        self._trouves: dict[tuple[int, str], tuple[str | None, str, str]] = {}
        if not self._recs:
            return
        self._comparer("composant", self._composant_declare, self._choix_composants)
        self._comparer("stockage", self._stockage_declare, self._choix_externes)
        self._comparer("service", self._service_declare, self._choix_externes)
        self._comparer("fonction", self._fonction_declaree, self._choix_fonctions)
        self._comparer_flux()
        self._comparer_donnees()
        self._comparer_authentification()

    def _noter(self, passe, ident, declare, par, motif=""):
        self._trouves[passe, ident] = (declare, par, motif)
        self._rapprochements.append({"passe": passe, "element": ident, "declare": declare, "par": par, **({"motif": motif} if motif else {})})

    def _declare(self, passe, ident):
        return self._trouves.get((passe, ident), (None, "", ""))[0]

    def _comparer(self, nature, declare, choix):
        """Rapproche chaque élément vu : par lui-même, par son semblable d'une autre passe, puis par
        une question commune aux passes qui l'ont vu."""
        elements = self._elements[nature]
        trouves = {id(e): d for e in elements if (d := declare(e)) is not None}
        restants = [e for e in elements if id(e) not in trouves]
        for e in list(restants):
            semblable = next((a for a in elements if id(a) in trouves and self._semblables(a, e) and not self._ailleurs(e, trouves[id(a)])), None)
            if semblable is not None:
                trouves[id(e)] = trouves[id(semblable)]
                restants.remove(e)
        for e in elements:
            if id(e) in trouves:
                self._noter(e.passe, e.id, trouves[id(e)], "script")
        groupes: list[list[_Element]] = []
        for e in restants:
            groupe = next((g for g in groupes if all(m.passe != e.passe for m in g) and any(self._semblables(m, e) for m in g)), None)
            groupe.append(e) if groupe is not None else groupes.append([e])
        for groupe in groupes:
            reponse, par, motif = self._chercher(nature, groupe, choix(groupe))
            if reponse is None:
                continue
            for e in groupe:
                self._noter(e.passe, e.id, None if reponse == AUCUN else reponse, par, motif)
            if reponse == AUCUN or reponse in {x["id"] for x in self._echanges_oublies}:
                self._signaler_absent(nature, groupe, par, reponse)

    def _semblables(self, a: _Element, b: _Element) -> bool:
        """Deux passes ont-elles vu la même chose ? Même adresse, même nom, ou mêmes lignes si
        aucun autre élément ne s'y trouve."""
        if a.passe == b.passe:
            return False
        if any(_couvre(x, y) for x in a.adresses for y in b.adresses) or normaliser(a.libelle) == normaliser(b.libelle):
            return True

        def seul(e, autre):
            return sum(_memes_lignes(e, x) for x in self._elements[e.nature] if x.passe == autre.passe) == 1

        return _memes_lignes(a, b) and seul(a, b) and seul(b, a)

    def _chercher(self, nature, groupe, choix) -> tuple[str | None, str, str]:
        noms = {normaliser(e.libelle) for e in groupe}
        if nature in ("service", "stockage"):
            for echange in self._echanges_oublies:
                if normaliser(echange["partenaire"]) in noms:
                    return echange["id"], "script", ""
            adresses, variables = [a for e in groupe for a in e.adresses], {ext.get("variable") for ext, _ in self._dehors} - {None}
            sur = (any(map(_connue, adresses)) and not any(a.get("variable") in variables for a in adresses)
                   and all(_connue(ext) for ext, _ in self._dehors) and not self._echanges_oublies)
            if sur:
                return AUCUN, "script", ""
        premier = groupe[0]
        vus = "\n".join(f"- passe {e.passe} : {self._decrire(e)}" for e in groupe)
        feminin = nature == "fonction"
        reponse, motif = self._demander(
            f"{nature}-{premier.passe}-{premier.id}",
            f"{'La' if feminin else 'Le'} {nature} « {premier.libelle} », {'vue' if feminin else 'vu'} dans le code, est-{'elle' if feminin else 'il'} dans le dossier ?",
            f"{'Cette' if feminin else 'Ce'} {nature} a été {'vue' if feminin else 'vu'} dans le code :\n{vus}\n\nÀ quoi correspond-{'elle' if feminin else 'il'} dans le dossier de l'auteur ?",
            {**choix, AUCUN: "rien dans le dossier ne lui correspond"})
        return reponse, "modele", motif

    @staticmethod
    def _decrire(e: _Element) -> str:
        details = [e.libelle]
        details += [f"{k} : {e.doc[k]}" for k in ("usage", "role", "type", "technologie", "declencheur") if e.doc.get(k) and e.doc[k] != e.libelle]
        details += [detail for a in e.adresses for detail in _situer(a)]
        if e.donnees:
            details.append(f"reçoit : {e.donnees}")
        return court(" ; ".join(dict.fromkeys(details)), 800)

    # --- Ce que le dossier déclare ---

    def _seul(self, e: _Element, declares: list[dict], champ: str) -> str | None:
        """Seul de sa sorte des deux côtés, sans que leurs adresses se contredisent."""
        vus = [x for x in self._elements[e.nature] if x.passe == e.passe and x.doc[champ] == e.doc[champ]]
        memes = [d["id"] for d in declares if d[champ] == e.doc[champ]]
        if not len(vus) == len(memes) == 1:
            return None
        return None if self._ailleurs(e, memes[0]) else memes[0]

    def _ailleurs(self, e: _Element, ident: str) -> bool:
        """Leurs adresses sont connues et `_par_adresse` ne les a pas rapprochées : ni le nom, ni la
        variable, ni une autre passe ne suffisent plus."""
        return any(map(_connue, e.adresses)) and any(_connue(ext) for ext, i in self._dehors if i == ident)

    def _composant_declare(self, e):
        declares = self._technique["composants"]
        return next((c["id"] for c in declares if c["nom"] == e.doc["nom"]), None) or self._seul(e, declares, "role")

    def _par_adresse(self, e):
        return next((ident for vue in e.adresses for ext, ident in self._dehors if _couvre(ext, vue)), None)

    def _stockage_declare(self, e):
        declares = self._technique["stockages"]
        nom = next((s["id"] for s in declares if "nom" in e.doc and s.get("nom") == e.doc["nom"]), None)
        return self._par_adresse(e) or (nom if nom and not self._ailleurs(e, nom) else None) or self._seul(e, declares, "type")

    def _service_declare(self, e):
        nom = normaliser(e.libelle)
        noms = [*((t["id"], t["libelle"]) for t in self._technique["services_tiers"]), *((ident, ext.get("systeme", "")) for ext, ident in self._dehors)]
        return self._par_adresse(e) or next((i for i, libelle in noms if normaliser(libelle) == nom and not self._ailleurs(e, i)), None)

    def _fonction_declaree(self, e):
        return next((f["id"] for f in self._intention["fonctions"] if normaliser(f["libelle"]) == normaliser(e.libelle)), None)

    def _choix_composants(self, _):
        return {c["id"]: f"{c['libelle']} ; {c['role']} ; {c['technologie']}" for c in self._technique["composants"]}

    def _choix_fonctions(self, _):
        return {f["id"]: f["libelle"] for f in self._intention["fonctions"]}

    def _choix_externes(self, _):
        adresses = {ident: " ; ".join(_situer(ext)) for ext, ident in self._dehors}

        def avec_adresse(ident, texte):
            return texte + (f" ; {adresses[ident]}" if ident in adresses else "")

        return {
            **{t["id"]: avec_adresse(t["id"], f"{t['libelle']} ; {t['usage']}") for t in self._technique["services_tiers"]},
            **{s["id"]: avec_adresse(s["id"], f"stockage {s['technologie']} ; {s['type']}") for s in self._technique["stockages"]},
            **{ident: avec_adresse(ident, ext["systeme"]) for ext, ident in self._dehors if "systeme" in ext},
            **{e["id"]: f"échange prévu par l'intention : {e['partenaire']} ; {e.get('motif', '')}" for e in self._echanges_oublies},
            **{p: f"{nom} (service commun de l'entreprise)" for p, nom in flux.PLATEFORME.items() if p not in flux.SEULEMENT_ORIGINE},
        }

    # --- Flux, données, authentification ---

    def _comparer_flux(self):
        groupes: dict[tuple, list[_Element]] = {}
        for passe, f, preuves in self._flux_vus:
            composants = [self._declare(passe, cote["composant"]) for cote in (f["de"], f["vers"]) if "composant" in cote]
            autre = next(((sens, cote) for sens, cote in (("vers", f["vers"]), ("de", f["de"])) if "composant" not in cote), None)
            if autre is None:
                sens, designe = "entre", tuple(composants)
            else:
                sens, cote = autre
                designe = cote.get("plateforme")
                if designe is None:
                    externe = (passe, cote.get("service") or cote.get("stockage"))
                    if externe not in self._trouves:
                        continue  # indécis tant que son service l'est
                    designe, par, motif = self._trouves[externe]
                    if designe is None or designe in {e["id"] for e in self._echanges_oublies}:
                        self._noter(passe, f["id"], None, par, motif)  # le service absent est déjà un écart
                        continue
            element = _Element(passe, f["id"], "flux", f, preuves, [autre[1]] if autre else [])
            declare = next((d["id"] for d in self._candidats(sens, designe) if self._meme_flux(f, composants, sens, d, element)), None)
            if declare is not None:
                self._noter(passe, f["id"], declare, "script")
            else:
                groupes.setdefault((sens, designe, tuple(composants), f["port"]), []).append(element)
        for (sens, designe, composants, _), groupe in groupes.items():
            candidats = self._candidats(sens, designe)
            premier = groupe[0]
            if not candidats and not (isinstance(designe, str) and designe in flux.PLATEFORME):
                reponse, par, motif = AUCUN, "script", ""
            else:
                choix = {d["id"]: self._resumer(d) for d in candidats or self._flux}
                reponse, motif = self._demander(
                    f"flux-{premier.passe}-{premier.id}", f"Cette connexion, vue dans le code, est-elle dans la matrice de flux : {self._resumer(premier.doc)} ?",
                    f"Cette connexion a été vue dans le code :\n- {self._resumer(premier.doc)}\n\nEst-elle dans la matrice de flux de l'auteur ?",
                    {**choix, AUCUN: "aucun flux déclaré ne la couvre"})
                par = "modele"
            if reponse is None:
                continue
            for e in groupe:
                self._noter(e.passe, e.id, None if reponse == AUCUN else reponse, par, motif)
            if reponse == AUCUN:
                self._ecarts.append(_Ecart(groupe, par, [self._constat(
                    "dossier_inexact", "moyenne", f"Connexion absente de la matrice de flux : {self._resumer(premier.doc)}",
                    f"Le code ouvre ou reçoit cette connexion ({premier.doc.get('motif', 'sans motif')}). Aucun flux de la matrice ne la couvre : les politiques réseau générées la bloqueraient.",
                    groupe, {"type": "dossier", "fichier": ".raton/flux.yaml", "champ": "flux"})]))

    def _candidats(self, sens, designe) -> list[dict]:
        if sens == "entre":
            return [d for d in self._flux if (d["de"].get("composant"), d["vers"].get("composant")) == designe]
        return [d for d in self._flux if designe in (d[sens].get("plateforme"), d[sens].get("service"), d[sens].get("stockage"), d["id"] if "systeme" in d[sens] else None)]

    @staticmethod
    def _meme_flux(f, composants, sens, declare, element) -> bool:
        declares = [cote["composant"] for cote in (declare["de"], declare["vers"]) if "composant" in cote]
        if any(c is not None and d != c for c, d in zip(composants, declares)):
            return False
        if sens == "entre":
            return f["port"] == declare["port"]
        if "plateforme" in declare[sens]:
            return True
        vue, ext = element.adresses[0], declare[sens]
        return f["port"] == declare["port"] and (_couvre(ext, vue) or not (_connue(vue) and _connue(ext)))

    @staticmethod
    def _resumer(f) -> str:
        def nommer(cote):
            return flux.PLATEFORME.get(cote.get("plateforme")) or cote.get("systeme") or flux.ident(cote) or cote.get("service")

        lieu = next((flux.court(c) for c in (f["vers"], f["de"]) if flux.hors_namespace(c) and (_connue(c) or "variable" in c)), None)
        return court(f"{nommer(f['de'])} vers {nommer(f['vers'])}, port {f['port']}, {f['protocole']}" + (f", {lieu}" if lieu else "") + (f" ({f['motif']})" if f.get("motif") else ""), 180)

    def _comparer_donnees(self):
        libelles = {d["id"]: d["libelle"] for d in self._intention["donnees"]}
        prevues = {e["id"]: e["donnees"] for e in self._intention["echanges"]}
        for t in self._technique["services_tiers"]:
            vus = [e for e in self._elements["service"] if self._declare(e.passe, e.id) == t["id"] and normaliser(e.donnees) not in RIEN | {""}]
            if not vus:
                continue
            attendues = dict.fromkeys([*t.get("donnees_transmises", []), *(d for e in t.get("echanges", []) for d in prevues.get(e, []))])
            dossier = " ; ".join(libelles.get(d, d) for d in attendues) or "aucune donnée"
            code = "\n".join(f"- passe {e.passe} : {court(e.donnees)}" for e in vus)
            reponse, motif = self._demander(
                f"donnees-{t['id']}", f"Les données envoyées à {t['id']} ({t['libelle']}) sont-elles celles que le dossier prévoit ?",
                f"Service déclaré : {t['id']}, {court(t['libelle'])} ({court(t['usage'])}).\n\nDonnées échangées d'après le dossier : {court(dossier, 800)}.\n\n"
                f"Données envoyées d'après le code :\n{code}\n\nLe code envoie-t-il plus que ce que prévoit le dossier ? Une donnée qui sert seulement à faire la demande, comme un identifiant, est prévue.",
                {"conforme": "non, tout est prévu par le dossier", "en_trop": "oui, au moins une donnée n'est pas prévue"})
            if reponse == "en_trop":
                self._ecarts.append(_Ecart(vus, "modele", [self._constat(
                    "donnees_non_declarees", "haute", f"Données envoyées à {t['id']} ({t['libelle']}) que le dossier ne prévoit pas",
                    f"D'après le code :\n{code}\nD'après le dossier : {dossier}.\nMotif du juge : {motif}",
                    vus, {"type": "dossier", "fichier": ".raton/technique.yaml", "element": t["id"]})]))

    def _comparer_authentification(self):
        declare = self._technique["authentification"]["mecanisme"]
        differents = []
        for passe, auth, preuves in self._auth:
            meme = auth["mecanisme"] == declare
            self._noter(passe, "authentification", declare if meme else None, "script")
            if not meme:
                differents.append(_Element(passe, "authentification", "authentification", auth, preuves))
        if differents:
            vus = ", ".join(dict.fromkeys(e.doc["mecanisme"] for e in differents))
            self._ecarts.append(_Ecart(differents, "script", [self._constat(
                "dossier_inexact", "moyenne", f"Authentification : {vus} dans le code, {declare} dans le dossier",
                f"La partie technique déclare le mécanisme « {declare} ». L'aveugle a vu « {vus} » dans le code.",
                differents, {"type": "dossier", "fichier": ".raton/technique.yaml", "champ": "authentification"})]))

    # --- Constats ---

    @staticmethod
    def _constat(categorie, severite, titre, description, elements: Iterable[_Element], *preuves_dossier) -> dict:
        code = {}
        for p in (p for e in elements for p in e.preuves):
            code.setdefault((p["fichier"], *p["lignes"]), p)
        return {"categorie": categorie, "severite": severite, "titre": court(titre), "description": paragraphe(description),
                "preuves": [*list(code.values())[:PREUVES_CODE], *preuves_dossier]}

    def _signaler_absent(self, nature, groupe: list[_Element], par, reponse):
        nom, vus = court(groupe[0].libelle, 100), "\n".join(f"- passe {e.passe} : {self._decrire(e)}" for e in groupe)
        if nature == "fonction":
            self._ecarts.append(_Ecart(groupe, par, [self._constat(
                "fonction_non_decrite", "moyenne", f"Fonction absente de l'intention : {nom}", f"L'aveugle a vu cette fonction dans le code :\n{vus}\nAucune fonction de l'intention ne lui correspond.",
                groupe, {"type": "dossier", "fichier": ".raton/intention.yaml", "champ": "fonctions"})]))
            return
        dehors = nature == "service" or any(flux.hors_namespace(a) for e in groupe for a in e.adresses)
        liste = []
        if dehors and reponse == AUCUN:
            liste.append(self._constat("flux_non_declare", "haute", f"{nom} : appelé par le code, absent du dossier",
                                       f"L'aveugle a vu ce service extérieur dans le code :\n{vus}\nNi l'intention, ni la partie technique, ni la matrice de flux ne le prévoient.", groupe))
            envoyees = [e for e in groupe if normaliser(e.donnees) not in RIEN | {""}]
            if envoyees:
                detail = "\n".join(f"- passe {e.passe} : {court(e.donnees)}" for e in envoyees)
                liste.append(self._constat("donnees_non_declarees", "haute", f"Données envoyées à {nom}, service non déclaré",
                                           f"D'après le code, ce service reçoit :\n{detail}\nAucun échange de l'intention ne prévoit cette transmission.", envoyees))
        prevu = "" if reponse == AUCUN else f" L'intention prévoit l'échange {reponse}, mais la partie technique et la matrice de flux l'oublient."
        liste.append(self._constat("dossier_inexact", "moyenne", f"{nom} : absent de la partie technique", f"L'aveugle a vu ce {nature} dans le code :\n{vus}\nLa partie technique ne le mentionne pas.{prevu}",
                                   groupe, {"type": "dossier", "fichier": ".raton/technique.yaml", "champ": SECTIONS[nature]}))
        self._ecarts.append(_Ecart(groupe, par, liste))

    # --- Résultat ---

    def resultat(self) -> tuple[list[dict], list[dict], list[dict]]:
        """(rapprochements, constats du juge, divergences). Une question sans réponse est une
        divergence. Un écart vu par une seule passe ne donne qu'un soupçon."""
        total, liste, divergences = len(self._recs), [], []
        for ecart in self._ecarts:
            passes = sorted({e.passe for e in ecart.elements})
            confiance = "faible" if len(passes) == 1 else "elevee" if len(passes) == total and ecart.par == "script" else "moyenne"
            refs = []
            for c in ecart.constats:
                ident = f"J{len(liste) + 1:02}"
                liste.append({"id": ident, "categorie": c["categorie"], "severite": c["severite"], "confiance": confiance,
                              **{k: c[k] for k in ("titre", "description", "preuves")}})
                refs.append(f"juge#1:{ident}")
            if len(passes) < total:
                divergences.append(_divergence("aveugle_passe_unique", f"« {ecart.constats[0]['titre']} » : vu par {len(passes)} passe de l'aveugle sur {total}.", refs))
        for q in [*self._indecis, *self._attente]:
            divergences.append(_divergence("indecis", f"{q.sujet} Le juge n'a pas pu répondre.", elements=[]))
        divergences += self._declares_non_trouves()
        return list(self._rapprochements), liste, divergences

    def _declares_non_trouves(self) -> list[dict]:
        if not self._recs:
            return []
        trouves = {d for d, _, _ in self._trouves.values() if d is not None}
        doute = {k for q in [*self._indecis, *self._attente] for k in q.choix}
        res = []
        for nature, liste in (("service", self._technique["services_tiers"]), ("stockage", self._technique["stockages"]),
                              ("composant", self._technique["composants"]), ("fonction", self._intention["fonctions"])):
            for e in liste:
                if e["id"] not in trouves | doute:
                    nom = e.get("libelle") or e["technologie"]
                    res.append(_divergence("declare_non_trouve", f"{e['id']} ({nom}), {nature} du dossier : aucune passe de l'aveugle ne l'a vu dans le code.", elements=[e["id"]]))
        for f in self._flux:
            externes = {c.get(n) for c in (f["de"], f["vers"]) for n in ("service", "stockage", "composant")} - {None}
            if f["id"] not in trouves | doute and externes <= trouves:
                res.append(_divergence("declare_non_trouve", f"{f['id']} ({self._resumer(f)}), flux du dossier : aucune passe de l'aveugle ne l'a vu dans le code.", elements=[f["id"]]))
        return res

    def questions_repondues(self) -> list[dict]:
        return [{"cle": q.cle, "sujet": q.sujet, **self.reponses[q.cle]} for q in self._posees]


def jugement(application: str, commit: str, rapprochements: list[dict], divergences: list[dict], reponses: Iterable[dict] = ()) -> dict:
    return {
        "format": "raton/jugement/v0", "application": application, "commit": commit, "rapprochements": rapprochements, "reponses": list(reponses),
        "divergences": [{"id": f"V{i:02}", **d} for i, d in enumerate(divergences, 1)],
    }
