"""Messages fixes renvoyés par YAM (refus, périmètre, données indisponibles) et motif d'identité."""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)



MESSAGE_HORS_PERIMETRE = (
    "Je suis YAM, l'assistant IKAN AI : je ne sais pas répondre à ça dans ce cadre. "
    "Je peux en revanche vous aider sur les feedbacks, alertes, thèmes et tendances de votre organisation."
)


MESSAGE_PRESENTATION = (
    "Je suis YAM, l'assistant IKAN AI. J'analyse les feedbacks clients de votre organisation : "
    "alertes critiques, thèmes, problèmes récurrents, tendances et recommandations d'actions. "
    "Posez-moi votre question !"
)


MESSAGE_VEILLE_REFUS = "Désolé, l'analyse de la veille externe est réservée au CX Manager de votre organisation."


_PATTERN_IDENTITE = re.compile(
    r"(qui es[- ]tu|tu es qui|qui etes[- ]vous|vous etes qui|comment t'?appelles[- ]tu|"
    r"comment tu t'?appelles|tu t'?appelles comment|quel est ton nom|c'?est quoi ton nom)",
    re.IGNORECASE,
)


MESSAGE_AGENCE_HORS_PERIMETRE = (
    "Je ne peux répondre que pour votre agence ({agence}). Je n'ai pas accès aux données des autres agences, "
    "donc je ne réponds pas à cette question. Posez-la sur votre agence et je l'analyserai."
)


MESSAGE_AGENCE_AMBIGUE = (
    "Plusieurs agences peuvent correspondre à votre question : {liste}. Laquelle voulez-vous analyser ? "
    "Donnez son nom complet, ou demandez-moi une vue sur tout le réseau."
)


MESSAGE_AGENCES_MULTIPLES = (
    "Votre question cite plusieurs agences : {liste}. J'analyse une agence à la fois : dites-moi laquelle, "
    "ou demandez-moi un classement de toutes les agences."
)


MESSAGE_AGENCE_EN_CONFLIT = (
    "Une agence est déjà sélectionnée ({selection}), mais votre question en cite d'autres : {liste}. "
    "Précisez l'agence à analyser."
)


MESSAGE_AGENCE_AMBIGUE_RESPONSABLE = (
    "Votre formulation peut désigner plusieurs agences, et je ne peux répondre que pour votre agence ({agence}). "
    "Reformulez sans nom d'agence, ou en nommant la vôtre."
)


MESSAGE_PRECISER_HOMONYMES = " Si deux agences portent le même nom, ajoutez leur ville ou leur adresse."


MESSAGE_RECO_DONNEES_INSUFFISANTES = (
    "YAM : je n'ai pas encore assez de données pour formuler des recommandations fiables. Continuez à collecter "
    "des feedbacks."
)


ACTIONS_IKAN_CX = (
    "Dans IKAN AI, vous pouvez suivre une suggestion en créant un problème à traiter ou en définissant une action à "
    "mener depuis l'avis concerné (écran « Avis clients »). Les actions de terrain (formation, réorganisation…) "
    "restent à votre charge : YAM ne les exécute pas."
)


ACTIONS_IKAN_RESPONSABLE = (
    "Dans IKAN AI, vous pouvez prendre en charge l'avis concerné, créer un problème à traiter ou transmettre une "
    "suggestion au siège depuis l'écran « Avis clients ». Les actions de terrain (formation, réorganisation…) "
    "restent à votre charge : YAM ne les exécute pas."
)


_SEUIL_VOLUME_RECO = 5  # en dessous, des suggestions « prioritaires » reposent sur trop peu d'avis


MESSAGE_METIER_NON_COMPRIS = (
    "Je n'ai pas bien compris votre question. Je peux analyser les avis, alertes, thèmes, tendances, "
    "problèmes récurrents et actions suggérées de votre périmètre : essayez par exemple « Faites-moi un résumé de "
    "la période » ou « Y a-t-il des alertes critiques ? »."
)


MESSAGE_DONNEE_INDISPONIBLE = (
    "Je n'ai pas accès à cette information : je travaille uniquement à partir des feedbacks clients et de leur "
    "analyse (alertes, thèmes, tendances), pas du suivi des problèmes, des actions, de la facturation ni des "
    "comptes. Vous la trouverez dans les écrans correspondants d'IKAN AI."
)
