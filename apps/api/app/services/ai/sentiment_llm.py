"""Mode d'analyse « hybride » (AD-05) : les règles d'abord, un modèle de langage pour les seuls avis douteux.

Choisi par l'administrateur (Paramètres système, `mode_ia`) et lu à CHAQUE analyse : un changement s'applique au prochain avis.

- Mode « deterministique » (défaut) : le sentiment vient du lexique (sentiment.py), aucun texte ne quitte le serveur.
- Mode « hybride » : le lexique décide, sauf pour un avis DOUTEUX, relu par le modèle Groq configuré (GROQ_MODEL) :
  - sentiment ambigu (score du lexique proche du neutre) sur un commentaire assez long pour être lu ;
  - désaccord entre la note et le texte (note haute et texte négatif, note basse et texte positif).

Garanties :
- le texte envoyé est tronqué et passé par `masquer_contacts` (téléphones et e-mails remplacés) ; ni nom, ni agence, ni organisation ;
- une seule tentative, délai court ; toute erreur (clé absente, réseau, réponse illisible) → le résultat des règles est gardé ;
- la note, la catégorie, la criticité et les recommandations restent calculées par les règles à partir du sentiment retenu ;
- rien n'est écrit dans les journaux à part le type d'erreur (jamais le texte, jamais la réponse du modèle).
"""
from __future__ import annotations

import json
import logging
import re
from typing import Optional

import requests

from app.core.config import settings
from app.utils.masquage import masquer_contacts

logger = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
DELAI_S = 8
LONGUEUR_MAX = 1000
LONGUEUR_MIN = 12          # en dessous, trop court pour qu'une relecture apporte quelque chose
MARGE_NEUTRE = 0.15        # score du lexique dans [0,5 − marge ; 0,5 + marge] → ambigu

MODE_DETERMINISTE = "deterministique"
MODE_HYBRIDE = "hybride"

# Score enregistré quand le modèle tranche (même échelle que le lexique : 0 négatif, 0,5 neutre, 1 positif).
SCORES = {"positive": 0.8, "neutral": 0.5, "negative": 0.2}
_LIBELLES = {"positif": "positive", "neutre": "neutral", "negatif": "negative", "négatif": "negative"}

CONSIGNE = (
    "Tu classes le sentiment d'un avis client laissé en agence (Burkina Faso, français courant, parfois approximatif). "
    "Réponds UNIQUEMENT par un objet JSON sur une ligne : {\"sentiment\": \"positif\"} ou \"neutre\" ou \"negatif\". "
    "Juge le texte lui-même : l'ironie et les plaintes polies sont négatives ; un simple constat sans jugement est neutre."
)


def avis_douteux(texte: str, note: Optional[int], sentiment: str, score: Optional[float]) -> bool:
    """Vrai si les règles hésitent ou contredisent la note : seul cas où le mode hybride consulte le modèle."""
    if not texte or len(texte.strip()) < LONGUEUR_MIN:
        return False
    if note is not None and ((note >= 4 and sentiment == "negative") or (note <= 2 and sentiment == "positive")):
        return True
    return score is not None and abs(float(score) - 0.5) <= MARGE_NEUTRE


def _lire_reponse(contenu: str) -> Optional[str]:
    trouve = re.search(r"\{.*?\}", contenu or "", re.S)
    if not trouve:
        return None
    try:
        valeur = str(json.loads(trouve.group(0)).get("sentiment", "")).strip().lower()
    except (ValueError, AttributeError):
        return None
    return _LIBELLES.get(valeur)


def sentiment_par_modele(texte: str, note: Optional[int]) -> Optional[str]:
    """« positive » / « neutral » / « negative », ou None (pas de clé, erreur, réponse illisible) : l'appelant garde les règles."""
    if not settings.GROQ_API_KEY:
        return None
    extrait = masquer_contacts(texte.strip())[:LONGUEUR_MAX]
    message = (f"Note donnée : {note}/5.\n" if note is not None else "") + f"Avis : {extrait}"
    charge = {
        "model": settings.GROQ_MODEL,
        "temperature": 0,
        "max_tokens": 300,
        "messages": [{"role": "system", "content": CONSIGNE}, {"role": "user", "content": message}],
    }
    effort = (settings.GROQ_REASONING_EFFORT or "").strip().lower()
    if effort and "gpt-oss" in settings.GROQ_MODEL.lower():
        charge["reasoning_effort"] = effort
    try:
        reponse = requests.post(
            GROQ_URL, json=charge, timeout=DELAI_S,
            headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}", "Content-Type": "application/json"},
        )
        reponse.raise_for_status()
        contenu = reponse.json()["choices"][0]["message"].get("content") or ""
    except Exception as exc:   # réseau, HTTP, JSON : jamais bloquant
        logger.warning("Mode hybride : modèle indisponible (%s), règles conservées", type(exc).__name__)
        return None
    resultat = _lire_reponse(contenu)
    if resultat is None:
        logger.warning("Mode hybride : réponse du modèle illisible, règles conservées")
    return resultat
