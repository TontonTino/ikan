"""
IA-08 — cible de 75 % de sentiments corrects sur au moins 100 vrais avis annotés ; sinon, résultats « indicatifs ».
"""
import json

import pytest

from app.services.ai import fiabilite as f
from evaluation.analyse_avis import evaluer


def mesure(**k):
    return {"date": "2027-01-10", "source": "reels", "avis": 120, "exactitude_sentiment": 0.81, **k}


def test_sans_mesure_indicatif():
    r = f.evaluer_fiabilite(None)
    assert r.statut == "indicatif" and "pas encore été mesurée" in r.raison and r.cible == 0.75


def test_jeu_synthetique_jamais_fiable_meme_au_dessus_de_la_cible():
    r = f.evaluer_fiabilite(mesure(source="synthetique", avis=204, exactitude_sentiment=0.892))
    assert r.statut == "indicatif" and "avis de test" in r.raison


def test_trop_peu_de_vrais_avis():
    r = f.evaluer_fiabilite(mesure(avis=50))
    assert r.statut == "indicatif" and "50 vrais avis" in r.raison and "100" in r.raison


@pytest.mark.parametrize("exactitude,statut", [(0.7499, "indicatif"), (0.75, "fiable"), (0.9, "fiable")])
def test_cible_de_75_pourcent(exactitude, statut):
    assert f.evaluer_fiabilite(mesure(exactitude_sentiment=exactitude)).statut == statut


def test_raisons_affichables():
    assert f.evaluer_fiabilite(mesure(exactitude_sentiment=0.7)).raison == "Le ton est juste dans 70 % des cas mesurés, sous la cible de 75 %."
    assert f.evaluer_fiabilite(mesure()).raison == "Le ton est juste dans 81 % des cas, sur 120 vrais avis annotés (cible : 75 %)."


def test_fichier_absent_ou_illisible(tmp_path):
    assert f.lire_fiabilite(tmp_path / "absent.json").statut == "indicatif"
    casse = tmp_path / "casse.json"
    casse.write_text("{pas du json", encoding="utf8")
    assert f.lire_fiabilite(casse).statut == "indicatif"
    incomplet = tmp_path / "incomplet.json"
    incomplet.write_text(json.dumps({"source": "reels"}), encoding="utf8")
    assert f.lire_fiabilite(incomplet).raison == "La mesure de fiabilité est illisible."


def test_aucune_mesure_officielle_versee_tant_que_les_vrais_avis_ne_sont_pas_annotes():
    # Le jour où l'équipe consigne sa mesure, ce test change avec elle (et le statut affiché aussi).
    assert not f.FICHIER_MESURE.exists() or json.loads(f.FICHIER_MESURE.read_text(encoding="utf8"))["source"] == "reels"


def test_evaluation_consigne_des_nombres_seulement(tmp_path, monkeypatch, capsys):
    cible = tmp_path / "mesure_officielle.json"
    monkeypatch.setattr(evaluer, "FICHIER_MESURE", cible)
    evaluer.main(["--erreurs", "0", "--consigner"])
    m = json.loads(cible.read_text(encoding="utf8"))
    assert set(m) == {"date", "source", "avis", "exactitude_sentiment", "exactitude_criticite", "cible_sentiment"}
    assert m["source"] == "synthetique" and m["avis"] == 204 and 0 < m["exactitude_sentiment"] <= 1
    sortie = capsys.readouterr().out
    assert "## Cible de la MOA (IA-08)" in sortie and "**indicatif**" in sortie


def test_consigner_un_autre_jeu_exige_sa_source(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluer, "FICHIER_MESURE", tmp_path / "m.json")
    with pytest.raises(SystemExit):
        evaluer.main(["--jeu", str(evaluer.JEU_PAR_DEFAUT.with_name("autre.csv")), "--consigner"])
