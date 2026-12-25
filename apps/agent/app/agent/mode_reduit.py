"""
Indépendance vis-à-vis du fournisseur du modèle de langage (Groq) : le MODE RÉDUIT de YAM.

Quand le modèle ne répond pas (panne, quota, clé absente, réponse vide), YAM ne renvoie plus une erreur : il répond avec les
chiffres DÉJÀ calculés par IKAN AI pour la question, mis en phrases par le code, sans interprétation ni recommandation, et dit
clairement qu'il fonctionne en mode réduit. Aucun nouveau fournisseur, aucune nouvelle clé, aucune donnée envoyée ailleurs.

Chaque intention a sa mise en forme ; une intention sans mise en forme dédiée reçoit un message court qui invite à consulter le
tableau de bord. Jamais de texte d'avis client dans ces réponses : seulement des nombres, des agences et des thèmes.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from app.agent import calculs

ENTETE = ("YAM fonctionne en mode réduit : le service de rédaction ne répond pas pour le moment. "
          "Voici les chiffres calculés par IKAN AI, sans analyse.")
SANS_MISE_EN_FORME = ("Je ne peux pas rédiger cette analyse pour le moment. Les chiffres détaillés restent disponibles dans "
                      "le tableau de bord ; réessayez dans quelques minutes.")
LIBELLES_CRITICITE = {"critique": "critiques", "elevee": "d'urgence élevée", "moyenne": "d'urgence moyenne", "faible": "d'urgence faible"}


def _pct(v: Optional[float]) -> str:
    if v is None:
        return "—"
    return (f"{v:.0f}" if float(v).is_integer() else f"{v:.1f}".replace(".", ",")) + " %"


def _n(n: int, singulier: str, pluriel: str) -> str:
    return f"{n} {singulier if n == 1 else pluriel}"


def _liste(lignes: list[str]) -> str:
    return "\n".join(f"- {ligne}" for ligne in lignes)


def _themes(themes: list[dict[str, Any]], cle_nombre: str = "nombre") -> str:
    return ", ".join(f"{t['theme']} ({t[cle_nombre]}, {_pct(t.get('pourcentage'))})" for t in themes[:3]) or "aucun"


def _resume_periode(d: dict[str, Any]) -> str:
    c = calculs.resume_periode(d)
    total = d.get("total", 0)
    if not total:
        return "Aucun avis reçu sur la période."
    return _liste([
        f"{_n(total, 'avis reçu', 'avis reçus')} sur la période.",
        f"{c['part_critiques']['nombre']} critiques ({_pct(c['part_critiques']['pourcentage'])}) et "
        f"{c['part_elevees']['nombre']} d'urgence élevée ({_pct(c['part_elevees']['pourcentage'])}).",
        f"Thèmes les plus cités : {_themes(c['top_themes'])}.",
    ])


def _alertes(d: list[dict[str, Any]]) -> str:
    c = calculs.alertes(d)
    if not c["nombre_alertes"]:
        return "Aucune alerte critique ou d'urgence élevée sur la période."
    niveaux = ", ".join(f"{v['nombre']} {LIBELLES_CRITICITE.get(k, k)}" for k, v in sorted(c["par_criticite"].items()))
    lignes = [f"{_n(c['nombre_alertes'], 'alerte', 'alertes')} : {niveaux}."]
    if c["par_agence"]:
        lignes.append("Agences les plus concernées : "
                      + ", ".join(f"{a['agence_nom']} ({a['nombre']})" for a in c["par_agence"][:3]) + ".")
    if c["par_theme"]:
        lignes.append("Thèmes : " + _themes(c["par_theme"]) + ".")
    return _liste(lignes)


def _statistiques_theme(d: dict[str, Any]) -> str:
    c = calculs.repartition_themes(d.get("par_theme", {}))
    if not c["total_feedbacks"]:
        return "Aucun avis sur la période."
    return _liste([f"{t['theme']} : {t['nombre']} avis ({_pct(t['pourcentage'])})" for t in c["themes"][:6]])


def _evolution(d: list[dict[str, Any]]) -> str:
    c = calculs.evolution(d)
    if c["sens"] == "indeterminee":
        return "Pas assez de périodes avec des avis pour établir une tendance."
    sens = {"hausse": "en hausse", "baisse": "en baisse", "stable": "stable"}[c["sens"]]
    return _liste([f"Ton moyen des avis {sens} entre {c['de_periode']} et {c['a_periode']}.",
                   f"Avis : {c['feedbacks_premiere_periode']} puis {c['feedbacks_derniere_periode']}."])


def _classement(d: dict[str, Any]) -> str:
    agences = d.get("classement_complet") or []
    if not agences:
        return "Aucune agence n'a reçu d'avis sur la période."
    lignes = [f"Satisfaction globale : {_pct(d.get('satisfaction_globale_pct'))} sur {_n(d.get('total_feedbacks', 0), 'avis', 'avis')}."]
    lignes += [f"{a['agence_nom']} : {_pct(a['satisfaction_pct'])} ({a['nb_feedbacks']} avis)"
               + (" — volume faible" if a.get("volume_faible") else "") for a in agences[:8]]
    if len(agences) > 8:
        lignes.append(f"et {len(agences) - 8} autres agences dans le tableau de bord.")
    return "Agences, de la moins à la plus satisfaisante :\n" + _liste(lignes)


def _recurrents(d: list[dict[str, Any]]) -> str:
    if not d:
        return "Aucun problème récurrent détecté sur la période."
    return "Thèmes signalés plusieurs fois dans la même agence :\n" + _liste(
        [f"{r['agence_nom']} — {r['theme']} : {r['occurrences']} fois" for r in d[:6]])


def _tendances(d: dict[str, Any]) -> str:
    anomalies = d.get("anomalies") or []
    actuelle, precedente = d.get("periode_actuelle") or {}, d.get("periode_precedente") or {}
    lignes = [f"Avis : {actuelle.get('total', 0)} sur la période, {precedente.get('total', 0)} sur la précédente."]
    lignes += [a["description"] for a in anomalies[:4] if a.get("description")]
    if not anomalies:
        lignes.append("Aucune anomalie détectée.")
    return _liste(lignes)


MISES_EN_FORME: dict[str, Callable[[Any], str]] = {
    "resume_periode": _resume_periode,
    "alertes_critiques": _alertes,
    "statistiques_theme": _statistiques_theme,
    "evolution_satisfaction": _evolution,
    "classement_agences": _classement,
    "problemes_recurrents": _recurrents,
    "tendances_anomalies": _tendances,
}


def reponse_sans_modele(intention: str, donnees: Any) -> str:
    """Réponse rédigée par le code, en-tête « mode réduit » compris. Ne lève jamais."""
    mise_en_forme = MISES_EN_FORME.get(intention)
    try:
        corps = mise_en_forme(donnees) if mise_en_forme else SANS_MISE_EN_FORME
    except Exception:  # noqa: BLE001 — données inattendues : message générique plutôt qu'une erreur
        corps = SANS_MISE_EN_FORME
    return f"{ENTETE}\n\n{corps}"
