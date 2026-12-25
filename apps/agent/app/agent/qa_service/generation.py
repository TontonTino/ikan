"""Génération contrôlée : prompt, appel au modèle, contrôles des chiffres et relance de correction."""
from __future__ import annotations

import json
import logging
from typing import Any, Callable, Optional

import requests

from app.agent import (
    calculs,
    coherence,
    secteur,
    verification,
)
from app.agent.minimisation import pour_llm
from app.config.settings import settings
from app.models.enums import UserRole
from app.providers import llm_provider
from app.providers.llm_provider import LLMEmptyResponseError, LLMProviderError

logger = logging.getLogger(__name__)

from app.agent.qa_service.messages import _SEUIL_VOLUME_RECO
from app.agent.qa_service.prompts import (
    _CONSIGNE_CORRECTION_NOMBRES,
    MARQUEUR_AFFIRMATIONS_NON_VERIFIEES,
    MARQUEUR_SUGGESTIONS_RETIREES,
    MARQUEUR_TRONQUEE,
    MARQUEUR_VALEURS_NON_VERIFIEES,
    MARQUEUR_VALEURS_NON_VERIFIEES_PLURIEL,
)

logger = logging.getLogger(__name__)


def _calculs_pour(intention: str, donnees: Any) -> Optional[dict[str, Any]]:
    """Calculs déterministes transmis au LLM (champ `calculs_verifies`) pour les intentions qui en ont besoin."""
    if intention == "alertes_critiques" and isinstance(donnees, list):
        return calculs.alertes(donnees)
    if intention == "statistiques_theme" and isinstance(donnees, dict):
        return calculs.repartition_themes(donnees.get("par_theme", {}))
    if intention == "resume_periode" and isinstance(donnees, dict):
        return calculs.resume_periode(donnees)
    if intention == "evolution_satisfaction" and isinstance(donnees, list):
        return calculs.evolution(donnees)
    return None


def _json_prompt(donnees: Any, calculs_verifies: Optional[dict[str, Any]] = None) -> str:
    """JSON des données du prompt (toujours filtré par pour_llm), avec les calculs vérifiés si fournis."""
    nettoyees = pour_llm(donnees)
    if calculs_verifies is None:
        payload = nettoyees
    elif isinstance(nettoyees, dict):
        payload = {**nettoyees, "calculs_verifies": calculs_verifies}
    else:
        payload = {"donnees": nettoyees, "calculs_verifies": calculs_verifies}
    return json.dumps(pour_llm(payload), ensure_ascii=False)


def _perimetre_texte(
    role: Optional[UserRole], agence_nom: Optional[str], nommee_par_question: bool, plusieurs_citees: bool = False
) -> str:
    if role == UserRole.AGENCY_MANAGER:
        cible = f"« {agence_nom} »" if agence_nom else "de son agence"
        return (
            f"Périmètre des données : uniquement l'agence {cible}. Le manager n'a pas accès aux autres agences : "
            "ne compare pas son agence à d'autres et ne prétends pas connaître le reste du réseau."
        )
    if agence_nom:
        origine = "car la question la nomme" if nommee_par_question else "sélectionnée par le manager"
        return f"Périmètre des données : uniquement l'agence « {agence_nom} », {origine}."
    if plusieurs_citees:
        return (
            "Périmètre des données : toutes les agences de l'organisation (la question en cite plusieurs : "
            "mets en avant celles qui sont citées, sans exclure les autres du classement)."
        )
    return "Périmètre des données : toutes les agences de l'organisation."


def _avec_perimetre(reponse: str, role: Optional[UserRole], agence_nom: Optional[str]) -> str:
    """
    Quand la réponse porte sur UNE agence alors que le manager peut en voir plusieurs (CX Manager qui nomme ou
    sélectionne une agence), le périmètre est rappelé en tête, de façon déterministe : le lecteur ne doit jamais
    avoir à deviner de quelle agence parlent les chiffres. Un responsable d'agence n'a qu'une agence : rien à préciser.
    """
    if agence_nom and role != UserRole.AGENCY_MANAGER:
        return f"Périmètre : agence « {agence_nom} ».\n\n{reponse}"
    return reponse


def _prompt_systeme(base: str, secteur_code: Optional[str], perimetre: str) -> str:
    """Prompt système + périmètre réel + consigne sectorielle (seulement si le secteur est connu en base)."""
    parties = [base.rstrip(), "", perimetre]
    consigne = secteur.consigne_secteur(secteur_code)
    if consigne:
        parties.append(consigne)
    return "\n".join(parties) + "\n"


def _textes_des_messages(messages: list[dict]) -> str:
    """Contenu des messages hors prompt système : tout ce que le LLM a le droit de citer (données, historique)."""
    return "\n".join(str(m.get("content", "")) for m in messages if m.get("role") != "system")


def _controles(texte: str, autorises: set[str], source_texte: str, justification_requise: bool) -> dict[str, list[str]]:
    """Problèmes détectables mécaniquement dans une réponse (voir app.agent.verification et app.agent.coherence)."""
    problemes: dict[str, list[str]] = {}
    inconnus = verification.nombres_non_justifies(texte, autorises)
    if inconnus:
        problemes["nombres"] = inconnus
    proportions = coherence.incoherences_proportions(texte)
    if proportions:
        problemes["proportions"] = proportions
    capacites = coherence.capacites_inventees(texte, source_texte)
    if capacites:
        problemes["capacites"] = capacites
    if justification_requise:
        sans_justification = coherence.recommandations_sans_justification(texte, source_texte)
        if sans_justification:
            problemes["justification"] = sans_justification
    return problemes


def _consigne_de_correction(problemes: dict[str, list[str]]) -> str:
    lignes = ["Corrige ta réponse précédente. Problèmes détectés :"]
    if "nombres" in problemes:
        lignes.append("- " + _CONSIGNE_CORRECTION_NOMBRES.format(nombres=", ".join(problemes["nombres"])))
    if "proportions" in problemes:
        lignes.append(
            "- Formulations de proportion contredites par les chiffres : " + " ; ".join(problemes["proportions"])
            + ". Reprends la formulation du champ `formulation` fourni, ou cite seulement les chiffres."
        )
    if "capacites" in problemes:
        lignes.append(
            "- Éléments absents des données (équipe, effectif, dispositif) : " + ", ".join(problemes["capacites"])
            + ". Retire-les : propose une orientation, pas un dispositif."
        )
    if "justification" in problemes:
        lignes.append(
            "- Actions sans justification ancrée dans les données : " + " ; ".join(problemes["justification"])
            + ". Termine chaque action par « fondée sur : » suivi d'un élément précis des données (agence, thème, "
            "nombre d'occurrences, alerte), ou retire-la."
        )
    lignes.append("Ne rajoute aucune valeur absente des données.")
    return "\n".join(lignes)


AVERTISSEMENT_MODE_REDUIT = "mode_reduit"


def _generer(
    system_prompt: str,
    user_prompt: str,
    messages: list[dict],
    max_tokens: int,
    sources: tuple[Any, ...] = (),
    justification_requise: bool = False,
    repli: Optional[Callable[[], str]] = None,
) -> tuple[str, bool, list[str]]:
    """
    Génère une réponse fiable : (texte, tronquee, avertissements).

    - Sortie vide (même après le nouvel essai du provider) → LLMEmptyResponseError : jamais une réponse vide.
    - Sortie tronquée → texte conservé, marqueur explicite ajouté, `tronquee=True`.
    - Contrôles mécaniques (nombres absents des données, proportion contredite par ses chiffres, équipe/effectif/
      dispositif absents des données, action sans « fondée sur » ancré) → UNE relance de correction groupée.
      Ce qui subsiste est SIGNALÉ dans le texte et dans `avertissements` — jamais caché ; seules les suggestions
      sans aucune justification ancrée sont retirées (avec mention), car une suggestion « prioritaire » doit
      reposer sur un constat. Ces contrôles ne garantissent pas la véracité de toutes les phrases.
    """
    budget = max(max_tokens, settings.LLM_MAX_TOKENS_REPONSE)
    try:
        texte = llm_provider.generate_text(system_prompt, user_prompt, messages_history=messages, max_tokens=budget)
        if not str(texte).strip():
            raise LLMEmptyResponseError("Le LLM n'a renvoyé aucun texte, même après un nouvel essai.")
    except (LLMProviderError, requests.RequestException) as exc:
        # Indépendance vis-à-vis du fournisseur : avec un repli (mode réduit, app/agent/mode_reduit.py), YAM répond avec les
        # chiffres calculés par le code au lieu d'une erreur. Sans repli, l'erreur remonte comme avant.
        if repli is None:
            raise
        logger.warning("Mode réduit : modèle de langage indisponible (%s), réponse rédigée par le code.", type(exc).__name__)
        return repli(), False, [AVERTISSEMENT_MODE_REDUIT]
    tronquee = bool(getattr(texte, "tronquee", False))

    historique = _textes_des_messages(messages)
    autorises = verification.nombres_autorises(historique, *sources)
    source_texte = historique + "\n" + str(sources)
    problemes = _controles(str(texte), autorises, source_texte, justification_requise)
    if problemes and not tronquee:
        correction = _consigne_de_correction(problemes)
        messages_correction = messages + [
            {"role": "assistant", "content": str(texte)},
            {"role": "user", "content": correction},
        ]
        logger.warning("Contrôles de cohérence échoués (%s) — relance de correction.", ", ".join(problemes))
        try:
            nouveau = llm_provider.generate_text(
                system_prompt, correction, messages_history=messages_correction, max_tokens=budget
            )
        except (LLMProviderError, requests.RequestException):
            # Panne pendant la correction : la première réponse est gardée, ses problèmes restent SIGNALÉS ci-dessous.
            logger.warning("Relance de correction impossible (modèle indisponible) : première réponse conservée et signalée.")
            nouveau = ""
        if str(nouveau).strip():
            texte = nouveau
            tronquee = bool(getattr(nouveau, "tronquee", False))
            problemes = _controles(str(texte), autorises, source_texte, justification_requise)

    avertissements: list[str] = []
    resultat = str(texte)
    if "justification" in problemes:
        resultat = coherence.retirer_lignes(resultat, problemes["justification"]).rstrip()
        avertissements.append("suggestions_non_justifiees_retirees")
        resultat += MARQUEUR_SUGGESTIONS_RETIREES
    if "nombres" in problemes:
        avertissements.append("valeurs_non_verifiees: " + ", ".join(problemes["nombres"]))
        marqueur = (
            MARQUEUR_VALEURS_NON_VERIFIEES if len(problemes["nombres"]) == 1 else MARQUEUR_VALEURS_NON_VERIFIEES_PLURIEL
        )
        resultat += marqueur.format(nombres=" ; ".join(problemes["nombres"]))
    autres = [f"proportion : {p}" for p in problemes.get("proportions", [])]
    autres += [f"élément absent des données : {c}" for c in problemes.get("capacites", [])]
    if autres:
        avertissements += [("proportion_incoherente" if a.startswith("proportion") else "capacite_non_demontree") for a in autres]
        details = " ; ".join(a[:160] for a in autres)
        resultat += MARQUEUR_AFFIRMATIONS_NON_VERIFIEES.format(details=details)
    if tronquee:
        avertissements.append("reponse_tronquee")
        resultat += MARQUEUR_TRONQUEE
    return resultat, tronquee, avertissements


def _limites_reco(donnees: dict[str, Any], nb_feedbacks: int) -> list[str]:
    """Ce qui manque pour une recommandation précise, établi par le code (transmis au modèle, jamais deviné par lui)."""
    limites = []
    if not donnees.get("alertes_prioritaires"):
        limites.append("aucune alerte prioritaire sur la période")
    if not donnees.get("problemes_systemiques"):
        limites.append("aucun problème récurrent détecté")
    if not donnees.get("risques_detectes"):
        limites.append("aucun risque détecté")
    if donnees.get("tendance_globale") in (None, "insuffisant"):
        limites.append("tendance globale non établie : période précédente sans feedbacks")
    if nb_feedbacks < _SEUIL_VOLUME_RECO:
        limites.append(f"volume faible : {nb_feedbacks} feedback{'s' if nb_feedbacks > 1 else ''} sur la période")
    return limites
