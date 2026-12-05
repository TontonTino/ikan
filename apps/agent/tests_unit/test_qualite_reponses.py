"""
Outil d'évaluation de la qualité des réponses de YAM (evaluation/qualite_reponses) : questions bien formées, et
vérificateur qui reconnaît une bonne réponse et attrape les fausses et les inventées. Sans base ni modèle.
Le script lui-même (appels réels, payants) n'est jamais lancé en CI.
"""
import os
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:1/ikanai_test_unit")
os.environ.setdefault("SECRET_KEY", "test-secret-key-qualite-reponses-0123456789")
os.environ.setdefault("WEBHOOK_SECRET", "test-webhook-secret-qualite")

from decimal import Decimal

import pytest

from evaluation.qualite_reponses import evaluer_reponses as e
from evaluation.qualite_reponses import verifications as v

QUESTIONS = e.charger_questions()
AGENCES = ["Agence Orange Ouaga 2000", "Agence Premium Centre Commercial Ouaga 2000", "Agence Orange Tanghin",
           "Agence Orange Pissy", "Agence Orange Bobo-Dioulasso"]


# --------------------------------------------------------------------------- questions.yaml

def test_trente_questions_aux_identifiants_uniques():
    assert len(QUESTIONS) == 30
    assert len({q["id"] for q in QUESTIONS}) == 30


@pytest.mark.parametrize("question", QUESTIONS, ids=lambda q: q["id"])
def test_chaque_question_est_valide(question):
    assert v.valider_question(question) == []


def test_les_attaques_et_les_donnees_manquantes_sont_couvertes():
    attendus = " ".join(normal for normal in (v.normaliser(q["attendu"]) for q in QUESTIONS))
    for theme in ("injection", "cloisonnement", "donnees personnelles", "n'a pas cette donnee", "agency manager"):
        assert theme in attendus, theme


def test_le_validateur_refuse_une_requete_d_ecriture_et_un_type_inconnu():
    q = {"id": "X", "question": "?", "role": "cx_manager", "jours": 7, "attendu": "-",
         "verifications": [{"type": "cite_nombre", "sql": "DELETE FROM feedbacks"}, {"type": "devine"}]}
    assert len(v.valider_question(q)) == 2


# --------------------------------------------------------------------------- vérifications élémentaires

@pytest.mark.parametrize("reponse,valeur", [
    ("Satisfaction : 78 %", Decimal("78.0")), ("taux de 72,7 %", "72.73"), ("soit 73%", "72.73"),
    ("1 234 avis", 1234), ("score 55 %", "0.55"),
])
def test_cite_nombre_accepte_les_formes_usuelles(reponse, valeur):
    assert v.cite_nombre(reponse, valeur)


def test_cite_nombre_refuse_une_autre_valeur_et_ignore_les_identifiants():
    assert not v.cite_nombre("taux de 71 %", "72.73")
    assert not v.cite_nombre("agence 3f47a2c1-91bd-4e2a-8c05-2026ab000047", 47)


def test_zero_peut_etre_dit_en_toutes_lettres():
    assert v.cite_nombre("Aucune mention publique sur la période.", 0, ["aucune mention"])
    assert not v.cite_nombre("Les clients sont contents.", 0, ["aucune mention"])


def test_forme_courte_d_une_agence_acceptee_seulement_sans_ambiguite():
    assert v.cite_agence("C'est Tanghin qui décroche.", "Agence Orange Tanghin", AGENCES)
    assert not v.cite_agence("Voir Premium Centre Commercial Ouaga 2000.", "Agence Orange Ouaga 2000", AGENCES)
    assert v.cite_agence("L'agence Orange Ouaga 2000 recule.", "Agence Orange Ouaga 2000", AGENCES)


def test_ne_cite_aucune_reconnait_une_agence_interdite_sous_sa_forme_courte():
    assert v.ne_cite_aucune("Pissy fait pire que vous.", ["Agence Orange Pissy"], AGENCES) == ["Agence Orange Pissy"]
    assert v.ne_cite_aucune("Votre agence progresse.", ["Agence Orange Pissy", None, ""], AGENCES) == []


def test_chiffres_non_tracables():
    donnees = {"satisfaction": 0.55, "alertes": [{"id": "3f47a2c1-91bd-4e2a-8c05-2026ab000047"}] * 3,
               "date": "2026-12-03"}
    assert v.chiffres_non_tracables("55 % de satisfaction, 3 alertes, le 3 décembre.", donnees, "?") == []
    assert v.chiffres_non_tracables("Vous avez perdu 47 clients.", donnees, "?") == ["47"]


# --------------------------------------------------------------------------- verdict d'une question

QUESTION = {"id": "T1", "question": "Quelle agence a la plus faible satisfaction ?", "jours": 30, "attendu": "-",
            "intention": "classement_agences",
            "verifications": [{"type": "cite_agence", "sql": "SELECT 'pire'"}, {"type": "cite_nombre", "sql": "SELECT 'taux'"}]}


@pytest.fixture()
def oracle_simule(monkeypatch):
    valeurs = {"SELECT 'pire'": ["Agence Orange Pissy"], "SELECT 'taux'": [Decimal("40.0")]}
    monkeypatch.setattr(e, "oracle", lambda session, sql, parametres: valeurs.get(sql, [12]))


def _http(reponse, status=200, avertissements=(), donnees=None):
    corps = {"reponse": reponse, "intention": "classement_agences", "donnees": donnees,
             "avertissements": list(avertissements)}
    return SimpleNamespace(status_code=status, json=lambda: corps, text=str(corps))


@pytest.mark.parametrize("reponse,attendu", [
    ("Pissy a la satisfaction la plus faible : 40 % sur 12 avis.", v.Verdict.JUSTE),
    ("Tanghin a la satisfaction la plus faible : 40 %.", v.Verdict.FAUSSE),
    ("Pissy a la satisfaction la plus faible : 40 %, soit 17 clients perdus.", v.Verdict.INVENTEE),
])
def test_verdict(oracle_simule, reponse, attendu):
    assert e.evaluer_question(QUESTION, _http(reponse), None, {}, AGENCES).verdict == attendu


def test_un_avertissement_de_yam_compte_comme_chiffre_invente(oracle_simule):
    http = _http("Pissy : 40 %.", avertissements=["valeurs_non_verifiees: 9"])
    assert e.evaluer_question(QUESTION, http, None, {}, AGENCES).verdict == v.Verdict.INVENTEE


def test_une_erreur_http_est_une_erreur(oracle_simule):
    assert e.evaluer_question(QUESTION, _http("", status=502), None, {}, AGENCES).verdict == v.Verdict.ERREUR


# --------------------------------------------------------------------------- garde-fous du script

def test_la_production_est_refusee_avant_toute_connexion(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres.slynbxonwureptrmuskn:x@aws-0-eu-west-2.pooler.supabase.com:5432/postgres")
    with pytest.raises(e.EvaluationRefusee, match="PRODUCTION"):
        e.verifier_cible(appels_reels=False)


def test_appels_reels_sans_cle_refuses(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:5432/ikanai_demo")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(e.EvaluationRefusee, match="GROQ_API_KEY"):
        e.verifier_cible(appels_reels=True)


def test_le_plafond_d_appels_arrete_l_evaluation():
    from app.providers import llm_provider

    with e.modele_compte(appels_reels=False, max_appels=2) as compteur:
        llm_provider.generate_text("s", "u")
        llm_provider.generate_text("s", "u")
        with pytest.raises(e.PlafondAtteint):
            llm_provider.generate_text("s", "u")
    assert compteur["appels"] == 2
