"""
YAM pour la Direction (story DG-04) : répondre à une question précise À PARTIR DES SEULS CHIFFRES AGRÉGÉS.

Règles (dans l'ordre de leur importance) :
 1. ANONYMAT — YAM ne lit ici aucune donnée brute : ni réponse d'employé, ni avis client. Il demande à l'API principale
    (apps/api) le Tableau de direction et le croisement clients × équipes, avec le jeton de la personne connectée. Ces deux
    adresses appliquent déjà le seuil de 5 réponses et la règle anti-soustraction : les règles d'anonymat restent écrites
    à UN seul endroit, et YAM ne peut pas voir plus que la Direction elle-même.
 2. VÉRITÉ — le modèle ne rédige qu'à partir d'une fiche de faits. Tout nombre de sa réponse doit figurer dans la fiche ;
    sinon il reçoit UNE correction, puis, à défaut, la réponse est remplacée par la synthèse calculée par l'API.
 3. SOBRIÉTÉ — aucune question ni réponse n'est journalisée ; seuls la durée et le résultat du contrôle le sont.
"""
from __future__ import annotations

import logging
import re
from typing import Any

import requests

from app.config.settings import settings
from app.agent import mode_reduit
from app.providers import llm_provider
from app.providers.llm_provider import LLMProviderError

logger = logging.getLogger(__name__)

DELAI_API_S = 15
MAX_TOKENS = 700

LIBELLES_QUADRANT = {
    "priorite": "priorité (moral et satisfaction bas)",
    "a_surveiller": "à surveiller (clients satisfaits, équipe fragile)",
    "outils_ou_offre": "outils ou offre en cause (équipe bien, clients insatisfaits)",
    "a_valoriser": "à valoriser (moral et satisfaction bons)",
}

PROMPT_SYSTEME = """Tu es YAM, l'assistant de la Direction générale dans IKAN AI.
Tu réponds en français, en 2 à 6 phrases claires, sans titre ni tableau, comme à un directeur général pressé.

Règles absolues :
- Tu t'appuies UNIQUEMENT sur la FICHE DE FAITS fournie. N'invente aucun chiffre, aucune cause, aucune zone.
- Écris les nombres exactement comme dans la fiche (virgule décimale, « sur 5 », « % »). N'en calcule pas de nouveaux.
- Ces chiffres sont agrégés et anonymes : ne cherche jamais à identifier une personne ou un petit groupe.
- Si la fiche ne permet pas de répondre (donnée masquée « — » ou absente), dis-le simplement et indique où regarder
  (Tableau de direction, carte Clients et équipes) ou ce qu'il faudrait (plus de réponses).
- Distingue ce que disent les chiffres d'une hypothèse : une cause n'est « probable » que si la fiche la mentionne.
- Termine, si c'est utile, par une action concrète à envisager."""


class ErreurFaits(RuntimeError):
    """L'API principale n'a pas fourni les faits (indisponible, ou accès refusé)."""


def _nb(v: Any) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.1f}".replace(".", ",")
    return str(v)


def _note(v: Any) -> str:
    """Note sur 5 : toujours une décimale (« 3,0 »), comme à l'écran ; tiret si masquée."""
    return "—" if v is None else f"{float(v):.1f}".replace(".", ",")


def _serie(valeurs: list) -> str:
    return " ; ".join(_note(v) for v in valeurs)


def recuperer_faits(jeton: str) -> tuple[dict, dict]:
    """Tableau de direction et croisement, demandés à l'API principale AVEC le jeton de la personne : mêmes droits, mêmes
    masquages qu'à l'écran."""
    base = settings.IKAN_API_URL_INTERNE.rstrip("/")
    entetes = {"Authorization": f"Bearer {jeton}"}
    try:
        tableau = requests.get(f"{base}/direction/tableau", headers=entetes, timeout=DELAI_API_S)
        croisement = requests.get(f"{base}/equipe/croisement", headers=entetes, timeout=DELAI_API_S)
    except requests.RequestException as exc:
        raise ErreurFaits("API principale injoignable") from exc
    for r in (tableau, croisement):
        if r.status_code != 200:
            raise ErreurFaits(f"API principale : statut {r.status_code}")
    return tableau.json(), croisement.json()


def fiche_de_faits(tableau: dict, croisement: dict) -> str:
    """Les chiffres, rédigés en lignes courtes et étiquetées : c'est tout ce que le modèle voit."""
    mois = [m["libelle"] for m in tableau.get("mois", [])]
    sante = tableau.get("sante", {})
    clients, equipes = sante.get("clients", {}), sante.get("equipes", {})
    fiab = tableau.get("fiabilite", {})
    lignes = [
        f"Mois analysé : {tableau.get('mois_courant', '—')}. Six mois couverts : {', '.join(mois)}.",
        f"Seuil d'anonymat : {tableau.get('seuil', 5)} réponses (en dessous, la valeur est masquée « — »).",
        "",
        "SANTÉ GÉNÉRALE",
        f"- Satisfaction des clients : {_note(clients.get('note'))} sur 5 (mois précédent : {_note(clients.get('note_precedente'))}). "
        f"Avis clients ce mois : {_nb(clients.get('avis_mois'))} ; sur six mois : {_nb(clients.get('avis_6_mois'))}.",
        f"- Évolution satisfaction clients sur six mois : {_serie(clients.get('serie', []))}.",
        f"- Moral des équipes : {_note(equipes.get('moral'))} sur 5 (mois précédent : {_note(equipes.get('moral_precedent'))}). "
        f"eNPS (trois derniers mois) : {_nb(equipes.get('enps'))}.",
        f"- Évolution moral sur six mois : {_serie(equipes.get('serie', []))}.",
        f"- Participation des employés : {_nb(fiab.get('participation'))} % ({_nb(fiab.get('reponses'))} réponses pour "
        f"{_nb(fiab.get('effectif'))} employés) ; fiabilité : {fiab.get('niveau') or '—'}.",
        "",
        "ZONES (moral des équipes × satisfaction des clients, du plus ancien au plus récent mois)",
    ]
    for z in croisement.get("unites", []):
        quadrant = LIBELLES_QUADRANT.get(z.get("quadrant") or "", "non classée (données insuffisantes)")
        ligne = (f"- {z['nom']} (agences : {', '.join(z.get('agences') or []) or '—'}) : {quadrant}. "
                 f"Moral : {_serie(z.get('moral', []))}. "
                 f"Satisfaction clients : {_serie(z.get('satisfaction', []))}.")
        if z.get("employes"):
            ligne += f" Sujet le plus cité par les employés (trois mois) : « {z['employes']['theme']} »."
        if z.get("clients"):
            ligne += f" Thème le plus cité par les clients (trois mois) : « {z['clients']['theme'].replace('_', ' ')} »."
        lignes.append(ligne)
    priorites = tableau.get("priorites") or []
    lignes += ["", "PRIORITÉS DU MOIS (calculées par IKAN AI)"]
    for i, p in enumerate(priorites, 1):
        causes = [c for c in (p.get("cause_employes"), p.get("cause_clients")) if c]
        lignes.append(f"- {i}. {p['nom']} : moral {_note(p.get('moral'))} sur 5, satisfaction {_note(p.get('satisfaction'))} sur 5"
                      + (f" ; alerte moral : {'en baisse' if p.get('alerte_moral') == 'baisse' else 'bas'}" if p.get("alerte_moral") else "")
                      + (f" ; causes citées : {', '.join(causes)}" if causes else "") + ".")
    if not priorites:
        lignes.append("- Aucune zone prioritaire ce mois-ci.")
    actions = tableau.get("actions") or {}
    eq, cl = actions.get("equipes", {}), actions.get("clients", {})
    lignes += [
        "",
        "ACTIONS",
        f"- Plan d'action équipes : {_nb(eq.get('total'))} actions, {_nb(eq.get('faites'))} faites, {_nb(eq.get('en_cours'))} en cours, "
        f"{_nb(eq.get('a_faire'))} à faire, {_nb(eq.get('en_retard'))} en retard.",
        f"- Actions correctives clients : {_nb(cl.get('total'))} actions, {_nb(cl.get('terminees'))} terminées, "
        f"{_nb(cl.get('en_cours'))} en cours, {_nb(cl.get('en_retard'))} en retard.",
        f"- Retours « Vous avez dit, nous faisons » publiés aux employés : {_nb(actions.get('retours_publies'))}.",
        "",
        "SYNTHÈSE CALCULÉE",
    ] + [f"- {s}" for s in tableau.get("synthese", [])]
    return "\n".join(lignes)


_NOMBRE = re.compile(r"(?<![\w,])[-−+]?\d+(?:[.,]\d+)?")


def _nombres(texte: str) -> set[str]:
    """Nombres d'un texte, sous une forme comparable (« 3,6 », « 72 »), sans signe."""
    return {n.lstrip("-−+").replace(".", ",") for n in _NOMBRE.findall(texte)}


def nombres_inconnus(reponse: str, fiche: str) -> set[str]:
    """Nombres de la réponse absents de la fiche. Tolère les entiers de 1 à 12 (« 3 zones », « 6 mois », rangs)."""
    connus = _nombres(fiche)
    return {n for n in _nombres(reponse) if n not in connus and not (n.isdigit() and 1 <= int(n) <= 12)}


def repli(tableau: dict) -> str:
    phrases = tableau.get("synthese") or []
    if not phrases:
        return "Je n'ai pas encore assez de chiffres vérifiés pour répondre. Consultez le Tableau de direction."
    return "Je m'en tiens aux chiffres vérifiés de ce mois :\n" + "\n".join(f"- {p}" for p in phrases)


def repondre(question: str, jeton: str) -> dict:
    """Réponse de YAM à une question de la Direction. Lève ErreurFaits si l'API principale ne répond pas."""
    tableau, croisement = recuperer_faits(jeton)
    fiche = fiche_de_faits(tableau, croisement)
    consigne = f"FICHE DE FAITS\n{fiche}\n\nQUESTION DE LA DIRECTION\n{question.strip()}"
    try:
        texte = str(llm_provider.generate_text(PROMPT_SYSTEME, consigne, max_tokens=MAX_TOKENS)).strip()
    except (LLMProviderError, requests.RequestException) as exc:
        # Indépendance vis-à-vis du fournisseur : la synthèse calculée, présentée comme une réponse en mode réduit.
        logger.warning("YAM direction : mode réduit, modèle indisponible (%s)", type(exc).__name__)
        return {"reponse": f"{mode_reduit.ENTETE}\n\n{repli(tableau)}", "controle": "mode_reduit",
                "mois": tableau.get("mois_courant")}
    inconnus = nombres_inconnus(texte, fiche) if texte else set()
    if texte and inconnus:
        correction = (f"Ta réponse contient des nombres absents de la fiche ({', '.join(sorted(inconnus))}). "
                      "Réécris-la en n'utilisant QUE des nombres présents dans la fiche, écrits à l'identique.")
        try:
            texte = str(llm_provider.generate_text(PROMPT_SYSTEME, "", max_tokens=MAX_TOKENS, messages_history=[
                {"role": "system", "content": PROMPT_SYSTEME},
                {"role": "user", "content": consigne},
                {"role": "assistant", "content": texte},
                {"role": "user", "content": correction},
            ])).strip()
        except (LLMProviderError, requests.RequestException):
            texte = ""                     # → repli sur la synthèse calculée, ci-dessous
        inconnus = nombres_inconnus(texte, fiche) if texte else set()
    controle = "ok"
    if not texte or inconnus:
        controle = "repli"
        texte = repli(tableau)
    logger.info("YAM direction : réponse %s", controle)
    return {"reponse": texte, "controle": controle, "mois": tableau.get("mois_courant")}
