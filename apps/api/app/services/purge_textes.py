"""
SD-06 — durée de conservation appliquée aux TEXTES LIBRES (décision du 24 décembre 2026) : à l'échéance, le texte est effacé et les
chiffres restent.

Ce qui est effacé, au-delà de la durée configurée (`retention_mois_affichee`, 24 mois par défaut), compté depuis la date de l'envoi :
 - le commentaire d'un avis client (`feedbacks.commentaire` → NULL) : la note, la date, l'agence, le thème, le sentiment et la criticité
   restent, donc les statistiques et l'historique restent justes ; un commentaire vide ne peut plus servir de citation d'exemple ;
 - le texte d'une suggestion client (`suggestions.contenu`, obligatoire) → TEXTE_EFFACE ; le statut et l'historique restent ;
 - mode Équipe : le commentaire du baromètre (`equipe_reponses.commentaire` → NULL ; le thème détecté reste) et le texte d'une idée
   (`equipe_idees.texte` → TEXTE_EFFACE ; le thème reste). La date de référence est la SEMAINE d'envoi (seule date conservée).
Rien d'autre n'est touché (coordonnées : voir purge_coordonnees.py ; textes écrits par le personnel : hors de cette règle).

Deux modes, comme la purge des coordonnées et avec le même réglage (PURGE_MODE, `simulation` par défaut) :
 - `simulation` : compte, par organisation et par catégorie, ce qui serait effacé ; une ligne de journal par organisation ;
 - `reelle` : efface par lots de TAILLE_LOT ; chaque lot est UNE transaction (effacement + ligne du journal d'audit, acteur « système »,
   des nombres seulement). Idempotente : ne vise que les textes encore présents.
Les textes ne sont JAMAIS lus : la recherche ne sélectionne que des identifiants, des dates et des organisations.
"""
from __future__ import annotations

import logging
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, time

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models.agence import Agence
from app.models.equipe import EquipeIdee, EquipeReponse, EquipeUnite
from app.models.feedback import Feedback
from app.models.qr_code import QRCode
from app.models.suggestion import Suggestion
from app.services import journal_audit as journal
from app.services.parametres_systeme import retention_mois_affichee
from app.services.purge_coordonnees import MODE_REELLE, MODE_SIMULATION, MODES, ajouter_mois

journal_technique = logging.getLogger("ikan.purge_textes")

TEXTE_EFFACE = "[Texte effacé : durée de conservation écoulée]"
TAILLE_LOT = 500

# Noms des catégories = clés du journal d'audit : ni « avis », ni « commentaire », ni « texte » (clés filtrées par assainir_details).
AVIS = "clients"
SUGGESTIONS = "suggestions"
EQUIPE_COMMENTAIRES = "equipe_reponses"
EQUIPE_IDEES = "equipe_idees"
CATEGORIES = (AVIS, SUGGESTIONS, EQUIPE_COMMENTAIRES, EQUIPE_IDEES)


@dataclass
class BilanTextes:
    mode: str
    maintenant: datetime
    duree_configuree_mois: int
    limite: datetime
    par_organisation: dict[uuid.UUID, Counter] = field(default_factory=lambda: defaultdict(Counter))
    effaces: Counter = field(default_factory=Counter)
    organisations_en_echec: list[uuid.UUID] = field(default_factory=list)

    @property
    def total_a_effacer(self) -> int:
        return sum(sum(c.values()) for c in self.par_organisation.values())


def _echus(db: Session, categorie: str, limite: datetime):
    """(identifiant, organisation) des textes ÉCHUS encore présents d'une catégorie. Aucun texte n'est sélectionné."""
    semaine_limite = limite.date()
    if categorie == AVIS:
        return (db.query(Feedback.id, Agence.organisation_id)
                .join(QRCode, QRCode.id == Feedback.qr_code_id).join(Agence, Agence.id == QRCode.agence_id)
                .filter(Feedback.commentaire.isnot(None), Feedback.date_soumission < limite))
    if categorie == SUGGESTIONS:
        # Une suggestion vient d'un avis (organisation de son agence) ou est déposée directement pour une agence.
        via_avis = (db.query(Suggestion.id, Agence.organisation_id)
                    .join(Feedback, Feedback.id == Suggestion.feedback_id).join(QRCode, QRCode.id == Feedback.qr_code_id)
                    .join(Agence, Agence.id == QRCode.agence_id)
                    .filter(Suggestion.contenu != TEXTE_EFFACE, Suggestion.date_soumission < limite))
        directes = (db.query(Suggestion.id, Agence.organisation_id).join(Agence, Agence.id == Suggestion.agence_id)
                    .filter(Suggestion.feedback_id.is_(None), Suggestion.contenu != TEXTE_EFFACE, Suggestion.date_soumission < limite))
        return via_avis.union_all(directes)
    if categorie == EQUIPE_COMMENTAIRES:
        return (db.query(EquipeReponse.id, EquipeUnite.organisation_id).join(EquipeUnite, EquipeUnite.id == EquipeReponse.unite_id)
                .filter(EquipeReponse.commentaire.isnot(None), EquipeReponse.semaine < semaine_limite))
    return (db.query(EquipeIdee.id, EquipeUnite.organisation_id).join(EquipeUnite, EquipeUnite.id == EquipeIdee.unite_id)
            .filter(EquipeIdee.texte != TEXTE_EFFACE, EquipeIdee.semaine < semaine_limite))


def _effacer(db: Session, categorie: str, ids: list[uuid.UUID]) -> int:
    if categorie == AVIS:
        requete = update(Feedback).where(Feedback.id.in_(ids), Feedback.commentaire.isnot(None)).values(commentaire=None)
    elif categorie == SUGGESTIONS:
        requete = update(Suggestion).where(Suggestion.id.in_(ids), Suggestion.contenu != TEXTE_EFFACE).values(contenu=TEXTE_EFFACE)
    elif categorie == EQUIPE_COMMENTAIRES:
        requete = update(EquipeReponse).where(EquipeReponse.id.in_(ids), EquipeReponse.commentaire.isnot(None)).values(commentaire=None)
    else:
        requete = update(EquipeIdee).where(EquipeIdee.id.in_(ids), EquipeIdee.texte != TEXTE_EFFACE).values(texte=TEXTE_EFFACE)
    return db.execute(requete.execution_options(synchronize_session=False)).rowcount or 0


def _details(bilan: BilanTextes, compteur: Counter, **en_plus) -> dict:
    return {"mode": bilan.mode, "duree_configuree_mois": bilan.duree_configuree_mois, "avant_le": bilan.limite.date().isoformat(),
            **{c: compteur.get(c, 0) for c in CATEGORIES}, **en_plus}


def purger_textes(db: Session, mode: str = MODE_SIMULATION, maintenant: datetime | None = None) -> BilanTextes:
    if mode not in MODES:
        raise ValueError(f"mode inconnu : {mode}")
    maintenant = (maintenant or datetime.now(UTC)).astimezone(UTC)
    duree = retention_mois_affichee(db)
    limite = ajouter_mois(maintenant, -duree)
    bilan = BilanTextes(mode=mode, maintenant=maintenant, duree_configuree_mois=duree, limite=limite)

    echus: dict[uuid.UUID, dict[str, list[uuid.UUID]]] = defaultdict(lambda: defaultdict(list))
    for categorie in CATEGORIES:
        for identifiant, organisation_id in _echus(db, categorie, limite).all():
            echus[organisation_id][categorie].append(identifiant)
            bilan.par_organisation[organisation_id][categorie] += 1

    if mode == MODE_SIMULATION:
        for organisation_id, compteur in bilan.par_organisation.items():
            journal.journaliser(db, action=journal.TEXTES_PURGE_SIMULEE, acteur=None, role_si_absent=journal.ROLE_SYSTEME,
                                cible_type="organisation", cible_id=organisation_id, organisation_id=organisation_id,
                                details=_details(bilan, compteur))
        db.commit()
        return bilan

    for organisation_id, categories in echus.items():
        try:
            for categorie, ids in categories.items():
                for debut in range(0, len(ids), TAILLE_LOT):
                    lot = ids[debut:debut + TAILLE_LOT]
                    n = _effacer(db, categorie, lot)
                    journal.journaliser(db, action=journal.TEXTES_EFFACES, acteur=None, role_si_absent=journal.ROLE_SYSTEME,
                                        cible_type="organisation", cible_id=organisation_id, organisation_id=organisation_id,
                                        details=_details(bilan, Counter({categorie: n}), categorie=categorie))
                    db.commit()
                    bilan.effaces[categorie] += n
        except Exception as erreur:  # noqa: BLE001 — une organisation en échec n'empêche pas les suivantes
            db.rollback()
            bilan.organisations_en_echec.append(organisation_id)
            journal_technique.error("Purge des textes : échec pour une organisation (%s)", type(erreur).__name__)
    return bilan


def executer_purge_textes_planifiee() -> None:
    """Tâche planifiée « purge_textes » : même réglage PURGE_MODE que la purge des coordonnées."""
    from app.core.config import settings
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        purger_textes(db, mode=settings.PURGE_MODE)
    finally:
        db.close()
