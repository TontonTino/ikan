"""
Endpoints CRUD Organisations — réservés exclusivement au rôle Administrateur (RBAC).
"""
import uuid
from uuid import UUID
from datetime import datetime, timedelta, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user, get_cx_manager, get_db
from app.core import demo
from app.core.config import settings
from app.models.changement_plan import ChangementPlan
from app.models.plan import Plan
from app.models.utilisateur import Utilisateur
from app.models.organisation import Organisation
from app.models.enums import UserRole
from app.models.journal_audit import JournalAudit
from app.schemas.organisation import (
    OrganisationCreate, OrganisationUpdate, OrganisationRead, UtilisationOrganisation,
    UpgradeCheckoutRequest, UpgradeCheckoutResponse, ChangementPlanRequest,
    DemandeForfaitRequest, PaiementManuelCreate, PaiementManuelRead,
)
from app.models.paiement_manuel import MOYENS_PAIEMENT, PaiementManuel
from app.services import facturation_manuelle
from app.services.email_service import envoyer_email
from app.services import journal_audit as journal
from app.services.administrateurs import controler_desactivation_organisation
from app.services.plan_catalog import STRIPE_PRICE_IDS
from app.services.plan_service import utilisation_organisation
from app.services.secteurs import libelle_secteur

router = APIRouter()

# Champs dont l'avant/après est écrit dans le journal (les autres modifications n'y figurent que par leur NOM).
CHAMPS_ORGANISATION_JOURNALISES = ("nom", "secteur_code", "pays_region", "active")


@router.get("/moi/utilisation", response_model=UtilisationOrganisation)
def utilisation_mon_organisation(
    db: Session = Depends(get_db),
    current_user: Utilisateur = Depends(get_cx_manager),
):
    """Forfait, quotas en temps réel et fonctionnalités de l'organisation du CX Manager connecté.
    Purement informatif : ne bloque jamais la création d'une agence, d'un compte ou d'un feedback."""
    if not current_user.organisation_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aucune organisation rattachée")
    return utilisation_organisation(db, current_user.organisation_id)


@router.post("/moi/upgrade-checkout", response_model=UpgradeCheckoutResponse)
def creer_session_checkout(
    data: UpgradeCheckoutRequest,
    db: Session = Depends(get_db),
    current_user: Utilisateur = Depends(get_cx_manager),
):
    """
    Crée une session Stripe Checkout en libre-service pour passer au forfait Starter ou Pro
    (Entreprise reste sur devis manuel, non exposé ici). Récupère ou crée le Customer Stripe
    de l'organisation au passage. Ne modifie jamais plan_id directement — c'est le webhook
    Stripe (Phase 2) qui le fera après confirmation réelle du paiement.
    """
    demo.refuser_en_demo()   # démonstration : aucun paiement, même de test
    if not current_user.organisation_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aucune organisation rattachée")

    price_id = STRIPE_PRICE_IDS.get(data.plan_code)
    if not settings.STRIPE_SECRET_KEY or not price_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Le paiement en ligne n'est pas configuré pour le moment. Contactez le support.",
        )

    org = db.query(Organisation).filter(Organisation.id == current_user.organisation_id).first()
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organisation introuvable")

    import stripe
    stripe.api_key = settings.STRIPE_SECRET_KEY

    try:
        if not org.stripe_customer_id:
            customer = stripe.Customer.create(
                email=org.email_pro,
                name=org.nom,
                metadata={"organisation_id": str(org.id)},
            )
            org.stripe_customer_id = customer.id
            db.commit()

        session = stripe.checkout.Session.create(
            mode="subscription",
            customer=org.stripe_customer_id,
            line_items=[{"price": price_id, "quantity": 1}],
            success_url=f"{settings.PUBLIC_DASHBOARD_URL}/?checkout=success",
            cancel_url=f"{settings.PUBLIC_DASHBOARD_URL}/?checkout=cancel",
            metadata={"organisation_id": str(org.id), "plan_code": data.plan_code},
        )
    except stripe.error.StripeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Erreur Stripe : {getattr(exc, 'user_message', None) or str(exc)}",
        )

    return {"checkout_url": session.url}


LIBELLES_PLANS_DEMANDES = {"starter": "Starter", "pro": "Pro", "entreprise": "Entreprise"}
DELAI_ENTRE_DEMANDES = timedelta(hours=1)


@router.post("/moi/demande-forfait", status_code=status.HTTP_202_ACCEPTED)
def demander_forfait(
    data: DemandeForfaitRequest,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user: Utilisateur = Depends(get_cx_manager),
):
    """Facturation manuelle : le CX Manager demande un forfait ; l'administrateur de l'organisation (à défaut, tous les
    administrateurs actifs) est prévenu par e-mail et envoie la facture. Une demande par heure et par organisation au plus."""
    demo.refuser_en_demo()
    org = db.get(Organisation, current_user.organisation_id) if current_user.organisation_id else None
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aucune organisation rattachée")
    depuis = datetime.now(timezone.utc) - DELAI_ENTRE_DEMANDES
    if db.query(JournalAudit).filter(JournalAudit.action == journal.DEMANDE_FORFAIT, JournalAudit.organisation_id == org.id,
                                     JournalAudit.date_action >= depuis).first():
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail="Votre demande a bien été reçue il y a moins d'une heure : l'équipe IKAN AI vous recontacte.")
    admins = []
    if org.created_by_id:
        createur = db.get(Utilisateur, org.created_by_id)
        if createur is not None and createur.active:
            admins = [createur]
    if not admins:
        admins = db.query(Utilisateur).filter(Utilisateur.role == UserRole.ADMIN, Utilisateur.active.is_(True)).all()
    libelle = LIBELLES_PLANS_DEMANDES[data.plan_code]
    paragraphes = [
        f"{current_user.prenom} {current_user.nom} ({current_user.email}), CX Manager de « {org.nom} », demande le forfait {libelle}.",
        f"Forfait actuel : {org.plan.nom if org.plan else 'non renseigné'}."
        + (f" Payé jusqu'au {facturation_manuelle.format_date(org.forfait_paye_jusqu_au)}." if org.forfait_paye_jusqu_au else ""),
    ]
    if data.message and data.message.strip():
        paragraphes.append(f"Message : {data.message.strip()}")
    paragraphes.append("Envoyez la facture, puis enregistrez le paiement reçu dans IKAN AI (Administration, Facturation).")
    corps = facturation_manuelle._email(f"Demande de forfait {libelle}", paragraphes)
    for admin in admins:
        envoyer_email(admin.email, f"IKAN AI — {org.nom} demande le forfait {libelle}", corps)
    journal.journaliser(db, action=journal.DEMANDE_FORFAIT, acteur=current_user, cible_type="organisation", cible_id=org.id,
                        cible_libelle=org.nom, organisation_id=org.id, details={"plan_code": data.plan_code}, requete=request)
    db.commit()
    return {"statut": "recue"}


def _organisation_de_l_admin(db: Session, org_id: UUID, admin: Utilisateur) -> Organisation:
    org = db.query(Organisation).filter(
        Organisation.id == org_id,
        (Organisation.created_by_id == admin.id) | (Organisation.created_by_id.is_(None)),
    ).first()
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organisation introuvable")
    return org


def _lire_paiement(db: Session, p: PaiementManuel) -> dict:
    plan = db.get(Plan, p.plan_id)
    auteur = db.get(Utilisateur, p.saisi_par_id) if p.saisi_par_id else None
    return {
        "id": p.id, "plan_id": p.plan_id, "plan_nom": plan.nom if plan else None, "montant_fcfa": p.montant_fcfa, "moyen": p.moyen,
        "moyen_libelle": MOYENS_PAIEMENT.get(p.moyen, p.moyen), "reference": p.reference, "periode_debut": p.periode_debut,
        "periode_fin": p.periode_fin, "note": p.note, "saisi_par_email": auteur.email if auteur else None, "cree_le": p.cree_le,
    }


@router.get("/{org_id}/paiements", response_model=List[PaiementManuelRead])
def lister_paiements(org_id: UUID, db: Session = Depends(get_db), current_user: Utilisateur = Depends(get_admin_user)):
    """Paiements enregistrés pour une organisation de l'administrateur, du plus récent au plus ancien."""
    org = _organisation_de_l_admin(db, org_id, current_user)
    paiements = db.query(PaiementManuel).filter(PaiementManuel.organisation_id == org.id).order_by(
        PaiementManuel.periode_fin.desc(), PaiementManuel.cree_le.desc()).all()
    return [_lire_paiement(db, p) for p in paiements]


@router.post("/{org_id}/paiements", response_model=PaiementManuelRead, status_code=status.HTTP_201_CREATED)
def enregistrer_paiement(
    org_id: UUID,
    data: PaiementManuelCreate,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user: Utilisateur = Depends(get_admin_user),
):
    """Enregistre un paiement reçu hors ligne : active son forfait et prolonge l'échéance (jamais ne la raccourcit)."""
    org = _organisation_de_l_admin(db, org_id, current_user)
    try:
        paiement = facturation_manuelle.enregistrer_paiement(
            db, org, plan_id=data.plan_id, montant_fcfa=data.montant_fcfa, moyen=data.moyen, reference=data.reference,
            periode_debut=data.periode_debut, periode_fin=data.periode_fin, note=data.note, admin=current_user, requete=request,
        )
    except facturation_manuelle.PaiementInvalide as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    db.commit()
    db.refresh(paiement)
    return _lire_paiement(db, paiement)


@router.get("/", response_model=List[OrganisationRead])
def list_organisations(
    db: Session = Depends(get_db),
    current_user: Utilisateur = Depends(get_admin_user),
):
    """Liste les organisations créées par l'Admin connecté."""
    try:
        return (
            db.query(Organisation)
            .filter((Organisation.created_by_id == current_user.id) | (Organisation.created_by_id.is_(None)))
            .order_by(Organisation.created_at.desc())
            .all()
        )
    except Exception:
        return (
            db.query(Organisation)
            .filter((Organisation.created_by_id == current_user.id) | (Organisation.created_by_id.is_(None)))
            .all()
        )


@router.post("/", response_model=OrganisationRead, status_code=status.HTTP_201_CREATED)
def create_organisation(
    data: OrganisationCreate,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user: Utilisateur = Depends(get_admin_user),
):
    """Crée une nouvelle organisation (Réservé au rôle Admin)."""
    # Vérification de l'unicité de l'email professionnel
    existing = db.query(Organisation).filter(
        (Organisation.email_pro == data.email_pro) | (Organisation.email == data.email_pro)
    ).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Une organisation avec l'email professionnel '{data.email_pro}' existe déjà."
        )

    org_data = data.model_dump()
    org_data["email"] = data.email_pro
    # secteur_activite (libre, legacy) déduit du libellé de secteur_code quand l'appelant
    # ne le fournit pas explicitement — secteur_code reste la seule source de décision.
    org_data["secteur_activite"] = data.secteur_activite or libelle_secteur(data.secteur_code)
    org_data["secteur"] = org_data["secteur_activite"]
    org_data["created_by_id"] = current_user.id

    org = Organisation(**org_data)
    org.id = org.id or uuid.uuid4()
    db.add(org)
    journal.journaliser(
        db, action=journal.ORGANISATION_CREEE, acteur=current_user, cible_type="organisation", cible_id=org.id, cible_libelle=org.nom,
        organisation_id=org.id, details={"secteur_code": org_data.get("secteur_code")}, requete=request,
    )
    db.commit()
    db.refresh(org)
    return org


@router.get("/{org_id}", response_model=OrganisationRead)
def get_organisation(
    org_id: UUID,
    db: Session = Depends(get_db),
    current_user: Utilisateur = Depends(get_admin_user),
):
    """Obtient le détail d'une organisation par son ID (Réservé au rôle Admin créateur)."""
    org = db.query(Organisation).filter(
        Organisation.id == org_id,
        (Organisation.created_by_id == current_user.id) | (Organisation.created_by_id.is_(None))
    ).first()
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organisation introuvable")
    return org


@router.patch("/{org_id}", response_model=OrganisationRead)
def update_organisation(
    org_id: UUID,
    data: OrganisationUpdate,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user: Utilisateur = Depends(get_admin_user),
):
    """Met à jour partiellement une organisation (Réservé au rôle Admin créateur)."""
    org = db.query(Organisation).filter(
        Organisation.id == org_id,
        (Organisation.created_by_id == current_user.id) | (Organisation.created_by_id.is_(None))
    ).first()
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organisation introuvable")

    # Si l'email pro est modifié, vérifier qu'il reste unique
    if data.email_pro and data.email_pro != org.email_pro:
        dup = db.query(Organisation).filter(
            (Organisation.email_pro == data.email_pro) | (Organisation.email == data.email_pro),
            Organisation.id != org_id
        ).first()
        if dup:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"L'email professionnel '{data.email_pro}' est déjà utilisé par une autre organisation."
            )

    update_dict = data.model_dump(exclude_unset=True)
    if update_dict.get("active") is False and org.active:
        # Désactivation réelle : les comptes de l'organisation ne se connectent plus (données conservées). Jamais le dernier
        # administrateur actif, jamais l'organisation de l'administrateur connecté. Réactiver n'est jamais bloqué.
        controler_desactivation_organisation(db, org.id, current_user, requete=request)
    if "email_pro" in update_dict:
        update_dict["email"] = update_dict["email_pro"]
    # secteur_code change sans secteur_activite explicite -> on redérive le libellé legacy,
    # pour ne pas laisser secteur_activite afficher l'ancien secteur après ce changement.
    if "secteur_code" in update_dict and "secteur_activite" not in update_dict:
        update_dict["secteur_activite"] = libelle_secteur(update_dict["secteur_code"])
    if "secteur_activite" in update_dict:
        update_dict["secteur"] = update_dict["secteur_activite"]

    avant_active = org.active
    avant_valeurs = {champ: getattr(org, champ, None) for champ in CHAMPS_ORGANISATION_JOURNALISES if champ in update_dict}
    for field, value in update_dict.items():
        setattr(org, field, value)

    # Journal d'audit (même transaction que la modification). L'activation et la désactivation ont leurs propres codes.
    autres_champs = sorted(champ for champ in update_dict if champ != "active")
    if "active" in update_dict and bool(update_dict["active"]) != bool(avant_active):
        journal.journaliser(
            db, action=journal.ORGANISATION_REACTIVEE if update_dict["active"] else journal.ORGANISATION_DESACTIVEE, acteur=current_user,
            cible_type="organisation", cible_id=org.id, cible_libelle=org.nom, organisation_id=org.id,
            details={"avant": {"active": bool(avant_active)}, "apres": {"active": bool(update_dict["active"])}}, requete=request,
        )
    if autres_champs:
        journal.journaliser(
            db, action=journal.ORGANISATION_MODIFIEE, acteur=current_user, cible_type="organisation", cible_id=org.id, cible_libelle=org.nom,
            organisation_id=org.id,
            details={"champs": autres_champs,
                     "avant": {c: v for c, v in avant_valeurs.items() if c != "active"},
                     "apres": {c: update_dict[c] for c in avant_valeurs if c != "active"}},
            requete=request,
        )
    db.commit()
    db.refresh(org)
    return org


@router.patch("/{org_id}/plan", response_model=OrganisationRead)
def changer_plan_organisation(
    org_id: UUID,
    data: ChangementPlanRequest,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user: Utilisateur = Depends(get_admin_user),
):
    """
    Override manuel du forfait (Réservé au rôle Admin créateur, réservé aux cas
    exceptionnels — partenariat négocié, etc.). Raison obligatoire (min. 10
    caractères), tracée dans changements_plan avec source="admin_override" et
    l'identité de l'Admin qui a fait le changement.
    """
    org = db.query(Organisation).filter(
        Organisation.id == org_id,
        (Organisation.created_by_id == current_user.id) | (Organisation.created_by_id.is_(None))
    ).first()
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organisation introuvable")

    plan = db.query(Plan).filter(Plan.id == data.plan_id).first()
    if not plan:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Forfait introuvable")

    ancien_plan_id = org.plan_id
    org.plan_id = data.plan_id

    if ancien_plan_id != data.plan_id:
        db.add(ChangementPlan(
            organisation_id=org.id,
            ancien_plan_id=ancien_plan_id,
            nouveau_plan_id=data.plan_id,
            raison=data.raison,
            modifie_par_id=current_user.id,
            source="admin_override",
        ))
        journal.journaliser(
            db, action=journal.FORFAIT_MODIFIE, acteur=current_user, cible_type="organisation", cible_id=org.id, cible_libelle=org.nom,
            organisation_id=org.id,
            details={"avant": {"plan_id": ancien_plan_id}, "apres": {"plan_id": data.plan_id}, "source": "admin_override"}, requete=request,
        )

    db.commit()
    db.refresh(org)
    return org
