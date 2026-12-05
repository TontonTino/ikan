from pathlib import Path
import logging
import re
import unicodedata
from typing import TypedDict, Optional

from app.services.ai.sentiment import analyser_sentiment
from app.models.enums import SentimentType

logger = logging.getLogger(__name__)

CURRENT_DIR = Path(__file__).resolve().parent
CONFIG_FILE = CURRENT_DIR / "categories.yaml"


def _strip_accents(text: str) -> str:
    """Supprime les accents pour une comparaison lexicale uniforme."""
    text = unicodedata.normalize("NFD", text)
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


# Mots-clés enrichis sans accents pour les 15 thèmes IKAN AI
FALLBACK_THEMES: dict[str, list[str]] = {
    "attente": [
        "attente", "attendre", "file", "queue", "delai", "delais", "retard", "lent", "lente",
        "lenteur", "ticket", "patienter", "temps d attente", "longue attente", "chrono", "guichet plein",
        "dure", "duree", "durer", "trop dure", "trop long", "long", "longtemps", "1h", "2h", "minutes", "minute"
    ],
    "accueil": [
        "accueil", "accueillir", "agent", "conseiller", "conseillere", "conseillers", "hote", "hotesse",
        "sourire", "souriant", "souriante", "aimable", "amabilite", "poli", "polie", "politesse",
        "courtois", "courtoise", "courtoisie", "bonjour", "respect", "impoli", "impolie", "desagreable",
        "chaleureux", "chaleureuse", "gentil", "gentille", "bien recu", "mal recu", "personnel", "equipe",
        "incompetent", "incompetente", "reception"
    ],
    "disponibilite_accessibilite": [
        "accessibilite", "accessible", "handicap", "handicape", "handicapee", "pmr", "fauteuil",
        "ouverture", "fermeture", "ouvert", "ferme", "fermee", "horaire", "horaires", "parking",
        "acces", "rampe", "ascenseur", "entree", "porte", "acces agence"
    ],
    "tarifs": [
        "tarif", "tarifs", "prix", "cout", "couts", "cher", "chere", "chers", "cheres",
        "frais", "commission", "commissions", "taxe", "taxes", "gratuit", "gratuite",
        "abordable", "abordables", "promotion", "remise", "reduction", "offre tarifaire", "trop cher",
        "bon tarifs", "bons tarifs", "argent", "facture elevee"
    ],
    "qualite_produit": [
        "qualite", "produit", "produits", "offre", "offres", "forfait", "forfaits", "abonnement",
        "abonnements", "box", "carte sim", "materiel", "equipement", "gamme", "terminal", "telephone",
        "service", "prestation", "satisfait", "satisfaction", "content"
    ],
    "proprete_cadre": [
        "proprete", "propre", "propres", "sale", "sales", "salete", "saletes", "cadre",
        "local", "locaux", "agence", "agences", "climatisation", "clim", "chauffage",
        "confort", "confortable", "odeur", "chaise", "espace", "poubelle", "lieux", "lieux propres", "lieux sales"
    ],
    "application_mobile": [
        "application", "appli", "app", "mobile", "ios", "android", "bug", "bugs",
        "crash", "plante", "apk", "espace client", "mise a jour app", "telechargement", "play store", "app store",
        "espace en ligne", "mon compte"
    ],
    "reseau": [
        "reseau", "connexion", "signal", "couverture", "4g", "5g", "3g", "fibre",
        "adsl", "wifi", "debit", "coupure", "antenne", "internet", "pas de reseau", "mauvaise connexion",
        "perte de reseau", "ligne coupe", "debit lent", "reseau mobile", "panne reseau"
    ],
    "facturation": [
        "facture", "factures", "facturation", "facturer", "prelevement", "prelevements", "preleve",
        "prelevee", "preleves", "prelevees", "montant", "paiement", "payer", "surfacturation", "surfacture",
        "compte debite", "frais facture", "frais bancaires", "double debit", "echeance", "solde", "remboursement",
        "credit", "recharge"
    ],
    "communication_information": [
        "communication", "information", "informations", "informer", "explication", "explications",
        "sms", "email", "mail", "clarte", "renseignement", "prevenir", "notification", "conseil flou",
        "conseil", "conseils", "comprendre", "message"
    ],
    "livraison_logistique": [
        "livraison", "livrer", "livreur", "colis", "expedition", "expedier", "suivi colis",
        "transporteur", "reception", "commande en cours", "paquet", "commande", "envoi", "livre"
    ],
    "resolution_probleme": [
        "resolution", "resoudre", "probleme", "problemes", "panne", "pannes", "sav",
        "service apres-vente", "depannage", "reclamation", "reclamations", "incident", "ticket sav",
        "reparation", "reparer", "litige", "solution"
    ],
    "securite_confidentialite": [
        "securite", "confidentialite", "donnees", "donnees personnelles", "piratage", "pirate",
        "fraude", "mot de passe", "password", "code secret", "otp", "usurpation", "vol", "fuite",
        "code", "secret", "arnaque", "protection"
    ],
    "disponibilite_produit": [
        "rupture", "stock", "stocks", "disponible", "disponibilite", "epuise", "epuisee",
        "indisponible", "carte sim epuisee", "reassort", "pas de stock", "plus en stock", "en stock"
    ],
    "personnalisation_besoin": [
        "ecoute", "besoin", "besoins", "sur-mesure", "personnalise", "personnalisee",
        "personnalisation", "conseil adapte", "a l ecoute", "comprehension", "proposition sur mesure",
        "proposition", "attentif", "adapte"
    ],
}


def _fallback_classifier_theme(texte: str) -> tuple[str, float, bool]:
    """
    Classifie le thème avec le dictionnaire de mots-clés normalisés parmi les 15 thèmes IKAN AI.
    Retourne (theme, confidence, matched), où matched indique qu'un mot-clé a été trouvé.
    """
    if not texte or len(texte.strip()) < 3:
        return "accueil", 0.5, False

    texte_clean = _strip_accents(texte.lower())
    scores: dict[str, int] = {}

    for theme, mots_cles in FALLBACK_THEMES.items():
        score = 0
        for mot in mots_cles:
            if mot in texte_clean:
                # Score plus élevé pour les expressions exactes multi-mots
                score += 2 if " " in mot else 1
        if score > 0:
            scores[theme] = score

    if not scores:
        return "accueil", 0.5, False

    best_theme = max(scores, key=lambda k: scores[k])
    total_score = sum(scores.values())
    confidence = min(0.95, round(scores[best_theme] / max(1, total_score) * 0.9, 3))
    return best_theme, max(0.6, confidence), True


# Liste des 15 thèmes, chargée à la première classification (categories.yaml).
_themes_charges = False
THEME_LABELS: list[str] = []


def _load_labels() -> list[str]:
    """Charge la liste ordonnée des 15 thèmes depuis categories.yaml."""
    try:
        import yaml
        if CONFIG_FILE.exists():
            with open(CONFIG_FILE, encoding="utf-8") as f:
                data = yaml.safe_load(f)
                labels = data.get("theme", [])
                if labels and len(labels) == 15:
                    return labels
    except Exception as e:
        logger.warning(f"Impossible de charger categories.yaml: {e}")
    return [
        "attente", "accueil", "disponibilite_accessibilite", "tarifs",
        "qualite_produit", "proprete_cadre", "application_mobile", "reseau",
        "facturation", "communication_information", "livraison_logistique",
        "resolution_probleme", "securite_confidentialite", "disponibilite_produit",
        "personnalisation_besoin"
    ]


def _charger_themes() -> None:
    """Charge une fois la liste des thèmes. Une affectation de liste est atomique : pas de verrou nécessaire, au pire
    deux premiers appels simultanés lisent tous deux le même fichier."""
    global _themes_charges, THEME_LABELS
    if not _themes_charges:
        THEME_LABELS = _load_labels()
        _themes_charges = True


class ClassificationResult(TypedDict):
    sentiment: str
    score_sentiment: float
    theme: str
    theme_confidence: float
    theme_matched: bool


def classify(text: str, note: Optional[int] = None) -> ClassificationResult:
    """
    Classifie le sentiment et le thème principal d'un retour utilisateur selon les 15 catégories IKAN AI.
    Moteur déterministe : analyse lexicale du sentiment et mots-clés pour le thème (aucun modèle chargé).

    Args:
        text: le commentaire à analyser.
        note: note déclarée par le client (1-5), transmise à l'analyseur de sentiment
            comme filet de sécurité quand le lexique ne trouve presque aucun signal.
    """
    _charger_themes()

    if not text or not text.strip():
        return {
            "sentiment": "neutral",
            "score_sentiment": 0.5,
            "theme": "accueil",
            "theme_confidence": 0.5,
            "theme_matched": False,
        }

    # 1. Analyse de sentiment déterministe enrichie (rapide, sans latence réseau)
    sent_enum, score_sent = analyser_sentiment(text, note)
    sentiment_str = (
        "positive" if sent_enum == SentimentType.POSITIF
        else "negative" if sent_enum == SentimentType.NEGATIF
        else "neutral"
    )

    # 2. Thème par mots-clés
    final_theme, final_conf, final_theme_matched = _fallback_classifier_theme(text)

    # Garantir que le thème est strictement l'un des 15 thèmes
    if final_theme not in THEME_LABELS:
        final_theme = "accueil"
        final_theme_matched = False

    return {
        "sentiment": sentiment_str,
        "score_sentiment": score_sent,
        "theme": final_theme,
        "theme_confidence": final_conf,
        "theme_matched": final_theme_matched,
    }


NIVEAUX_CRITICITE = ["faible", "moyenne", "elevee", "critique"]

# Signaux d'urgence et de préjudice (mots-clés normalisés sans accents) : renfort de
# la criticité de base (note + sentiment) quand le texte indique une situation qui
# ne peut pas attendre ou un dommage concret pour le client. Ne peut que FAIRE MONTER
# le niveau, jamais le baisser — la note et le sentiment restent le signal principal.
# NB: "argent" et "facture" (seuls, sans accent) ont été volontairement exclus de la
# liste préjudice d'origine : trop génériques, ils apparaissent aussi dans des avis
# neutres/positifs ("bon rapport qualité prix", "facture reçue à temps") et
# déclencheraient des faux positifs.
SIGNAUX_URGENCE = [
    "urgent", "immediatement", "tout de suite", "depuis plusieurs jours",
    "depuis des semaines", "toujours pas", "aucune reponse", "personne ne repond",
]
SIGNAUX_PREJUDICE = [
    "debite", "rembourser", "remboursement", "paye deux fois", "double debit",
    "perdu", "vol", "securite", "danger", "blesse",
]


# Formes acceptées pour les signaux très courts : mot entier uniquement (« vol » ne doit pas matcher
# « volume », « évolution », « volonté »…), avec ses flexions usuelles (vol, vols, volé, voleur…).
_FORMES_MOT_ENTIER = {
    "vol": r"vol(?:s|e|es|ee|ees|er|ent|eur|eurs|erie|eries)?",
}


def _motif_signal(signal: str) -> "re.Pattern[str]":
    """Un signal doit COMMENCER un mot (jamais en milieu de mot) ; les signaux longs acceptent un suffixe
    (« danger » → « dangereux », « urgent » → « urgente »), les signaux courts sont des mots entiers."""
    debut = r"(?<![a-z0-9])"
    if signal in _FORMES_MOT_ENTIER:
        return re.compile(debut + _FORMES_MOT_ENTIER[signal] + r"(?![a-z0-9])")
    return re.compile(debut + re.escape(signal))


_MOTIFS_URGENCE = [(m, _motif_signal(m)) for m in SIGNAUX_URGENCE]
_MOTIFS_PREJUDICE = [(m, _motif_signal(m)) for m in SIGNAUX_PREJUDICE]


def detecter_signaux(texte: str) -> tuple[list[str], list[str]]:
    """Détecte les mots-clés d'urgence et de préjudice présents dans le texte (comparaison sans accents,
    en début de mot : pas de faux positif sur « volume » ou « évolution »)."""
    if not texte:
        return [], []
    texte_clean = _strip_accents(texte.lower())
    urgence = [m for m, motif in _MOTIFS_URGENCE if motif.search(texte_clean)]
    prejudice = [m for m, motif in _MOTIFS_PREJUDICE if motif.search(texte_clean)]
    return urgence, prejudice


def _est_un_remerciement(texte: str) -> bool:
    """Le TEXTE seul est positif (note ignorée) : client qui remercie pour un problème réglé.

    On n'utilise pas le sentiment du pipeline, car il retombe sur la note quand le texte est peu parlant : avec 5/5,
    « on m'a débité deux fois » y serait « positif » et la plainte disparaîtrait.
    """
    return bool(texte and texte.strip()) and analyser_sentiment(texte, None)[0] == SentimentType.POSITIF


def compute_criticite(note: int, sentiment: str, texte: str = "") -> str:
    """
    Calcule le niveau de criticité basé sur le sentiment déclaré (1=Négatif, 3=Neutre, 5=Positif)
    et le sentiment détecté, puis applique un renfort par mots-clés d'urgence/préjudice qui ne
    peut que faire monter le niveau (jamais le baisser) — sauf si le texte est un remerciement.
    """
    sent = sentiment.lower()
    if sent in ("negative", "negatif") and note <= 2:
        niveau = "critique"
    elif sent in ("negative", "negatif") or note <= 2:
        niveau = "elevee"
    elif sent in ("neutral", "neutre") or note == 3:
        niveau = "moyenne"
    else:
        niveau = "faible"

    if _est_un_remerciement(texte):
        return niveau

    urgence, prejudice = detecter_signaux(texte)
    if (urgence or prejudice) and NIVEAUX_CRITICITE.index(niveau) < NIVEAUX_CRITICITE.index("elevee"):
        niveau = "elevee"
    if urgence and prejudice and niveau != "critique":
        niveau = "critique"

    return niveau


def detect_discordance(note: int, sentiment: str) -> bool:
    """Détecte une anomalie / discordance entre le sentiment déclaré et le sentiment analysé dans le texte."""
    sent = sentiment.lower()
    if note >= 4 and sent in ("negative", "negatif"):
        return True
    if note <= 2 and sent in ("positive", "positif"):
        return True
    return False
