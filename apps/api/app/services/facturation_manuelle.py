"""
Facturation manuelle (pilote) : paiements enregistrés par l'administrateur, échéances, rappels et retour au forfait Gratuit.

Pourquoi : Stripe n'encaisse pas pour une entreprise établie au Burkina Faso. Pendant le pilote, l'équipe IKAN AI facture
elle-même (virement, Orange Money, Moov Money…) et l'administrateur enregistre chaque paiement reçu.

Règles :
- un paiement couvre une période [debut, fin] ; il active son forfait et prolonge `forfait_paye_jusqu_au` (jamais ne la raccourcit) ;
- une organisation SANS date d'échéance (NULL : Gratuit, partenariat, forfait attribué à la main) n'expire jamais ;
- une organisation abonnée par Stripe (abonnement actif) suit Stripe, jamais ces règles ;
- rappels par e-mail aux CX Managers de l'organisation et à son administrateur : 15 jours puis 3 jours avant la fin ;
- 7 jours de grâce après la fin, puis retour au forfait Gratuit (tracé dans changements_plan et le journal d'audit). Aucune donnée
  n'est supprimée : seules les fonctionnalités et les quotas redeviennent ceux du forfait Gratuit.
"""
from __future__ import annotations

import html
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.changement_plan import ChangementPlan
from app.models.enums import UserRole
from app.models.organisation import Organisation
from app.models.paiement_manuel import MOYENS_PAIEMENT, PaiementManuel
from app.models.plan import Plan
from app.models.utilisateur import Utilisateur
from app.services import journal_audit as journal
from app.services.email_service import envoyer_email
from app.services.plan_catalog import PLAN_GRATUIT_ID

logger = logging.getLogger(__name__)

RAPPEL_J15, RAPPEL_J3, EXPIRE = "j15", "j3", "expire"
JOURS_GRACE = 7
SOURCE_PAIEMENT = "paiement_manuel"
SOURCE_ECHEANCE = "echeance"
STATUTS_STRIPE_ACTIFS = {"active", "trialing", "past_due"}


def format_fcfa(montant: int) -> str:
    return f"{montant:,}".replace(",", "\u202f") + " FCFA"


def format_date(d: date) -> str:
    mois = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")
    return f"{d.day} {mois[d.month - 1]} {d.year}"


# ─────────────────────────── enregistrement d'un paiement ───────────────────────────

class PaiementInvalide(ValueError):
    """Message destiné à l'administrateur."""


def enregistrer_paiement(db: Session, org: Organisation, *, plan_id, montant_fcfa: int, moyen: str, reference: Optional[str],
                         periode_debut: date, periode_fin: date, note: Optional[str], admin: Utilisateur, requete=None) -> PaiementManuel:
    """Enregistre le paiement, active son forfait, prolonge l'échéance. Ne valide PAS la transaction (l'appelant le fait)."""
    if plan_id == PLAN_GRATUIT_ID:
        raise PaiementInvalide("Le forfait Gratuit ne se paie pas : choisissez un forfait payant.")
    plan = db.get(Plan, plan_id)
    if plan is None:
        raise PaiementInvalide("Forfait introuvable.")
    if moyen not in MOYENS_PAIEMENT:
        raise PaiementInvalide("Moyen de paiement inconnu.")
    if periode_fin <= periode_debut:
        raise PaiementInvalide("La fin de la période doit être après son début.")
    if (periode_fin - periode_debut).days > 400:
        raise PaiementInvalide("Une période ne peut pas dépasser un an (400 jours).")

    paiement = PaiementManuel(
        organisation_id=org.id, plan_id=plan.id, montant_fcfa=montant_fcfa, moyen=moyen, reference=(reference or "").strip() or None,
        periode_debut=periode_debut, periode_fin=periode_fin, note=(note or "").strip() or None, saisi_par_id=admin.id,
    )
    db.add(paiement)

    ancien_plan_id = org.plan_id
    if ancien_plan_id != plan.id:
        org.plan_id = plan.id
        db.add(ChangementPlan(
            organisation_id=org.id, ancien_plan_id=ancien_plan_id, nouveau_plan_id=plan.id, modifie_par_id=admin.id,
            source=SOURCE_PAIEMENT, raison=f"Paiement enregistré : {format_fcfa(montant_fcfa)} ({MOYENS_PAIEMENT[moyen]}), "
                                         f"du {format_date(periode_debut)} au {format_date(periode_fin)}.",
        ))
        journal.journaliser(
            db, action=journal.FORFAIT_MODIFIE, acteur=admin, cible_type="organisation", cible_id=org.id, cible_libelle=org.nom,
            organisation_id=org.id, details={"avant": {"plan_id": ancien_plan_id}, "apres": {"plan_id": plan.id}, "source": SOURCE_PAIEMENT},
            requete=requete,
        )
    if org.forfait_paye_jusqu_au is None or periode_fin > org.forfait_paye_jusqu_au:
        org.forfait_paye_jusqu_au = periode_fin
        org.dernier_rappel_echeance = None          # nouvelle échéance : les rappels repartent
    journal.journaliser(
        db, action=journal.PAIEMENT_ENREGISTRE, acteur=admin, cible_type="organisation", cible_id=org.id, cible_libelle=org.nom,
        organisation_id=org.id, requete=requete,
        details={"montant_fcfa": montant_fcfa, "moyen": moyen, "plan_id": plan.id, "periode_debut": periode_debut.isoformat(),
                 "periode_fin": periode_fin.isoformat(), "paye_jusqu_au": org.forfait_paye_jusqu_au.isoformat()},
    )
    return paiement


# ─────────────────────────── échéances ───────────────────────────

@dataclass
class BilanEcheances:
    rappels: int = 0
    retours_gratuit: int = 0
    echecs: int = 0


def _destinataires(db: Session, org: Organisation) -> list[str]:
    emails = [u.email for u in db.query(Utilisateur).filter(
        Utilisateur.organisation_id == org.id, Utilisateur.role == UserRole.CX_MANAGER, Utilisateur.active.is_(True)).all()]
    if org.created_by_id:
        admin = db.get(Utilisateur, org.created_by_id)
        if admin is not None and admin.active:
            emails.append(admin.email)
    return sorted(set(e for e in emails if e))


def _email(titre: str, paragraphes: list[str]) -> str:
    corps = "".join(f'<p style="font-size:15px;line-height:1.6;color:#0F2A22;margin:0 0 14px">{html.escape(p)}</p>' for p in paragraphes)
    lien = html.escape(settings.PUBLIC_DASHBOARD_URL.rstrip("/"), quote=True)
    return (f'<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"></head><body style="margin:0;background:#F6F5EF;'
            f'font-family:Poppins,Segoe UI,Arial,sans-serif"><table role="presentation" style="width:100%"><tr><td style="padding:24px 12px">'
            f'<table role="presentation" style="max-width:560px;margin:0 auto;background:#fff;border-radius:16px;width:100%">'
            f'<tr><td style="background:#0E3B2E;color:#fff;padding:18px 26px;font-weight:700;font-size:18px;border-radius:16px 16px 0 0">IKAN AI</td></tr>'
            f'<tr><td style="padding:26px"><h1 style="font-size:20px;color:#0F2A22;margin:0 0 16px">{html.escape(titre)}</h1>{corps}'
            f'<a href="{lien}" style="display:inline-block;margin-top:8px;background:#C54825;color:#fff;padding:12px 20px;'
            f'border-radius:12px;text-decoration:none;font-weight:600">Ouvrir IKAN AI</a></td></tr></table></td></tr></table></body></html>')


def _prevenir(db: Session, org: Organisation, sujet: str, titre: str, paragraphes: list[str]) -> bool:
    destinataires = _destinataires(db, org)
    corps = _email(titre, paragraphes)
    resultats = [envoyer_email(d, sujet, corps) for d in destinataires]
    return bool(destinataires) and all(resultats)


def _suit_stripe(org: Organisation) -> bool:
    return bool(org.stripe_subscription_id) and (org.stripe_subscription_status or "") in STATUTS_STRIPE_ACTIFS


def traiter_echeances(db: Session, aujourd_hui: Optional[date] = None) -> BilanEcheances:
    """Rappels J-15 et J-3, retour au forfait Gratuit après la grâce. Idempotent : un rappel n'est envoyé qu'une fois."""
    aujourd_hui = aujourd_hui or datetime.now(timezone.utc).date()
    bilan = BilanEcheances()
    organisations = db.query(Organisation).filter(
        Organisation.forfait_paye_jusqu_au.isnot(None), Organisation.plan_id != PLAN_GRATUIT_ID).order_by(Organisation.nom).all()
    for org in organisations:
        if _suit_stripe(org):
            continue
        try:
            fin = org.forfait_paye_jusqu_au
            restant = (fin - aujourd_hui).days
            nom_plan = org.plan.nom if org.plan else "payant"
            if restant < -JOURS_GRACE:
                ancien = org.plan_id
                org.plan_id = PLAN_GRATUIT_ID
                org.dernier_rappel_echeance = EXPIRE
                db.add(ChangementPlan(organisation_id=org.id, ancien_plan_id=ancien, nouveau_plan_id=PLAN_GRATUIT_ID, source=SOURCE_ECHEANCE,
                                      raison=f"Période payée terminée le {format_date(fin)}, sans renouvellement après {JOURS_GRACE} jours."))
                journal.journaliser(
                    db, action=journal.FORFAIT_MODIFIE, acteur=None, role_si_absent=journal.ROLE_SYSTEME, cible_type="organisation",
                    cible_id=org.id, cible_libelle=org.nom,
                    organisation_id=org.id, details={"avant": {"plan_id": ancien}, "apres": {"plan_id": PLAN_GRATUIT_ID}, "source": SOURCE_ECHEANCE},
                )
                db.commit()
                bilan.retours_gratuit += 1
                _prevenir(db, org, f"IKAN AI — {org.nom} est repassée au forfait Gratuit",
                          "Votre organisation est repassée au forfait Gratuit",
                          [f"La période payée du forfait {nom_plan} s'est terminée le {format_date(fin)} et n'a pas été renouvelée.",
                           "Vos données sont intactes : seules les fonctionnalités et les limites du forfait Gratuit s'appliquent désormais.",
                           "Pour retrouver votre forfait, demandez-le depuis IKAN AI (menu du compte, « Forfait ») : l'équipe vous enverra la facture."])
                continue
            rappel = RAPPEL_J3 if restant <= 3 else RAPPEL_J15 if restant <= 15 else None
            deja = org.dernier_rappel_echeance
            if rappel is None or deja == rappel or (rappel == RAPPEL_J15 and deja == RAPPEL_J3) or deja == EXPIRE:
                continue
            if restant >= 0:
                quand = "aujourd'hui" if restant == 0 else f"dans {restant} jour{'s' if restant > 1 else ''}"
                texte = f"La période payée du forfait {nom_plan} se termine {quand}, le {format_date(fin)}."
            else:
                texte = (f"La période payée du forfait {nom_plan} s'est terminée le {format_date(fin)}. Sans renouvellement, "
                         f"l'organisation repassera au forfait Gratuit le {format_date(fin + timedelta(days=JOURS_GRACE + 1))}.")
            envoye = _prevenir(db, org, f"IKAN AI — {org.nom} : votre forfait arrive à échéance", "Votre forfait arrive à échéance",
                               [texte, "Pour le renouveler, répondez à cet e-mail ou demandez-le depuis IKAN AI (menu du compte, « Forfait ») : "
                                       "l'équipe vous enverra la facture. Vos données restent intactes dans tous les cas."])
            if envoye:
                org.dernier_rappel_echeance = rappel
                db.commit()
                bilan.rappels += 1
            else:
                bilan.echecs += 1                        # nouvel essai demain
        except Exception:  # noqa: BLE001 — une organisation en erreur n'empêche pas les suivantes
            db.rollback()
            logger.exception("Échéance du forfait impossible à traiter (organisation %s)", org.id)
            bilan.echecs += 1
    logger.info("Échéances des forfaits : %d rappel(s), %d retour(s) au Gratuit, %d échec(s)", bilan.rappels, bilan.retours_gratuit, bilan.echecs)
    return bilan


def executer_echeances_planifiees() -> None:
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        traiter_echeances(db)
    finally:
        db.close()
