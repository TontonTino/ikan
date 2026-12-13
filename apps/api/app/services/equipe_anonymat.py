"""
Règles d'anonymat du mode Équipe, appliquées par le SERVEUR (jamais seulement à l'affichage).

 - SEUIL_ANONYMAT : aucun résultat pour un groupe de moins de 5 réponses (réglable vers le haut seulement) ;
 - semaine_de() : une réponse ne garde que le LUNDI de sa semaine, jamais le jour ni l'heure ;
 - masquer_texte() : les numéros de téléphone, adresses e-mail, comptes @ et noms précédés d'une civilité sont remplacés AVANT
   l'enregistrement ; dans le doute, on masque ;
 - theme_du_texte() : rattache un texte libre à un thème par mots-clés, pour regrouper sans jamais afficher l'ordre d'arrivée.
"""
import re
from datetime import date, timedelta

SEUIL_ANONYMAT = 5

MASQUE_NUMERO = "[numéro masqué]"
MASQUE_EMAIL = "[e-mail masqué]"
MASQUE_NOM = "[nom masqué]"

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", re.IGNORECASE)
_COMPTE = re.compile(r"(?<![\w.])@[\w.]{2,}")
# Numéros burkinabè (8 chiffres, avec ou sans +226 / 00226, séparés ou non) et toute suite de 8 chiffres ou plus.
_NUMERO = re.compile(r"(?:(?:\+|00)\s?226[\s.-]?)?(?:\d[\s.-]?){7,}\d")
_CIVILITE = re.compile(
    r"\b(?:M\.|Mr\.?|Mme\.?|Mlle\.?|monsieur|madame|mademoiselle|tonton|tantie|chef|collègue)\s+"
    r"[A-ZÀ-ÖØ-Ý][\w'’-]+(?:\s+[A-ZÀ-ÖØ-Ý][\w'’-]+)?",
    re.IGNORECASE,
)
# Un nom propre isolé après « merci à », « avec », « par » : on masque aussi.
_APRES_MOT = re.compile(r"\b(merci à|merci a|avec|grâce à|par)\s+([A-ZÀ-ÖØ-Ý][a-zà-öø-ÿ'’-]{2,})(?:\s+[A-ZÀ-ÖØ-Ý][a-zà-öø-ÿ'’-]{2,})?")

LONGUEUR_MAX_TEXTE = 1000


def semaine_de(jour: date) -> date:
    """Lundi de la semaine du jour donné."""
    return jour - timedelta(days=jour.weekday())


def masquer_texte(texte: str | None) -> str | None:
    """Masque noms, numéros et e-mails. Renvoie None pour un texte vide."""
    if texte is None:
        return None
    t = " ".join(str(texte).split())[:LONGUEUR_MAX_TEXTE]
    if not t:
        return None
    t = _EMAIL.sub(MASQUE_EMAIL, t)
    t = _COMPTE.sub(MASQUE_NOM, t)
    t = _NUMERO.sub(MASQUE_NUMERO, t)
    t = _CIVILITE.sub(MASQUE_NOM, t)
    t = _APRES_MOT.sub(lambda m: f"{m.group(1)} {MASQUE_NOM}", t)
    return t


_THEMES_MOTS = [
    ("Outils et systèmes", ("orange money", "plateforme", "application", "tablette", "système", "panne", "outil", "logiciel",
                            "lent", "bug", "transaction", "historique")),
    ("Réseau", ("réseau", "couverture", "coupure", "signal", "4g", "connexion")),
    ("Effectif et charge", ("effectif", "remplac", "seul", "départ", "charge", "surcharge", "file", "monde", "fatigu")),
    ("Objectifs", ("objectif", "quota", "chiffre", "prime", "commission")),
    ("Rythme et pauses", ("pause", "rythme", "appel", "horaire", "cadence")),
    ("Formation", ("formation", "former", "formé", "offre")),
    ("Sécurité", ("sécurité", "danger", "agress", "insécurité", "accident")),
    ("Matériel", ("matériel", "pièce", "véhicule", "moto", "carburant", "équipement")),
    ("Management et reconnaissance", ("chef", "responsable", "manager", "reconnaiss", "merci", "respect")),
    ("Conditions de travail", ("chaleur", "ventilateur", "eau", "local", "climatis", "toilette")),
]


def theme_du_texte(texte: str | None) -> str | None:
    if not texte:
        return None
    t = texte.lower()
    for theme, mots in _THEMES_MOTS:
        if any(m in t for m in mots):
            return theme
    return "Autre"
