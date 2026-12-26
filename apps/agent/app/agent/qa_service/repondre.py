"""Point d'entrée Q&A : intention, périmètre, données, génération, puis enregistrement du tour."""
from __future__ import annotations

import logging
import uuid
from typing import Any, Optional

import requests
from sqlalchemy.orm import Session

from app.agent import (
    classement,
    conversation_manager,
    perimetre,
    queries,
)
from app.agent.intent_classifier import (
    MOTS_CLES_INTENTIONS,
    _strip_accents,
    categoriser_question_sans_intention,
    classifier_intention,
    detect_followup_question,
)
from app.models.enums import UserRole
from app.providers import llm_provider
from app.providers.llm_provider import LLMProviderError

logger = logging.getLogger(__name__)

from app.agent.qa_service.contexte import (
    _agences_organisation,
    _jours_pour_classement,
    _resume_agregats,
    _secteur_organisation,
)
from app.agent import mode_reduit
from app.agent.qa_service.generation import (
    AVERTISSEMENT_MODE_REDUIT,
    _avec_perimetre,
    _calculs_pour,
    _generer,
    _json_prompt,
    _limites_reco,
    _perimetre_texte,
    _prompt_systeme,
)
from app.agent.qa_service.memoire import (
    _charger_memoire,
    _finaliser_tour,
    _resoudre_references,
)
from app.agent.qa_service.messages import (
    _PATTERN_IDENTITE,
    _SEUIL_VOLUME_RECO,
    ACTIONS_IKAN_CX,
    ACTIONS_IKAN_RESPONSABLE,
    MESSAGE_AGENCE_AMBIGUE,
    MESSAGE_AGENCE_AMBIGUE_RESPONSABLE,
    MESSAGE_AGENCE_EN_CONFLIT,
    MESSAGE_AGENCE_HORS_PERIMETRE,
    MESSAGE_AGENCES_MULTIPLES,
    MESSAGE_DONNEE_INDISPONIBLE,
    MESSAGE_HORS_PERIMETRE,
    MESSAGE_METIER_NON_COMPRIS,
    MESSAGE_PRECISER_HOMONYMES,
    MESSAGE_PRESENTATION,
    MESSAGE_RECO_DONNEES_INSUFFISANTES,
    MESSAGE_VEILLE_REFUS,
)
from app.agent.qa_service.prompts import (
    _SYSTEM_PROMPT_BASE,
    _SYSTEM_PROMPT_CLASSEMENT,
    _SYSTEM_PROMPT_RECOMMANDATIONS,
)
from app.agent.qa_service.veille import (
    _VEILLE_SYSTEM_PROMPT,
    MENTION_SOURCE_VEILLE,
    _libelle_theme,
    _nombres_non_autorises,
    _prompt_veille,
    _reponse_veille,
    _resume_chiffre_veille,
)

logger = logging.getLogger(__name__)


def repondre_question(
    db: Session,
    organisation_id: uuid.UUID,
    question: str,
    agence_id: Optional[uuid.UUID] = None,
    jours: int = 7,
    conversation_id: Optional[uuid.UUID] = None,
    utilisateur_id: Optional[uuid.UUID] = None,
    role: Optional[UserRole] = None,
) -> dict[str, Any]:
    """
    Répond à une question en langage naturel d'un manager.

    Retourne {'intention': str, 'reponse': str, 'donnees': Any,
    'conversation_id': UUID}. `conversation_id` est toujours renvoyé (même
    en mode dégradé, où il est généré localement sans être persisté) — le
    client le renvoie au tour suivant pour poursuivre la conversation.

    `organisation_id` provient TOUJOURS du JWT de l'appelant (jamais du
    corps de la requête). Si `agence_id` est fourni, il est vérifié comme
    appartenant à cette organisation AVANT toute requête de données
    (PerimetreOrganisationError sinon).
    """
    # Cette route fixe est évaluée avant toute requête DB (y compris le
    # chargement de la mémoire) afin que le rôle ne puisse pas être contourné
    # par le contenu de la question. Le rôle vient de l'utilisateur authentifié.
    intention_initiale = classifier_intention(question, None)
    if intention_initiale == "veille_externe" and role != UserRole.CX_MANAGER:
        return {
            "intention": intention_initiale,
            "reponse": MESSAGE_VEILLE_REFUS,
            "donnees": None,
            "conversation_id": conversation_id or uuid.uuid4(),
        }

    if agence_id is not None:
        queries.verifier_agence_dans_organisation(db, organisation_id, agence_id)

    conversation, turns_precedents = _charger_memoire(db, conversation_id, utilisateur_id, agence_id)
    conversation_id_effectif = conversation.id if conversation is not None else (conversation_id or uuid.uuid4())

    # Question d'identité : réponse fixe, sans LLM ni accès aux données.
    if _PATTERN_IDENTITE.search(_strip_accents(question)):
        return _finaliser_tour(
            db, conversation, conversation_id_effectif, question, "presentation",
            MESSAGE_PRESENTATION, None, agence_id, jours,
        )

    contexte_actif = conversation.contexte_actif if conversation else None
    question_resolue = _resoudre_references(question, contexte_actif or {})

    # --- Périmètre. Le NOM d'agence lu dans le texte n'est jamais une source de droits (voir app.agent.perimetre) :
    # il ne fait que restreindre un CX Manager à UNE agence de son organisation, ou faire refuser clairement un
    # responsable d'agence qui nomme une autre agence que la sienne. L'agence du responsable vient du JWT.
    agences_org = _agences_organisation(db, organisation_id)
    noms_agences = {a["id"]: a["nom"] for a in agences_org}
    agence_nommee: Optional[dict[str, Any]] = None
    plusieurs_agences_citees = False
    resolution = perimetre.resoudre_agences(question_resolue, agences_org)
    ids_citees = {a["id"] for a in resolution.agences}

    def _demander_precision(label: str, message: str) -> dict[str, Any]:
        return _finaliser_tour(db, conversation, conversation_id_effectif, question, label, message, None, agence_id, jours)

    if role == UserRole.AGENCY_MANAGER:
        if resolution.statut != perimetre.AUCUNE and ids_citees != {agence_id}:
            nom_propre = noms_agences.get(agence_id) or "votre agence"
            if agence_id in ids_citees:
                # Le texte peut désigner la sienne ET d'autres : on ne devine pas, sans rien dire des autres.
                return _demander_precision("agence_a_preciser", MESSAGE_AGENCE_AMBIGUE_RESPONSABLE.format(agence=nom_propre))
            return _demander_precision("agence_hors_perimetre", MESSAGE_AGENCE_HORS_PERIMETRE.format(agence=nom_propre))
    elif resolution.statut != perimetre.AUCUNE:
        liste = ", ".join(perimetre.libelle_agence(a) for a in resolution.agences)
        homonymes = len({(perimetre.normaliser(a["nom"]), perimetre.normaliser(a.get("ville") or "")) for a in resolution.agences}) < len(resolution.agences)
        suite_homonymes = MESSAGE_PRECISER_HOMONYMES if homonymes else ""
        if agence_id is not None:
            if ids_citees != {agence_id}:
                return _demander_precision(
                    "agence_a_preciser",
                    MESSAGE_AGENCE_EN_CONFLIT.format(selection=noms_agences.get(agence_id) or "sélectionnée", liste=liste),
                )
        elif resolution.statut == perimetre.UNIQUE:
            agence_nommee = resolution.agences[0]
            agence_id = agence_nommee["id"]
            queries.verifier_agence_dans_organisation(db, organisation_id, agence_id)
        elif resolution.statut == perimetre.AMBIGUE:
            return _demander_precision("agence_a_preciser", MESSAGE_AGENCE_AMBIGUE.format(liste=liste) + suite_homonymes)
        elif classifier_intention(question_resolue, contexte_actif) == "classement_agences":
            plusieurs_agences_citees = True  # comparer plusieurs agences = un classement de tout le réseau, dit comme tel
        else:
            return _demander_precision("agence_a_preciser", MESSAGE_AGENCES_MULTIPLES.format(liste=liste))
    perimetre_txt = _perimetre_texte(
        role, noms_agences.get(agence_id) if agence_id else None, agence_nommee is not None, plusieurs_agences_citees
    )
    secteur_code = _secteur_organisation(db, organisation_id)
    sys_base = _prompt_systeme(_SYSTEM_PROMPT_BASE, secteur_code, perimetre_txt)
    sys_classement = _prompt_systeme(_SYSTEM_PROMPT_CLASSEMENT, secteur_code, perimetre_txt)
    sys_reco = _prompt_systeme(_SYSTEM_PROMPT_RECOMMANDATIONS, secteur_code, perimetre_txt)
    intention = classifier_intention(question_resolue, contexte_actif)
    est_relance_avec_contexte = (
        detect_followup_question(question_resolue)
        and contexte_actif is not None
        and contexte_actif.get("intention_precedente") in MOTS_CLES_INTENTIONS
    )

    if intention == "veille_externe":
        if role != UserRole.CX_MANAGER:
            return _finaliser_tour(
                db, conversation, conversation_id_effectif, question, intention,
                MESSAGE_VEILLE_REFUS, None, agence_id, jours,
            )

        jours_veille = _jours_pour_classement(question_resolue, 30)
        donnees = queries.query_veille_externe(
            db, organisation_id, jours=jours_veille, agence_id=agence_id,
        )
        reponse_chiffree = _resume_chiffre_veille(donnees)
        if donnees["total"] == 0:
            reponse_veille = (
                f"Veille réseaux sociaux — {jours_veille} derniers jours\n"
                "Aucune mention n'a été trouvée sur cette période.\n"
                + MENTION_SOURCE_VEILLE
            )
        else:
            exemples_qualitatifs = [
                {
                    **{cle: exemple[cle] for cle in ("texte", "plateforme", "sentiment")},
                    "theme": _libelle_theme(exemple["theme"]),
                }
                for exemple in donnees["exemples"][:5]
            ]
            prompt_veille = _prompt_veille(exemples_qualitatifs)
            try:
                synthese = llm_provider.generate_text(
                    _VEILLE_SYSTEM_PROMPT, prompt_veille, max_tokens=120,
                )
                synthese = synthese.strip()
                if not synthese:
                    logger.warning(
                        "Repli Veille utilisé : le LLM a renvoyé une synthèse vide ; seuls les chiffres sont conservés."
                    )
                    reponse_veille = _reponse_veille(reponse_chiffree)
                elif nombres_rejetes := _nombres_non_autorises(synthese, reponse_chiffree, prompt_veille):
                    # Les chiffres viennent du code, jamais du LLM : on ne journalise que les
                    # nombres rejetés, jamais la synthèse ni le texte des mentions.
                    logger.warning(
                        "Repli Veille utilisé : synthèse rejetée, nombre(s) absent(s) des chiffres du code "
                        "et des données envoyées : %s",
                        ", ".join(nombres_rejetes),
                    )
                    reponse_veille = _reponse_veille(reponse_chiffree)
                else:
                    reponse_veille = _reponse_veille(reponse_chiffree, synthese)
            except (LLMProviderError, requests.RequestException):
                logger.warning(
                    "Repli Veille utilisé après une erreur du LLM ; réponse limitée aux chiffres.",
                    exc_info=True,
                )
                reponse_veille = _reponse_veille(reponse_chiffree)
        return _finaliser_tour(
            db, conversation, conversation_id_effectif, question, intention,
            reponse_veille, donnees, agence_id, jours_veille,
        )

    if intention == "autre":
        categorie = categoriser_question_sans_intention(question_resolue)
        message_autre = {
            "donnee_indisponible": MESSAGE_DONNEE_INDISPONIBLE,
            "metier_non_compris": MESSAGE_METIER_NON_COMPRIS,
        }.get(categorie, MESSAGE_HORS_PERIMETRE)
        return _finaliser_tour(
            db, conversation, conversation_id_effectif, question, "autre",
            message_autre, None, agence_id, jours,
        )

    if intention == "classement_agences":
        # Toujours recalculé (même en relance : « et la meilleure ? » change le sens
        # de la question) et rédigé avec son propre prompt système, qui impose de
        # NOMMER les agences avec leurs chiffres.
        jours_classement = _jours_pour_classement(question, jours)
        donnees = queries.query_classement_agences(
            db, organisation_id, agence_id=agence_id, jours=jours_classement
        )
        if not donnees["perimetre_restreint_a_une_agence"] and not classement.comparaison_possible(donnees):
            # Moins de deux agences avec un volume suffisant : aucun verdict, réponse écrite par le code
            # (aucun appel au modèle, donc aucune phrase « la plus faible » possible).
            donnees = {**donnees, "comparaison_possible": False}
            return _finaliser_tour(
                db, conversation, conversation_id_effectif, question, intention,
                classement.reponse_comparaison_impossible(donnees), donnees, agence_id, jours_classement,
                perimetre_texte=perimetre_txt,
            )
        user_prompt = (
            f"Question du manager : « {question} »\n\n"
            "Voici le classement des agences (rang 1 = la moins satisfaisante) sur la période, "
            f"au format JSON :\n{_json_prompt(donnees, _calculs_pour(intention, donnees))}"
        )
        if est_relance_avec_contexte:
            user_prompt = (
                "[CONTEXTE : relance dans une conversation ; l'historique est disponible ci-dessus.]\n\n"
                + user_prompt
            )
        messages_classement = conversation_manager.build_messages_history(
            turns_precedents, sys_classement, user_prompt
        )
        reponse_classement, tronquee, avertissements = _generer(
            sys_classement, user_prompt, messages_classement, 600, sources=(donnees, question),
            repli=lambda: mode_reduit.reponse_sans_modele(intention, donnees),
        )
        if AVERTISSEMENT_MODE_REDUIT in avertissements:
            # Mode réduit : texte entièrement écrit par le code ; le verdict calculé vient juste après l'en-tête.
            if not donnees["perimetre_restreint_a_une_agence"]:
                verdict = classement.verdict_calcule(donnees, classement.sens_de_la_question(question))
                reponse_classement = reponse_classement.replace(
                    mode_reduit.ENTETE, f"{mode_reduit.ENTETE}\n\n{verdict}", 1)
        elif not donnees["perimetre_restreint_a_une_agence"]:
            # Comparaison affichée (au moins deux agences à volume suffisant) : le verdict vient du classement
            # calculé ; une ligne du modèle qui le contredit est retirée.
            reponse_classement, contredites = classement.retirer_verdicts_contradictoires(reponse_classement, donnees)
            if contredites:
                avertissements = [*avertissements, "verdict_modele_contradictoire_retire"]
            verdict = classement.verdict_calcule(donnees, classement.sens_de_la_question(question))
            reponse_classement = f"{verdict}\n\n{reponse_classement}" if reponse_classement else verdict
        reponse_classement = _avec_perimetre(reponse_classement, role, noms_agences.get(agence_id) if agence_id else None)
        return _finaliser_tour(
            db, conversation, conversation_id_effectif, question, intention,
            reponse_classement, donnees, agence_id, jours_classement,
            tronquee=tronquee, avertissements=avertissements, perimetre_texte=perimetre_txt,
        )

    # Relance confirmée : même intention que le tour précédent, avec de
    # l'historique disponible. On NE recharge PAS les données depuis la DB
    # (déjà transmises au LLM dans les tours précédents via l'historique de
    # messages) — on construit un prompt minimal ciblé sur la question
    # posée, pour éviter que le LLM ne régénère une analyse complète déjà
    # donnée au tour précédent.
    is_followup = (
        len(turns_precedents) > 0
        and contexte_actif is not None
        and contexte_actif.get("intention_precedente") == intention
    )

    if is_followup:
        donnees = None
        user_prompt = (
            f"[RELANCE] Le manager demande : '{question}'\n\n"
            f"Contexte actif : sujet='{contexte_actif.get('sujet_actif')}', "
            f"agence='{contexte_actif.get('agence_nom')}'\n\n"
            f"L'historique complet de la conversation est disponible ci-dessus. "
            f"Réponds UNIQUEMENT à la question posée en utilisant ce qui a déjà "
            f"été analysé. Ne répète pas les données du tour précédent. "
            f"Donne une réponse courte et directe."
        )
    elif intention == "alertes_critiques":
        donnees = queries.query_alertes_critiques(db, organisation_id, agence_id=agence_id, jours=jours)
        user_prompt = (
            "Voici la liste des feedbacks d'alerte critique (criticité "
            "élevée ou critique) des derniers jours, DÉJÀ TRIÉE par ordre "
            "de priorité décroissant (champ 'score_priorite', qui combine "
            "criticité, fraîcheur et fréquence du thème), au format JSON :\n"
            f"{_json_prompt(donnees, _calculs_pour(intention, donnees))}\n\n"
            "Commence par identifier le problème dominant et son urgence. "
            "Explique POURQUOI ces alertes sont préoccupantes (volume, "
            "concentration, récurrence). Identifie l'agence ou le thème le "
            "plus critique. Les répartitions sont dans `calculs_verifies` : "
            "cite-les telles quelles, sans les recalculer. Si les données le "
            "justifient, termine par une suggestion prudente appuyée sur ces "
            "alertes ; sinon n'en donne pas."
        )

    elif intention == "statistiques_theme":
        donnees = queries.query_statistiques_theme(db, organisation_id, agence_id=agence_id, jours=jours)
        user_prompt = (
            "Voici la répartition des feedbacks par thème sur la période, "
            f"au format JSON :\n{_json_prompt(donnees, _calculs_pour(intention, donnees))}\n\n"
            "Commence par identifier le thème dominant et ce qu'il révèle "
            "sur la satisfaction client. Explique si la répartition est "
            "normale ou préoccupante. Les pourcentages sont dans "
            "`calculs_verifies` : cite-les tels quels, sans les recalculer. "
            "N'indique une priorité que si les données la justifient."
        )

    elif intention == "a_verifier":
        donnees = queries.query_a_verifier(db, organisation_id, agence_id=agence_id, jours=jours)
        user_prompt = (
            "Voici les feedbacks signalés comme nécessitant une "
            f"vérification manuelle, au format JSON :\n"
            f"{_json_prompt(donnees, _calculs_pour(intention, donnees))}\n\n"
            "Commence par expliquer pourquoi ces feedbacks nécessitent "
            "attention (discordance entre note et sentiment). Évalue le "
            "risque que ces cas représentent. Recommande une action de "
            "vérification ciblée."
        )

    elif intention == "resume_periode":
        feedbacks = queries.get_feedbacks(db, organisation_id, agence_id=agence_id, jours=jours)
        donnees = _resume_agregats(feedbacks)
        user_prompt = (
            "Voici les agrégats de l'activité feedbacks sur la période, au "
            f"format JSON :\n{_json_prompt(donnees, _calculs_pour(intention, donnees))}\n\n"
            "Commence par le verdict global de la période en une phrase. "
            "Identifie la tendance principale (amélioration, dégradation, "
            "stable). Mets en avant le fait le plus important que le "
            "manager doit retenir. Les pourcentages sont dans "
            "`calculs_verifies` : cite-les tels quels, sans les recalculer."
        )

    elif intention == "problemes_recurrents":
        donnees = queries.query_problemes_recurrents(db, organisation_id, agence_id=agence_id, jours=max(jours, 30))
        user_prompt = (
            "Voici les problèmes récurrents détectés (même thème signalé "
            "plusieurs fois dans la même agence), au format JSON :\n"
            f"{_json_prompt(donnees, _calculs_pour(intention, donnees))}\n\n"
            "Commence par identifier le problème récurrent le plus grave. "
            "Explique ce que la récurrence signifie sans affirmer une cause "
            "qui n'est pas dans les données. Si elles le justifient, suggère "
            "une action pour briser le cycle. Les fréquences justifient ton "
            "propos."
        )

    elif intention == "tendances_anomalies":
        donnees = queries.comparer_periodes(db, organisation_id, agence_id=agence_id, jours_periode=jours)
        user_prompt = (
            "Voici une comparaison entre la période actuelle et la période "
            "précédente de même durée, avec les anomalies déjà détectées "
            f"(champ 'anomalies'), au format JSON :\n"
            f"{_json_prompt(donnees, _calculs_pour(intention, donnees))}\n\n"
            "Une valeur 'null' signifie qu'aucun feedback n'a été reçu sur la "
            "période : dis-le, et ne conclus alors à aucune hausse ni baisse. "
            "Commence par identifier si la situation s'améliore ou se "
            "dégrade. Mets en avant l'anomalie la plus significative si "
            "elle existe. Explique ce que cette tendance implique si elle "
            "continue. Les comparaisons chiffrées viennent en support."
        )

    elif intention == "evolution_satisfaction":
        donnees = queries.query_evolution_satisfaction(db, organisation_id, agence_id=agence_id, jours_periode=min(jours, 7))
        user_prompt = (
            "Voici l'évolution du sentiment moyen sur plusieurs périodes "
            f"consécutives, de la plus ancienne à la plus récente, au format JSON :\n"
            f"{_json_prompt(donnees, _calculs_pour(intention, donnees))}\n\n"
            "La tendance est DÉJÀ calculée dans `calculs_verifies` (champ 'sens') : "
            "reprends-la telle quelle, sans la recalculer ('null' = pas assez "
            "de feedbacks sur cette période : dis-le plutôt que de l'ignorer ; "
            "'indeterminee' = aucune tendance ne peut être établie). Commence "
            "par le verdict, n'explique la cause que si les données le "
            "permettent, et ne suggère une action que si elles la justifient."
        )

    elif intention == "predictions_risques":
        donnees = queries.query_predictions(db, organisation_id, agence_id=agence_id, jours_periode=jours)
        if donnees.get("donnees_insuffisantes"):
            return _finaliser_tour(
                db, conversation, conversation_id_effectif, question, intention,
                (
                    "YAM : pas encore assez de données pour établir des prédictions "
                    "fiables. Continuez à collecter des feedbacks."
                ),
                donnees, agence_id, jours,
            )
        user_prompt = (
            "Voici les risques et opportunités détectés par comparaison entre "
            "la période actuelle et la période précédente, au format JSON :\n"
            f"{_json_prompt(donnees, _calculs_pour(intention, donnees))}\n\n"
            "Le champ 'donnees_insuffisantes' indique si l'analyse est fiable. "
            "Pour chaque RISQUE : commence par l'urgence, explique le signal "
            "détecté et recommande une action préventive spécifique. Pour "
            "chaque OPPORTUNITÉ : explique ce qui s'améliore et comment "
            "capitaliser dessus. Distingue clairement ce qui est un FAIT "
            "observé d'une PRÉDICTION basée sur une tendance."
        )

    elif intention == "recommandations":
        # Branche à part (retour direct, pas de passage par l'appel LLM
        # partagé en fin de fonction) : le prompt demandé pour cette
        # intention a son propre system prompt "consultant business" et son
        # propre max_tokens=500, différents de _SYSTEM_PROMPT_BASE/600
        # utilisés par toutes les autres intentions — même schéma que le
        # retour anticipé de "predictions_risques" ci-dessus pour le cas
        # donnees_insuffisantes.
        donnees = queries.query_recommandations(db, organisation_id, agence_id=agence_id, jours=jours)
        if not donnees.get("donnees_disponibles"):
            return _finaliser_tour(
                db, conversation, conversation_id_effectif, question, intention,
                MESSAGE_RECO_DONNEES_INSUFFISANTES
                + " Il manque : aucune alerte prioritaire, aucun problème récurrent et aucun risque détecté sur la période.",
                donnees, agence_id, jours,
            )

        nb_feedbacks = len(queries.get_feedbacks(db, organisation_id, agence_id=agence_id, jours=jours))
        limites = _limites_reco(donnees, nb_feedbacks)
        user_prompt_recommandations = (
            "Voici les données agrégées (alertes prioritaires, problèmes "
            "systémiques, risques détectés, tendance globale), au format "
            f"JSON :\n{_json_prompt(donnees, {'limites_des_donnees': limites})}"
        )
        messages_recommandations = conversation_manager.build_messages_history(
            turns_precedents, sys_reco, user_prompt_recommandations
        )
        reponse_recommandations, tronquee, avertissements = _generer(
            sys_reco, user_prompt_recommandations, messages_recommandations, 500,
            sources=(donnees, question), justification_requise=True,
            repli=lambda: mode_reduit.reponse_sans_modele(intention, donnees),
        )
        if AVERTISSEMENT_MODE_REDUIT in avertissements:
            # Mode réduit : aucune suggestion sans le modèle (une recommandation exige un raisonnement) ; message seul.
            return _finaliser_tour(
                db, conversation, conversation_id_effectif, question, intention,
                _avec_perimetre(reponse_recommandations, role, noms_agences.get(agence_id) if agence_id else None),
                donnees, agence_id, jours, tronquee=False, avertissements=avertissements, perimetre_texte=perimetre_txt,
            )
        # Pied de réponse : volume, période, limites et fonctions disponibles viennent du code, jamais du LLM.
        reponse_recommandations += (
            f"\n\nCes suggestions sont fondées sur {nb_feedbacks} feedback{'s' if nb_feedbacks > 1 else ''} "
            f"analysé{'s' if nb_feedbacks > 1 else ''} sur les {jours} derniers jours. Elles sont à valider : "
            "rien n'a été exécuté."
        )
        if nb_feedbacks < _SEUIL_VOLUME_RECO:
            reponse_recommandations += (
                f"\nAttention : le volume est faible ({nb_feedbacks}), ces suggestions sont à confirmer avec "
                "davantage de données."
            )
        reponse_recommandations += "\n" + (ACTIONS_IKAN_RESPONSABLE if role == UserRole.AGENCY_MANAGER else ACTIONS_IKAN_CX)
        reponse_recommandations = _avec_perimetre(
            reponse_recommandations, role, noms_agences.get(agence_id) if agence_id else None
        )
        return _finaliser_tour(
            db, conversation, conversation_id_effectif, question, intention,
            reponse_recommandations, donnees, agence_id, jours,
            tronquee=tronquee, avertissements=avertissements, perimetre_texte=perimetre_txt,
        )

    else:
        # Filet de sécurité si intentions.yaml évolue sans que ce service
        # ne soit mis à jour en conséquence.
        return _finaliser_tour(
            db, conversation, conversation_id_effectif, question, "autre",
            MESSAGE_HORS_PERIMETRE, None, agence_id, jours,
        )

    if est_relance_avec_contexte:
        prefixe_relance = (
            f"[CONTEXTE : cette question est une relance sur "
            f"'{contexte_actif.get('intention_precedente', 'la question précédente')}'. "
            f"Sujet actif : {contexte_actif.get('sujet_actif', 'non spécifié')}. "
            f"L'historique de la conversation est disponible ci-dessus.]\n\n"
        )
        user_prompt = prefixe_relance + user_prompt

    messages = conversation_manager.build_messages_history(turns_precedents, sys_base, user_prompt)
    logger.info(
        f"Appel LLM pour intention='{intention}' avec {len(turns_precedents)} "
        f"tour(s) d'historique ({len(messages)} message(s) au total transmis au LLM)"
    )
    reponse, tronquee, avertissements = _generer(
        sys_base, user_prompt, messages, 600, sources=(donnees, question, {"jours": jours}),
        # Une relance (« et à Gounghin ? ») ne recharge pas toujours les données : sans elles, message générique.
        repli=lambda: mode_reduit.reponse_sans_modele(intention if donnees is not None else "", donnees),
    )

    reponse = _avec_perimetre(reponse, role, noms_agences.get(agence_id) if agence_id else None)
    return _finaliser_tour(
        db, conversation, conversation_id_effectif, question, intention, reponse, donnees, agence_id, jours,
        tronquee=tronquee, avertissements=avertissements, perimetre_texte=perimetre_txt,
    )
