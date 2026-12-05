"""
Demandes de contact (rappel client) — liste scopée par organisation/agence et
cloisonnement du PATCH .../traiter, jusque-là totalement absent (faille corrigée dans
cette même tâche : n'importe quel CX Manager ou Agency Manager authentifié pouvait
marquer traitée une DemandeContact hors de son périmètre en devinant/obtenant son UUID).

Base SQLite en mémoire (même pattern que test_issues.py) — seule façon d'exercer
réellement le routage et l'isolation sans toucher la base partagée.
"""
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-demandes-contact-tests-0123456789")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_current_active_user
from app.api.v1.endpoints import feedbacks
from app.db.session import Base, get_db
from app.models.agence import Agence
from app.models.analyse_ia import AnalyseIA
from app.models.categorie import Categorie
from app.models.demande_contact import DemandeContact
from app.models.enums import UserRole
from app.models.feedback import Feedback
from app.models.historique_feedback import HistoriqueFeedback
from app.models.organisation import Organisation
from app.models.qr_code import QRCode
from app.models.suggestion import Suggestion
from app.models.system_settings import SystemSettings
from app.models.utilisateur import Utilisateur
from tests.base_de_test import creer_moteur_de_test

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def ctx():
    engine = creer_moteur_de_test()
    Base.metadata.create_all(
        engine,
        tables=[Organisation.__table__, Agence.__table__, Utilisateur.__table__,
                QRCode.__table__, Categorie.__table__, Feedback.__table__, HistoriqueFeedback.__table__,
                DemandeContact.__table__, AnalyseIA.__table__, Suggestion.__table__, SystemSettings.__table__],
    )
    Session = sessionmaker(bind=engine)
    db = Session()

    org_a = Organisation(id=uuid4(), nom="Org A", active=True)
    org_b = Organisation(id=uuid4(), nom="Org B", active=True)
    db.add_all([org_a, org_b])
    db.flush()

    agence_a = Agence(id=uuid4(), organisation_id=org_a.id, nom="Agence A", active=True)
    agence_a2 = Agence(id=uuid4(), organisation_id=org_a.id, nom="Agence A2", active=True)
    agence_b = Agence(id=uuid4(), organisation_id=org_b.id, nom="Agence B", active=True)
    db.add_all([agence_a, agence_a2, agence_b])
    db.flush()

    qr_a = QRCode(id=uuid4(), agence_id=agence_a.id, code="QR-A", url="http://test/a", actif=True)
    qr_a2 = QRCode(id=uuid4(), agence_id=agence_a2.id, code="QR-A2", url="http://test/a2", actif=True)
    qr_b = QRCode(id=uuid4(), agence_id=agence_b.id, code="QR-B", url="http://test/b", actif=True)
    db.add_all([qr_a, qr_a2, qr_b])
    db.flush()
    categorie_a = Categorie(id=uuid4(), agence_id=agence_a.id, nom="Accueil", active=True)
    db.add(categorie_a)

    # Org A / Agence A : 2 feedbacks avec demande de contact (1 non traitée, 1 traitée).
    fb_a1 = Feedback(id=uuid4(), qr_code_id=qr_a.id, note=2, commentaire="A1 non traite", statut_traitement="nouveau", date_soumission=NOW)
    fb_a2 = Feedback(id=uuid4(), qr_code_id=qr_a.id, note=1, commentaire="A2 deja traite", statut_traitement="nouveau", date_soumission=NOW)
    db.add_all([fb_a1, fb_a2])
    db.flush()
    dc_a1 = DemandeContact(id=uuid4(), feedback_id=fb_a1.id, nom="Client A1", telephone="0100000001", souhaite_etre_rappele=True, traitee=False, date_demande=NOW)
    dc_a2 = DemandeContact(id=uuid4(), feedback_id=fb_a2.id, nom="Client A2", telephone="0100000002", souhaite_etre_rappele=True, traitee=True, date_demande=NOW)
    db.add_all([dc_a1, dc_a2])

    # Org A / Agence A2 : 1 feedback non traité, pour tester le filtre agence_id du CX Manager.
    fb_a2_ag2 = Feedback(id=uuid4(), qr_code_id=qr_a2.id, note=3, commentaire="A2-bis non traite", statut_traitement="nouveau", date_soumission=NOW)
    db.add(fb_a2_ag2)
    db.flush()
    dc_a2_ag2 = DemandeContact(id=uuid4(), feedback_id=fb_a2_ag2.id, nom="Client Agence A2", souhaite_etre_rappele=True, traitee=False, date_demande=NOW)
    db.add(dc_a2_ag2)

    # Org B : 1 feedback avec demande de contact non traitée (donnees tres differentes de
    # A pour detecter facilement toute fuite).
    fb_b1 = Feedback(id=uuid4(), qr_code_id=qr_b.id, note=1, commentaire="B1 non traite", statut_traitement="nouveau", date_soumission=NOW)
    db.add(fb_b1)
    db.flush()
    dc_b1 = DemandeContact(id=uuid4(), feedback_id=fb_b1.id, nom="Client B1", telephone="0200000001", souhaite_etre_rappele=True, traitee=False, date_demande=NOW)
    db.add(dc_b1)
    db.commit()

    ids = SimpleNamespace(
        org_a=org_a.id, org_b=org_b.id, agence_a=agence_a.id, agence_a2=agence_a2.id, agence_b=agence_b.id,
        qr_a=qr_a.id, categorie_a=categorie_a.id,
        fb_a1=fb_a1.id, fb_a2=fb_a2.id, fb_b1=fb_b1.id,
        dc_a1=dc_a1.id, dc_a2=dc_a2.id, dc_b1=dc_b1.id,
    )
    db.close()

    def _db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app = FastAPI()
    app.include_router(feedbacks.router, prefix="/feedbacks")
    app.dependency_overrides[get_db] = _db

    users = {
        "cx_a": SimpleNamespace(id=uuid4(), role=UserRole.CX_MANAGER, active=True, agence_id=None, organisation_id=ids.org_a, nom="A", prenom="CX"),
        "am_a": SimpleNamespace(id=uuid4(), role=UserRole.AGENCY_MANAGER, active=True, agence_id=ids.agence_a, organisation_id=ids.org_a, nom="A", prenom="AM"),
        "cx_b": SimpleNamespace(id=uuid4(), role=UserRole.CX_MANAGER, active=True, agence_id=None, organisation_id=ids.org_b, nom="B", prenom="CX"),
        "am_b": SimpleNamespace(id=uuid4(), role=UserRole.AGENCY_MANAGER, active=True, agence_id=ids.agence_b, organisation_id=ids.org_b, nom="B", prenom="AM"),
    }
    # Ces comptes existent aussi en base, avec les mêmes identifiants : le traitement d'une demande enregistre son auteur
    # (demandes_contact.traitee_par_id, clé étrangère vers utilisateurs), comme en production où l'utilisateur connecté existe.
    s_comptes = Session()
    for cle, u in users.items():
        s_comptes.add(Utilisateur(id=u.id, organisation_id=u.organisation_id, agence_id=u.agence_id, nom=u.nom, prenom=u.prenom,
                                  email=f"{cle}@test.invalid", mot_de_passe_hash="compte-de-test-sans-mot-de-passe", role=u.role, active=True))
    s_comptes.commit()
    s_comptes.close()
    client = TestClient(app)

    def call(user_key, method, path, **kw):
        app.dependency_overrides[get_current_active_user] = lambda: users[user_key]
        return getattr(client, method)(path, **kw)

    return SimpleNamespace(Session=Session, call=call, **vars(ids))


def test_soumission_feedback_persiste_nps_et_le_retourne(ctx, monkeypatch):
    monkeypatch.setattr(feedbacks, "analyser_feedback", lambda feedback_id, db: None)
    response = ctx.call(
        "cx_a", "post", "/feedbacks/", params={"qr_code": "QR-A"},
        json={"categorie_id": str(ctx.categorie_a), "note": 4, "nps_note": 10},
    )
    assert response.status_code == 201, response.text
    assert set(response.json()) == {"id", "nps_token", "message"}  # réponse publique minimale

    db = ctx.Session()
    persisted = db.query(Feedback).filter(Feedback.id == UUID(response.json()["id"])).one()
    assert (persisted.note, persisted.nps_note) == (4, 10)
    db.close()


def test_soumission_feedback_sans_nps_reste_valide(ctx, monkeypatch):
    monkeypatch.setattr(feedbacks, "analyser_feedback", lambda feedback_id, db: None)
    response = ctx.call(
        "cx_a", "post", "/feedbacks/", params={"qr_code": "QR-A"},
        json={"categorie_id": str(ctx.categorie_a), "note": 3},
    )
    assert response.status_code == 201, response.text
    assert set(response.json()) == {"id", "nps_token", "message"}
    db = ctx.Session()
    assert db.query(Feedback).filter(Feedback.id == UUID(response.json()["id"])).one().nps_note is None
    db.close()


# ── Liste : scoping organisation / agence ─────────────────────────────────────────

def test_cx_a_liste_uniquement_org_a_non_traitees_par_defaut(ctx):
    r = ctx.call("cx_a", "get", "/feedbacks/demandes-contact")
    assert r.status_code == 200, r.text
    noms = {d["nom"] for d in r.json()}
    # Toute l'organisation A (agence_a + agence_a2), A2 déjà traitée exclue, B jamais visible.
    assert noms == {"Client A1", "Client Agence A2"}


def test_cx_a_avec_agence_id_restreint_a_une_seule_agence(ctx):
    r = ctx.call("cx_a", "get", "/feedbacks/demandes-contact", params={"agence_id": str(ctx.agence_a2)})
    assert r.status_code == 200, r.text
    noms = {d["nom"] for d in r.json()}
    assert noms == {"Client Agence A2"}


def test_am_a_agence_id_est_ignore_reste_force_sur_sa_propre_agence(ctx):
    """Le paramètre agence_id n'est appliqué que pour le CX Manager (voir list_feedbacks,
    même convention) : pour l'Agency Manager, le périmètre reste sa propre agence quel que
    soit ce qui est passé en query."""
    r = ctx.call("am_a", "get", "/feedbacks/demandes-contact", params={"agence_id": str(ctx.agence_a2)})
    assert r.status_code == 200, r.text
    noms = {d["nom"] for d in r.json()}
    assert noms == {"Client A1"}


def test_cx_a_avec_traitee_true_voit_a2(ctx):
    r = ctx.call("cx_a", "get", "/feedbacks/demandes-contact", params={"traitee": True})
    assert r.status_code == 200
    noms = {d["nom"] for d in r.json()}
    assert noms == {"Client A2"}


def test_am_a_ne_voit_que_son_agence_non_traitees(ctx):
    r = ctx.call("am_a", "get", "/feedbacks/demandes-contact")
    assert r.status_code == 200
    noms = {d["nom"] for d in r.json()}
    assert noms == {"Client A1"}
    assert "Client B1" not in noms


def test_am_a_avec_traitee_true_voit_a2_pas_b(ctx):
    r = ctx.call("am_a", "get", "/feedbacks/demandes-contact", params={"traitee": True})
    assert r.status_code == 200
    noms = {d["nom"] for d in r.json()}
    assert noms == {"Client A2"}


def test_cx_b_ne_voit_jamais_les_donnees_de_a(ctx):
    r = ctx.call("cx_b", "get", "/feedbacks/demandes-contact")
    assert r.status_code == 200
    noms = {d["nom"] for d in r.json()}
    assert noms == {"Client B1"}


def test_item_contient_le_contexte_feedback(ctx):
    r = ctx.call("cx_a", "get", "/feedbacks/demandes-contact", params={"agence_id": str(ctx.agence_a)})
    items = r.json()
    assert len(items) == 1
    item = items[0]
    assert item["feedback_id"] == str(ctx.fb_a1)
    assert item["feedback_note"] == 2
    assert item["feedback_commentaire"] == "A1 non traite"
    assert item["agence_nom"] == "Agence A"
    assert "date_demande" in item


# ── Faille corrigée : PATCH .../traiter doit vérifier l'accès ────────────────────

def test_am_b_ne_peut_pas_traiter_une_demande_de_a_403(ctx):
    """Avant la correction : aucune vérification, ce PATCH réussissait (200) pour
    n'importe quel utilisateur authentifié, quelle que soit l'agence/organisation."""
    r = ctx.call("am_b", "patch", f"/feedbacks/demandes-contact/{ctx.dc_a1}/traiter")
    assert r.status_code == 403, r.text

    # Vérifie qu'elle n'a PAS été modifiée malgré la tentative.
    db = ctx.Session()
    dc = db.query(DemandeContact).filter(DemandeContact.id == ctx.dc_a1).first()
    assert dc.traitee is False
    db.close()


def test_cx_b_ne_peut_pas_traiter_une_demande_de_a_403(ctx):
    r = ctx.call("cx_b", "patch", f"/feedbacks/demandes-contact/{ctx.dc_a1}/traiter")
    assert r.status_code == 403, r.text


def test_am_a_peut_traiter_une_demande_de_sa_propre_agence(ctx):
    r = ctx.call("am_a", "patch", f"/feedbacks/demandes-contact/{ctx.dc_a1}/traiter")
    assert r.status_code == 200, r.text

    db = ctx.Session()
    dc = db.query(DemandeContact).filter(DemandeContact.id == ctx.dc_a1).first()
    assert dc.traitee is True
    db.close()


def test_cx_a_ne_peut_pas_traiter_une_demande_hors_organisation(ctx):
    r = ctx.call("cx_a", "patch", f"/feedbacks/demandes-contact/{ctx.dc_b1}/traiter")
    # dc_b1 appartient à org B : le CX Manager de A doit être refusé.
    assert r.status_code == 403, r.text


def test_cx_a_peut_traiter_une_demande_de_son_organisation(ctx):
    r = ctx.call("cx_a", "patch", f"/feedbacks/demandes-contact/{ctx.dc_a1}/traiter")
    assert r.status_code == 200, r.text

    db = ctx.Session()
    dc = db.query(DemandeContact).filter(DemandeContact.id == ctx.dc_a1).first()
    assert dc.traitee is True
    db.close()


# ── Validation du numéro à la création de la demande de rappel ────────────────────

def _soumettre_avec_telephone(ctx, telephone):
    return ctx.call(
        "cx_a", "post", "/feedbacks/", params={"qr_code": "QR-A"},
        json={"categorie_id": str(ctx.categorie_a), "note": 2, "souhaite_etre_rappele": True,
              "contact_telephone": telephone, "consentement_contact": True},
    )


@pytest.mark.parametrize("saisie", ["+226 70 12 34 56", "+33 6 12 34 56 78", "0022670123456"])
def test_soumission_avec_telephone_valide_est_acceptee_et_stockee_telle_quelle(ctx, monkeypatch, saisie):
    monkeypatch.setattr(feedbacks, "analyser_feedback", lambda feedback_id, db: None)
    response = _soumettre_avec_telephone(ctx, saisie)
    assert response.status_code == 201, response.text
    db = ctx.Session()
    dc = db.query(DemandeContact).filter(DemandeContact.feedback_id == UUID(response.json()["id"])).one()
    assert dc.telephone == saisie
    db.close()


@pytest.mark.parametrize("saisie", ["7012345", "70 12 34 56", "22670123456", "70 12 34 5a", "abcdefgh", "+1234567"])
def test_soumission_avec_telephone_invalide_refusee_422_sans_rien_creer(ctx, monkeypatch, saisie):
    monkeypatch.setattr(feedbacks, "analyser_feedback", lambda feedback_id, db: None)
    db = ctx.Session()
    avant = db.query(Feedback).count()
    db.close()
    response = _soumettre_avec_telephone(ctx, saisie)
    assert response.status_code == 422, response.text
    assert "Numéro de téléphone invalide" in response.text
    db = ctx.Session()
    assert db.query(Feedback).count() == avant
    db.close()


def test_soumission_avec_telephone_vide_reste_acceptee(ctx, monkeypatch):
    monkeypatch.setattr(feedbacks, "analyser_feedback", lambda feedback_id, db: None)
    response = _soumettre_avec_telephone(ctx, "   ")
    assert response.status_code == 201, response.text


# ── telephone_whatsapp : exposé au seul Agency Manager ────────────────────────────

def _definir_telephone(ctx, dc_id, telephone):
    db = ctx.Session()
    db.query(DemandeContact).filter(DemandeContact.id == dc_id).one().telephone = telephone
    db.commit()
    db.close()


def test_am_recoit_telephone_whatsapp_normalise_sur_detail_liste_et_demandes(ctx, monkeypatch):
    monkeypatch.setattr(feedbacks, "analyser_feedback", lambda feedback_id, db: None)
    _definir_telephone(ctx, ctx.dc_a1, "+226 70 12 34 56")
    detail = ctx.call("am_a", "get", f"/feedbacks/{ctx.fb_a1}").json()["demande_contact"]
    assert detail["telephone"] == "+226 70 12 34 56"  # valeur stockée inchangée
    assert detail["telephone_whatsapp"] == "22670123456"

    liste = ctx.call("am_a", "get", "/feedbacks/").json()
    dc = next(f["demande_contact"] for f in liste if f["id"] == str(ctx.fb_a1))
    assert dc["telephone_whatsapp"] == "22670123456"

    item = ctx.call("am_a", "get", "/feedbacks/demandes-contact").json()[0]
    assert item["telephone_whatsapp"] == "22670123456"


def test_cx_ne_recoit_jamais_telephone_whatsapp_mais_garde_le_numero_brut(ctx, monkeypatch):
    monkeypatch.setattr(feedbacks, "analyser_feedback", lambda feedback_id, db: None)
    _definir_telephone(ctx, ctx.dc_a1, "70 12 34 56")
    detail = ctx.call("cx_a", "get", f"/feedbacks/{ctx.fb_a1}").json()["demande_contact"]
    assert detail["telephone"] == "70 12 34 56"
    assert detail["telephone_whatsapp"] is None
    items = ctx.call("cx_a", "get", "/feedbacks/demandes-contact").json()
    assert all(i["telephone_whatsapp"] is None for i in items)
    assert any(i["telephone"] == "70 12 34 56" for i in items)


def test_numero_stocke_invalide_donne_telephone_whatsapp_none_pour_am(ctx, monkeypatch):
    monkeypatch.setattr(feedbacks, "analyser_feedback", lambda feedback_id, db: None)
    # dc_a1 porte "0100000001" (10 chiffres) : numéro historique non valide.
    detail = ctx.call("am_a", "get", f"/feedbacks/{ctx.fb_a1}").json()["demande_contact"]
    assert detail["telephone"] == "0100000001"
    assert detail["telephone_whatsapp"] is None


def test_telephone_whatsapp_persiste_apres_une_action_du_workflow(ctx):
    """Les endpoints d'action renvoient aussi le feedback : le champ ne doit pas disparaître."""
    _definir_telephone(ctx, ctx.dc_a1, "70123456")
    r = ctx.call("am_a", "post", f"/feedbacks/{ctx.fb_a1}/notes", json={"texte": "note"})
    assert r.status_code == 200, r.text
    assert r.json()["demande_contact"]["telephone_whatsapp"] is None
    # Rien n'est écrit en base : le numéro stocké reste celui saisi.
    db = ctx.Session()
    assert db.query(DemandeContact).filter(DemandeContact.id == ctx.dc_a1).one().telephone == "70123456"
    db.close()


def test_am_hors_agence_garde_403_et_ne_voit_pas_le_numero(ctx, monkeypatch):
    monkeypatch.setattr(feedbacks, "analyser_feedback", lambda feedback_id, db: None)
    assert ctx.call("am_b", "get", f"/feedbacks/{ctx.fb_a1}").status_code == 403
