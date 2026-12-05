"""Contexte d'une question : période, agences et secteur de l'organisation, agrégats des avis."""
from __future__ import annotations

import logging
import re
import uuid
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.agent import (
    queries,
)
from app.agent.intent_classifier import (
    _strip_accents,
)

logger = logging.getLogger(__name__)


logger = logging.getLogger(__name__)


def _jours_pour_classement(question: str, jours: int) -> int:
    """
    Période d'un classement d'agences. Un classement sur quelques jours est trop
    bruité : par défaut au moins 30 jours ; la question peut préciser
    (« cette semaine » = 7, « ce trimestre » = 90, « cette année » = 365, « ce mois » = 30).
    """
    q = _strip_accents(question.lower())
    if "aujourd'hui" in q or "aujourd hui" in q or "hier" in q:
        return 1
    if "semaine" in q:
        return 7
    if "trimestre" in q:
        return 90
    if re.search(r"\b(annee|an)\b", q):
        return 365
    if "mois" in q:
        return 30
    return max(jours, 30)


def _resume_agregats(feedbacks: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(feedbacks)
    critiques = sum(1 for f in feedbacks if f["criticite"] == "critique")
    elevees = sum(1 for f in feedbacks if f["criticite"] == "elevee")

    par_theme: dict[str, int] = {}
    sentiment_par_theme: dict[str, list[float]] = {}
    for f in feedbacks:
        theme = f["theme_principal"]
        par_theme[theme] = par_theme.get(theme, 0) + 1
        sentiment_par_theme.setdefault(theme, []).append(f["sentiment_score"])
    top_themes = sorted(par_theme.items(), key=lambda item: item[1], reverse=True)[:3]

    moyennes_theme = {
        theme: sum(scores) / len(scores) for theme, scores in sentiment_par_theme.items()
    }
    theme_plus_negatif = min(moyennes_theme.items(), key=lambda x: x[1]) if moyennes_theme else None

    return {
        "total": total,
        "critiques": critiques,
        "elevees": elevees,
        "top_themes": [{"theme": theme, "count": count} for theme, count in top_themes],
        "theme_sentiment_le_plus_negatif": (
            {"theme": theme_plus_negatif[0], "sentiment_moyen": round(theme_plus_negatif[1], 3)}
            if theme_plus_negatif else None
        ),
    }


def _agences_organisation(db: Session, organisation_id: uuid.UUID) -> list[dict[str, Any]]:
    """Agences de l'organisation de l'appelant (jamais d'une autre) ; liste vide si la lecture échoue."""
    try:
        return queries.lister_agences_organisation(db, organisation_id)
    except Exception:
        logger.warning("Lecture des agences de l'organisation impossible — détection d'agence nommée ignorée.", exc_info=True)
        return []


def _secteur_organisation(db: Session, organisation_id: uuid.UUID) -> Optional[str]:
    try:
        return queries.get_secteur_organisation(db, organisation_id)
    except Exception:
        logger.warning("Lecture du secteur de l'organisation impossible — aucun contexte sectoriel utilisé.", exc_info=True)
        return None
