"""
Mode Équipe — écoute anonyme des employés.

Deux familles de routes :
 - PUBLIQUES (formulaire employé, ouvert depuis l'affiche QR d'une unité) : lire le questionnaire, envoyer une réponse ou une idée.
   Aucune donnée personnelle n'est demandée ni gardée : ni IP (utilisée seulement, en mémoire, pour limiter le débit), ni heure,
   ni identifiant d'appareil ; le texte libre est masqué AVANT l'enregistrement.
 - PROTÉGÉES, par rôle (une seule application, chacun ne voit que son domaine) :
     * RH : toute l'organisation — résultats agrégés à seuil, unités et affiches, idées, plan d'action, retours, chefs d'unité ;
     * chef d'unité (rôle principal ou cumulé) : ses unités seulement — résultats agrégés à seuil, SANS idées ni commentaires bruts,
       et le plan d'action de ses unités ;
     * direction : résultats agrégés de l'organisation et croisement employés × clients (voir aussi /direction/tableau).
   Aucune route ne renvoie une réponse seule.
"""
import secrets
import uuid
from datetime import date
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import false, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import RequireRole, get_db
from app.core.config import settings
from app.core.rate_limit import _refuser, adresse_ip_client, limiteur
from app.models.agence import Agence
from app.core.security import get_password_hash
from app.models.enums import UserRole
from app.models.equipe import EquipeAction, EquipeIdee, EquipeReponse, EquipeRetour, EquipeUnite, equipe_unite_chefs
from app.services import journal_audit as journal
from app.schemas.mot_de_passe import exiger_mot_de_passe_acceptable
from app.services.comptes import normaliser_email
from app.models.utilisateur import Utilisateur
from app.services.equipe_anonymat import SEUIL_ANONYMAT, masquer_texte, semaine_de, theme_du_texte
from app.services.equipe_questionnaire import THEMES_IDEES, questionnaire_public
from app.services.equipe_resultats import croisement, resultats_par_question, vue_ensemble

router = APIRouter()
rh = RequireRole(UserRole.RH)
rh_ou_chef = RequireRole(UserRole.RH, UserRole.CHEF_UNITE)
lecteurs = RequireRole(UserRole.RH, UserRole.CHEF_UNITE, UserRole.DIRECTION)
dirigeants = RequireRole(UserRole.DIRECTION)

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


# ───────────────────────────── Routes protégées ─────────────────────────────

def perimetre_de(db: Session, user: Utilisateur) -> set | None:
    """None : toute l'organisation (RH, direction). Sinon : identifiants des unités racines dirigées par ce chef d'unité (peut être
    vide : un chef sans unité ne voit rien)."""
    if user.roles & {UserRole.RH, UserRole.DIRECTION}:
        return None
    lignes = (db.query(EquipeUnite.id).join(equipe_unite_chefs, equipe_unite_chefs.c.unite_id == EquipeUnite.id)
              .filter(equipe_unite_chefs.c.utilisateur_id == user.id, EquipeUnite.organisation_id == user.organisation_id,
                      EquipeUnite.parent_id.is_(None)).all())
    return {i for (i,) in lignes}


@router.get("/vue-ensemble")
def lire_vue_ensemble(user: Utilisateur = Depends(lecteurs), db: Session = Depends(get_db)):
    return vue_ensemble(db, user.organisation_id, perimetre=perimetre_de(db, user))


@router.get("/questions")
def lire_questions(unite_id: UUID | None = None, user: Utilisateur = Depends(rh_ou_chef), db: Session = Depends(get_db)):
    """RH-07 : résultats question par question et leur évolution, au même seuil d'anonymat que la vue d'ensemble.
    Le chef d'unité ne voit que ses unités ; une unité hors de son périmètre répond 404, comme une unité inconnue."""
    try:
        return resultats_par_question(db, user.organisation_id, perimetre=perimetre_de(db, user), unite_id=unite_id)
    except LookupError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Équipe introuvable.")


@router.get("/croisement")
def lire_croisement(user: Utilisateur = Depends(dirigeants), db: Session = Depends(get_db)):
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


@router.get("/agences")
def lister_agences(user: Utilisateur = Depends(rh), db: Session = Depends(get_db)):
    """Agences de l'organisation à rattacher aux équipes (croisement avec les avis clients) : nom et ville, rien d'autre."""
    agences = (db.query(Agence).filter(Agence.organisation_id == user.organisation_id, Agence.active == True)  # noqa: E712
               .order_by(Agence.nom).all())
    return [{"id": str(a.id), "nom": a.nom, "ville": a.ville} for a in agences]


@router.get("/unites")
def lister_unites(user: Utilisateur = Depends(rh_ou_chef), db: Session = Depends(get_db)):
    """Unités et lien public de leur affiche QR (le chef d'unité : les siennes et leurs sous-unités, pour les diffuser).
    Aucun nombre de réponses ici (voir /vue-ensemble, à seuil)."""
    requete = db.query(EquipeUnite).filter(EquipeUnite.organisation_id == user.organisation_id)
    perimetre = perimetre_de(db, user)
    if perimetre is not None:
        requete = requete.filter(EquipeUnite.id.in_(perimetre) | EquipeUnite.parent_id.in_(perimetre)) if perimetre else requete.filter(false())
    unites = requete.order_by(EquipeUnite.ordre, EquipeUnite.nom).all()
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
def creer_unite(corps: UniteEntrante, user: Utilisateur = Depends(rh), db: Session = Depends(get_db)):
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
def modifier_unite(corps: UniteModification, equipe_unite_id: UUID, user: Utilisateur = Depends(rh),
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
def renouveler_code(equipe_unite_id: UUID, user: Utilisateur = Depends(rh), db: Session = Depends(get_db)):
    """Nouveau lien pour l'équipe (affiche diffusée hors de l'entreprise) : l'ancien cesse aussitôt de fonctionner.
    Les réponses déjà reçues restent comptées."""
    unite = _unite_de(db, equipe_unite_id, user.organisation_id)
    unite.code = _nouveau_code()
    db.commit()
    return _unite(unite, _base_publique())


@router.get("/idees")
def lister_idees(user: Utilisateur = Depends(rh), db: Session = Depends(get_db)):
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
    unite_id: Optional[UUID] = None        # obligatoire pour un chef d'unité : l'une de ses unités


class ActionModification(BaseModel):
    model_config = {"extra": "forbid"}

    statut: Optional[Literal["a_faire", "en_cours", "fait"]] = None
    echeance: Optional[date] = None
    responsable: Optional[str] = Field(None, min_length=2, max_length=120)


def _action(a: EquipeAction, noms: dict | None = None) -> dict:
    return {"id": str(a.id), "titre": a.titre, "origine": a.origine, "responsable": a.responsable,
            "echeance": a.echeance.isoformat() if a.echeance else None, "statut": a.statut,
            "unite_id": str(a.unite_id) if a.unite_id else None,
            "unite": (noms or {}).get(a.unite_id) if a.unite_id else None}


def _noms_unites(db: Session, organisation_id) -> dict:
    return dict(db.query(EquipeUnite.id, EquipeUnite.nom).filter(EquipeUnite.organisation_id == organisation_id).all())


@router.get("/actions")
def lister_actions(user: Utilisateur = Depends(rh_ou_chef), db: Session = Depends(get_db)):
    """RH : tout le plan d'action. Chef d'unité : les actions de ses unités."""
    ordre = {"en_cours": 0, "a_faire": 1, "fait": 2}
    requete = db.query(EquipeAction).filter(EquipeAction.organisation_id == user.organisation_id)
    perimetre = perimetre_de(db, user)
    if perimetre is not None:
        requete = requete.filter(EquipeAction.unite_id.in_(perimetre)) if perimetre else requete.filter(false())
    noms = _noms_unites(db, user.organisation_id)
    return [_action(a, noms) for a in sorted(requete.all(), key=lambda a: (ordre.get(a.statut, 9), a.echeance or date.max))]


@router.post("/actions", status_code=status.HTTP_201_CREATED)
def creer_action(corps: ActionEntrante, user: Utilisateur = Depends(rh_ou_chef), db: Session = Depends(get_db)):
    perimetre = perimetre_de(db, user)
    if corps.unite_id is not None:
        unite = db.get(EquipeUnite, corps.unite_id)
        if unite is None or unite.organisation_id != user.organisation_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Équipe introuvable")
    if perimetre is not None and corps.unite_id not in perimetre:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Choisissez l'une de vos équipes")
    action = EquipeAction(organisation_id=user.organisation_id, **corps.model_dump())
    db.add(action)
    db.commit()
    return _action(action, _noms_unites(db, user.organisation_id))


@router.patch("/actions/{equipe_action_id}")
def modifier_action(corps: ActionModification, equipe_action_id: UUID, user: Utilisateur = Depends(rh_ou_chef),
                    db: Session = Depends(get_db)):
    action = db.get(EquipeAction, equipe_action_id)
    perimetre = perimetre_de(db, user)
    if (action is None or action.organisation_id != user.organisation_id
            or (perimetre is not None and action.unite_id not in perimetre)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action introuvable")
    for champ, valeur in corps.model_dump(exclude_unset=True).items():
        if valeur is not None:
            setattr(action, champ, valeur)
    db.commit()
    return _action(action, _noms_unites(db, user.organisation_id))


class RetourEntrant(BaseModel):
    model_config = {"extra": "forbid"}

    vous_avez_dit: str = Field(..., min_length=3, max_length=300)
    nous_faisons: str = Field(..., min_length=3, max_length=300)
    etat: str = Field("En cours", min_length=2, max_length=80)


def _retour(r: EquipeRetour) -> dict:
    return {"id": str(r.id), "vous_avez_dit": r.vous_avez_dit, "nous_faisons": r.nous_faisons, "etat": r.etat}


@router.get("/retours")
def lister_retours(user: Utilisateur = Depends(rh), db: Session = Depends(get_db)):
    retours = (db.query(EquipeRetour).filter(EquipeRetour.organisation_id == user.organisation_id)
               .order_by(EquipeRetour.ordre, EquipeRetour.date_publication.desc()).all())
    return [_retour(r) for r in retours]


@router.post("/retours", status_code=status.HTTP_201_CREATED)
def publier_retour(corps: RetourEntrant, user: Utilisateur = Depends(rh), db: Session = Depends(get_db)):
    retour = EquipeRetour(organisation_id=user.organisation_id, **corps.model_dump())
    db.add(retour)
    db.commit()
    return _retour(retour)



# ───────────────────────────── Chefs d'unité (gérés par le RH) ─────────────────────────────

MESSAGE_EMAIL_UTILISE = "Email déjà utilisé"


def _est_chef(u: Utilisateur) -> bool:
    return UserRole.CHEF_UNITE in u.roles


def _chef(db: Session, u: Utilisateur) -> dict:
    unites = (db.query(EquipeUnite.id, EquipeUnite.nom).join(equipe_unite_chefs, equipe_unite_chefs.c.unite_id == EquipeUnite.id)
              .filter(equipe_unite_chefs.c.utilisateur_id == u.id).order_by(EquipeUnite.nom).all())
    return {"id": str(u.id), "nom": u.nom, "prenom": u.prenom, "email": u.email, "active": bool(u.active),
            "cumul": u.role != UserRole.CHEF_UNITE, "agence": u.agence_nom,
            "unites": [{"id": str(i), "nom": n} for i, n in unites]}


def _chef_de(db: Session, utilisateur_id: UUID, organisation_id) -> Utilisateur:
    u = db.get(Utilisateur, utilisateur_id)
    if u is None or u.organisation_id != organisation_id or not _est_chef(u):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chef d'unité introuvable")
    return u


def _unites_racines(db: Session, ids: list[UUID], organisation_id) -> list[UUID]:
    """Un chef dirige des unités principales (leurs sous-unités suivent) de SON organisation ; au moins une."""
    uniques = set(ids)
    trouvees = {i for (i,) in db.query(EquipeUnite.id).filter(
        EquipeUnite.id.in_(uniques), EquipeUnite.organisation_id == organisation_id, EquipeUnite.parent_id.is_(None)).all()}
    if not uniques or trouvees != uniques:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choisissez une ou plusieurs équipes principales")
    return sorted(uniques)


def _rattacher(db: Session, utilisateur_id: UUID, unite_ids: list[UUID]) -> None:
    db.execute(equipe_unite_chefs.delete().where(equipe_unite_chefs.c.utilisateur_id == utilisateur_id))
    if unite_ids:
        db.execute(equipe_unite_chefs.insert(), [{"unite_id": i, "utilisateur_id": utilisateur_id} for i in unite_ids])


class ChefEntrant(BaseModel):
    model_config = {"extra": "forbid"}

    nom: str = Field(..., min_length=1, max_length=150)
    prenom: str = Field(..., min_length=1, max_length=150)
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=200)
    unite_ids: list[UUID] = Field(..., min_length=1, max_length=50)


class CumulEntrant(BaseModel):
    model_config = {"extra": "forbid"}

    utilisateur_id: UUID
    unite_ids: list[UUID] = Field(..., min_length=1, max_length=50)


class ChefModification(BaseModel):
    model_config = {"extra": "forbid"}

    unite_ids: list[UUID] = Field(..., min_length=1, max_length=50)


@router.get("/chefs")
def lister_chefs(user: Utilisateur = Depends(rh), db: Session = Depends(get_db)):
    chefs = (db.query(Utilisateur).filter(Utilisateur.organisation_id == user.organisation_id, Utilisateur.active == True,  # noqa: E712
                                          (Utilisateur.role == UserRole.CHEF_UNITE) | (Utilisateur.role_secondaire == UserRole.CHEF_UNITE))
             .order_by(Utilisateur.nom, Utilisateur.prenom).all())
    return [_chef(db, u) for u in chefs]


@router.get("/chefs/candidats")
def lister_candidats(user: Utilisateur = Depends(rh), db: Session = Depends(get_db)):
    """Responsables d'agence de l'organisation qui peuvent AUSSI devenir chefs d'unité (cumul : un compte, deux sections de menu)."""
    comptes = (db.query(Utilisateur).filter(Utilisateur.organisation_id == user.organisation_id, Utilisateur.active == True,  # noqa: E712
                                            Utilisateur.role == UserRole.AGENCY_MANAGER, Utilisateur.role_secondaire.is_(None))
               .order_by(Utilisateur.nom, Utilisateur.prenom).all())
    return [{"id": str(u.id), "nom": u.nom, "prenom": u.prenom, "agence": u.agence_nom} for u in comptes]


@router.post("/chefs", status_code=status.HTTP_201_CREATED)
def creer_chef(corps: ChefEntrant, request: Request, user: Utilisateur = Depends(rh), db: Session = Depends(get_db)):
    """Nouveau compte chef d'unité (sans accès aux avis clients)."""
    email = normaliser_email(corps.email)
    exiger_mot_de_passe_acceptable(corps.password, email)
    if db.query(Utilisateur.id).filter(func.lower(Utilisateur.email) == email).first():
        raise HTTPException(status_code=400, detail=MESSAGE_EMAIL_UTILISE)
    unite_ids = _unites_racines(db, corps.unite_ids, user.organisation_id)
    chef = Utilisateur(id=uuid.uuid4(), organisation_id=user.organisation_id, nom=corps.nom.strip(), prenom=corps.prenom.strip(),
                       email=email, mot_de_passe_hash=get_password_hash(corps.password), role=UserRole.CHEF_UNITE,
                       doit_changer_mot_de_passe=True,   # AD-04 : mot de passe connu de la RH → à remplacer à la première connexion
                       created_by_id=user.id, active=True)
    db.add(chef)
    db.flush()
    _rattacher(db, chef.id, unite_ids)
    journal.journaliser(db, action=journal.COMPTE_CREE, acteur=user, cible_type="utilisateur", cible_id=chef.id, cible_libelle=chef.email,
                        organisation_id=user.organisation_id, details={"role": UserRole.CHEF_UNITE, "unites": [str(i) for i in unite_ids]},
                        requete=request)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail=MESSAGE_EMAIL_UTILISE)
    return _chef(db, chef)


@router.post("/chefs/cumul")
def ajouter_cumul(corps: CumulEntrant, request: Request, user: Utilisateur = Depends(rh), db: Session = Depends(get_db)):
    """Un responsable d'agence devient AUSSI chef d'unité : un seul compte, le menu affiche ses deux sections."""
    compte = db.get(Utilisateur, corps.utilisateur_id)
    if (compte is None or compte.organisation_id != user.organisation_id or not compte.active
            or compte.role != UserRole.AGENCY_MANAGER or compte.role_secondaire is not None):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Responsable d'agence introuvable")
    unite_ids = _unites_racines(db, corps.unite_ids, user.organisation_id)
    compte.role_secondaire = UserRole.CHEF_UNITE
    _rattacher(db, compte.id, unite_ids)
    journal.journaliser(db, action=journal.COMPTE_MODIFIE, acteur=user, cible_type="utilisateur", cible_id=compte.id,
                        cible_libelle=compte.email, organisation_id=user.organisation_id,
                        details={"champs": ["role_secondaire"], "avant": {"role_secondaire": None},
                                 "apres": {"role_secondaire": UserRole.CHEF_UNITE}}, requete=request)
    db.commit()
    return _chef(db, compte)


@router.patch("/chefs/{utilisateur_id}")
def modifier_chef(corps: ChefModification, utilisateur_id: UUID, user: Utilisateur = Depends(rh), db: Session = Depends(get_db)):
    chef = _chef_de(db, utilisateur_id, user.organisation_id)
    _rattacher(db, chef.id, _unites_racines(db, corps.unite_ids, user.organisation_id))
    db.commit()
    return _chef(db, chef)


@router.delete("/chefs/{utilisateur_id}", status_code=status.HTTP_204_NO_CONTENT)
def retirer_chef(utilisateur_id: UUID, request: Request, user: Utilisateur = Depends(rh), db: Session = Depends(get_db)):
    """Retire les droits de chef d'unité : un compte cumulé redevient simple responsable d'agence ; un compte chef d'unité seul est
    suspendu. Ses unités n'ont plus de chef ; les résultats et actions restent."""
    chef = _chef_de(db, utilisateur_id, user.organisation_id)
    _rattacher(db, chef.id, [])
    if chef.role == UserRole.CHEF_UNITE:
        chef.active = False
        action, details = journal.COMPTE_SUSPENDU, {"avant": {"active": True}, "apres": {"active": False}}
    else:
        chef.role_secondaire = None
        action, details = journal.COMPTE_MODIFIE, {"champs": ["role_secondaire"], "avant": {"role_secondaire": UserRole.CHEF_UNITE},
                                                   "apres": {"role_secondaire": None}}
    journal.journaliser(db, action=action, acteur=user, cible_type="utilisateur", cible_id=chef.id, cible_libelle=chef.email,
                        organisation_id=user.organisation_id, details=details, requete=request)
    db.commit()
