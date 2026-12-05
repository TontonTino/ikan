"""
Service de Question/Réponse pour les managers. CONVERTI depuis le prototype :
mock_store remplacé par de vraies requêtes SQLAlchemy (app.agent.queries),
chaque fonction reçoit désormais une session `db` explicite.

Flux strict (conservé du prototype) :
  1. classifier_intention() détermine l'intention SANS jamais passer par le LLM.
  2. La fonction de requête correspondante va chercher les données en base.
  3. Un prompt Groq est construit avec UNIQUEMENT ces données réelles.
  4. Si l'intention est "autre", on répond avec un message fixe SANS
     appeler le LLM du tout.

MÉMOIRE CONVERSATIONNELLE (voir app.agent.conversation_manager) :
  - Chaque appel charge/crée une Conversation et ses derniers tours, puis
    construit l'historique de messages envoyé au LLM.
  - Chaque appel persiste le tour courant et met à jour le contexte actif
    de la conversation.
  - RÈGLE : la mémoire est TOUJOURS best-effort. Toute panne côté
    ConversationManager (DB indisponible, etc.) est capturée, journalisée
    en WARNING, et le Q&A continue en mode dégradé (stateless) — jamais
    d'échec de la question à cause de la mémoire.

ORGANISATION DU PAQUET (découpage de l'ancien qa_service.py, comportement inchangé) :
  repondre.py    point d'entrée repondre_question : intention → périmètre → données → génération → tour enregistré
  generation.py  génération contrôlée (prompt, appel au modèle, contrôles des chiffres, relance de correction)
  veille.py      veille réseaux sociaux (chiffres du code, synthèse qualitative du modèle sous contrôle)
  memoire.py     mémoire conversationnelle best-effort
  contexte.py    période, agences, secteur, agrégats
  proactif.py    analyse proactive à l'ouverture de l'assistant
  prompts.py     consignes système et marqueurs de fiabilité
  messages.py    messages fixes (refus, périmètre, données indisponibles)

Ce module reste la seule porte d'entrée : appelants et tests continuent d'écrire `qa_service.repondre_question`,
`qa_service.queries.…` ou `qa_service.llm_provider.…` (mêmes objets module, donc les remplacements en test portent
partout). Les loggers des sous-modules sont des enfants de « app.agent.qa_service ».
"""
import logging

from app.agent import queries
from app.agent.qa_service.contexte import _jours_pour_classement
from app.agent.qa_service.proactif import generer_resume_proactif
from app.agent.qa_service.repondre import repondre_question
from app.agent.qa_service.veille import (
    _VEILLE_PROMPT_MAX_CHARS, MENTION_SOURCE_VEILLE, _libelle_theme, _nombres_non_autorises, _prompt_veille,
    _resume_chiffre_veille, _textes_envoyes_au_llm,
)
from app.providers import llm_provider
from app.providers.llm_provider import LLMProviderError

logger = logging.getLogger(__name__)

__all__ = [
    "repondre_question", "generer_resume_proactif",
    # Modules partagés : les tests y remplacent des fonctions (queries.…, llm_provider.generate_text).
    "queries", "llm_provider", "LLMProviderError", "logger",
    # Détails internes utilisés directement par les tests unitaires.
    "_jours_pour_classement", "_VEILLE_PROMPT_MAX_CHARS", "MENTION_SOURCE_VEILLE", "_libelle_theme",
    "_nombres_non_autorises", "_prompt_veille", "_resume_chiffre_veille", "_textes_envoyes_au_llm",
]
