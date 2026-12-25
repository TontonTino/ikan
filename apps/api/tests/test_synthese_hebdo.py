"""
IA-07 — synthèse hebdomadaire par e-mail : bons destinataires, bons chiffres, aucun texte de client, jamais deux envois.
"""
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db.session import Base
from app.models.agence import Agence
from app.models.analyse_ia import AnalyseIA
from app.models.categorie import Categorie
from app.models.enums import CriticiteType, SentimentType, UserRole
from app.models.feedback import Feedback
from app.models.organisation import Organisation
from app.models.qr_code import QRCode
from app.models.synthese_hebdo_envoi import SyntheseHebdoEnvoi
from app.models.utilisateur import Utilisateur
from app.services import synthese_hebdo as sh
from tests.base_de_test import creer_moteur_de_test

# Lundi 21 décembre 2026, 7 h : la semaine résumée va du lundi 14 au dimanche 20 décembre.
MAINTENANT = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
SEMAINE = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
PRECEDENTE = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
SECRET = "Le caissier Ibrahim m'a mal parlé, mon numéro 70123456"


class Courrier:
    def __init__(self, echoue=()):
        self.envois, self.echoue = [], set(echoue)

    def __call__(self, destinataire, sujet, corps):
        if destinataire in self.echoue:
            return False
        self.envois.append((destinataire, sujet, corps))
        return True

    def pour(self, email):
        return [e for e in self.envois if e[0] == email]


@pytest.fixture()
def jeu(monkeypatch):
    moteur = creer_moteur_de_test()
    Base.metadata.create_all(moteur)
    db = sessionmaker(bind=moteur)()
    org = Organisation(id=uuid4(), nom="Orange BF", active=True)
    autre_org = Organisation(id=uuid4(), nom="Autre", active=True)
    a1 = Agence(id=uuid4(), organisation_id=org.id, nom="Ouaga 2000", active=True)
    a2 = Agence(id=uuid4(), organisation_id=org.id, nom="Gounghin", active=True)
    a3 = Agence(id=uuid4(), organisation_id=org.id, nom="Fermée", active=False)
    b1 = Agence(id=uuid4(), organisation_id=autre_org.id, nom="Bobo", active=True)
    db.add_all([org, autre_org, a1, a2, a3, b1]); db.flush()
    qr = {a.id: QRCode(id=uuid4(), agence_id=a.id, code=f"QR-{a.nom}", url="http://t", actif=True) for a in (a1, a2, a3, b1)}
    attente = Categorie(id=uuid4(), agence_id=a1.id, nom="Temps d'attente", active=True)
    accueil = Categorie(id=uuid4(), agence_id=a1.id, nom="Accueil", active=True)
    db.add_all([*qr.values(), attente, accueil]); db.flush()

    def avis(agence, note, quand, categorie=None, criticite=CriticiteType.FAIBLE, sentiment=SentimentType.POSITIF, discordance=False,
             statut="nouveau", commentaire=None):
        fb = Feedback(id=uuid4(), qr_code_id=qr[agence.id].id, note=note, date_soumission=quand, statut_traitement=statut,
                      categorie_id=categorie.id if categorie else None, commentaire=commentaire)
        db.add(fb); db.flush()
        db.add(AnalyseIA(id=uuid4(), feedback_id=fb.id, sentiment=sentiment, criticite=criticite, discordance_detectee=discordance))

    # Ouaga 2000 : 4 avis cette semaine (2 satisfaits = 50 %), 2 la précédente (2 satisfaits = 100 %).
    avis(a1, 5, SEMAINE, accueil)
    avis(a1, 4, SEMAINE, attente, discordance=True)
    avis(a1, 1, SEMAINE, attente, CriticiteType.CRITIQUE, SentimentType.NEGATIF, commentaire=SECRET)
    avis(a1, 2, SEMAINE, attente, CriticiteType.ELEVEE, SentimentType.NEGATIF, statut="en_cours")
    avis(a1, 5, PRECEDENTE); avis(a1, 4, PRECEDENTE)
    avis(a1, 1, SEMAINE + timedelta(days=7))           # semaine en cours : hors période
    avis(a3, 1, SEMAINE)                                # agence fermée : ignorée
    avis(b1, 3, SEMAINE)                                # autre organisation

    def compte(email, role, organisation, agence=None, active=True, synthese=True):
        u = Utilisateur(id=uuid4(), organisation_id=organisation.id, agence_id=agence.id if agence else None, nom="N", prenom="P",
                        email=email, mot_de_passe_hash="x", role=role, active=active, synthese_hebdo_active=synthese)
        db.add(u)
        return u

    compte("chef1@t.io", UserRole.AGENCY_MANAGER, org, a1)
    compte("chef2@t.io", UserRole.AGENCY_MANAGER, org, a2)
    compte("chef-off@t.io", UserRole.AGENCY_MANAGER, org, a1, synthese=False)
    compte("chef-inactif@t.io", UserRole.AGENCY_MANAGER, org, a1, active=False)
    compte("cx@t.io", UserRole.CX_MANAGER, org)
    compte("rh@t.io", UserRole.RH, org)
    compte("dg@t.io", UserRole.DIRECTION, org)
    compte("cx-autre@t.io", UserRole.CX_MANAGER, autre_org)
    db.commit()
    courrier = Courrier()
    monkeypatch.setattr(sh, "envoyer_email", courrier)
    yield type("Jeu", (), {"db": db, "courrier": courrier, "a1": a1, "a2": a2})
    db.close()


def test_semaine_ecoulee_et_libelle():
    lundi, debut, fin = sh.semaine_ecoulee(MAINTENANT)
    assert lundi == date(2026, 12, 14) and debut == datetime(2026, 12, 14, tzinfo=timezone.utc) and fin - debut == timedelta(days=7)
    assert sh.libelle_semaine(date(2026, 12, 14)) == "du 14 au 20 décembre 2026"
    assert sh.libelle_semaine(date(2026, 12, 28)) == "du 28 décembre 2026 au 3 janvier 2027"
    assert sh.libelle_semaine(date(2026, 11, 30)) == "du 30 novembre au 6 décembre 2026"


def test_destinataires_chef_son_agence_cx_le_reseau_personne_d_autre(jeu):
    bilan = sh.envoyer_syntheses(jeu.db, MAINTENANT)
    destinataires = sorted(e[0] for e in jeu.courrier.envois)
    assert destinataires == ["chef1@t.io", "chef2@t.io", "cx-autre@t.io", "cx@t.io"]
    assert bilan.envoyees == 4 and bilan.echecs == 0
    (chef1,) = jeu.courrier.pour("chef1@t.io")
    assert "Ouaga 2000" in chef1[1] and "Gounghin" not in chef1[2]
    (cx,) = jeu.courrier.pour("cx@t.io")
    assert "réseau" in cx[1] and "Ouaga 2000" in cx[2] and "Gounghin" in cx[2] and "Fermée" not in cx[2] and "Bobo" not in cx[2]


def test_chiffres_de_l_agence(jeu):
    _, debut, fin = sh.semaine_ecoulee(MAINTENANT)
    s = sh.calculer(jeu.db, [jeu.a1.id, jeu.a2.id], debut, fin)[jeu.a1.id]
    assert (s.avis, s.satisfaits, s.avis_precedente, s.satisfaction, s.satisfaction_precedente, s.evolution) == (4, 2, 2, 50.0, 100.0, -50.0)
    assert s.themes[0] == ("Temps d'attente", 3)
    assert s.graves_non_pris == 1                      # le critique « nouveau » ; l'élevé « en_cours » est déjà pris en charge
    assert s.discordances == 1 and s.negatifs == 2 and s.theme_negatif == ("Temps d'attente", 2)


def test_points_d_attention(jeu):
    _, debut, fin = sh.semaine_ecoulee(MAINTENANT)
    chiffres = sh.calculer(jeu.db, [jeu.a1.id, jeu.a2.id], debut, fin)
    points = sh.points_d_attention(chiffres[jeu.a1.id])
    assert points[0] == "1 avis grave attend encore une prise en charge."
    assert "La satisfaction a baissé de 50 points" in points[1]
    assert any("Temps d'attente (2 avis)" in p for p in points) and any("à relire" in p for p in points)
    assert sh.points_d_attention(chiffres[jeu.a2.id]) == [
        "Aucun avis cette semaine : vérifiez que le QR code est bien visible et accessible aux clients."]


def test_aucun_texte_de_client_dans_les_e_mails(jeu):
    sh.envoyer_syntheses(jeu.db, MAINTENANT)
    for _dest, sujet, corps in jeu.courrier.envois:
        assert "Ibrahim" not in corps and "70123456" not in corps and "mal parlé" not in corps and "Ibrahim" not in sujet


def test_jamais_deux_envois_et_l_echec_est_retente(jeu, monkeypatch):
    sh.envoyer_syntheses(jeu.db, MAINTENANT)
    second = sh.envoyer_syntheses(jeu.db, MAINTENANT + timedelta(hours=3))
    assert second.envoyees == 0 and second.deja_envoyees == 4 and len(jeu.courrier.envois) == 4
    assert jeu.db.query(SyntheseHebdoEnvoi).filter(SyntheseHebdoEnvoi.statut == "envoyee").count() == 4


def test_un_envoi_echoue_est_retente_au_passage_suivant(jeu, monkeypatch):
    panne = Courrier(echoue={"cx@t.io"})
    monkeypatch.setattr(sh, "envoyer_email", panne)
    premier = sh.envoyer_syntheses(jeu.db, MAINTENANT)
    assert premier.echecs == 1 and premier.envoyees == 3
    monkeypatch.setattr(sh, "envoyer_email", jeu.courrier)
    second = sh.envoyer_syntheses(jeu.db, MAINTENANT + timedelta(hours=3))
    assert second.envoyees == 1 and [e[0] for e in jeu.courrier.envois] == ["cx@t.io"]


def test_une_nouvelle_semaine_repart(jeu):
    sh.envoyer_syntheses(jeu.db, MAINTENANT)
    bilan = sh.envoyer_syntheses(jeu.db, MAINTENANT + timedelta(days=7))
    assert bilan.envoyees == 4


def test_une_organisation_en_erreur_n_empeche_pas_les_autres(jeu, monkeypatch):
    vrai = sh.calculer

    def calcul_casse(db, agence_ids, debut, fin):
        if jeu.a1.id in agence_ids:
            raise RuntimeError("panne")
        return vrai(db, agence_ids, debut, fin)

    monkeypatch.setattr(sh, "calculer", calcul_casse)
    bilan = sh.envoyer_syntheses(jeu.db, MAINTENANT)
    assert bilan.echecs == 1 and [e[0] for e in jeu.courrier.envois] == ["cx-autre@t.io"]


def test_les_noms_sont_echappes_dans_le_html(jeu):
    jeu.a1.nom = "<b>Agence</b> & co"
    jeu.db.commit()
    sh.envoyer_syntheses(jeu.db, MAINTENANT)
    (cx,) = jeu.courrier.pour("cx@t.io")
    assert "<b>Agence</b>" not in cx[2] and "&lt;b&gt;Agence&lt;/b&gt; &amp; co" in cx[2]


def test_evolution_et_pourcentages():
    s = sh.Semaine(avis=3, satisfaits=2, avis_precedente=4, satisfaits_precedente=2)
    assert s.satisfaction == 66.7 and s.evolution == 16.7 and sh._pct(66.7) == "66,7 %" and sh._pct(50.0) == "50 %"
    assert sh.Semaine().satisfaction is None and sh._pct(None) == "—"
