"""
AD-05 — le mode d'analyse des Paramètres système change réellement le moteur :
- « deterministique » (défaut) : aucun appel au modèle, même pour un avis douteux ;
- « hybride » : seul un avis DOUTEUX est relu par le modèle, coordonnées masquées ; toute erreur → les règles gardent la main ;
- le mode est relu à chaque analyse (changement appliqué au prochain avis) ; l'origine du sentiment est enregistrée.
"""
from uuid import uuid4

import pytest
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db.session import Base
from app.models.agence import Agence
from app.models.analyse_ia import AnalyseIA
from app.models.enums import SentimentType
from app.models.feedback import Feedback
from app.models.organisation import Organisation
from app.models.qr_code import QRCode
from app.models.system_settings import SystemSettings
from app.services.ai import analyse_service, sentiment_llm
from tests.base_de_test import creer_moteur_de_test

DISCORDANT = "Le guichetier était lent, désagréable et personne ne répond, appelez-moi au 70 12 34 56 ou a.b@exemple.bf"
CLAIR = "Très bon accueil, personnel souriant et rapide, merci beaucoup"


class FauxModele:
    def __init__(self, reponse='{"sentiment": "positif"}', erreur=None):
        self.appels, self.reponse, self.erreur = [], reponse, erreur

    def __call__(self, url, json=None, timeout=None, headers=None):
        self.appels.append(json)
        if self.erreur:
            raise self.erreur
        reponse = type("R", (), {})()
        reponse.raise_for_status = lambda: None
        reponse.json = lambda: {"choices": [{"message": {"content": self.reponse}}]}
        return reponse


@pytest.fixture()
def jeu(monkeypatch):
    monkeypatch.setattr(analyse_service, "_notifier_agent", lambda *a, **k: None)
    monkeypatch.setattr(sentiment_llm.settings, "GROQ_API_KEY", "cle-de-test")
    moteur = creer_moteur_de_test()
    Base.metadata.create_all(moteur)
    db = sessionmaker(bind=moteur)()
    org = Organisation(id=uuid4(), nom="Org", active=True)
    agence = Agence(id=uuid4(), organisation_id=org.id, nom="Agence", active=True)
    qr = QRCode(id=uuid4(), agence_id=agence.id, code="QR-H", url="http://t/h", actif=True)
    db.add_all([org, agence, qr]); db.commit()
    modele = FauxModele()
    monkeypatch.setattr(sentiment_llm.requests, "post", modele)

    def avis(texte, note):
        fb = Feedback(id=uuid4(), qr_code_id=qr.id, note=note, commentaire=texte, statut_traitement="nouveau")
        db.add(fb); db.commit()
        analyse_service.analyser_feedback(fb.id, db=db)
        return db.query(AnalyseIA).filter(AnalyseIA.feedback_id == fb.id).one()

    def mode(valeur):
        ligne = db.query(SystemSettings).first() or SystemSettings(id=uuid4())
        ligne.mode_ia = valeur
        db.add(ligne); db.commit()

    yield type("Jeu", (), {"avis": staticmethod(avis), "mode": staticmethod(mode), "modele": modele, "db": db})
    db.close()


def test_mode_deterministe_par_defaut_aucun_appel(jeu):
    analyse = jeu.avis(DISCORDANT, 5)
    assert jeu.modele.appels == [] and analyse.source_sentiment == "regle"
    assert analyse.sentiment == SentimentType.NEGATIF


def test_mode_hybride_un_avis_douteux_est_relu(jeu):
    jeu.mode("hybride")
    analyse = jeu.avis(DISCORDANT, 5)
    assert len(jeu.modele.appels) == 1
    assert analyse.sentiment == SentimentType.POSITIF and analyse.source_sentiment == "modele" and analyse.score_sentiment == 0.8


def test_mode_hybride_un_avis_clair_n_est_pas_relu(jeu):
    jeu.mode("hybride")
    analyse = jeu.avis(CLAIR, 5)
    assert jeu.modele.appels == [] and analyse.source_sentiment == "regle" and analyse.sentiment == SentimentType.POSITIF


def test_le_texte_envoye_est_masque_et_sans_contexte(jeu):
    jeu.mode("hybride")
    jeu.avis(DISCORDANT, 5)
    envoye = " ".join(m["content"] for m in jeu.modele.appels[0]["messages"])
    assert "70 12 34 56" not in envoye and "a.b@exemple.bf" not in envoye
    assert "[téléphone masqué]" in envoye and "[e-mail masqué]" in envoye
    assert "Agence" not in envoye and "Org" not in envoye
    assert jeu.modele.appels[0]["temperature"] == 0


@pytest.mark.parametrize("modele", [FauxModele(erreur=TimeoutError()), FauxModele(reponse="je ne sais pas"),
                                    FauxModele(reponse='{"sentiment": "furieux"}')])
def test_toute_erreur_du_modele_garde_les_regles(jeu, monkeypatch, modele):
    monkeypatch.setattr(sentiment_llm.requests, "post", modele)
    jeu.mode("hybride")
    analyse = jeu.avis(DISCORDANT, 5)
    assert len(modele.appels) == 1 and analyse.source_sentiment == "regle" and analyse.sentiment == SentimentType.NEGATIF


def test_sans_cle_le_mode_hybride_ne_contacte_personne(jeu, monkeypatch):
    monkeypatch.setattr(sentiment_llm.settings, "GROQ_API_KEY", "")
    jeu.mode("hybride")
    assert jeu.avis(DISCORDANT, 5).source_sentiment == "regle" and jeu.modele.appels == []


def test_le_changement_de_mode_s_applique_au_prochain_avis(jeu):
    jeu.mode("hybride")
    assert jeu.avis(DISCORDANT, 5).source_sentiment == "modele"
    jeu.mode("deterministique")
    assert jeu.avis(DISCORDANT, 5).source_sentiment == "regle"
    assert len(jeu.modele.appels) == 1


def test_le_modele_peut_confirmer_le_negatif(jeu, monkeypatch):
    monkeypatch.setattr(sentiment_llm.requests, "post", FauxModele(reponse='{"sentiment": "negatif"}'))
    jeu.mode("hybride")
    analyse = jeu.avis(DISCORDANT, 5)
    assert analyse.sentiment == SentimentType.NEGATIF and analyse.source_sentiment == "modele"


@pytest.mark.parametrize("texte,note,sentiment,score,attendu", [
    ("court", 5, "negative", 0.2, False),                         # trop court pour être relu
    ("Service correct dans l'ensemble", 3, "neutral", 0.5, True),  # ambigu
    ("Service très lent et désagréable", 1, "negative", 0.1, False),
    ("Service très lent et désagréable", 5, "negative", 0.1, True),  # note haute, texte négatif
    ("Parfait, merci beaucoup à toute l'équipe", 1, "positive", 0.9, True),
])
def test_avis_douteux(texte, note, sentiment, score, attendu):
    assert sentiment_llm.avis_douteux(texte, note, sentiment, score) is attendu
