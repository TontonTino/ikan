"""
Indépendance vis-à-vis de Groq — quand le modèle ne répond pas, YAM répond avec les chiffres calculés par IKAN AI (mode réduit) :
jamais d'erreur 502 pour une panne du fournisseur, jamais de texte d'avis client, jamais de recommandation inventée.
"""
import uuid

import pytest
import requests

from app.agent import direction, mode_reduit
from app.agent import qa_service
from app.models.enums import UserRole
from app.providers.llm_provider import LLMProviderError
from tests_unit.test_fiabilite_yam import AGENCES, ORG, espion, poser, texte  # noqa: F401


class Panne:
    def __init__(self, erreur):
        self.erreur, self.appels = erreur, 0

    def __call__(self, *a, **k):
        self.appels += 1
        raise self.erreur


@pytest.fixture(params=[LLMProviderError("quota"), requests.ConnectionError("réseau")], ids=["fournisseur", "reseau"])
def panne(request, espion, monkeypatch):  # noqa: F811
    p = Panne(request.param)
    monkeypatch.setattr(qa_service.llm_provider, "generate_text", p)
    return p


def test_alertes_en_mode_reduit(panne):
    res = poser("Y a-t-il des alertes critiques ?")
    assert res["reponse"].startswith(mode_reduit.ENTETE)
    assert "4 alertes : 4 critiques." in res["reponse"] and "Agence Tunis Bourguiba (4)" in res["reponse"]
    assert "Attente" not in res["reponse"]               # le commentaire du client ne sort jamais
    assert res["avertissements"] == ["mode_reduit"] and panne.appels == 1


def test_resume_en_mode_reduit(panne):
    res = poser("Fais-moi un résumé de la semaine")
    assert res["reponse"].startswith(mode_reduit.ENTETE) and "4 avis reçus sur la période." in res["reponse"]


def test_recommandations_sans_modele_aucune_suggestion(panne):
    res = poser("Que me recommandes-tu de faire en priorité ?")
    assert res["reponse"].startswith(mode_reduit.ENTETE) and mode_reduit.SANS_MISE_EN_FORME in res["reponse"]
    assert "Ces suggestions sont fondées" not in res["reponse"] and "Reprendre" not in res["reponse"]


def test_une_panne_pendant_la_correction_garde_la_premiere_reponse_signalee(espion, monkeypatch):  # noqa: F811
    reponses = [texte("Il y a 99 alertes critiques.")]

    def llm(*a, **k):
        if reponses:
            return reponses.pop(0)
        raise LLMProviderError("panne")

    monkeypatch.setattr(qa_service.llm_provider, "generate_text", llm)
    res = poser("Y a-t-il des alertes critiques ?")
    assert "99" in res["reponse"] and any(a.startswith("valeurs_non_verifiees") for a in res["avertissements"])


@pytest.mark.parametrize("intention,donnees,attendu", [
    ("statistiques_theme", {"par_theme": {"accueil": 3, "attente": 1}}, "accueil : 3 avis (75 %)"),
    ("evolution_satisfaction", [{"periode": "S1", "sentiment_moyen": 0.4, "nombre_feedbacks": 5},
                                {"periode": "S2", "sentiment_moyen": 0.7, "nombre_feedbacks": 8}], "en hausse entre S1 et S2"),
    ("problemes_recurrents", [{"agence_nom": "Gounghin", "theme": "attente", "occurrences": 4}], "Gounghin — attente : 4 fois"),
    ("classement_agences", {"total_feedbacks": 10, "satisfaction_globale_pct": 60.0, "classement_complet": [
        {"agence_nom": "A", "satisfaction_pct": 40.0, "nb_feedbacks": 5}, {"agence_nom": "B", "satisfaction_pct": 80.0, "nb_feedbacks": 5}]},
     "A : 40 % (5 avis)"),
    ("tendances_anomalies", {"periode_actuelle": {"total": 6}, "periode_precedente": {"total": 4}, "anomalies": []}, "Aucune anomalie"),
    ("resume_periode", {"total": 0}, "Aucun avis reçu"),
    ("intention_inconnue", None, mode_reduit.SANS_MISE_EN_FORME),
    ("statistiques_theme", "données inattendues", mode_reduit.SANS_MISE_EN_FORME),
])
def test_mises_en_forme(intention, donnees, attendu):
    r = mode_reduit.reponse_sans_modele(intention, donnees)
    assert r.startswith(mode_reduit.ENTETE) and attendu in r


def test_yam_direction_en_mode_reduit(monkeypatch):
    tableau = {"mois_courant": "2026-12", "synthese": "Satisfaction clients stable."}
    monkeypatch.setattr(direction, "recuperer_faits", lambda jeton: (tableau, {}))
    monkeypatch.setattr(direction, "fiche_de_faits", lambda t, c: "fiche")
    monkeypatch.setattr(direction, "repli", lambda t: "Synthèse calculée.")
    monkeypatch.setattr(direction.llm_provider, "generate_text", Panne(LLMProviderError("quota")))
    r = direction.repondre("Pourquoi ?", "jeton")
    assert r["controle"] == "mode_reduit" and r["reponse"] == f"{mode_reduit.ENTETE}\n\nSynthèse calculée."
