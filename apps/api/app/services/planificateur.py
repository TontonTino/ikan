"""
Tâches planifiées de l'API (APScheduler, dans le processus de l'API) : déclarées UNE fois ici, planifiées au démarrage par
`planifier_taches` (app/main.py → on_startup).

Chaque tâche est planifiée indépendamment : l'échec de l'une (import impossible, déclencheur invalide) est journalisé en
ERROR avec son identifiant, trace comprise, et n'empêche jamais les autres d'être planifiées. Les échecs d'EXÉCUTION d'une
tâche sont journalisés par APScheduler lui-même (journal « apscheduler.executors.default », niveau ERROR, avec la trace),
désormais dans le format commun (app/core/journaux.py).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

journal = logging.getLogger("ikan.planificateur")


class Planificateur(Protocol):
    running: bool

    def add_job(self, func: Callable[..., Any], trigger: Any, id: str, **options: Any) -> Any: ...

    def start(self) -> None: ...


@dataclass(frozen=True)
class TachePlanifiee:
    """`charger` renvoie (fonction, déclencheur) ; l'import se fait à ce moment-là, pour qu'un échec soit attribué à la tâche."""

    identifiant: str
    description: str
    charger: Callable[[], tuple[Callable[..., Any], Any]]
    options: dict[str, Any] = field(default_factory=lambda: {"replace_existing": True})


def _purge_coordonnees() -> tuple[Callable[..., Any], Any]:
    from apscheduler.triggers.cron import CronTrigger

    from app.services.purge_coordonnees import executer_purge_planifiee

    return executer_purge_planifiee, CronTrigger(hour=2, minute=0)


def _purge_textes() -> tuple[Callable[..., Any], Any]:
    from apscheduler.triggers.cron import CronTrigger

    from app.services.purge_textes import executer_purge_textes_planifiee

    return executer_purge_textes_planifiee, CronTrigger(hour=2, minute=30)


def _degradation_paiement_echoue() -> tuple[Callable[..., Any], Any]:
    from apscheduler.triggers.cron import CronTrigger

    from app.services.stripe_downgrade_job import degrader_organisations_en_echec_de_paiement

    return degrader_organisations_en_echec_de_paiement, CronTrigger(hour=3, minute=0)


def _alertes_quota() -> tuple[Callable[..., Any], Any]:
    from apscheduler.triggers.cron import CronTrigger

    from app.services.quota_alert_job import envoyer_alertes_quota

    return envoyer_alertes_quota, CronTrigger(hour=4, minute=0)


def _echeances_forfaits() -> tuple[Callable[..., Any], Any]:
    from apscheduler.triggers.cron import CronTrigger

    from app.services.facturation_manuelle import executer_echeances_planifiees

    return executer_echeances_planifiees, CronTrigger(hour=5, minute=0)


def _syntheses_hebdo() -> tuple[Callable[..., Any], Any]:
    from apscheduler.triggers.cron import CronTrigger

    from app.services.synthese_hebdo import executer_syntheses_planifiees

    # 7 h : envoi ; 10 h : nouvel essai pour les envois échoués (les envois réussis ne repartent jamais, voir synthese_hebdo.py).
    return executer_syntheses_planifiees, CronTrigger(day_of_week="mon", hour="7,10", minute=0)


def _reprise_analyses_ia() -> tuple[Callable[..., Any], Any]:
    from apscheduler.triggers.interval import IntervalTrigger

    from app.services.ai.reprise_analyse import INTERVALLE_JOB_MINUTES, reprendre_analyses

    return reprendre_analyses, IntervalTrigger(minutes=INTERVALLE_JOB_MINUTES)


TACHES: tuple[TachePlanifiee, ...] = (
    # Promesse faite au client (« conservé N mois ») : simulation par défaut, effacement si PURGE_MODE=reelle.
    TachePlanifiee("purge_coordonnees", "purge des coordonnées échues des demandes de contact, tous les jours à 2 h (UTC)",
                   _purge_coordonnees, {"replace_existing": True, "max_instances": 1, "coalesce": True}),
    # SD-06 : textes libres échus (avis, suggestions, mode Équipe) effacés, chiffres conservés ; même réglage PURGE_MODE.
    TachePlanifiee("purge_textes", "effacement des textes libres échus, chiffres conservés, tous les jours à 2 h 30 (UTC)",
                   _purge_textes, {"replace_existing": True, "max_instances": 1, "coalesce": True}),
    TachePlanifiee(
        "degradation_paiement_echoue", "dégradation des forfaits en échec de paiement, tous les jours à 3 h (UTC)", _degradation_paiement_echoue
    ),
    TachePlanifiee("alertes_quota", "alertes de quota par e-mail, tous les jours à 4 h (UTC)", _alertes_quota),
    # Facturation manuelle : rappels d'échéance (J-15, J-3) et retour au forfait Gratuit après 7 jours de grâce.
    TachePlanifiee("echeances_forfaits", "échéances des forfaits payés à la main, tous les jours à 5 h (UTC)", _echeances_forfaits,
                   {"replace_existing": True, "max_instances": 1, "coalesce": True}),
    # IA-07 : synthèse de la semaine écoulée (chef d'agence : son agence ; CX Manager : le réseau).
    TachePlanifiee("syntheses_hebdo", "synthèses hebdomadaires par e-mail, le lundi à 7 h (UTC), nouvel essai à 10 h",
                   _syntheses_hebdo, {"replace_existing": True, "max_instances": 1, "coalesce": True}),
    # IA-01 : une seule exécution à la fois ; les passages manqués sont regroupés en un seul.
    TachePlanifiee(
        "reprise_analyses_ia",
        "reprise des analyses IA en échec, à intervalle régulier",
        _reprise_analyses_ia,
        {"replace_existing": True, "max_instances": 1, "coalesce": True},
    ),
)


def planifier_taches(planificateur: Planificateur, taches: Sequence[TachePlanifiee] = TACHES) -> list[str]:
    """Planifie chaque tâche puis démarre le planificateur. Renvoie les identifiants des tâches effectivement planifiées."""
    planifiees: list[str] = []
    for tache in taches:
        try:
            fonction, declencheur = tache.charger()
            planificateur.add_job(fonction, declencheur, id=tache.identifiant, **tache.options)
        except Exception:  # noqa: BLE001 — journalisé avec la trace ; une tâche cassée ne doit pas empêcher les autres
            journal.exception("Planification impossible de la tâche « %s » (%s) : elle ne s'exécutera pas.", tache.identifiant, tache.description)
            continue
        planifiees.append(tache.identifiant)
        journal.info("Tâche « %s » planifiée : %s.", tache.identifiant, tache.description)

    if not planificateur.running:
        try:
            planificateur.start()
        except Exception:  # noqa: BLE001 — journalisé avec la trace ; l'API reste disponible sans ses tâches de fond
            journal.exception("Démarrage du planificateur impossible : aucune tâche planifiée ne s'exécutera.")
            return planifiees
    journal.info("Planificateur démarré : %d tâche(s) sur %d planifiée(s).", len(planifiees), len(taches))
    return planifiees
