"""
Seuil d'alerte d'une agence : l'Admin ne le règle que dans les organisations qu'il gère (tâche 5).

L'Admin a un droit structurel sur le seuil (PATCH /alertes/agences/{id}/seuil), mais il s'appliquait à TOUTES les agences, de toutes
les organisations. Partout ailleurs, l'Admin est limité aux organisations qu'il a créées, ou sans créateur enregistré
(organisations.py, utilisateurs.py, admin_facturation.py). Le seuil suit maintenant la même règle. Le CX Manager ne change pas :
agences de son organisation.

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
from app.models.organisation import Organisation
from app.models.utilisateur import Utilisateur
from tests.base_de_test import (
    creer_moteur_de_test,
    est_moteur_jetable,
    restaurer_dependance,
)

SEUIL_INITIAL = 70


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
    ids = {n: uuid.uuid4() for n in ("plateforme", "org_1", "org_2", "org_sans_createur", "ag_1", "ag_2", "ag_sans_createur",
                                     "admin_1", "admin_2", "cx_1")}
    db.add(Organisation(id=ids["plateforme"], nom="Plateforme", active=True))
    db.flush()
    for cle in ("admin_1", "admin_2"):
        db.add(Utilisateur(id=ids[cle], organisation_id=ids["plateforme"], nom="N", prenom=cle, role=UserRole.ADMIN, active=True,
                           email=f"{cle}-{uuid.uuid4().hex[:8]}@test.invalid", mot_de_passe_hash="inutilisable"))
    db.flush()
    for org, createur, agence in [("org_1", "admin_1", "ag_1"), ("org_2", "admin_2", "ag_2"), ("org_sans_createur", None, "ag_sans_createur")]:
        db.add(Organisation(id=ids[org], nom=org, active=True, created_by_id=ids[createur] if createur else None))
        db.flush()
        db.add(Agence(id=ids[agence], organisation_id=ids[org], nom=agence, ville="V", active=True, seuil_alerte=SEUIL_INITIAL))
    db.add(Utilisateur(id=ids["cx_1"], organisation_id=ids["org_1"], nom="N", prenom="cx", role=UserRole.CX_MANAGER, active=True,
                       email=f"cx-{uuid.uuid4().hex[:8]}@test.invalid", mot_de_passe_hash="inutilisable"))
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


def regler(ids, client, acteur, agence, valeur=55):
    return client.patch(f"/api/v1/alertes/agences/{ids[agence]}/seuil", json={"seuil_alerte": valeur},
                        headers={"Authorization": f"Bearer {create_access_token(str(ids[acteur]))}"})


def seuil(Session, ids, agence):
    db = Session()
    try:
        return db.get(Agence, ids[agence]).seuil_alerte
    finally:
        db.close()


@pytest.mark.parametrize("acteur, agence", [
    ("admin_1", "ag_1"),               # organisation qu'il a créée
    ("admin_1", "ag_sans_createur"),   # organisation sans créateur enregistré : même règle qu'organisations.py
    ("cx_1", "ag_1"),                  # CX Manager, son organisation : inchangé
])
def test_reglage_autorise_dans_son_perimetre(ctx, acteur, agence):
    ids, Session, client = ctx
    r = regler(ids, client, acteur, agence)
    assert r.status_code == 200, r.text
    assert seuil(Session, ids, agence) == 55


@pytest.mark.parametrize("acteur, agence", [
    ("admin_1", "ag_2"),               # organisation créée par un AUTRE Admin
    ("cx_1", "ag_2"),                  # CX d'une autre organisation : inchangé
])
def test_reglage_refuse_hors_perimetre_sans_rien_ecrire(ctx, acteur, agence):
    ids, Session, client = ctx
    r = regler(ids, client, acteur, agence)
    assert r.status_code == 403, r.text
    assert seuil(Session, ids, agence) == SEUIL_INITIAL
    assert "org_2" not in r.text and "ag_2" not in r.text


def test_agence_inconnue_404(ctx):
    ids, _, client = ctx
    ids = {**ids, "inconnue": uuid.uuid4()}
    assert regler(ids, client, "admin_1", "inconnue").status_code == 404
