"""
SD-06 — textes libres échus : effacés à l'échéance (avis, suggestions, mode Équipe), chiffres conservés ; simulation par défaut ;
journal d'audit sans texte ; organisations isolées ; idempotence.
"""
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db.session import Base
from app.models.agence import Agence
from app.models.analyse_ia import AnalyseIA
from app.models.enums import CriticiteType, SentimentType
from app.models.equipe import EquipeIdee, EquipeReponse, EquipeUnite
from app.models.feedback import Feedback
from app.models.journal_audit import JournalAudit
from app.models.organisation import Organisation
from app.models.qr_code import QRCode
from app.models.suggestion import Suggestion
from app.models.system_settings import SystemSettings
from app.services import journal_audit as journal
from app.services import purge_textes as purge
from tests.base_de_test import creer_moteur_de_test

MAINTENANT = datetime(2026, 12, 24, 2, 30, tzinfo=UTC)
ANCIEN = MAINTENANT - timedelta(days=800)          # au-delà de 24 mois
RECENT = MAINTENANT - timedelta(days=30)
SECRET = "Texte-client-SECRET"


class Jeu:
    def __init__(self):
        moteur = creer_moteur_de_test()
        Base.metadata.create_all(moteur)
        self.db = sessionmaker(bind=moteur)()
        self.org, self.qr, self.unite = {}, {}, {}
        for cle in ("a", "b"):
            org = Organisation(id=uuid4(), nom=f"Org {cle}", active=True)
            agence = Agence(id=uuid4(), organisation_id=org.id, nom=f"Agence {cle}", active=True)
            qr = QRCode(id=uuid4(), agence_id=agence.id, code=f"QR-{cle}", url=f"http://t/{cle}", actif=True)
            unite = EquipeUnite(id=uuid4(), organisation_id=org.id, nom=f"Équipe {cle}", groupe="Siège", metier="siege", effectif=10,
                                code=f"EQ-{cle}-{uuid4().hex[:6]}")
            self.db.add_all([org, agence, qr, unite]); self.db.flush()
            self.org[cle], self.qr[cle], self.unite[cle] = org, qr, unite
        self.db.commit()

    def avis(self, cle, quand, commentaire=SECRET, suggestion=None):
        fb = Feedback(id=uuid4(), qr_code_id=self.qr[cle].id, note=2, commentaire=commentaire, statut_traitement="nouveau",
                      date_soumission=quand)
        self.db.add(fb); self.db.flush()
        self.db.add(AnalyseIA(id=uuid4(), feedback_id=fb.id, sentiment=SentimentType.NEGATIF, criticite=CriticiteType.ELEVEE,
                              score_sentiment=0.2, theme_principal="attente"))
        sid = None
        if suggestion:
            s = Suggestion(id=uuid4(), feedback_id=fb.id, contenu=suggestion, date_soumission=quand)
            self.db.add(s); sid = s.id
        self.db.commit()
        return fb.id, sid

    def equipe(self, cle, semaine):
        r = EquipeReponse(id=uuid4(), unite_id=self.unite[cle].id, semaine=semaine, metier="siege", q1=3, q2=3, q3=3, q4=3, q5=3, q6=3,
                          commentaire=SECRET, theme_commentaire="Outils")
        i = EquipeIdee(id=uuid4(), unite_id=self.unite[cle].id, semaine=semaine, theme="Outils", texte=SECRET)
        self.db.add_all([r, i]); self.db.commit()
        return r.id, i.id

    def lire(self, modele, ident):
        self.db.expire_all()
        return self.db.get(modele, ident)

    def audits(self, action):
        self.db.expire_all()
        return self.db.query(JournalAudit).filter(JournalAudit.action == action).all()


@pytest.fixture()
def jeu():
    j = Jeu()
    yield j
    j.db.close()


def test_simulation_par_defaut_ne_modifie_rien(jeu):
    fb, sug = jeu.avis("a", ANCIEN, suggestion=SECRET)
    rep, idee = jeu.equipe("a", (ANCIEN).date())
    bilan = purge.purger_textes(jeu.db, maintenant=MAINTENANT)
    assert bilan.mode == "simulation" and bilan.total_a_effacer == 4
    assert jeu.lire(Feedback, fb).commentaire == SECRET and jeu.lire(Suggestion, sug).contenu == SECRET
    assert jeu.lire(EquipeReponse, rep).commentaire == SECRET and jeu.lire(EquipeIdee, idee).texte == SECRET
    (ligne,) = jeu.audits(journal.TEXTES_PURGE_SIMULEE)
    assert ligne.acteur_role == "systeme" and ligne.organisation_id == jeu.org["a"].id
    assert ligne.details["clients"] == 1 and ligne.details["suggestions"] == 1 and ligne.details["equipe_idees"] == 1
    assert SECRET not in str(ligne.details)


def test_effacement_reel_garde_les_chiffres(jeu):
    fb, sug = jeu.avis("a", ANCIEN, suggestion=SECRET)
    rep, idee = jeu.equipe("a", ANCIEN.date())
    bilan = purge.purger_textes(jeu.db, mode="reelle", maintenant=MAINTENANT)
    assert sum(bilan.effaces.values()) == 4 and bilan.organisations_en_echec == []
    avis = jeu.lire(Feedback, fb)
    assert avis.commentaire is None and avis.note == 2 and avis.date_soumission is not None
    assert jeu.db.query(AnalyseIA).filter(AnalyseIA.feedback_id == fb).one().theme_principal == "attente"
    assert jeu.lire(Suggestion, sug).contenu == purge.TEXTE_EFFACE
    reponse = jeu.lire(EquipeReponse, rep)
    assert reponse.commentaire is None and reponse.q1 == 3 and reponse.theme_commentaire == "Outils"
    idee_lue = jeu.lire(EquipeIdee, idee)
    assert idee_lue.texte == purge.TEXTE_EFFACE and idee_lue.theme == "Outils"
    lignes = jeu.audits(journal.TEXTES_EFFACES)
    assert {l.details["categorie"] for l in lignes} == set(purge.CATEGORIES) and all(SECRET not in str(l.details) for l in lignes)


def test_rien_avant_l_echeance(jeu):
    fb, sug = jeu.avis("a", RECENT, suggestion=SECRET)
    rep, idee = jeu.equipe("a", RECENT.date())
    purge.purger_textes(jeu.db, mode="reelle", maintenant=MAINTENANT)
    assert jeu.lire(Feedback, fb).commentaire == SECRET and jeu.lire(EquipeIdee, idee).texte == SECRET


def test_duree_configuree_respectee(jeu):
    jeu.db.add(SystemSettings(retention_mois=6)); jeu.db.commit()
    fb, _ = jeu.avis("a", MAINTENANT - timedelta(days=200))      # 6 mois < 200 jours < 24 mois
    bilan = purge.purger_textes(jeu.db, mode="reelle", maintenant=MAINTENANT)
    assert bilan.duree_configuree_mois == 6 and jeu.lire(Feedback, fb).commentaire is None


def test_organisations_comptees_separement_et_idempotence(jeu):
    jeu.avis("a", ANCIEN); jeu.avis("a", ANCIEN); jeu.avis("b", ANCIEN)
    bilan = purge.purger_textes(jeu.db, mode="reelle", maintenant=MAINTENANT)
    assert bilan.par_organisation[jeu.org["a"].id]["clients"] == 2 and bilan.par_organisation[jeu.org["b"].id]["clients"] == 1
    assert {l.organisation_id for l in jeu.audits(journal.TEXTES_EFFACES)} == {jeu.org["a"].id, jeu.org["b"].id}
    encore = purge.purger_textes(jeu.db, mode="reelle", maintenant=MAINTENANT)
    assert encore.total_a_effacer == 0 and sum(encore.effaces.values()) == 0


def test_suggestion_deposee_directement_pour_une_agence(jeu):
    agence_id = jeu.db.get(QRCode, jeu.qr["a"].id).agence_id
    s = Suggestion(id=uuid4(), agence_id=agence_id, contenu=SECRET, date_soumission=ANCIEN)
    jeu.db.add(s); jeu.db.commit()
    purge.purger_textes(jeu.db, mode="reelle", maintenant=MAINTENANT)
    assert jeu.lire(Suggestion, s.id).contenu == purge.TEXTE_EFFACE


def test_mode_inconnu_refuse(jeu):
    with pytest.raises(ValueError):
        purge.purger_textes(jeu.db, mode="tout_effacer")
