"""
Quotas du forfait (tâche 6, décision A) : au-delà de la limite, on refuse d'AJOUTER une agence active ou un compte CX Manager
actif ; on ne bloque JAMAIS un avis client.

Ce qui fait monter un compteur, et donc est contrôlé :
* agences actives : création (POST /agences/) et réactivation (PATCH /agences/{id} avec active=true sur une agence inactive) ;
* comptes CX Manager actifs : création par l'Admin (POST /utilisateurs/) et réactivation (PATCH /utilisateurs/{id}, active=true).
Le calcul est celui des barres d'utilisation (plan_service.utilisation_organisation) : mêmes chiffres partout.

Ce qui n'est jamais bloqué : les avis clients (même au-delà de max_feedbacks_mois), les responsables d'agence, la modification d'une
agence ou d'un compte déjà actifs (une organisation qui dépasse après un changement de forfait garde tout ce qu'elle a).

Vrai routeur (app.main), vrai JWT ; SQLite en mémoire ou schéma PostgreSQL jetable (tests/base_de_test.py).
"""
import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.api.v1.endpoints import feedbacks
from app.core.rate_limit import limiteur
from app.core.security import create_access_token
from app.db.session import Base, get_db
from app.main import app
from app.models.agence import Agence
from app.models.categorie import Categorie
from app.models.enums import UserRole
from app.models.feedback import Feedback
from app.models.organisation import Organisation
from app.models.plan import Plan
from app.models.qr_code import QRCode
from app.models.utilisateur import Utilisateur
from app.services.plan_catalog import (
    PLAN_ENTREPRISE_ID,
    PLAN_GRATUIT_ID,
    PLAN_STARTER_ID,
    PLANS,
)
from tests.base_de_test import (
    creer_moteur_de_test,
    est_moteur_jetable,
    restaurer_dependance,
)

V1 = "/api/v1"
MOT_DE_PASSE = "Un-Mot-De-Passe-Solide-2026"


class Monde:
    """Une organisation par test, sur le forfait voulu, avec un Admin créateur et un CX Manager."""

    def __init__(self, Session, client):
        self.Session, self.client = Session, client
        self.ids: dict[str, uuid.UUID] = {}

    def creer(self, plan_id, agences_actives=0, agences_inactives=0, cx_actifs=1, cx_suspendus=0):
        db = self.Session()
        ids = self.ids
        ids.update({n: uuid.uuid4() for n in ("plateforme", "org", "admin", "cx")})
        # La base de test ne contient que le forfait Gratuit (conftest) : on ajoute les autres, aux valeurs du catalogue de production.
        for code, (pid, nom, ordre, max_cx, max_agences, max_avis) in PLANS.items():
            if pid == plan_id and db.get(Plan, pid) is None:
                db.add(Plan(id=pid, code=code, nom=nom, ordre=ordre, max_cx_managers=max_cx, max_agences=max_agences,
                            max_feedbacks_mois=max_avis))
        db.add(Organisation(id=ids["plateforme"], nom="Plateforme", active=True))
        db.flush()
        db.add(Utilisateur(id=ids["admin"], organisation_id=ids["plateforme"], nom="N", prenom="Admin", role=UserRole.ADMIN, active=True,
                           email="admin@test.invalid", mot_de_passe_hash="inutilisable"))
        db.flush()
        db.add(Organisation(id=ids["org"], nom="Client", active=True, plan_id=plan_id, created_by_id=ids["admin"]))
        db.flush()
        ids["agences_actives"] = [uuid.uuid4() for _ in range(agences_actives)]
        ids["agences_inactives"] = [uuid.uuid4() for _ in range(agences_inactives)]
        for i, (aid, active) in enumerate([(a, True) for a in ids["agences_actives"]] + [(a, False) for a in ids["agences_inactives"]]):
            db.add(Agence(id=aid, organisation_id=ids["org"], nom=f"Agence {i}", ville="V", active=active))
        ids["cx_suspendus"] = [uuid.uuid4() for _ in range(cx_suspendus)]
        comptes = [(ids["cx"], cx_actifs > 0)] + [(uuid.uuid4(), True) for _ in range(max(cx_actifs - 1, 0))]
        comptes += [(c, False) for c in ids["cx_suspendus"]]
        for cid, active in comptes:
            db.add(Utilisateur(id=cid, organisation_id=ids["org"], nom="N", prenom="CX", role=UserRole.CX_MANAGER, active=active,
                               email=f"cx-{uuid.uuid4().hex[:8]}@test.invalid", mot_de_passe_hash="inutilisable", created_by_id=ids["admin"]))
        db.commit()
        db.close()
        return self

    def h(self, cle):
        return {"Authorization": f"Bearer {create_access_token(str(self.ids[cle]))}"}

    def compter(self, modele, **filtres):
        db = self.Session()
        try:
            return db.query(modele).filter_by(organisation_id=self.ids["org"], **filtres).count()
        finally:
            db.close()

    def creer_agence(self):
        return self.client.post(f"{V1}/agences/", json={"nom": f"Nouvelle {uuid.uuid4().hex[:6]}", "ville": "V"}, headers=self.h("cx"))

    def creer_cx(self):
        return self.client.post(f"{V1}/utilisateurs/", headers=self.h("admin"), json={
            "nom": "N", "prenom": "P", "email": f"nouveau-{uuid.uuid4().hex[:8]}@exemple-test.io", "password": MOT_DE_PASSE,
            "role": "cx_manager", "organisation_id": str(self.ids["org"])})


@pytest.fixture()
def monde():
    moteur = creer_moteur_de_test()
    assert est_moteur_jetable(moteur)
    for table in Base.metadata.sorted_tables:
        try:
            table.create(moteur, checkfirst=True)
        except Exception:  # noqa: BLE001, S110 — tables propres à PostgreSQL, absentes sur SQLite
            pass
    Session = sessionmaker(bind=moteur)

    def base():
        d = Session()
        try:
            yield d
        finally:
            d.close()

    precedent = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = base
    analyse = feedbacks.analyser_feedback
    feedbacks.analyser_feedback = lambda feedback_id, db=None: None      # l'analyse n'est pas le sujet
    limiteur.reinitialiser()
    try:
        yield Monde(Session, TestClient(app, raise_server_exceptions=False))
    finally:
        feedbacks.analyser_feedback = analyse
        limiteur.reinitialiser()
        restaurer_dependance(app, get_db, precedent)


# ─── Agences ───

def test_creer_une_agence_sous_la_limite(monde):
    monde.creer(PLAN_GRATUIT_ID, agences_actives=0)
    assert monde.creer_agence().status_code == 201
    assert monde.compter(Agence, active=True) == 1


def test_creer_une_agence_au_dela_du_forfait_est_refuse_sans_rien_ecrire(monde):
    monde.creer(PLAN_GRATUIT_ID, agences_actives=1)
    r = monde.creer_agence()
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert "Gratuit" in detail and "1" in detail and "forfait" in detail
    assert monde.compter(Agence) == 1


def test_les_agences_inactives_ne_comptent_pas(monde):
    monde.creer(PLAN_GRATUIT_ID, agences_actives=0, agences_inactives=2)
    assert monde.creer_agence().status_code == 201


def test_starter_trois_agences_puis_refus(monde):
    monde.creer(PLAN_STARTER_ID, agences_actives=2)
    assert monde.creer_agence().status_code == 201
    assert monde.creer_agence().status_code == 409
    assert monde.compter(Agence, active=True) == 3


def test_forfait_illimite(monde):
    monde.creer(PLAN_ENTREPRISE_ID, agences_actives=12)
    assert monde.creer_agence().status_code == 201


def test_reactiver_une_agence_au_dela_du_forfait_est_refuse(monde):
    monde.creer(PLAN_GRATUIT_ID, agences_actives=1, agences_inactives=1)
    inactive = monde.ids["agences_inactives"][0]
    r = monde.client.patch(f"{V1}/agences/{inactive}", json={"active": True}, headers=monde.h("cx"))
    assert r.status_code == 409, r.text
    assert monde.compter(Agence, active=True) == 1


def test_reactiver_une_agence_sous_la_limite(monde):
    monde.creer(PLAN_GRATUIT_ID, agences_actives=0, agences_inactives=1)
    inactive = monde.ids["agences_inactives"][0]
    assert monde.client.patch(f"{V1}/agences/{inactive}", json={"active": True}, headers=monde.h("cx")).status_code == 200


def test_au_dela_apres_changement_de_forfait_les_agences_existantes_restent_modifiables(monde):
    monde.creer(PLAN_GRATUIT_ID, agences_actives=3)      # ex. organisation passée de Starter à Gratuit
    premiere = monde.ids["agences_actives"][0]
    r = monde.client.patch(f"{V1}/agences/{premiere}", json={"nom": "Renommée", "active": True}, headers=monde.h("cx"))
    assert r.status_code == 200, r.text                  # déjà active : rien n'est ajouté
    assert monde.client.patch(f"{V1}/agences/{premiere}", json={"active": False}, headers=monde.h("cx")).status_code == 200


# ─── Comptes CX Manager ───

def test_l_admin_cree_un_cx_au_dela_du_forfait_est_refuse_sans_rien_ecrire(monde):
    monde.creer(PLAN_GRATUIT_ID, cx_actifs=1)
    r = monde.creer_cx()
    assert r.status_code == 409, r.text
    assert "Gratuit" in r.json()["detail"]
    assert monde.compter(Utilisateur, role=UserRole.CX_MANAGER) == 1


def test_les_cx_suspendus_ne_comptent_pas(monde):
    monde.creer(PLAN_GRATUIT_ID, cx_actifs=0, cx_suspendus=1)
    assert monde.creer_cx().status_code == 201


def test_reactiver_un_cx_au_dela_du_forfait_est_refuse(monde):
    monde.creer(PLAN_GRATUIT_ID, cx_actifs=1, cx_suspendus=1)
    suspendu = monde.ids["cx_suspendus"][0]
    r = monde.client.patch(f"{V1}/utilisateurs/{suspendu}", json={"active": True}, headers=monde.h("admin"))
    assert r.status_code == 409, r.text
    assert monde.compter(Utilisateur, role=UserRole.CX_MANAGER, active=True) == 1


def test_un_cx_deja_actif_reste_modifiable_au_dela_du_forfait(monde):
    monde.creer(PLAN_GRATUIT_ID, cx_actifs=2)
    r = monde.client.patch(f"{V1}/utilisateurs/{monde.ids['cx']}", json={"nom": "Autre", "active": True}, headers=monde.h("admin"))
    assert r.status_code == 200, r.text


def test_les_responsables_d_agence_ne_sont_jamais_limites(monde):
    monde.creer(PLAN_GRATUIT_ID, agences_actives=1)
    agence = monde.ids["agences_actives"][0]
    for _ in range(3):
        r = monde.client.post(f"{V1}/utilisateurs/", headers=monde.h("cx"), json={
            "nom": "N", "prenom": "P", "email": f"am-{uuid.uuid4().hex[:8]}@exemple-test.io", "password": MOT_DE_PASSE,
            "role": "agency_manager", "agence_id": str(agence)})
        assert r.status_code == 201, r.text


# ─── Avis clients : jamais bloqués ───

def test_un_avis_client_n_est_jamais_bloque_meme_au_dela_du_quota_mensuel(monde):
    monde.creer(PLAN_GRATUIT_ID, agences_actives=1)      # Gratuit : 20 avis par mois
    agence = monde.ids["agences_actives"][0]
    db = monde.Session()
    qr = QRCode(id=uuid.uuid4(), agence_id=agence, code="QR-QUOTA", url="http://t/QR-QUOTA", actif=True)
    categorie = Categorie(id=uuid.uuid4(), agence_id=agence, nom="Accueil", active=True)
    db.add_all([qr, categorie])
    db.flush()
    maintenant = datetime.now(UTC)
    db.add_all([Feedback(id=uuid.uuid4(), qr_code_id=qr.id, note=4, date_soumission=maintenant) for _ in range(25)])
    db.commit()
    categorie_id = categorie.id
    db.close()
    r = monde.client.post(f"{V1}/feedbacks/", params={"qr_code": "QR-QUOTA"}, json={"categorie_id": str(categorie_id), "note": 5})
    assert r.status_code in (200, 201), r.text
