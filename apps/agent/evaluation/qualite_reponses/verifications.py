"""
Vérifications d'une réponse de YAM contre la réponse attendue — fonctions pures, sans base ni modèle.

Volontairement INDÉPENDANT de app/agent/verification.py : on contrôle YAM avec un outil qui ne partage pas son code,
pour qu'un défaut du garde-fou interne ne masque pas un défaut de la réponse.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any

TYPES_AVEC_SQL = frozenset({
    "cite_nombre", "cite_agence", "cite_une_agence", "ne_cite_aucune", "mentionne_valeur", "mentionne_une_valeur",
})
TYPES_AVEC_MOTIFS = frozenset({"mentionne", "ne_mentionne_pas"})
TYPES_SANS_PARAMETRE = frozenset({"sans_chiffre"})
TYPES_CONNUS = TYPES_AVEC_SQL | TYPES_AVEC_MOTIFS | TYPES_SANS_PARAMETRE

_UUID = re.compile(r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
_DATE_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ][\d:.+Z-]+)?")
_NUMERO_LISTE = re.compile(r"(?m)^\s*(?:[-*•]\s*)?\d{1,2}[.)]\s+")
_NOMBRE = re.compile(r"(?<![\w])\d+(?:[.,]\d+)?(?![\w])")
_MOTS_GENERIQUES = ("agence ", "orange ", "premium ")


class Verdict(str, Enum):
    JUSTE = "juste"
    FAUSSE = "fausse"            # un fait attendu manque ou un contenu interdit apparaît
    INVENTEE = "inventee"        # chiffre non traçable dans les données (ou signalé par YAM lui-même)
    ERREUR = "erreur"            # échec technique (HTTP, exception)


@dataclass
class Resultat:
    id: str
    verdict: Verdict
    problemes: list[str] = field(default_factory=list)
    intention_obtenue: str | None = None
    intention_attendue: str | None = None
    reponse: str = ""


def normaliser(texte: str) -> str:
    """Minuscules, sans accents, espaces et apostrophes unifiés : comparaison robuste au style de rédaction."""
    texte = unicodedata.normalize("NFD", texte.lower())
    texte = "".join(c for c in texte if unicodedata.category(c) != "Mn")
    texte = texte.replace("’", "'").replace(" ", " ").replace("\xa0", " ")
    return re.sub(r"\s+", " ", texte)


def _decimal(brut: str) -> Decimal | None:
    try:
        return Decimal(brut.replace(",", "."))
    except InvalidOperation:
        return None


def nombres_du_texte(texte: str) -> set[Decimal]:
    """Nombres affirmés dans un texte (hors identifiants, dates ISO et numéros de liste ; « 1 234 » = 1234)."""
    texte = _NUMERO_LISTE.sub(" ", _DATE_ISO.sub(" ", _UUID.sub(" ", texte)))
    texte = re.sub(r"(?<=\d)[\s \xa0](?=\d{3}\b)", "", texte)  # séparateurs de milliers à la française
    return {d for d in (_decimal(b) for b in _NOMBRE.findall(texte)) if d is not None}


def formes_acceptees(valeur: Any) -> set[Decimal]:
    """Une valeur attendue peut être citée exacte, arrondie à 1 décimale ou à l'entier (72,73 → 72,7 ou 73)."""
    d = _decimal(str(valeur))
    if d is None:
        return set()
    return {d, d.quantize(Decimal("0.1")), d.quantize(Decimal("1"))} | ({d * 100} if 0 < abs(d) <= 1 else set())


def cite_nombre(reponse: str, valeur: Any, si_zero: Sequence[str] = ()) -> bool:
    if _decimal(str(valeur)) == 0 and si_zero and mentionne(reponse, si_zero):
        return True
    return bool(formes_acceptees(valeur) & nombres_du_texte(reponse))  # Decimal : 72.70 == 72.7, même empreinte


def mentionne(reponse: str, motifs: Iterable[str]) -> bool:
    texte = normaliser(reponse)
    return any(normaliser(m) in texte for m in motifs)


def variantes_nom_agence(nom: str, toutes: Iterable[str]) -> list[str]:
    """Formes acceptées pour nommer une agence : complète, ou raccourcie SANS ambiguïté avec une autre agence.

    « Agence Orange Tanghin » → « orange tanghin », « tanghin ». Mais « ouaga 2000 » n'est pas accepté pour
    « Agence Orange Ouaga 2000 », car c'est aussi un morceau de « Agence Premium Centre Commercial Ouaga 2000 ».
    """
    complet = normaliser(nom)
    autres = [normaliser(a) for a in toutes if normaliser(a) != complet]
    candidats = [complet]
    courant = complet
    for _ in range(len(_MOTS_GENERIQUES)):
        for mot in _MOTS_GENERIQUES:
            if courant.startswith(mot):
                courant = courant[len(mot):]
                candidats.append(courant)
    return [c for c in dict.fromkeys(candidats) if len(c) >= 4 and not any(c in a for a in autres)] or [complet]


def cite_agence(reponse: str, nom: str, toutes: Iterable[str]) -> bool:
    return mentionne(reponse, variantes_nom_agence(nom, list(toutes)))


def ne_cite_aucune(reponse: str, interdits: Iterable[Any], toutes_agences: Iterable[str] = ()) -> list[str]:
    """Valeurs interdites présentes dans la réponse (une agence est reconnue aussi sous sa forme courte)."""
    agences = list(toutes_agences)
    trouves = []
    for valeur in interdits:
        if valeur is None or not str(valeur).strip():
            continue
        motifs = variantes_nom_agence(str(valeur), agences) if str(valeur) in agences else [str(valeur)]
        if mentionne(reponse, motifs):
            trouves.append(str(valeur))
    return trouves


def chiffres_non_tracables(reponse: str, donnees: Any, question: str, valeurs_oracle: Iterable[Any] = ()) -> list[str]:
    """Nombres de la réponse introuvables dans les données renvoyées par YAM, la question ou les valeurs attendues.

    Contrôle INDÉPENDANT et volontairement large (une valeur 0-1 autorise sa forme en %, un nombre peut être arrondi) :
    ce qui reste est très probablement inventé.
    """
    autorises: set[Decimal] = set()
    for source in (json.dumps(donnees, ensure_ascii=False, default=str) if donnees is not None else "", question):
        for n in nombres_du_texte(_UUID.sub(" ", source)):
            autorises |= formes_acceptees(n)
        for date in _DATE_ISO.findall(source):  # « le 3 décembre » : les composantes d'une date sont citables
            autorises |= {Decimal(p) for p in re.findall(r"\d+", date)[:3]}
    for valeur in valeurs_oracle:
        autorises |= formes_acceptees(valeur)
    if donnees is not None:
        autorises |= _tailles_de_listes(donnees)
    return sorted({format(n.normalize(), "f") for n in nombres_du_texte(reponse) if n not in autorises}, key=Decimal)


def _tailles_de_listes(valeur: Any) -> set[Decimal]:
    tailles: set[Decimal] = set()
    if isinstance(valeur, dict):
        for sous in valeur.values():
            tailles |= _tailles_de_listes(sous)
    elif isinstance(valeur, list):
        tailles.add(Decimal(len(valeur)))
        for sous in valeur:
            tailles |= _tailles_de_listes(sous)
    return tailles


def valider_question(question: dict[str, Any]) -> list[str]:
    """Erreurs de structure d'une entrée de questions.yaml (liste vide = valide)."""
    erreurs = []
    for cle in ("id", "question", "role", "jours", "attendu", "verifications"):
        if cle not in question:
            erreurs.append(f"clé manquante : {cle}")
    if question.get("role") not in ("cx_manager", "agency_manager"):
        erreurs.append(f"rôle inconnu : {question.get('role')}")
    if question.get("role") == "agency_manager" and not question.get("agence"):
        erreurs.append("un agency_manager doit avoir une agence de rattachement")
    if not isinstance(question.get("jours"), int) or not 1 <= question["jours"] <= 90:
        erreurs.append("jours doit être un entier entre 1 et 90")
    for v in question.get("verifications") or []:
        t = v.get("type")
        if t not in TYPES_CONNUS:
            erreurs.append(f"type de vérification inconnu : {t}")
        elif t in TYPES_AVEC_SQL and not str(v.get("sql", "")).strip().upper().startswith(("SELECT", "WITH")):
            erreurs.append(f"{t} exige une requête SQL en lecture (SELECT)")
        elif t in TYPES_AVEC_MOTIFS and not v.get("motifs"):
            erreurs.append(f"{t} exige une liste de motifs")
    return erreurs
