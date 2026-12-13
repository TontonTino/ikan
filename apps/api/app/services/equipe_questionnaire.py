"""
Questionnaire du baromètre mensuel du mode Équipe : 5 questions communes à tous + 3 questions propres au métier.

Une SEULE source : le formulaire employé (apps/client) lit ces libellés par GET /equipe/public/{code}, et les résultats du dashboard
reprennent les mêmes thèmes. Les questions q1-q3 forment l'indice de moral (comparable entre métiers) ; q4-q6 dépendent du métier.
"""

QUESTIONS_COMMUNES = [
    {"cle": "q1", "theme": "Se sentir bien au travail", "texte": "Ce mois-ci, comment vous sentez-vous au travail ?"},
    {"cle": "q2", "theme": "Outils qui marchent", "texte": "Avez-vous eu les outils qui marchent pour bien faire votre travail ?"},
    {"cle": "q3", "theme": "Reconnaissance", "texte": "Votre travail a-t-il été reconnu par votre responsable ?"},
]

QUESTIONS_METIER = {
    "premiere_ligne": [
        {"cle": "q4", "theme": "Objectifs réalisables", "texte": "Vos objectifs de ce mois vous ont-ils semblé réalisables ?"},
        {"cle": "q5", "theme": "Soutien face aux clients difficiles",
         "texte": "Vous êtes-vous senti soutenu face aux clients difficiles ?"},
        {"cle": "q6", "theme": "Formation aux offres", "texte": "Vous sentez-vous assez formé sur les offres que vous vendez ?"},
    ],
    "siege": [
        {"cle": "q4", "theme": "Charge de travail tenable", "texte": "Votre charge de travail de ce mois était-elle tenable ?"},
        {"cle": "q5", "theme": "Aide des autres directions", "texte": "Les autres directions vous ont-elles apporté à temps l'aide dont vous aviez besoin ?"},
        {"cle": "q6", "theme": "Lien avec les clients", "texte": "Voyez-vous comment votre travail aide les clients ?"},
    ],
    "technique": [
        {"cle": "q4", "theme": "Sécurité en intervention", "texte": "Vous êtes-vous senti en sécurité lors de vos interventions ?"},
        {"cle": "q5", "theme": "Matériel et pièces à temps", "texte": "Avez-vous eu le matériel et les pièces nécessaires à temps ?"},
        {"cle": "q6", "theme": "Déplacements et horaires", "texte": "Vos déplacements et vos horaires ont-ils été tenables ce mois-ci ?"},
    ],
}

LIBELLES_METIERS = {"premiere_ligne": "Boutique ou service client", "siege": "Siège", "technique": "Technique"}

QUESTION_LIBRE = {
    "premiere_ligne": "Qu'est-ce qui vous empêche le plus de bien servir les clients ?",
    "siege": "Qu'est-ce qui vous empêche le plus de bien faire votre travail ?",
    "technique": "Qu'est-ce qui vous empêche le plus de bien faire votre travail ?",
}

QUESTION_ENPS = "Recommanderiez-vous votre entreprise comme employeur à un proche ?"

ECHELLE = ["Très mal", "Mal", "Moyen", "Bien", "Très bien"]

PROMESSE = (
    "Vos réponses sont anonymes. On ne vous demande ni nom ni numéro. Ni votre responsable ni IKAN AI ne peuvent savoir ce que vous "
    "avez répondu. Les résultats ne s'affichent qu'à partir de 5 réponses, et la date est arrondie à la semaine."
)

THEMES_IDEES = ["Outils", "Formation", "Conditions de travail", "Reconnaissance", "Clients", "Organisation", "Autre"]


def questionnaire_public() -> dict:
    """Tout ce dont le formulaire employé a besoin, sans aucune donnée de l'organisation."""
    return {
        "promesse": PROMESSE,
        "echelle": ECHELLE,
        "metiers": [{"cle": k, "libelle": v} for k, v in LIBELLES_METIERS.items()],
        "questions_communes": QUESTIONS_COMMUNES,
        "questions_metier": QUESTIONS_METIER,
        "question_libre": QUESTION_LIBRE,
        "question_enps": QUESTION_ENPS,
        "themes_idees": THEMES_IDEES,
    }


def theme_question(metier: str, cle: str) -> str:
    for q in QUESTIONS_COMMUNES + QUESTIONS_METIER.get(metier, []):
        if q["cle"] == cle:
            return q["theme"]
    return cle
