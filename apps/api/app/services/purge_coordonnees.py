"""
Purge des coordonnées des demandes de contact : la promesse faite au client est tenue.

Le formulaire affiche : « J'accepte que l'agence utilise mon numéro uniquement pour me recontacter au sujet de cet avis. Il sera
conservé N mois. » À l'échéance, les coordonnées de la demande (nom, téléphone, e-mail) sont EFFACÉES ; la demande elle-même est
conservée (avis, rappel demandé, traitement) : le KPI « taux de rappel » et l'historique restent justes, YAM continue de fonctionner
(il affiche simplement « pas de numéro »). La date d'effacement est inscrite dans `coordonnees_effacees_le` (migration 035).

Échéance d'une demande (décision validée le 6 décembre 2026) :
- numéro avec consentement enregistré : date du consentement + durée PROMISE à ce moment-là (`consentement_retention_mois`), même si
  la durée configurée a changé depuis, et même si la demande n'a pas été traitée (la promesse fixe un maximum) ;
- demande sans consentement enregistré (antérieure à cet enregistrement, ou par e-mail seul) : date de la demande + durée configurée
  aujourd'hui (`retention_mois_affichee` : la valeur des paramètres, 24 mois par défaut).
Les mois sont des mois CALENDAIRES (31 janvier + 1 mois = 28 ou 29 février).

Deux modes :
- `simulation` (défaut partout) : compte, par organisation et par règle, ce qui serait effacé, sans rien modifier ;
- `reelle` : efface, par lots de TAILLE_LOT demandes. Chaque lot est UNE transaction : effacement + ligne du journal d'audit
  (acteur « système », nombre et règles, aucune donnée personnelle). Tout le lot réussit, ou rien n'est écrit.

Sûretés :
- les coordonnées ne sont JAMAIS lues : la recherche ne sélectionne que des identifiants, des dates et la présence d'un numéro ;
- idempotente et sûre en parallèle : l'effacement ne vise que des demandes non encore effacées (`coordonnees_effacees_le IS NULL`),
  une demande n'est donc effacée et comptée qu'une fois, même si deux processus purgent en même temps ;
- l'échec d'un lot est annulé, journalisé, et n'empêche pas les autres organisations d'être traitées.
"""

from __future__ import annotations

import calendar
import logging
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from app.models.agence import Agence
from app.models.demande_contact import DemandeContact
from app.models.feedback import Feedback
from app.models.qr_code import QRCode
from app.services import journal_audit as journal
from app.services.parametres_systeme import retention_mois_affichee

journal_technique = logging.getLogger("ikan.purge_coordonnees")

MODE_SIMULATION = "simulation"
MODE_REELLE = "reelle"
MODES = (MODE_SIMULATION, MODE_REELLE)

REGLE_DUREE_PROMISE = "duree_promise"  # consentement enregistré : durée affichée au client ce jour-là
REGLE_SANS_CONSENTEMENT_ENREGISTRE = "sans_consentement_enregistre"  # demande ancienne, ou par e-mail seul : durée configurée

TAILLE_LOT = 500  # demandes effacées par transaction : aucun verrou long sur demandes_contact
JOURS_PREVISION = 30  # le bilan annonce aussi les échéances des 30 prochains jours
TAILLE_LECTURE = 1000  # lignes lues à la fois pendant la recherche (mémoire bornée)


@dataclass
class BilanOrganisation:
    """Ce que la purge a trouvé (et, en mode réel, effacé) pour une organisation."""

    a_effacer: Counter = field(default_factory=Counter)  # par règle
    effacees: int = 0
    echeance_la_plus_ancienne: datetime | None = None
    dans_les_prochains_jours: int = 0
    echec: bool = False


@dataclass
class BilanPurge:
    mode: str
    maintenant: datetime
    duree_configuree_mois: int
    organisations: dict[uuid.UUID, BilanOrganisation] = field(default_factory=dict)

    @property
    def total_a_effacer(self) -> int:
        return sum(sum(b.a_effacer.values()) for b in self.organisations.values())

    @property
    def total_effacees(self) -> int:
        return sum(b.effacees for b in self.organisations.values())

    @property
    def total_dans_les_prochains_jours(self) -> int:
        return sum(b.dans_les_prochains_jours for b in self.organisations.values())

    @property
    def organisations_en_echec(self) -> list[uuid.UUID]:
        return [org for org, b in self.organisations.items() if b.echec]


def ajouter_mois(moment: datetime, mois: int) -> datetime:
    """Ajoute des mois CALENDAIRES ; le jour est ramené au dernier jour du mois si besoin (31 janvier + 1 mois = 28/29 février)."""
    total = moment.month - 1 + mois
    annee, mois_cible = moment.year + total // 12, total % 12 + 1
    jour = min(moment.day, calendar.monthrange(annee, mois_cible)[1])
    return moment.replace(year=annee, month=mois_cible, day=jour)


def _en_utc(moment: datetime) -> datetime:
    """Les dates lues depuis SQLite n'ont pas de fuseau : elles sont en UTC (comme toutes les dates de l'API)."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def echeance(
    date_demande: datetime,
    consentement_date: datetime | None,
    consentement_retention_mois: int | None,
    duree_configuree_mois: int,
) -> tuple[str, datetime]:
    """Règle appliquée et date à partir de laquelle les coordonnées doivent être effacées (voir l'en-tête du module)."""
    if consentement_retention_mois and consentement_retention_mois > 0:
        depart = consentement_date or date_demande
        return REGLE_DUREE_PROMISE, ajouter_mois(_en_utc(depart), consentement_retention_mois)
    return REGLE_SANS_CONSENTEMENT_ENREGISTRE, ajouter_mois(_en_utc(date_demande), duree_configuree_mois)


def _demandes_identifiantes(db: Session):
    """Demandes encore identifiantes (index partiel ix_demandes_contact_a_purger), avec leur organisation. Jointures strictes :
    avis → QR code → agence sont obligatoires et supprimés en cascade, aucune demande ne peut donc manquer. Les coordonnées ne sont
    pas sélectionnées."""
    return (
        db.query(
            DemandeContact.id,
            DemandeContact.date_demande,
            DemandeContact.consentement_date,
            DemandeContact.consentement_retention_mois,
            Agence.organisation_id,
        )
        .join(Feedback, Feedback.id == DemandeContact.feedback_id)
        .join(QRCode, QRCode.id == Feedback.qr_code_id)
        .join(Agence, Agence.id == QRCode.agence_id)
        .filter(
            DemandeContact.coordonnees_effacees_le.is_(None),
            or_(DemandeContact.nom.isnot(None), DemandeContact.telephone.isnot(None), DemandeContact.email.isnot(None)),
        )
        .order_by(DemandeContact.date_demande, DemandeContact.id)
        .yield_per(TAILLE_LECTURE)
    )


def _rechercher(db: Session, bilan: BilanPurge) -> dict[uuid.UUID, list[tuple[uuid.UUID, str]]]:
    """Remplit le bilan et renvoie, par organisation, les demandes échues : (identifiant, règle)."""
    horizon = bilan.maintenant + timedelta(days=JOURS_PREVISION)
    echues: dict[uuid.UUID, list[tuple[uuid.UUID, str]]] = {}
    for demande_id, date_demande, consentement_date, retention, organisation_id in _demandes_identifiantes(db):
        regle, date_echeance = echeance(date_demande, consentement_date, retention, bilan.duree_configuree_mois)
        if date_echeance > horizon:
            continue
        bilan_org = bilan.organisations.setdefault(organisation_id, BilanOrganisation())
        if date_echeance > bilan.maintenant:
            bilan_org.dans_les_prochains_jours += 1
            continue
        bilan_org.a_effacer[regle] += 1
        if bilan_org.echeance_la_plus_ancienne is None or date_echeance < bilan_org.echeance_la_plus_ancienne:
            bilan_org.echeance_la_plus_ancienne = date_echeance
        echues.setdefault(organisation_id, []).append((demande_id, regle))
    return echues


def _details(bilan: BilanPurge, bilan_org: BilanOrganisation, **en_plus) -> dict:
    """Détails du journal d'audit : des nombres et des dates, jamais une coordonnée."""
    return {
        "mode": bilan.mode,
        "duree_configuree_mois": bilan.duree_configuree_mois,
        "echeance_la_plus_ancienne": bilan_org.echeance_la_plus_ancienne.isoformat() if bilan_org.echeance_la_plus_ancienne else None,
        **en_plus,
    }


def _journaliser_simulation(db: Session, bilan: BilanPurge) -> None:
    """Une ligne par organisation qui a des demandes échues : ce qui SERAIT effacé. Une transaction, aucune modification des demandes."""
    for organisation_id, bilan_org in bilan.organisations.items():
        if not bilan_org.a_effacer:
            continue
        journal.journaliser(
            db,
            action=journal.PURGE_SIMULEE,
            acteur=None,
            role_si_absent=journal.ROLE_SYSTEME,
            organisation_id=organisation_id,
            cible_type="demandes_contact",
            details=_details(
                bilan,
                bilan_org,
                a_effacer=sum(bilan_org.a_effacer.values()),
                par_regle=dict(bilan_org.a_effacer),
                dans_les_prochains_jours=bilan_org.dans_les_prochains_jours,
            ),
        )
    db.commit()


def _effacer_organisation(db: Session, bilan: BilanPurge, organisation_id: uuid.UUID, demandes: list[tuple[uuid.UUID, str]]) -> None:
    """Efface par lots ; chaque lot = effacement + ligne d'audit, dans UNE transaction. Un lot en échec est annulé et arrête
    l'organisation (les lots précédents restent effacés et journalisés)."""
    bilan_org = bilan.organisations[organisation_id]
    for debut in range(0, len(demandes), TAILLE_LOT):
        lot = demandes[debut : debut + TAILLE_LOT]
        identifiants = [demande_id for demande_id, _ in lot]
        try:
            resultat = db.execute(
                update(DemandeContact)
                .where(DemandeContact.id.in_(identifiants), DemandeContact.coordonnees_effacees_le.is_(None))
                .values(nom=None, telephone=None, email=None, coordonnees_effacees_le=bilan.maintenant)
                .execution_options(synchronize_session=False)
            )
            effacees = resultat.rowcount or 0
            if effacees:
                journal.journaliser(
                    db,
                    action=journal.COORDONNEES_EFFACEES,
                    acteur=None,
                    role_si_absent=journal.ROLE_SYSTEME,
                    organisation_id=organisation_id,
                    cible_type="demandes_contact",
                    details=_details(bilan, bilan_org, effacees=effacees, par_regle=dict(Counter(regle for _, regle in lot))),
                )
            db.commit()
        except Exception:  # noqa: BLE001 — annulé et journalisé ; les autres organisations sont traitées quand même
            db.rollback()
            bilan_org.echec = True
            journal_technique.exception("Purge des coordonnées : lot de %d demande(s) annulé pour l'organisation %s.", len(lot), organisation_id)
            return
        bilan_org.effacees += effacees


def purger_coordonnees(db: Session, mode: str = MODE_SIMULATION, maintenant: datetime | None = None) -> BilanPurge:
    """Recherche les demandes échues ; en mode `reelle`, efface leurs coordonnées. Renvoie le bilan (voir l'en-tête du module)."""
    if mode not in MODES:
        raise ValueError(f"Mode de purge inconnu : {mode!r} (attendu : {', '.join(MODES)})")
    bilan = BilanPurge(mode=mode, maintenant=_en_utc(maintenant or datetime.now(UTC)), duree_configuree_mois=retention_mois_affichee(db))
    echues = _rechercher(db, bilan)
    db.rollback()  # fin de la transaction de lecture : chaque lot ouvrira la sienne

    if mode == MODE_SIMULATION:
        _journaliser_simulation(db, bilan)
    else:
        for organisation_id, demandes in echues.items():
            _effacer_organisation(db, bilan, organisation_id, demandes)

    journal_technique.info(
        "Purge des coordonnées (%s) : %d demande(s) échue(s), %d effacée(s), %d échéance(s) dans les %d prochains jours, "
        "%d organisation(s) en échec.",
        mode,
        bilan.total_a_effacer,
        bilan.total_effacees,
        bilan.total_dans_les_prochains_jours,
        JOURS_PREVISION,
        len(bilan.organisations_en_echec),
    )
    return bilan


def executer_purge_planifiee() -> None:
    """Point d'entrée de la tâche planifiée « purge_coordonnees » (app/services/planificateur.py) : mode lu dans PURGE_MODE."""
    from app.core.config import settings
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        purger_coordonnees(db, mode=settings.PURGE_MODE)
    finally:
        db.close()
