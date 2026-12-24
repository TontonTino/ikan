"""
SD-10 / AD-08 : un 403 sur un compte connecté apparaît dans le journal d'audit ; au 5e refus en 10 minutes, une alerte est écrite
et les administrateurs sont prévenus, une seule fois par fenêtre ; un compte qui martèle une route ne remplit pas la table.
"""
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.security import get_password_hash
from app.models.enums import UserRole
from app.models.journal_audit import JournalAudit
from app.models.utilisateur import Utilisateur
from app.services import email_service
from app.services import journal_audit as journal
from tests._fixture_deux_agences import SECRET_A2, construire_contexte


@pytest.fixture(autouse=True)
def _ecriture_immediate(monkeypatch):
    monkeypatch.setattr(journal, "EXECUTION_DIFFEREE", False)


@pytest.fixture()
def ctx(monkeypatch):
    c = construire_contexte()
    db = c.Session()
    org_b = db.get(Utilisateur, c.am_b1).organisation_id
    admin = Utilisateur(id=uuid4(), organisation_id=org_b, nom="A", prenom="Admin", email="admin@ikan.test",
                        mot_de_passe_hash=get_password_hash("Motdepasse-123"), role=UserRole.ADMIN, active=True)
    db.add(admin); db.commit(); db.close()
    c.emails = []
    monkeypatch.setattr(email_service, "envoyer_email", lambda dest, sujet, corps: c.emails.append((dest, sujet, corps)) or True)
    return c


def _lignes(ctx, action):
    db = ctx.Session()
    try:
        return db.execute(select(JournalAudit).where(JournalAudit.action == action).order_by(JournalAudit.date_action)).scalars().all()
    finally:
        db.close()


def _refuser(ctx, n):
    for _ in range(n):
        assert ctx.client.get(f"/feedbacks/{ctx.fb_a2}", headers=ctx.H(ctx.am_a1)).status_code == 403


def test_un_403_ecrit_une_ligne_d_audit_sans_donnee_sensible(ctx):
    _refuser(ctx, 1)
    (ligne,) = _lignes(ctx, journal.ACCES_REFUSE)
    assert ligne.resultat == "refus" and ligne.acteur_id == ctx.am_a1 and ligne.acteur_role == "agency_manager"
    assert ligne.acteur_email and ligne.organisation_id is not None          # relus en base, pour les filtres du journal
    assert ligne.cible_type == "route" and ligne.cible_libelle == "GET /feedbacks/{feedback_id}"
    assert str(ctx.fb_a2) not in (ligne.cible_libelle or "") and SECRET_A2 not in str(ligne.details)
    assert ligne.details == {"code": 403}
    assert _lignes(ctx, journal.REFUS_REPETES) == [] and ctx.emails == []


def test_les_401_et_les_succes_ne_vont_pas_dans_le_journal_d_audit(ctx):
    assert ctx.client.get(f"/feedbacks/{ctx.fb_a1}", headers={"Authorization": "Bearer invalide"}).status_code == 401
    assert ctx.client.get(f"/feedbacks/{ctx.fb_a1}", headers=ctx.H(ctx.am_a1)).status_code == 200
    assert _lignes(ctx, journal.ACCES_REFUSE) == []


def test_alerte_au_cinquieme_refus_une_seule_fois(ctx):
    _refuser(ctx, 4)
    assert _lignes(ctx, journal.REFUS_REPETES) == [] and ctx.emails == []
    _refuser(ctx, 1)
    (alerte,) = _lignes(ctx, journal.REFUS_REPETES)
    assert alerte.cible_id == str(ctx.am_a1) and alerte.details == {"refus": 5, "minutes": 10}
    assert [d for d, _, _ in ctx.emails] == ["admin@ikan.test"]
    assert "Journal d'audit" in ctx.emails[0][2] and SECRET_A2 not in ctx.emails[0][2]
    _refuser(ctx, 3)                                                   # toujours dans la fenêtre : pas de nouvelle alerte
    assert len(_lignes(ctx, journal.REFUS_REPETES)) == 1 and len(ctx.emails) == 1


def test_les_refus_d_un_autre_compte_ne_comptent_pas(ctx):
    _refuser(ctx, 3)
    for _ in range(3):
        assert ctx.client.get(f"/feedbacks/{ctx.fb_a1}", headers=ctx.H(ctx.am_b1)).status_code in (403, 404)
    assert _lignes(ctx, journal.REFUS_REPETES) == []


def test_plafond_par_compte_et_par_fenetre(ctx, monkeypatch):
    monkeypatch.setattr(journal, "PLAFOND_REFUS", 6)
    _refuser(ctx, 10)
    assert len(_lignes(ctx, journal.ACCES_REFUSE)) == 6


def test_une_panne_du_journal_ne_change_pas_la_reponse(ctx, monkeypatch):
    monkeypatch.setattr(journal, "_ecrire_acces_refuse", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("panne")))
    r = ctx.client.get(f"/feedbacks/{ctx.fb_a2}", headers=ctx.H(ctx.am_a1))
    assert r.status_code == 403 and r.json() == {"detail": "Accès refusé à ce feedback hors de votre agence"}
