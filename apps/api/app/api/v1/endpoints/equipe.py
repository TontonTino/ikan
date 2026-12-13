"""
Mode Équipe — écoute anonyme des employés.

Deux familles de routes :
 - PUBLIQUES (formulaire employé, ouvert depuis l'affiche QR d'une unité) : lire le questionnaire, envoyer une réponse ou une idée.
   Aucune donnée personnelle n'est demandée ni gardée : ni IP (utilisée seulement, en mémoire, pour limiter le débit), ni heure,
   ni identifiant d'appareil ; le texte libre est masqué AVANT l'enregistrement.
 - DIRECTION (CX Manager du siège, en attendant les rôles Responsable RH et Manager d'unité) : résultats agrégés à seuil,
   croisement employés × clients, idées, plan d'action, retours aux employés. Aucune route ne renvoie une réponse seule.
"""
import secrets
from datetime import date
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import RequireRole, get_db
from app.core.config import settings
from app.core.rate_limit import _refuser, adresse_ip_client, limiteur
from app.models.agence import Agence
from app.models.enums import UserRole
from app.models.equipe import EquipeAction, EquipeIdee, EquipeReponse, EquipeRetour, EquipeUnite
from app.models.utilisateur import Utilisateur
from app.services.equipe_anonymat import SEUIL_ANONYMAT, masquer_texte, semaine_de, theme_du_texte
from app.services.equipe_questionnaire import THEMES_IDEES, questionnaire_public
from app.services.equipe_resultats import croisement, vue_ensemble

router = APIRouter()
direction = RequireRole(UserRole.CX_MANAGER)

MESSAGE_UNITE_INCONNUE = "Ce lien n'est pas valide. Scannez à nouveau l'affiche de votre équipe."


# ───────────────────────────── Routes publiques (formulaire employé) ─────────────────────────────

def limiter_envoi_equipe(request: Request, code_unite: str = Path(..., max_length=60)) -> None:
    """Limite par adresse IP puis par unité, EN MÉMOIRE seulement : l'adresse n'est jamais écrite avec la réponse."""
    ok, attente = limiteur.tenter(f"eq-ip:{adresse_ip_client(request)}", settings.RATE_LIMIT_FEEDBACK_PAR_IP)
    if not ok:
        raise _refuser(attente)
    ok, attente = limiteur.tenter(f"eq-code:{code_unite.strip().lower()}", settings.RATE_LIMIT_FEEDBACK_PAR_QR)
    if not ok:
        raise _refuser(attente)


def _unite_par_code(db: Session, code: str) -> EquipeUnite:
    unite = db.query(EquipeUnite).filter(EquipeUnite.code == code.strip()).first()
    if unite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=MESSAGE_UNITE_INCONNUE)
    return unite


@router.get("/public/{code_unite}")
def lire_formulaire(code_unite: str = Path(..., max_length=60), db: Session = Depends(get_db)):
    """Questionnaire, nom de l'unité et retours publiés aux employés (« Vous avez dit, nous faisons »)."""
    unite = _unite_par_code(db, code_unite)
    retours = (db.query(EquipeRetour).filter(EquipeRetour.organisation_id == unite.organisation_id)
               .order_by(EquipeRetour.ordre, EquipeRetour.date_publication.desc()).limit(10).all())
    return {
        "unite": unite.nom,
        "metier_suggere": unite.metier,
        "seuil": SEUIL_ANONYMAT,
        **questionnaire_public(),
        "retours": [{"vous_avez_dit": r.vous_avez_dit, "nous_faisons": r.nous_faisons, "etat": r.etat} for r in retours],
    }


class ReponseEntrante(BaseModel):
    model_config = {"extra": "forbid"}

    metier: Literal["premiere_ligne", "siege", "technique"]
    q1: int = Field(..., ge=1, le=5)
    q2: int = Field(..., ge=1, le=5)
    q3: int = Field(..., ge=1, le=5)
    q4: int = Field(..., ge=1, le=5)
    q5: int = Field(..., ge=1, le=5)
    q6: int = Field(..., ge=1, le=5)
    enps: Optional[int] = Field(None, ge=0, le=10)
    commentaire: Optional[str] = Field(None, max_length=1000)


@router.post("/public/{code_unite}/reponses", status_code=status.HTTP_201_CREATED, dependencies=[Depends(limiter_envoi_equipe)])
def envoyer_reponse(corps: ReponseEntrante, code_unite: str = Path(..., max_length=60), db: Session = Depends(get_db)):
    unite = _unite_par_code(db, code_unite)
    commentaire = masquer_texte(corps.commentaire)
    db.add(EquipeReponse(
        unite_id=unite.id, semaine=semaine_de(date.today()), metier=corps.metier,
        q1=corps.q1, q2=corps.q2, q3=corps.q3, q4=corps.q4, q5=corps.q5, q6=corps.q6, enps=corps.enps,
        commentaire=commentaire, theme_commentaire=theme_du_texte(commentaire),
    ))
    db.commit()
    # Rien n'est renvoyé qui permettrait de retrouver la réponse : ni identifiant, ni date.
    return {"enregistre": True, "commentaire_masque": commentaire}


class IdeeEntrante(BaseModel):
    model_config = {"extra": "forbid"}

    theme: str = Field(..., max_length=60)
    texte: str = Field(..., min_length=3, max_length=1000)


@router.post("/public/{code_unite}/idees", status_code=status.HTTP_201_CREATED, dependencies=[Depends(limiter_envoi_equipe)])
def deposer_idee(corps: IdeeEntrante, code_unite: str = Path(..., max_length=60), db: Session = Depends(get_db)):
    unite = _unite_par_code(db, code_unite)
    texte = masquer_texte(corps.texte)
    if not texte:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Écrivez votre idée avant de l'envoyer.")
    theme = corps.theme if corps.theme in THEMES_IDEES else "Autre"
    db.add(EquipeIdee(unite_id=unite.id, semaine=semaine_de(date.today()), theme=theme, texte=texte))
    db.commit()
    return {"enregistre": True, "texte_masque": texte}


# ───────────────────────────── Routes de la direction ─────────────────────────────

@router.get("/vue-ensemble")
def lire_vue_ensemble(user: Utilisateur = Depends(direction), db: Session = Depends(get_db)):
    return vue_ensemble(db, user.organisation_id)


@router.get("/croisement")
def lire_croisement(user: Utilisateur = Depends(direction), db: Session = Depends(get_db)):
    return croisement(db, user.organisation_id)


def _nouveau_code() -> str:
    """Code d'affiche non devinable (48 bits aléatoires). Il désigne une équipe, jamais une personne."""
    return f"EQ-{secrets.token_hex(6).upper()}"


def _unite(u: EquipeUnite, base: str) -> dict:
    return {"id": str(u.id), "nom": u.nom, "groupe": u.groupe, "metier": u.metier, "effectif": u.effectif,
            "parent_id": str(u.parent_id) if u.parent_id else None, "code": u.code, "lien": f"{base}/equipe/{u.code}",
            "agences": [{"id": str(a.id), "nom": a.nom} for a in u.agences]}


def _base_publique() -> str:
    return settings.PUBLIC_CLIENT_URL.rstrip("/")


def _unite_de(db: Session, unite_id: UUID, organisation_id) -> EquipeUnite:
    unite = db.get(EquipeUnite, unite_id)
    if unite is None or unite.organisation_id != organisation_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Équipe introuvable")
    return unite


def _agences_de(db: Session, ids: list[UUID], organisation_id) -> list[Agence]:
    """Agences rattachées (croisement avec les avis clients) : uniquement celles de l'organisation."""
    if not ids:
        return []
    agences = db.query(Agence).filter(Agence.id.in_(ids), Agence.organisation_id == organisation_id).all()
    if len(agences) != len(set(ids)):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Agence inconnue")
    return agences


@router.get("/unites")
def lister_unites(user: Utilisateur = Depends(direction), db: Session = Depends(get_db)):
    """Unités et lien public de leur affiche QR. Aucun nombre de réponses ici (voir /vue-ensemble, à seuil)."""
    unites = (db.query(EquipeUnite).filter(EquipeUnite.organisation_id == user.organisation_id)
              .order_by(EquipeUnite.ordre, EquipeUnite.nom).all())
    base = _base_publique()
    return [_unite(u, base) for u in unites]


class UniteEntrante(BaseModel):
    model_config = {"extra": "forbid"}

    nom: str = Field(..., min_length=2, max_length=150)
    groupe: str = Field(..., min_length=2, max_length=60)
    metier: Literal["premiere_ligne", "siege", "technique"]
    effectif: int = Field(..., ge=0, le=100_000)
    parent_id: Optional[UUID] = None
    agence_ids: list[UUID] = Field(default_factory=list, max_length=200)


class UniteModification(BaseModel):
    model_config = {"extra": "forbid"}

    nom: Optional[str] = Field(None, min_length=2, max_length=150)
    groupe: Optional[str] = Field(None, min_length=2, max_length=60)
    metier: Optional[Literal["premiere_ligne", "siege", "technique"]] = None
    effectif: Optional[int] = Field(None, ge=0, le=100_000)
    agence_ids: Optional[list[UUID]] = Field(None, max_length=200)


@router.post("/unites", status_code=status.HTTP_201_CREATED)
def creer_unite(corps: UniteEntrante, user: Utilisateur = Depends(direction), db: Session = Depends(get_db)):
    if corps.parent_id is not None:
        parent = _unite_de(db, corps.parent_id, user.organisation_id)
        if parent.parent_id is not None:  # un seul niveau : la règle anti-soustraction raisonne parent → sous-unités
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="Une sous-équipe ne peut pas avoir elle-même de sous-équipe")
    rang = db.query(EquipeUnite).filter(EquipeUnite.organisation_id == user.organisation_id).count()
    unite = EquipeUnite(organisation_id=user.organisation_id, parent_id=corps.parent_id, nom=corps.nom.strip(),
                        groupe=corps.groupe.strip(), metier=corps.metier, effectif=corps.effectif, ordre=rang,
                        code=_nouveau_code())
    unite.agences = _agences_de(db, corps.agence_ids, user.organisation_id)
    db.add(unite)
    db.commit()
    return _unite(unite, _base_publique())


@router.patch("/unites/{equipe_unite_id}")
def modifier_unite(corps: UniteModification, equipe_unite_id: UUID, user: Utilisateur = Depends(direction),
                   db: Session = Depends(get_db)):
    unite = _unite_de(db, equipe_unite_id, user.organisation_id)
    for champ, valeur in corps.model_dump(exclude_unset=True, exclude={"agence_ids"}).items():
        if valeur is not None:
            setattr(unite, champ, valeur.strip() if isinstance(valeur, str) else valeur)
    if corps.agence_ids is not None:
        unite.agences = _agences_de(db, corps.agence_ids, user.organisation_id)
    db.commit()
    return _unite(unite, _base_publique())


@router.post("/unites/{equipe_unite_id}/nouveau-code")
def renouveler_code(equipe_unite_id: UUID, user: Utilisateur = Depends(direction), db: Session = Depends(get_db)):
    """Nouveau lien pour l'équipe (affiche diffusée hors de l'entreprise) : l'ancien cesse aussitôt de fonctionner.
    Les réponses déjà reçues restent comptées."""
    unite = _unite_de(db, equipe_unite_id, user.organisation_id)
    unite.code = _nouveau_code()
    db.commit()
    return _unite(unite, _base_publique())


@router.get("/idees")
def lister_idees(user: Utilisateur = Depends(direction), db: Session = Depends(get_db)):
    """Idées regroupées par thème. Dans chaque thème, ordre ALPHABÉTIQUE du texte (jamais l'ordre d'arrivée) ; semaine seulement ;
    l'unité n'est indiquée que si elle compte au moins SEUIL_ANONYMAT idées (sinon « Plusieurs équipes »)."""
    lignes = (db.query(EquipeIdee, EquipeUnite.nom).join(EquipeUnite, EquipeUnite.id == EquipeIdee.unite_id)
              .filter(EquipeUnite.organisation_id == user.organisation_id).all())
    par_unite: dict[str, int] = {}
    for _, nom in lignes:
        par_unite[nom] = par_unite.get(nom, 0) + 1
    themes: dict[str, list] = {}
    for idee, nom in lignes:
        themes.setdefault(idee.theme, []).append({
            "texte": idee.texte, "semaine": idee.semaine.isoformat(),
            "unite": nom if par_unite[nom] >= SEUIL_ANONYMAT else "Plusieurs équipes",
        })
    return [{"theme": t, "nombre": len(v), "idees": sorted(v, key=lambda x: x["texte"].lower())}
            for t, v in sorted(themes.items(), key=lambda kv: -len(kv[1]))]


class ActionEntrante(BaseModel):
    model_config = {"extra": "forbid"}

    titre: str = Field(..., min_length=3, max_length=200)
    origine: str = Field(..., min_length=3, max_length=300)
    responsable: str = Field(..., min_length=2, max_length=120)
    echeance: Optional[date] = None
    statut: Literal["a_faire", "en_cours", "fait"] = "a_faire"


class ActionModification(BaseModel):
    model_config = {"extra": "forbid"}

    statut: Optional[Literal["a_faire", "en_cours", "fait"]] = None
    echeance: Optional[date] = None
    responsable: Optional[str] = Field(None, min_length=2, max_length=120)


def _action(a: EquipeAction) -> dict:
    return {"id": str(a.id), "titre": a.titre, "origine": a.origine, "responsable": a.responsable,
            "echeance": a.echeance.isoformat() if a.echeance else None, "statut": a.statut}


@router.get("/actions")
def lister_actions(user: Utilisateur = Depends(direction), db: Session = Depends(get_db)):
    ordre = {"en_cours": 0, "a_faire": 1, "fait": 2}
    actions = db.query(EquipeAction).filter(EquipeAction.organisation_id == user.organisation_id).all()
    return [_action(a) for a in sorted(actions, key=lambda a: (ordre.get(a.statut, 9), a.echeance or date.max))]


@router.post("/actions", status_code=status.HTTP_201_CREATED)
def creer_action(corps: ActionEntrante, user: Utilisateur = Depends(direction), db: Session = Depends(get_db)):
    action = EquipeAction(organisation_id=user.organisation_id, **corps.model_dump())
    db.add(action)
    db.commit()
    return _action(action)


@router.patch("/actions/{equipe_action_id}")
def modifier_action(corps: ActionModification, equipe_action_id: UUID, user: Utilisateur = Depends(direction),
                    db: Session = Depends(get_db)):
    action = db.get(EquipeAction, equipe_action_id)
    if action is None or action.organisation_id != user.organisation_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action introuvable")
    for champ, valeur in corps.model_dump(exclude_unset=True).items():
        if valeur is not None:
            setattr(action, champ, valeur)
    db.commit()
    return _action(action)


class RetourEntrant(BaseModel):
    model_config = {"extra": "forbid"}

    vous_avez_dit: str = Field(..., min_length=3, max_length=300)
    nous_faisons: str = Field(..., min_length=3, max_length=300)
    etat: str = Field("En cours", min_length=2, max_length=80)


def _retour(r: EquipeRetour) -> dict:
    return {"id": str(r.id), "vous_avez_dit": r.vous_avez_dit, "nous_faisons": r.nous_faisons, "etat": r.etat}


@router.get("/retours")
def lister_retours(user: Utilisateur = Depends(direction), db: Session = Depends(get_db)):
    retours = (db.query(EquipeRetour).filter(EquipeRetour.organisation_id == user.organisation_id)
               .order_by(EquipeRetour.ordre, EquipeRetour.date_publication.desc()).all())
    return [_retour(r) for r in retours]


@router.post("/retours", status_code=status.HTTP_201_CREATED)
def publier_retour(corps: RetourEntrant, user: Utilisateur = Depends(direction), db: Session = Depends(get_db)):
    retour = EquipeRetour(organisation_id=user.organisation_id, **corps.model_dump())
    db.add(retour)
    db.commit()
    return _retour(retour)

