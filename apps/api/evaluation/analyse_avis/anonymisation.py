"""
Préparation de VRAIS avis pour l'étiquetage humain : anonymisation, exclusion des avis de démonstration, échantillonnage.

Fonctions pures (aucune base) : le script scripts/extraire_avis_a_etiqueter.py s'en sert sur la production, en lecture seule.

Ce qui est masqué dans le texte d'un avis :
  - numéros de téléphone (formats burkinabè : 8 chiffres groupés ou non, avec ou sans +226 / 00226)  → [TELEPHONE]
  - adresses e-mail                                                                                → [EMAIL]
  - noms CONNUS de la base (client qui a laissé ses coordonnées, employés de l'organisation)       → [NOM]
  - nom qui suit une civilité ou une présentation (« M. Kaboré », « je m'appelle Awa »)            → [NOM]
Limite assumée : un nom écrit seul, inconnu de la base et sans civilité (« merci à Awa ») n'est pas détectable de façon sûre.
C'est pourquoi les fichiers produits ne quittent jamais l'équipe et ne sont jamais versés dans le dépôt (public).
"""
from __future__ import annotations

import ast
import random
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# 8 chiffres (éventuellement groupés par 2 ou 4 avec espace, point ou tiret), précédés ou non de l'indicatif.
_TELEPHONE = re.compile(r"(?<!\d)(?:(?:\+|00)\s?226[\s.-]?)?(?:\d{2}[\s.-]?){3}\d{2}(?!\d)")
_APRES_CIVILITE = re.compile(
    # Insensible à la casse pour la civilité seulement : le nom, lui, doit commencer par une majuscule.
    r"\b((?i:m\.|mr\.?|mme\.?|mlle\.?|monsieur|madame|mademoiselle|je m'appelle|je m’appelle|mon nom est))\s+"
    r"([A-ZÀ-ÖØ-Þ][\wÀ-ÿ'’-]+(?:\s+[A-ZÀ-ÖØ-Þ][\wÀ-ÿ'’-]+)?)"
)
LONGUEUR_MIN_NOM = 3          # « Ali » oui ; en dessous, trop de faux positifs (« de », « Ba »…)
LONGUEUR_MIN_TEXTE_DEMO = 15  # chaînes plus courtes des scripts de démo : libellés, pas des avis


def _normaliser(texte: str) -> str:
    texte = unicodedata.normalize("NFD", texte.lower())
    return re.sub(r"\s+", " ", "".join(c for c in texte if unicodedata.category(c) != "Mn")).strip()


def masquer(texte: str, noms_connus: Iterable[str] = ()) -> str:
    """Texte d'avis sans téléphone, e-mail ni nom identifiable par la base ou par une civilité."""
    texte = _EMAIL.sub("[EMAIL]", texte)
    texte = _TELEPHONE.sub("[TELEPHONE]", texte)
    texte = _APRES_CIVILITE.sub(lambda m: f"{m.group(1)} [NOM]", texte)
    mots = sorted({m.strip() for nom in noms_connus if nom for m in re.split(r"[\s-]+", nom)
                   if len(m.strip()) >= LONGUEUR_MIN_NOM}, key=len, reverse=True)
    for mot in mots:
        # Mot entier, sans tenir compte des accents ni de la casse (« Kabore » masque aussi « KABORÉ »).
        motif = "".join(f"[{c}{_sans_accent(c)}{c.upper()}{_sans_accent(c).upper()}]" if c.isalpha() else re.escape(c)
                        for c in mot.lower())
        texte = re.sub(rf"(?<![\wÀ-ÿ]){motif}(?![\wÀ-ÿ])", "[NOM]", texte, flags=re.IGNORECASE)
    return texte


def _sans_accent(c: str) -> str:
    return unicodedata.normalize("NFD", c)[0]


def textes_de_demo(racine_api: Path) -> set[str]:
    """Toutes les chaînes longues écrites dans les scripts de démonstration (seed*.py, demo*.py), normalisées.

    Lues dans le CODE (arbre syntaxique, sans rien exécuter) : un nouveau script de démo est pris en compte sans y penser.
    """
    fichiers = [racine_api / "seed.py", *sorted((racine_api / "scripts").rglob("*.py"))]
    textes: set[str] = set()
    for fichier in fichiers:
        if not fichier.is_file() or not re.search(r"(seed|demo)", fichier.name):
            continue
        for noeud in ast.walk(ast.parse(fichier.read_text(encoding="utf-8"))):
            if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str) \
                    and len(noeud.value) >= LONGUEUR_MIN_TEXTE_DEMO:
                textes.add(_normaliser(noeud.value))
    return textes


def est_un_avis_de_demo(commentaire: str, textes_demo: set[str]) -> bool:
    return _normaliser(commentaire) in textes_demo


@dataclass(frozen=True)
class AvisBrut:
    note: int
    commentaire: str
    secteur: str
    noms_connus: tuple[str, ...] = ()


def echantillonner(avis: Sequence[AvisBrut], total: int, graine: int) -> list[AvisBrut]:
    """Échantillon équilibré par note (1 à 5), reproductible avec la même graine.

    Les notes rares sont prises en entier ; la place libérée revient aux autres notes, sans dépasser `total`.
    """
    par_note: dict[int, list[AvisBrut]] = defaultdict(list)
    for a in avis:
        par_note[a.note].append(a)
    hasard = random.Random(graine)
    for groupe in par_note.values():
        hasard.shuffle(groupe)
    choisis: list[AvisBrut] = []
    notes = sorted(par_note)
    while len(choisis) < total and any(par_note[n] for n in notes):
        for n in notes:
            if par_note[n] and len(choisis) < total:
                choisis.append(par_note[n].pop())
    hasard.shuffle(choisis)  # l'ordre de la feuille ne doit pas trahir la note
    return choisis
