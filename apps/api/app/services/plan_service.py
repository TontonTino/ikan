"""
Service de vérification des forfaits — FAIL-OPEN par conception.

Règle non négociable : si la vérification échoue pour une raison quelconque
(organisation introuvable, plan introuvable, erreur DB ou réseau), la
fonctionnalité est AUTORISÉE. Le risque accepté est « une fonctionnalité payante
s'exécute par erreur », jamais « un feedback légitime n'est pas traité ».

Les lectures passent par une connexion SÉPARÉE de la session de l'appelant : une
erreur SQL ici ne peut pas invalider (transaction avortée) la session qui
persiste l'analyse du feedback.

Exception : les QUOTAS d'agences et de comptes CX Manager (exiger_place_dans_le_forfait).
Ils s'appliquent dans la transaction de l'appelant, qui crée ou réactive la ressource :
une erreur fait échouer cette création, ce qui est voulu. Les avis clients ne sont
jamais soumis à un quota.
"""
import logging
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import text

from app.services.plan_catalog import (
    FEATURES_GATEES,
    FEATURES_TOUJOURS_ACTIVES,
    FEATURE_LIBELLES,
    FEATURE_LIBELLES_A_VENIR,
)

logger = logging.getLogger(__name__)

_CACHE_KEY = "_plan_features_cache"


def _lire_feature(organisation_id: uuid.UUID, feature_code: str) -> bool | None:
    """
    Interroge la base. Retourne True/False si le plan de l'organisation est
    connu, None si la situation est indéterminée (organisation ou plan absent,
    plan sans aucune fonctionnalité configurée) — l'appelant traite None en
    fail-open. Peut lever : l'appelant capture.
    """
    from app.db.session import engine

    with engine.connect() as conn:
        row = conn.execute(
            text("""
                SELECT o.plan_id,
                       (SELECT count(*) FROM plan_features pf
                         WHERE pf.plan_id = o.plan_id AND pf.feature_code = :code) AS a_la_feature,
                       (SELECT count(*) FROM plan_features pf
                         WHERE pf.plan_id = o.plan_id) AS total_features
                  FROM organisations o
                 WHERE o.id = :org
            """),
            {"org": organisation_id, "code": feature_code},
        ).first()

    if row is None or row.plan_id is None or row.total_features == 0:
        return None
    return row.a_la_feature > 0


def organisation_a_la_fonctionnalite(
    organisation_id: uuid.UUID | None,
    feature_code: str,
    db=None,
) -> bool:
    """
    True si l'organisation a accès à la fonctionnalité. Ne lève JAMAIS.

    `db` (optionnel) sert uniquement de support de cache : le résultat est mémorisé
    dans `db.info`, donc au plus une requête par (organisation, fonctionnalité)
    pendant la vie de la session/requête.
    """
    # Fonctionnalités de base : inconditionnelles, avant tout accès DB ou cache.
    if feature_code in FEATURES_TOUJOURS_ACTIVES:
        return True

    try:
        # Code inconnu du catalogue gaté, ou organisation non identifiée : autorisé.
        if feature_code not in FEATURES_GATEES or organisation_id is None:
            return True

        cache = None
        if db is not None:
            cache = db.info.setdefault(_CACHE_KEY, {})
            cle = (str(organisation_id), feature_code)
            if cle in cache:
                return cache[cle]

        resultat = _lire_feature(organisation_id, feature_code)
        autorise = True if resultat is None else bool(resultat)

        if cache is not None:
            cache[cle] = autorise
        return autorise
    except Exception as exc:  # noqa: BLE001 — fail-open volontaire
        logger.error(
            "[plan_service] Vérification '%s' impossible pour l'organisation %s, "
            "autorisée par défaut (fail-open) : %s",
            feature_code, organisation_id, exc,
        )
        return True


def organisation_du_feedback(feedback) -> uuid.UUID | None:
    """Organisation d'un feedback (feedback → QR code → agence). None si indéterminable."""
    try:
        return feedback.qr_code.agence.organisation_id
    except Exception as exc:  # noqa: BLE001
        logger.error("[plan_service] Organisation du feedback %s introuvable : %s",
                     getattr(feedback, "id", None), exc)
        return None


def utilisation_organisation(db, organisation_id: uuid.UUID) -> dict:
    """
    Plan, quotas réels (comptés en temps réel) et statut des fonctionnalités
    gatées d'une organisation. Purement informatif : ne bloque rien (le contrôle
    des quotas est exiger_place_dans_le_forfait, qui compte de la même façon).
    """
    from app.models.plan import Plan, PlanFeature
    from app.models.organisation import Organisation
    from app.models.agence import Agence
    from app.models.feedback import Feedback
    from app.models.qr_code import QRCode

    org = db.query(Organisation).filter(Organisation.id == organisation_id).first()
    plan = db.query(Plan).filter(Plan.id == org.plan_id).first() if org else None

    nb_cx = compter_cx_actifs(db, organisation_id)
    nb_agences = compter_agences_actives(db, organisation_id)

    maintenant = datetime.now(timezone.utc)
    debut_mois = maintenant.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    nb_feedbacks = (
        db.query(Feedback)
        .join(QRCode, Feedback.qr_code_id == QRCode.id)
        .join(Agence, QRCode.agence_id == Agence.id)
        .filter(Agence.organisation_id == organisation_id, Feedback.date_soumission >= debut_mois)
        .count()
    )

    codes_actifs = set()
    if plan:
        codes_actifs = {
            f.feature_code for f in db.query(PlanFeature).filter(PlanFeature.plan_id == plan.id).all()
        }

    from app.core.config import settings

    return {
        "forfait_paye_jusqu_au": getattr(org, "forfait_paye_jusqu_au", None),
        "paiement_en_ligne": bool(settings.STRIPE_SECRET_KEY),
        "plan": {"code": plan.code, "nom": plan.nom} if plan else None,
        "cx_managers": {"actuel": nb_cx, "max": plan.max_cx_managers if plan else None},
        "agences": {"actuel": nb_agences, "max": plan.max_agences if plan else None},
        "feedbacks_ce_mois": {"actuel": nb_feedbacks, "max": plan.max_feedbacks_mois if plan else None},
        "fonctionnalites": construire_fonctionnalites(plan is not None, codes_actifs),
    }


QUOTA_AGENCES = "agences"
QUOTA_CX_MANAGERS = "cx_managers"


def compter_cx_actifs(db, organisation_id: uuid.UUID) -> int:
    """Comptes CX Manager actifs de l'organisation (les comptes suspendus ne comptent pas)."""
    from app.models.enums import UserRole
    from app.models.utilisateur import Utilisateur

    return db.query(Utilisateur).filter(
        Utilisateur.organisation_id == organisation_id,
        Utilisateur.role == UserRole.CX_MANAGER,
        Utilisateur.active == True,  # noqa: E712
    ).count()


def compter_agences_actives(db, organisation_id: uuid.UUID) -> int:
    """Agences actives de l'organisation (les agences désactivées ne comptent pas)."""
    from app.models.agence import Agence

    return db.query(Agence).filter(
        Agence.organisation_id == organisation_id, Agence.active == True  # noqa: E712
    ).count()


def _accorder(nombre: int, singulier: str, pluriel: str) -> str:
    return f"{nombre} {singulier if nombre <= 1 else pluriel}"


def exiger_place_dans_le_forfait(db, organisation_id: uuid.UUID, quota: str) -> None:
    """
    Refuse (409) d'AJOUTER une agence active ou un compte CX Manager actif au-delà du forfait de l'organisation.

    À appeler juste avant la création ou la réactivation, dans la même transaction. La ligne de l'organisation est verrouillée
    (PostgreSQL) : deux créations simultanées passent l'une après l'autre et ne peuvent pas dépasser la limite ensemble.
    Sans forfait connu, ou avec une limite vide (illimité), rien n'est refusé. Ce qui existe déjà n'est jamais retiré : une
    organisation au-delà de sa limite après un changement de forfait garde tout, mais ne peut plus rien ajouter.
    """
    from app.models.organisation import Organisation
    from app.models.plan import Plan

    org = db.query(Organisation).filter(Organisation.id == organisation_id).with_for_update().first()
    plan = db.get(Plan, org.plan_id) if org is not None and org.plan_id is not None else None
    if plan is None:
        return
    if quota == QUOTA_AGENCES:
        maximum, actuel = plan.max_agences, (compter_agences_actives(db, organisation_id) if plan.max_agences is not None else 0)
        quoi = _accorder(maximum or 0, "agence active", "agences actives")
        conseil = "Changez de forfait, ou désactivez une agence, pour en ajouter une."
    elif quota == QUOTA_CX_MANAGERS:
        maximum, actuel = plan.max_cx_managers, (compter_cx_actifs(db, organisation_id) if plan.max_cx_managers is not None else 0)
        quoi = _accorder(maximum or 0, "compte CX Manager actif", "comptes CX Manager actifs")
        conseil = "Changez de forfait, ou suspendez un compte CX Manager, pour en ajouter un."
    else:
        raise ValueError(f"quota inconnu : {quota}")
    if maximum is not None and actuel >= maximum:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Le forfait {plan.nom} permet {quoi}, et l'organisation en a déjà {actuel}. {conseil}",
        )


def construire_fonctionnalites(plan_connu: bool, codes_actifs: set[str]) -> list[dict]:
    """
    Catalogue affiché dans le menu Utilisation. Trois statuts :
    - "disponible" / "verrouille" : fonctionnalités réellement gatées, selon le forfait
      (sans plan connu, tout est « disponible » : cohérent avec le fail-open) ;
    - "a_venir" : les 4 fonctionnalités sans implémentation, identiques pour TOUS les
      forfaits (aucun forfait ne les débloque, donc jamais « disponible » ni « verrouille »).
    """
    resultat = []
    for code in FEATURES_GATEES:
        actif = (not plan_connu) or code in FEATURES_TOUJOURS_ACTIVES or code in codes_actifs
        resultat.append({
            "code": code,
            "libelle": FEATURE_LIBELLES[code],
            "statut": "disponible" if actif else "verrouille",
            "actif": actif,
        })
    for code, libelle in FEATURE_LIBELLES_A_VENIR.items():
        resultat.append({"code": code, "libelle": libelle, "statut": "a_venir", "actif": False})
    return resultat
