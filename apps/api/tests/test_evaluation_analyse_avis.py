"""
Intégrité du jeu d'évaluation de l'analyse des avis, et bon fonctionnement de l'évaluateur.

Ces tests ne fixent AUCUN seuil de précision : ils garantissent que la mesure reste fiable (jeu bien formé, anonymisé,
évaluateur déterministe). Les chiffres eux-mêmes sont dans evaluation/analyse_avis/RAPPORT.md.
"""
import re

import pytest

from evaluation.analyse_avis import evaluer
from evaluation.analyse_avis.evaluer import CRITICITES, DIFFICULTES, SENTIMENTS

JEU = evaluer.charger_jeu()

# Montants (« 50 000 », « 15000f ») autorisés ; numéros de téléphone burkinabè (8 chiffres, indicatif 226) interdits.
_TELEPHONE = re.compile(r"(?:\+|00)?226[\s.-]?\d{2}|(?<!\d)\d{2}[\s.-]?\d{2}[\s.-]?\d{2}[\s.-]?\d{2}(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.\w+")


def test_le_jeu_compte_au_moins_200_avis_aux_identifiants_uniques():
    assert len(JEU) >= 200
    assert len({a.id for a in JEU}) == len(JEU)
    assert len({a.texte.strip().lower() for a in JEU}) == len(JEU), "doublon de texte"


@pytest.mark.parametrize("avis", JEU, ids=lambda a: a.id)
def test_chaque_avis_est_bien_forme(avis):
    assert 1 <= avis.note <= 5
    assert avis.texte.strip()
    assert avis.sentiment_attendu in SENTIMENTS
    assert avis.criticite_attendue in CRITICITES
    assert avis.difficultes <= set(DIFFICULTES), f"code de difficulté inconnu : {avis.difficultes - set(DIFFICULTES)}"


@pytest.mark.parametrize("avis", JEU, ids=lambda a: a.id)
def test_aucune_donnee_personnelle_dans_le_jeu(avis):
    """Le dépôt est public : ni téléphone ni e-mail, même inventés."""
    assert not _TELEPHONE.search(avis.texte), avis.texte
    assert not _EMAIL.search(avis.texte), avis.texte


def test_toutes_les_classes_sont_representees():
    assert {a.sentiment_attendu for a in JEU} == set(SENTIMENTS)
    assert {a.criticite_attendue for a in JEU} == set(CRITICITES)


def test_l_evaluateur_est_complet_et_deterministe():
    premieres = [evaluer.predire(a) for a in JEU]
    secondes = [evaluer.predire(a) for a in JEU]
    assert [(p.sentiment, p.criticite) for p in premieres] == [(p.sentiment, p.criticite) for p in secondes]
    for champ in ("sentiment", "criticite"):
        assert sum(evaluer.matrice_confusion(premieres, champ).values()) == len(JEU)
        assert 0.0 <= evaluer.exactitude(premieres, champ) <= 1.0


def test_les_metriques_sont_justes_sur_un_cas_calcule_a_la_main():
    a = evaluer.Avis("X1", 1, "t", "negatif", "critique", frozenset(), "telecom")
    b = evaluer.Avis("X2", 5, "t", "positif", "faible", frozenset(), "telecom")
    predictions = [
        evaluer.Prediction(a, "negatif", "elevee"),  # sentiment juste, criticité sous-estimée d'un niveau
        evaluer.Prediction(b, "negatif", "faible"),  # sentiment faux, criticité juste
    ]
    assert evaluer.exactitude(predictions, "sentiment") == 0.5
    assert evaluer.exactitude(predictions, "criticite") == 0.5
    assert predictions[0].ecart_criticite == -1
    precision, rappel, _, effectif = evaluer.precision_rappel_f1(predictions, "sentiment", SENTIMENTS)["negatif"]
    assert (precision, rappel, effectif) == (0.5, 1.0, 1)


def test_le_rapport_contient_ses_sections():
    rapport = evaluer.rapport_markdown([evaluer.predire(a) for a in JEU], nb_erreurs=3)
    for section in ("## Synthèse", "## Sentiment", "## Criticité", "## Exactitude par difficulté", "## Erreurs"):
        assert section in rapport
