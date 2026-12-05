"""Mémoire conversationnelle (best-effort : une panne ne fait jamais échouer la question)."""
from __future__ import annotations

import logging
import re
import uuid
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.agent import (
    conversation_manager,
)
from app.models.conversation import Conversation, ConversationTurn

logger = logging.getLogger(__name__)


logger = logging.getLogger(__name__)


def _charger_memoire(
    db: Session,
    conversation_id: Optional[uuid.UUID],
    utilisateur_id: Optional[uuid.UUID],
    agence_id: Optional[uuid.UUID],
) -> tuple[Optional[Conversation], list[ConversationTurn]]:
    """
    Charge (ou crée) la conversation et ses derniers tours — best-effort :
    toute exception est capturée ici, journalisée en WARNING, et le Q&A
    continue en mode dégradé (conversation=None, aucun historique).
    """
    try:
        conversation = conversation_manager.get_or_create_conversation(
            db, conversation_id, utilisateur_id, agence_id
        )
        turns = conversation_manager.get_recent_turns(db, conversation.id)
        return conversation, turns
    except Exception:
        logger.warning(
            "ConversationManager indisponible (chargement) — Q&A en mode "
            "dégradé, sans mémoire conversationnelle.",
            exc_info=True,
        )
        try:
            db.rollback()
        except Exception:
            pass
        return None, []


def _finaliser_tour(
    db: Session,
    conversation: Optional[Conversation],
    conversation_id_effectif: uuid.UUID,
    question: str,
    intention: str,
    reponse: str,
    donnees: Any,
    agence_id: Optional[uuid.UUID],
    jours: int,
    tronquee: bool = False,
    avertissements: Optional[list[str]] = None,
    perimetre_texte: Optional[str] = None,
) -> dict[str, Any]:
    """
    Persiste le tour courant (best-effort — voir _charger_memoire) et
    construit le résultat final avec conversation_id. `tronquee`, `avertissements` et `perimetre` sont des
    champs additifs du contrat (le dashboard historique les ignore).
    """
    if conversation is not None:
        try:
            conversation_manager.save_turn(db, conversation.id, question, intention, reponse, donnees)
            conversation_manager.update_contexte_actif(db, conversation, intention, donnees, agence_id, jours)
        except Exception:
            logger.warning(
                "ConversationManager indisponible (sauvegarde) — ce tour "
                "n'a pas été mémorisé.",
                exc_info=True,
            )
            try:
                db.rollback()
            except Exception:
                pass

    return {
        "intention": intention,
        "reponse": reponse,
        "donnees": donnees,
        "conversation_id": conversation_id_effectif,
        "tronquee": tronquee,
        "avertissements": avertissements or [],
        "perimetre": perimetre_texte,
    }


_PATTERNS_SUJET_ACTIF = [
    r"\bça\b", r"\bca\b", r"\bcela\b", r"\bceci\b",
    r"\bce probl[eè]me\b", r"\ble probl[eè]me\b",
]


_PATTERNS_AGENCE = [
    r"\bl'agence\b", r"\bl agence\b", r"\bcette agence\b", r"\bl[aà]-bas\b",
]


def _resoudre_references(question: str, contexte: dict) -> str:
    """
    Remplace les références pronominales par leur référent dans le contexte
    actif, pour améliorer la classification.
    Exemple : "Et ça ?" + contexte.sujet_actif="accueil"
              → "Et accueil ?"

    Substitution DIRECTE (le motif est remplacé tel quel par la valeur du
    contexte, pas de reformulation grammaticale — voir note dans le rapport
    de Phase 2 pour la divergence avec l'exemple illustratif de la spec).
    Recherche insensible à la casse. Si aucun référent n'est disponible pour
    un motif donné, ce motif n'est pas remplacé ; "ces clients"/"les clients"
    sont volontairement laissés tels quels (neutres, pas de référent unique).
    Si rien n'a de référent, retourne la question inchangée.
    """
    resultat = question

    sujet_actif = contexte.get("sujet_actif")
    if sujet_actif:
        for pattern in _PATTERNS_SUJET_ACTIF:
            resultat = re.sub(pattern, sujet_actif, resultat, flags=re.IGNORECASE)

    agence_nom = contexte.get("agence_nom")
    if agence_nom:
        for pattern in _PATTERNS_AGENCE:
            resultat = re.sub(pattern, agence_nom, resultat, flags=re.IGNORECASE)

    return resultat
