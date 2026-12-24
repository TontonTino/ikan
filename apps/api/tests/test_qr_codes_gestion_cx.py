"""
Gestion des QR codes d'une agence : réservée au CX Manager, sur les agences de SON organisation (tâche 5, décision 2A).

La page « Rôles & permissions » confie au CX Manager « les agences, leurs QR codes et les comptes des responsables d'agence », et dit
que l'Admin ne gère pas les agences. Les routes de gestion étaient pourtant réservées à l'Admin, sur toutes les organisations.

Ce que ces tests fixent :
* créer, lister, supprimer un QR code : CX Manager de l'organisation de l'agence ; Admin, Agency Manager et CX d'une autre organisation
  refusés, sans rien écrire ;
* supprimer un QR code qui a reçu des avis est refusé (409) : la suppression partirait en cascade sur les avis, leurs analyses et les
  demandes de contact, c'est-à-dire des données clients. Même règle que la suppression d'une agence (agences.py).

Vrai routeur (app.main), vrai JWT ; SQLite en mémoire ou schéma PostgreSQL jetable (tests/base_de_test.py).
"""
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.security import create_access_token
from app.db.session import Base, get_db
from app.main import app
from app.models.agence import Agence
from app.models.enums import UserRole
from app.models.feedback import Feedback
from app.models.journal_audit import JournalAudit
from app.models.organisation import Organisation
from app.models.qr_code import QRCode
from app.models.utilisateur import Utilisateur
from app.services import journal_audit as journal
from tests.base_de_test import (
    creer_moteur_de_test,
    est_moteur_jetable,
    restaurer_dependance,
)

V1 = "/api/v1/qr-codes"


@pytest.fixture()
def ctx():
    moteur = creer_moteur_de_test()
    assert est_moteur_jetable(moteur)
    for table in Base.metadata.sorted_tables:
        try:
            table.create(moteur, checkfirst=True)
        except Exception:  # noqa: BLE001, S110 — tables propres à PostgreSQL, absentes sur SQLite
            pass
    Session = sessionmaker(bind=moteur)
    db = Session()
    ids = {n: uuid.uuid4() for n in ("plateforme", "org_a", "org_b", "a1", "b1", "qr_a1", "qr_b1", "qr_vide_a1",
                                     "admin", "cx_a", "cx_b", "am_a1")}
    db.add_all([Organisation(id=ids["plateforme"], nom="Plateforme", active=True),
                Organisation(id=ids["org_a"], nom="Organisation A", active=True),
                Organisation(id=ids["org_b"], nom="Organisation B", active=True)])
    db.flush()
    db.add_all([Agence(id=ids["a1"], organisation_id=ids["org_a"], nom="Agence A1", ville="V", active=True),
                Agence(id=ids["b1"], organisation_id=ids["org_b"], nom="Agence B1", ville="V", active=True)])
    db.flush()
    db.add_all([QRCode(id=ids["qr_a1"], agence_id=ids["a1"], code="QR-A1", url="http://t/QR-A1", actif=True),
                QRCode(id=ids["qr_vide_a1"], agence_id=ids["a1"], code="QR-A1-VIDE", url="http://t/QR-A1-VIDE", actif=True),
                QRCode(id=ids["qr_b1"], agence_id=ids["b1"], code="QR-B1", url="http://t/QR-B1", actif=True)])
    for cle, role, org, agence in [("admin", UserRole.ADMIN, "plateforme", None), ("cx_a", UserRole.CX_MANAGER, "org_a", None),
                                   ("cx_b", UserRole.CX_MANAGER, "org_b", None), ("am_a1", UserRole.AGENCY_MANAGER, "org_a", "a1")]:
        db.add(Utilisateur(id=ids[cle], organisation_id=ids[org], agence_id=ids[agence] if agence else None, nom="N", prenom=cle,
                           email=f"{cle}-{uuid.uuid4().hex[:8]}@test.invalid", mot_de_passe_hash="inutilisable", role=role, active=True))
    db.flush()
    db.add(Feedback(id=uuid.uuid4(), qr_code_id=ids["qr_a1"], note=4, commentaire="Avis client"))   # QR-A1 a reçu un avis
    db.commit()
    db.close()

    def base():
        d = Session()
        try:
            yield d
        finally:
            d.close()

    precedent = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = base
    try:
        yield ids, Session, TestClient(app, raise_server_exceptions=False)
    finally:
        restaurer_dependance(app, get_db, precedent)


def entetes(ids, cle):
    return {"Authorization": f"Bearer {create_access_token(str(ids[cle]))}"}


def compter(Session, modele, **filtres):
    db = Session()
    try:
        return db.query(modele).filter_by(**filtres).count()
    finally:
        db.close()


# ─── Créer ───

def test_le_cx_cree_un_qr_code_pour_une_agence_de_son_organisation(ctx):
    ids, Session, client = ctx
    r = client.post(f"{V1}/agences/{ids['a1']}", json={"label": "Comptoir"}, headers=entetes(ids, "cx_a"))
    assert r.status_code == 201, r.text
    assert r.json()["agence_id"] == str(ids["a1"]) and r.json()["label"] == "Comptoir"
    assert compter(Session, QRCode, agence_id=ids["a1"]) == 3


@pytest.mark.parametrize("acteur, agence, attendu", [
    ("admin", "a1", 403),       # l'Admin ne gère plus les QR codes (décision 2A)
    ("am_a1", "a1", 403),       # l'Agency Manager non plus, même pour son agence
    ("cx_b", "a1", 403),        # CX d'une autre organisation
    ("cx_a", "b1", 403),
])
def test_creation_refusee_hors_perimetre_sans_rien_ecrire(ctx, acteur, agence, attendu):
    ids, Session, client = ctx
    avant = compter(Session, QRCode)
    r = client.post(f"{V1}/agences/{ids[agence]}", json={"label": "X"}, headers=entetes(ids, acteur))
    assert r.status_code == attendu, r.text
    assert compter(Session, QRCode) == avant
    assert "Organisation" not in r.text and "Agence B1" not in r.text


def test_agence_inconnue_refusee_comme_une_agence_d_une_autre_organisation(ctx):
    """403 dans les deux cas : la réponse ne dit pas si l'identifiant existe ailleurs."""
    ids, _, client = ctx
    r = client.post(f"{V1}/agences/{uuid.uuid4()}", json={}, headers=entetes(ids, "cx_a"))
    assert r.status_code == 403


# ─── Lister ───

def test_le_cx_liste_les_qr_codes_d_une_agence_de_son_organisation(ctx):
    ids, _, client = ctx
    r = client.get(f"{V1}/agences/{ids['a1']}", headers=entetes(ids, "cx_a"))
    assert r.status_code == 200, r.text
    assert {q["code"] for q in r.json()} == {"QR-A1", "QR-A1-VIDE"}


@pytest.mark.parametrize("acteur, agence", [("admin", "a1"), ("am_a1", "a1"), ("cx_b", "a1"), ("cx_a", "b1")])
def test_liste_refusee_hors_perimetre(ctx, acteur, agence):
    ids, _, client = ctx
    r = client.get(f"{V1}/agences/{ids[agence]}", headers=entetes(ids, acteur))
    assert r.status_code == 403 and "QR-" not in r.text


# ─── Supprimer ───

def test_le_cx_supprime_un_qr_code_sans_avis_de_son_organisation_et_c_est_journalise(ctx):
    ids, Session, client = ctx
    r = client.delete(f"{V1}/{ids['qr_vide_a1']}", headers=entetes(ids, "cx_a"))
    assert r.status_code == 204, r.text
    assert compter(Session, QRCode, id=ids["qr_vide_a1"]) == 0
    db = Session()
    try:
        entree = db.query(JournalAudit).filter_by(action=journal.QR_SUPPRIME).one()
        assert entree.acteur_id == ids["cx_a"] and entree.organisation_id == ids["org_a"]
    finally:
        db.close()


def test_supprimer_un_qr_code_qui_a_recu_des_avis_est_refuse_et_les_avis_restent(ctx):
    ids, Session, client = ctx
    r = client.delete(f"{V1}/{ids['qr_a1']}", headers=entetes(ids, "cx_a"))
    assert r.status_code == 409, r.text
    assert "avis" in r.json()["detail"]
    assert compter(Session, QRCode, id=ids["qr_a1"]) == 1
    assert compter(Session, Feedback, qr_code_id=ids["qr_a1"]) == 1
    assert compter(Session, JournalAudit) == 0          # rien n'a eu lieu : rien n'est journalisé


@pytest.mark.parametrize("acteur, qr, attendu", [
    ("admin", "qr_vide_a1", 403),
    ("am_a1", "qr_vide_a1", 403),
    ("cx_b", "qr_vide_a1", 404),     # QR d'une autre organisation : traité comme inconnu, rien n'est révélé
    ("cx_a", "qr_b1", 404),
])
def test_suppression_refusee_hors_perimetre_sans_rien_ecrire(ctx, acteur, qr, attendu):
    ids, Session, client = ctx
    avant = compter(Session, QRCode)
    r = client.delete(f"{V1}/{ids[qr]}", headers=entetes(ids, acteur))
    assert r.status_code == attendu, r.text
    assert compter(Session, QRCode) == avant
    # Seule trace permise : l'accès refusé lui-même (SD-10, 403 d'un compte connecté) ; aucune suppression journalisée.
    db = Session()
    try:
        assert db.query(JournalAudit).filter(JournalAudit.action != "acces.refuse").count() == 0
    finally:
        db.close()


def test_qr_code_inconnu_404(ctx):
    ids, _, client = ctx
    assert client.delete(f"{V1}/{uuid.uuid4()}", headers=entetes(ids, "cx_a")).status_code == 404
