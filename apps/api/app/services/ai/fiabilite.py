"""
IA-08 — fiabilité mesurée de l'analyse du sentiment, et ce qu'elle autorise à afficher.

Cible fixée par la MOA (décembre 2026) : au moins 75 % de sentiments corrects, mesurés sur au moins 100 VRAIS avis annotés à la
main par deux personnes (evaluation/analyse_avis/README.md). Tant que cette mesure n'existe pas, ou qu'elle est sous la cible,
les résultats de l'analyse sont présentés comme « indicatifs ». Le jeu synthétique (204 avis inventés) mesure la robustesse du
moteur mais ne vaut jamais validation : il a été écrit et étiqueté par une seule source.

La mesure officielle est un petit fichier JSON écrit par `python -m evaluation.analyse_avis.evaluer --consigner` : uniquement des
nombres agrégés (aucun texte d'avis), il peut être versé dans le dépôt et déployé avec l'API.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

CIBLE_SENTIMENT = 0.75
AVIS_MINIMUM = 100
SOURCE_REELS = "reels"
SOURCE_SYNTHETIQUE = "synthetique"
FICHIER_MESURE = Path(__file__).resolve().parents[3] / "evaluation" / "analyse_avis" / "mesure_officielle.json"

STATUT_FIABLE = "fiable"
STATUT_INDICATIF = "indicatif"


@dataclass(frozen=True)
class Fiabilite:
    statut: str                         # « fiable » ou « indicatif »
    raison: str                         # phrase affichable, en français
    cible: float = CIBLE_SENTIMENT
    exactitude_sentiment: Optional[float] = None
    avis: Optional[int] = None
    source: Optional[str] = None
    date: Optional[str] = None

    def en_dict(self) -> dict:
        return asdict(self)


def evaluer_fiabilite(mesure: Optional[dict]) -> Fiabilite:
    """Statut d'affichage à partir d'une mesure consignée (ou de son absence)."""
    if not mesure:
        return Fiabilite(STATUT_INDICATIF, "La fiabilité de l'analyse n'a pas encore été mesurée sur de vrais avis annotés.")
    try:
        exactitude, avis = float(mesure["exactitude_sentiment"]), int(mesure["avis"])
        source, date = str(mesure.get("source", "")), mesure.get("date")
    except (KeyError, TypeError, ValueError):
        logger.warning("Mesure de fiabilité illisible : résultats présentés comme indicatifs")
        return Fiabilite(STATUT_INDICATIF, "La mesure de fiabilité est illisible.")
    base = dict(exactitude_sentiment=exactitude, avis=avis, source=source, date=date)
    if source != SOURCE_REELS:
        return Fiabilite(STATUT_INDICATIF, "La fiabilité n'a été mesurée que sur des avis de test, pas encore sur de vrais avis.", **base)
    if avis < AVIS_MINIMUM:
        return Fiabilite(STATUT_INDICATIF, f"La fiabilité a été mesurée sur {avis} vrais avis : il en faut au moins {AVIS_MINIMUM}.", **base)
    pct, cible = round(exactitude * 100), round(CIBLE_SENTIMENT * 100)
    if exactitude < CIBLE_SENTIMENT:
        return Fiabilite(STATUT_INDICATIF, f"Le ton est juste dans {pct} % des cas mesurés, sous la cible de {cible} %.", **base)
    return Fiabilite(STATUT_FIABLE, f"Le ton est juste dans {pct} % des cas, sur {avis} vrais avis annotés (cible : {cible} %).", **base)


def lire_fiabilite(fichier: Path = FICHIER_MESURE) -> Fiabilite:
    try:
        mesure = json.loads(fichier.read_text(encoding="utf8"))
    except FileNotFoundError:
        mesure = None
    except (OSError, ValueError):
        logger.warning("Mesure de fiabilité illisible (%s)", fichier.name)
        mesure = {"illisible": True}
    return evaluer_fiabilite(mesure)
