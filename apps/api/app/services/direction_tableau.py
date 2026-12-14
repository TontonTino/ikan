"""
Tableau de direction — les cinq questions d'un dirigeant, sur une seule page, à partir de données DÉJÀ agrégées :

  1. Est-ce que ça va, globalement ?       satisfaction des clients et moral des équipes, sur 6 mois ;
  2. Où ça va mal ?                        croisement des zones (moral × satisfaction), en 4 cases ;
  3. Pourquoi ?                            pour chaque zone prioritaire, la cause principale vue des deux côtés ;
  4. Est-ce qu'on agit ?                   plan d'action équipes + actions correctives clients ;
  5. Peut-on se fier aux chiffres ?        participation des employés, volume d'avis clients.

Plus une synthèse du mois en quelques phrases, écrite à partir de ces seuls chiffres (aucun avis, aucun commentaire, aucun modèle de
langage : rien ne peut être inventé ni divulgué). Aucune donnée individuelle ne sort d'ici : les règles de seuil du mode Équipe
(equipe_resultats) et le minimum d'avis clients par mois s'appliquent telles quelles.
"""
from collections import defaultdict
from datetime import date, datetime, timezone
from statistics import mean
from uuid import UUID

from sqlalchemy.orm import Session

from app.api.v1.endpoints.dashboard_statistics_shared import THEME_LABELS_MAP
from app.models.action_corrective import ActionCorrective
from app.models.agence import Agence
from app.models.equipe import EquipeAction, EquipeRetour
from app.models.feedback import Feedback
from app.models.issue import Issue
from app.models.qr_code import QRCode
from app.services.equipe_resultats import MIN_AVIS_CLIENTS, _arrondi, _cle_mois, croisement, vue_ensemble

PARTICIPATION_SOLIDE = 60      # % d'employés ayant répondu : au-delà, les résultats sont représentatifs
PARTICIPATION_FAIBLE = 30
STATUTS_ACTION_CLIENT_FINIS = ("terminee", "annulee")
RANG_QUADRANT = {"priorite": 0, "a_surveiller": 1, "outils_ou_offre": 2, "a_valoriser": 3}


def _theme_client(cle: str | None) -> str | None:
    if not cle:
        return None
    return THEME_LABELS_MAP.get(cle, cle.replace("_", " ").capitalize())


def _nombre(v: float) -> str:
    return f"{v:.1f}".replace(".", ",")


def _ecart(v: float | None, avant: float | None) -> str:
    if v is None or avant is None:
        return ""
    d = round(v - avant, 1)
    if d == 0:
        return " (stable sur un mois)"
    return f" ({'+' if d > 0 else '−'}{_nombre(abs(d))} sur un mois)"


def _clients(db: Session, organisation_id: UUID, mois: list[str]) -> dict:
    lignes = (db.query(Feedback.note, Feedback.date_soumission)
              .join(QRCode, QRCode.id == Feedback.qr_code_id).join(Agence, Agence.id == QRCode.agence_id)
              .filter(Agence.organisation_id == organisation_id, Feedback.note.isnot(None)).all())
    par_mois = defaultdict(list)
    for note, quand in lignes:
        if quand is not None:
            cle = _cle_mois(quand.date())
            if cle in mois:
                par_mois[cle].append(note)
    serie = [_arrondi(mean(par_mois[m])) if len(par_mois[m]) >= MIN_AVIS_CLIENTS else None for m in mois]
    return {"serie": serie, "note": serie[-1], "note_precedente": serie[-2],
            "avis_mois": len(par_mois[mois[-1]]), "avis_6_mois": sum(len(par_mois[m]) for m in mois)}


def _actions(db: Session, organisation_id: UUID) -> dict:
    aujourdhui = date.today()
    equipe = db.query(EquipeAction).filter(EquipeAction.organisation_id == organisation_id).all()
    maintenant = datetime.now(timezone.utc)
    clients = (db.query(ActionCorrective).join(Issue, Issue.id == ActionCorrective.issue_id)
               .filter(Issue.organisation_id == organisation_id).all())

    def en_retard_client(a):
        if a.statut in STATUTS_ACTION_CLIENT_FINIS or a.echeance is None:
            return False
        echeance = a.echeance if a.echeance.tzinfo else a.echeance.replace(tzinfo=timezone.utc)
        return echeance < maintenant

    return {
        "equipes": {
            "total": len(equipe),
            "faites": sum(a.statut == "fait" for a in equipe),
            "en_cours": sum(a.statut == "en_cours" for a in equipe),
            "a_faire": sum(a.statut == "a_faire" for a in equipe),
            "en_retard": sum(a.statut != "fait" and a.echeance is not None and a.echeance < aujourdhui for a in equipe),
        },
        "clients": {
            "total": len(clients),
            "terminees": sum(a.statut == "terminee" for a in clients),
            "en_cours": sum(a.statut not in STATUTS_ACTION_CLIENT_FINIS for a in clients),
            "en_retard": sum(en_retard_client(a) for a in clients),
        },
        "retours_publies": db.query(EquipeRetour).filter(EquipeRetour.organisation_id == organisation_id).count(),
    }


def _priorites(zones: list[dict], alertes: list[dict]) -> list[dict]:
    """Zones à regarder d'abord : quadrant « priorité », puis « à surveiller » / « outils ou offre », puis les alertes de moral seules."""
    raisons_moral = {a["unite_id"]: a["type"] for a in alertes}
    liste = []
    for z in zones:
        alerte = raisons_moral.get(z["id"])
        if z["quadrant"] in ("priorite", "a_surveiller", "outils_ou_offre") or alerte:
            liste.append({
                "id": z["id"], "nom": z["nom"], "quadrant": z["quadrant"], "alerte_moral": alerte,
                "moral": z["moral"][-1], "satisfaction": z["satisfaction"][-1],
                "cause_employes": (z.get("employes") or {}).get("theme"),
                "cause_clients": _theme_client((z.get("clients") or {}).get("theme")),
            })
    vus = {p["id"] for p in liste}
    for a in alertes:                      # unité en alerte mais sans agence rattachée (siège, plateau…) : pas dans le croisement
        if a["unite_id"] not in vus:
            liste.append({"id": a["unite_id"], "nom": a["unite"], "quadrant": None, "alerte_moral": a["type"], "moral": a["valeurs"][-1],
                          "satisfaction": None, "cause_employes": None, "cause_clients": None})
    liste.sort(key=lambda p: (RANG_QUADRANT.get(p["quadrant"], 1.5), 0 if p["alerte_moral"] else 1, p["moral"] or 5))
    return liste[:3]


def _synthese(mois_libelle, clients, equipes, priorites, actions, fiabilite) -> list[str]:
    phrases = []
    ec, ee = _ecart(clients["note"], clients["note_precedente"]), _ecart(equipes["moral"], equipes["moral_precedent"])
    tous_stables = clients["note"] is not None and equipes["moral"] is not None and ec == ee == " (stable sur un mois)"
    if tous_stables:                       # une seule mention, pas deux fois la même parenthèse
        ec = ee = ""
    morceaux = []
    if clients["note"] is not None:
        morceaux.append(f"la satisfaction des clients est de {_nombre(clients['note'])}/5{ec}")
    if equipes["moral"] is not None:
        morceaux.append(f"le moral des équipes de {_nombre(equipes['moral'])}/5{ee}")
    if morceaux:
        phrases.append(f"En {mois_libelle}, " + " et ".join(morceaux) + (", tous deux stables sur un mois." if tous_stables else "."))
    dc = None if clients["note"] is None or clients["note_precedente"] is None else clients["note"] - clients["note_precedente"]
    de = None if equipes["moral"] is None or equipes["moral_precedent"] is None else equipes["moral"] - equipes["moral_precedent"]
    if dc is not None and de is not None:
        if dc <= -0.1 and de <= -0.1:
            phrases.append("Les deux indicateurs baissent ensemble : la cause est probablement commune, à chercher sur le terrain.")
        elif dc >= 0.1 and de >= 0.1:
            phrases.append("Les deux indicateurs progressent ensemble : les efforts en cours portent.")
    if priorites:
        noms = [p["nom"] for p in priorites]
        if len(noms) == 1:
            phrases.append(f"Une zone demande une attention prioritaire : {noms[0]}.")
        else:
            phrases.append(f"{len(noms)} zones demandent une attention prioritaire : {', '.join(noms[:-1])} et {noms[-1]}.")
        p = next((p for p in priorites if p["cause_employes"] and p["cause_clients"]), None)
        if p:
            phrases.append(f"À {p['nom']}, les employés évoquent d'abord « {p['cause_employes']} », les clients « {p['cause_clients']} ».")
    else:
        phrases.append("Aucune zone n'est en alerte ce mois-ci.")
    eq = actions["equipes"]
    if eq["total"]:
        phrase = f"{eq['faites']} action{'s' if eq['faites'] > 1 else ''} du plan équipes sur {eq['total']} {'sont réalisées' if eq['faites'] > 1 else 'est réalisée'}"
        phrase += f" ; {eq['en_retard']} en retard." if eq["en_retard"] else "."
        phrases.append(phrase)
    if fiabilite["participation"] is not None:
        if fiabilite["niveau"] == "faible":
            phrases.append(f"Prudence : seuls {fiabilite['participation']} % des employés ont répondu ; relancer la diffusion avant de décider.")
        elif fiabilite["niveau"] == "solide":
            phrases.append(f"{fiabilite['participation']} % des employés ont répondu : les résultats sont représentatifs.")
    return phrases


def tableau_direction(db: Session, organisation_id: UUID, reference: date | None = None) -> dict:
    vue = vue_ensemble(db, organisation_id, reference)
    cles = [m["cle"] for m in vue["mois"]]
    zones = croisement(db, organisation_id, reference)["unites"]
    clients = _clients(db, organisation_id, cles)
    equipes = {"serie": vue["serie"], "moral": vue["moral"], "moral_precedent": vue["moral_mois_precedent"], "enps": vue["enps"]}
    participation = vue["participation"]
    niveau = None
    if participation is not None:
        niveau = "solide" if participation >= PARTICIPATION_SOLIDE else "faible" if participation < PARTICIPATION_FAIBLE else "moyenne"
    fiabilite = {"participation": participation, "reponses": vue["reponses"], "effectif": vue["effectif_total"], "niveau": niveau,
                 "avis_clients_mois": clients["avis_mois"], "avis_clients_6_mois": clients["avis_6_mois"]}
    priorites = _priorites(zones, vue["alertes"])
    actions = _actions(db, organisation_id)
    return {
        "seuil": vue["seuil"],
        "mois": vue["mois"],
        "mois_courant": vue["mois_courant"],
        "sante": {"clients": clients, "equipes": equipes},
        "zones": [{"id": z["id"], "nom": z["nom"], "quadrant": z["quadrant"], "moral": z["moral"][-1],
                   "satisfaction": z["satisfaction"][-1]} for z in zones],
        "priorites": priorites,
        "actions": actions,
        "fiabilite": fiabilite,
        "synthese": _synthese(vue["mois_courant"], clients, equipes, priorites, actions, fiabilite),
    }
