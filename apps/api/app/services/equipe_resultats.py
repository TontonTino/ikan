"""
Résultats du mode Équipe : agrégation À SEUIL, calculée par le serveur.

Rien ne sort d'ici qui concerne moins de SEUIL_ANONYMAT réponses :
 - une unité sous le seuil est masquée (ni score, ni nombre de réponses) ;
 - PAS DE DÉDUCTION PAR SOUSTRACTION : quand un total englobant est affiché (l'organisation, ou une zone qui contient des
   boutiques), la part masquée doit être nulle ou atteindre elle-même le seuil ; sinon, la plus petite unité visible est masquée
   aussi, jusqu'à ce que la soustraction ne révèle plus rien (`choisir_visibles`) ;
 - les réponses d'une sous-unité comptent TOUJOURS dans son unité parente ; les réponses propres d'une unité parente ne sont jamais
   affichées à part de celles de ses sous-unités ;
 - le croisement avec les avis clients ne se fait qu'au niveau d'une unité visible.
"""
from collections import Counter, defaultdict
from datetime import date
from statistics import mean
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.analyse_ia import AnalyseIA
from app.models.equipe import EquipeReponse, EquipeUnite
from app.models.feedback import Feedback
from app.models.qr_code import QRCode
from app.services.equipe_anonymat import SEUIL_ANONYMAT
from app.services.equipe_questionnaire import QUESTIONS_COMMUNES, QUESTIONS_METIER

NB_MOIS = 6
MIN_AVIS_CLIENTS = 5
MOIS_FR = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def _cle_mois(jour: date) -> str:
    return f"{jour.year:04d}-{jour.month:02d}"


def _mois_precedents(reference: date, nombre: int = NB_MOIS) -> list[str]:
    annee, mois = reference.year, reference.month
    cles = []
    for _ in range(nombre):
        cles.append(f"{annee:04d}-{mois:02d}")
        mois -= 1
        if mois == 0:
            annee, mois = annee - 1, 12
    return list(reversed(cles))


def libelle_mois(cle: str) -> str:
    annee, mois = cle.split("-")
    return f"{MOIS_FR[int(mois) - 1]} {annee}"


def choisir_visibles(total: int, effectifs: dict, seuil: int = SEUIL_ANONYMAT) -> set:
    """Parmi des parties (clé → nombre de réponses) d'un total affiché, renvoie les clés affichables : chacune atteint le seuil,
    ET la part non affichée (total - somme affichée) vaut 0 ou atteint le seuil, pour qu'aucune soustraction ne révèle un petit
    groupe."""
    visibles = {k for k, n in effectifs.items() if n >= seuil}
    while True:
        reste = total - sum(effectifs[k] for k in visibles)
        if reste == 0 or reste >= seuil or not visibles:
            return visibles
        visibles.remove(min(visibles, key=lambda k: (effectifs[k], str(k))))


def _moral(reponses) -> float:
    return mean((r.q1 + r.q2 + r.q3) / 3 for r in reponses)


def _arrondi(v):
    return None if v is None else round(v, 2)


class _Donnees:
    """Réponses de l'organisation sur la fenêtre, rangées par unité d'affichage et par mois."""

    def __init__(self, db: Session, organisation_id: UUID, reference: date | None):
        self.unites = (db.query(EquipeUnite).filter(EquipeUnite.organisation_id == organisation_id)
                       .order_by(EquipeUnite.ordre, EquipeUnite.nom).all())
        self.par_id = {u.id: u for u in self.unites}
        self.racines = [u for u in self.unites if u.parent_id is None]
        self.enfants = defaultdict(list)
        for u in self.unites:
            if u.parent_id is not None:
                self.enfants[u.parent_id].append(u)
        ids = list(self.par_id)
        toutes = db.query(EquipeReponse).filter(EquipeReponse.unite_id.in_(ids)).all() if ids else []
        if reference is None:
            reference = max((r.semaine for r in toutes), default=date.today())
        self.mois = _mois_precedents(reference)
        self.fenetre = [r for r in toutes if _cle_mois(r.semaine) in self.mois]
        # Réponses par unité PROPRE puis agrégées : une racine contient ses sous-unités.
        self.propres = defaultdict(lambda: defaultdict(list))
        for r in self.fenetre:
            self.propres[r.unite_id][_cle_mois(r.semaine)].append(r)

    def reponses(self, unite: EquipeUnite, mois: str) -> list:
        res = list(self.propres[unite.id][mois])
        for enfant in self.enfants[unite.id]:
            res += self.propres[enfant.id][mois]
        return res

    def toutes_du_mois(self, mois: str) -> list:
        return [r for r in self.fenetre if _cle_mois(r.semaine) == mois]

    def visibilite(self, mois: str) -> tuple[set, dict]:
        """(identifiants des racines visibles, {racine: identifiants des sous-unités visibles}) pour un mois."""
        total = len(self.toutes_du_mois(mois))
        racines = choisir_visibles(total, {u.id: len(self.reponses(u, mois)) for u in self.racines})
        sous = {}
        for parent_id, enfants in self.enfants.items():
            if parent_id not in racines:
                sous[parent_id] = set()
                continue
            parent = self.par_id[parent_id]
            sous[parent_id] = choisir_visibles(len(self.reponses(parent, mois)),
                                               {e.id: len(self.propres[e.id][mois]) for e in enfants})
        return racines, sous


def vue_ensemble(db: Session, organisation_id: UUID, reference: date | None = None, perimetre: set | None = None) -> dict:
    """Vue d'ensemble de l'organisation ; avec `perimetre` (identifiants d'unités racines d'un chef d'unité), la même vue réduite à
    ces unités. La visibilité (seuil, anti-soustraction) est TOUJOURS calculée sur l'organisation entière, puis filtrée : réduire le
    périmètre ne rend jamais visible ce que l'organisation masque."""
    d = _Donnees(db, organisation_id, reference)
    mois_courant, mois_precedent = d.mois[-1], d.mois[-2]
    visibilites = {m: d.visibilite(m) for m in d.mois}
    du_mois = d.toutes_du_mois(mois_courant)
    effectif_total = sum(u.effectif for u in d.racines)
    n_total = len(du_mois)

    def serie_unite(u, sous_unite=False):
        valeurs = []
        for m in d.mois:
            racines, sous = visibilites[m]
            visible = (u.id in sous.get(u.parent_id, set())) if sous_unite else (u.id in racines)
            rep = d.propres[u.id][m] if sous_unite else d.reponses(u, m)
            valeurs.append(_arrondi(_moral(rep)) if visible and rep else None)
        return valeurs

    unites = []
    for u in d.racines:
        racines, sous = visibilites[mois_courant]
        rep = d.reponses(u, mois_courant)
        visible = u.id in racines
        entree = {
            "id": str(u.id), "nom": u.nom, "groupe": u.groupe, "metier": u.metier, "effectif": u.effectif,
            "visible": visible,
            "reponses": len(rep) if visible else None,
            "moral": _arrondi(_moral(rep)) if visible else None,
            "serie": serie_unite(u),
            "sous_unites": [],
        }
        for e in d.enfants[u.id]:
            e_visible = e.id in sous.get(u.id, set())
            n_e = len(d.propres[e.id][mois_courant])
            entree["sous_unites"].append({
                "id": str(e.id), "nom": e.nom, "visible": e_visible,
                "reponses": n_e if e_visible else None,
                "moral": _arrondi(_moral(d.propres[e.id][mois_courant])) if e_visible else None,
                "motif_masquage": None if e_visible else "moins de 5 réponses, ou résultat déductible par soustraction : compté dans l'unité",
            })
        unites.append(entree)

    org_visible = n_total >= SEUIL_ANONYMAT
    serie_org = []
    for m in d.mois:
        rep = d.toutes_du_mois(m)
        serie_org.append(_arrondi(_moral(rep)) if len(rep) >= SEUIL_ANONYMAT else None)

    # Thèmes par métier, sur le mois courant, seulement si le métier atteint le seuil.
    themes = []
    par_metier = defaultdict(list)
    for r in du_mois:
        par_metier[r.metier].append(r)
    for metier, rep in par_metier.items():
        if len(rep) < SEUIL_ANONYMAT:
            continue
        questions = QUESTIONS_COMMUNES + QUESTIONS_METIER.get(metier, [])
        scores = [{"theme": q["theme"], "score": _arrondi(mean(getattr(r, q["cle"]) for r in rep))} for q in questions]
        themes.append({"metier": metier, "reponses": len(rep), "scores": sorted(scores, key=lambda s: s["score"])})

    # eNPS sur les 3 derniers mois.
    notes = [r.enps for r in d.fenetre if r.enps is not None and _cle_mois(r.semaine) in d.mois[-3:]]
    enps = None
    if len(notes) >= SEUIL_ANONYMAT:
        enps = round(100 * (sum(n >= 9 for n in notes) - sum(n <= 6 for n in notes)) / len(notes))

    alertes = []
    for e in unites:
        s = e["serie"]
        if None in s[-3:]:
            continue
        if s[-3] > s[-2] > s[-1] and s[-3] - s[-1] >= 0.4:
            alertes.append({"type": "baisse", "unite_id": e["id"], "unite": e["nom"], "valeurs": s[-3:]})
        elif s[-1] < 3.0:
            alertes.append({"type": "bas", "unite_id": e["id"], "unite": e["nom"], "valeurs": s[-3:]})

    vue = {
        "seuil": SEUIL_ANONYMAT,
        "perimetre": "organisation",
        "mois": [{"cle": m, "libelle": libelle_mois(m)} for m in d.mois],
        "mois_courant": libelle_mois(mois_courant),
        "effectif_total": effectif_total,
        "reponses": n_total if org_visible else None,
        "participation": round(100 * n_total / effectif_total) if org_visible and effectif_total else None,
        "moral": _arrondi(_moral(du_mois)) if org_visible else None,
        "moral_mois_precedent": serie_org[-2],
        "serie": serie_org,
        "enps": enps,
        "unites": unites,
        "themes": themes,
        "alertes": alertes,
        "mois_precedent": libelle_mois(mois_precedent),
    }
    if perimetre is None:
        return vue
    return _reduire_au_perimetre(d, vue, visibilites, {str(i) for i in perimetre})


def _reduire_au_perimetre(d: _Donnees, vue: dict, visibilites: dict, ids: set) -> dict:
    """Vue d'un chef d'unité : ses unités, et des indicateurs calculés sur ses seules unités VISIBLES, au même seuil."""
    unites = [u for u in d.racines if str(u.id) in ids]
    mois_courant = d.mois[-1]

    def reponses_visibles(m):
        return [r for u in unites if u.id in visibilites[m][0] for r in d.reponses(u, m)]

    du_mois = reponses_visibles(mois_courant)
    effectif = sum(u.effectif for u in unites)
    serie = []
    for m in d.mois:
        rep = reponses_visibles(m)
        serie.append(_arrondi(_moral(rep)) if len(rep) >= SEUIL_ANONYMAT else None)
    visible = len(du_mois) >= SEUIL_ANONYMAT
    notes = [r.enps for m in d.mois[-3:] for r in reponses_visibles(m) if r.enps is not None]
    enps = None
    if len(notes) >= SEUIL_ANONYMAT:
        enps = round(100 * (sum(n >= 9 for n in notes) - sum(n <= 6 for n in notes)) / len(notes))
    par_metier = defaultdict(list)
    for r in du_mois:
        par_metier[r.metier].append(r)
    themes = []
    for metier, rep in par_metier.items():
        if len(rep) < SEUIL_ANONYMAT:
            continue
        questions = QUESTIONS_COMMUNES + QUESTIONS_METIER.get(metier, [])
        scores = [{"theme": q["theme"], "score": _arrondi(mean(getattr(r, q["cle"]) for r in rep))} for q in questions]
        themes.append({"metier": metier, "reponses": len(rep), "scores": sorted(scores, key=lambda s: s["score"])})
    return {
        **vue,
        "perimetre": "unites",
        "effectif_total": effectif,
        "reponses": len(du_mois) if visible else None,
        "participation": round(100 * len(du_mois) / effectif) if visible and effectif else None,
        "moral": _arrondi(_moral(du_mois)) if visible else None,
        "moral_mois_precedent": serie[-2],
        "serie": serie,
        "serie_organisation": vue["serie"],      # repère : la moyenne de l'organisation, déjà agrégée au seuil
        "enps": enps,
        "unites": [e for e in vue["unites"] if e["id"] in ids],
        "themes": themes,
        "alertes": [a for a in vue["alertes"] if a["unite_id"] in ids],
    }


def croisement(db: Session, organisation_id: UUID, reference: date | None = None) -> dict:
    """Moral des unités rattachées à des agences × satisfaction des clients de ces agences, mois par mois."""
    d = _Donnees(db, organisation_id, reference)
    visibilites = {m: d.visibilite(m) for m in d.mois}
    racines_visibles_courant = visibilites[d.mois[-1]][0]
    resultat = []
    for u in d.racines:
        agence_ids = [a.id for a in u.agences]
        if not agence_ids:
            continue
        moral = []
        for m in d.mois:
            rep = d.reponses(u, m)
            moral.append(_arrondi(_moral(rep)) if u.id in visibilites[m][0] and rep else None)
        avis = (db.query(Feedback.note, Feedback.date_soumission, Feedback.id)
                .join(QRCode, QRCode.id == Feedback.qr_code_id)
                .filter(QRCode.agence_id.in_(agence_ids), Feedback.note.isnot(None)).all())
        par_mois = defaultdict(list)
        ids_recents = []
        for note, quand, fid in avis:
            if quand is None:
                continue
            cle = _cle_mois(quand.date())
            if cle in d.mois:
                par_mois[cle].append(note)
                if cle in d.mois[-3:]:
                    ids_recents.append(fid)
        satisfaction = [_arrondi(mean(par_mois[m])) if len(par_mois[m]) >= MIN_AVIS_CLIENTS else None for m in d.mois]

        visible = u.id in racines_visibles_courant
        employes = None
        if visible:
            rep = [r for m in d.mois[-3:] for r in d.reponses(u, m)]
            themes = Counter(r.theme_commentaire for r in rep if r.theme_commentaire and r.theme_commentaire != "Autre")
            if themes and len(rep) >= SEUIL_ANONYMAT:
                theme, n = themes.most_common(1)[0]
                employes = {"theme": theme, "mentions": n, "reponses": len(rep)}
        clients = None
        if ids_recents:
            themes_c = Counter(t for (t,) in db.query(AnalyseIA.theme_principal)
                               .filter(AnalyseIA.feedback_id.in_(ids_recents), AnalyseIA.theme_principal.isnot(None)).all())
            if themes_c:
                theme, n = themes_c.most_common(1)[0]
                clients = {"theme": theme, "mentions": n, "avis": len(ids_recents)}

        m_c, s_c = moral[-1], satisfaction[-1]
        quadrant = None
        if m_c is not None and s_c is not None:
            quadrant = ("a_valoriser" if m_c >= 3.5 and s_c >= 3.6 else
                        "outils_ou_offre" if m_c >= 3.5 else
                        "a_surveiller" if s_c >= 3.6 else "priorite")
        resultat.append({
            "id": str(u.id), "nom": u.nom, "groupe": u.groupe, "visible": visible,
            "agences": [a.nom for a in u.agences],
            "moral": moral, "satisfaction": satisfaction, "quadrant": quadrant,
            "employes": employes, "clients": clients,
        })
    return {"seuil": SEUIL_ANONYMAT, "mois": [{"cle": m, "libelle": libelle_mois(m)} for m in d.mois], "unites": resultat}
