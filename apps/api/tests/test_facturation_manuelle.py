"""
Facturation manuelle (pilote) : paiement enregistré par l'admin, échéance, rappels J-15 et J-3, retour au Gratuit après 7 jours,
demande de forfait par le CX Manager. Contexte : vrai routeur, vrais JWT, SQLite jetable (fixture du journal d'audit).
"""
from datetime import date, timedelta

import pytest

from app.models.changement_plan import ChangementPlan
from app.models.organisation import Organisation
from app.models.paiement_manuel import PaiementManuel
from app.models.plan import Plan
from app.services import facturation_manuelle as fm
from app.services import journal_audit as journal
from app.services.plan_catalog import PLAN_GRATUIT_ID
from tests.test_journal_audit import PLAN_A, PLAN_B, _ecriture_synchrone, ctx, lignes  # noqa: F401

DEBUT, FIN = date(2027, 1, 1), date(2027, 3, 31)


def payer(ctx, org=None, **k):
    corps = {"plan_id": str(PLAN_B), "montant_fcfa": 150000, "moyen": "orange_money", "reference": "OM-12345",
             "periode_debut": DEBUT.isoformat(), "periode_fin": FIN.isoformat(), **k}
    return ctx.client.post(f"/organisations/{org or ctx.ids.org_x}/paiements", json=corps, headers=ctx.H(ctx.ids.admin_p))


def org(ctx):
    db = ctx.Session()
    try:
        o = db.get(Organisation, ctx.ids.org_x)
        db.expunge(o)
        return o
    finally:
        db.close()


@pytest.fixture()
def courrier(monkeypatch):
    envois = []
    monkeypatch.setattr(fm, "envoyer_email", lambda d, s, c: envois.append((d, s, c)) or True)
    from app.api.v1.endpoints import organisations
    monkeypatch.setattr(organisations, "envoyer_email", lambda d, s, c: envois.append((d, s, c)) or True)
    return envois


def test_paiement_active_le_forfait_et_fixe_l_echeance(ctx):
    r = payer(ctx)
    assert r.status_code == 201, r.text
    assert r.json()["moyen_libelle"] == "Orange Money" and r.json()["plan_nom"] == "Pro" and r.json()["saisi_par_email"] == "admin.p@test.io"
    o = org(ctx)
    assert o.plan_id == PLAN_B and o.forfait_paye_jusqu_au == FIN
    db = ctx.Session()
    try:
        (chg,) = db.query(ChangementPlan).filter(ChangementPlan.organisation_id == ctx.ids.org_x).all()
        assert chg.source == "paiement_manuel" and "150\u202f000 FCFA" in chg.raison and chg.nouveau_plan_id == PLAN_B
    finally:
        db.close()
    (ligne,) = lignes(ctx, action=journal.PAIEMENT_ENREGISTRE)
    assert ligne.details["montant_fcfa"] == 150000 and ligne.details["paye_jusqu_au"] == FIN.isoformat()
    assert len(lignes(ctx, action=journal.FORFAIT_MODIFIE)) == 1


def test_un_paiement_plus_court_ne_raccourcit_jamais_l_echeance(ctx):
    payer(ctx)
    assert payer(ctx, periode_debut="2027-01-01", periode_fin="2027-01-31").status_code == 201
    assert org(ctx).forfait_paye_jusqu_au == FIN
    assert payer(ctx, periode_debut="2027-04-01", periode_fin="2027-06-30").status_code == 201
    assert org(ctx).forfait_paye_jusqu_au == date(2027, 6, 30)
    assert len(lignes(ctx, action=journal.FORFAIT_MODIFIE)) == 1          # même forfait : un seul changement


@pytest.mark.parametrize("modif,code", [
    ({"plan_id": str(PLAN_GRATUIT_ID)}, 400), ({"periode_fin": "2026-12-31"}, 400), ({"periode_fin": "2028-06-30"}, 400),
    ({"montant_fcfa": 0}, 422), ({"moyen": "bitcoin"}, 422), ({"champ_inconnu": 1}, 422),
])
def test_paiements_invalides_refuses_sans_rien_changer(ctx, modif, code):
    assert payer(ctx, **modif).status_code == code
    o = org(ctx)
    assert o.plan_id == PLAN_A and o.forfait_paye_jusqu_au is None


def test_historique_des_paiements_reserve_a_l_admin(ctx):
    payer(ctx)
    payer(ctx, periode_debut="2027-04-01", periode_fin="2027-06-30", moyen="virement", reference=None)
    r = ctx.client.get(f"/organisations/{ctx.ids.org_x}/paiements", headers=ctx.H(ctx.ids.admin_p))
    assert r.status_code == 200 and [p["periode_fin"] for p in r.json()] == ["2027-06-30", "2027-03-31"]
    assert ctx.client.get(f"/organisations/{ctx.ids.org_x}/paiements", headers=ctx.H(ctx.ids.cx_x)).status_code == 403
    assert ctx.client.post(f"/organisations/{ctx.ids.org_x}/paiements", json={}, headers=ctx.H(ctx.ids.cx_x)).status_code == 403


# ─────────────────────────── échéances ───────────────────────────

@pytest.fixture()
def paye(ctx):
    db = ctx.Session()
    if db.get(Plan, PLAN_GRATUIT_ID) is None and not db.query(Plan).filter(Plan.code == "gratuit").first():
        db.add(Plan(id=PLAN_GRATUIT_ID, code="gratuit", nom="Gratuit", ordre=1))
        db.commit()
    db.close()
    payer(ctx)
    return ctx


def echeances(ctx, jour):
    db = ctx.Session()
    try:
        return fm.traiter_echeances(db, jour)
    finally:
        db.close()


def test_rappels_j15_puis_j3_une_seule_fois_chacun(paye, courrier):
    assert echeances(paye, FIN - timedelta(days=20)).rappels == 0
    assert echeances(paye, FIN - timedelta(days=15)).rappels == 1
    assert echeances(paye, FIN - timedelta(days=14)).rappels == 0          # déjà prévenu
    destinataires = sorted({d for d, _s, _c in courrier})
    assert destinataires == ["cx.x@test.io"]                               # org sans créateur : les CX Managers
    assert "dans 15 jours" in courrier[0][2] and "31 mars 2027" in courrier[0][2]
    assert echeances(paye, FIN - timedelta(days=3)).rappels == 1
    assert echeances(paye, FIN).rappels == 0
    assert org(paye).plan_id == PLAN_B


def test_retour_au_gratuit_apres_7_jours_de_grace(paye, courrier):
    assert echeances(paye, FIN + timedelta(days=7)).retours_gratuit == 0   # encore dans la grâce
    bilan = echeances(paye, FIN + timedelta(days=8))
    assert bilan.retours_gratuit == 1
    o = org(paye)
    assert o.plan_id == PLAN_GRATUIT_ID and o.dernier_rappel_echeance == "expire"
    assert any("repassée au forfait Gratuit" in s for _d, s, _c in courrier)
    ligne = lignes(paye, action=journal.FORFAIT_MODIFIE)[-1]
    assert ligne.details["source"] == "echeance" and ligne.acteur_role == "systeme"
    assert echeances(paye, FIN + timedelta(days=9)).retours_gratuit == 0   # rien de plus


def test_un_renouvellement_relance_les_rappels(paye, courrier):
    echeances(paye, FIN - timedelta(days=3))
    payer(paye, periode_debut="2027-04-01", periode_fin="2027-06-30")
    assert org(paye).dernier_rappel_echeance is None
    assert echeances(paye, date(2027, 6, 30) - timedelta(days=15)).rappels == 1


def test_sans_echeance_ou_abonnement_stripe_jamais_touche(paye, courrier):
    db = paye.Session()
    o = db.get(Organisation, paye.ids.org_x)
    o.stripe_subscription_id, o.stripe_subscription_status = "sub_1", "active"
    db.commit(); db.close()
    assert echeances(paye, FIN + timedelta(days=30)).retours_gratuit == 0 and courrier == []
    assert org(paye).plan_id == PLAN_B


def test_un_rappel_non_envoye_est_retente(paye, monkeypatch):
    monkeypatch.setattr(fm, "envoyer_email", lambda *a: False)
    assert echeances(paye, FIN - timedelta(days=15)).echecs == 1
    assert org(paye).dernier_rappel_echeance is None
    monkeypatch.setattr(fm, "envoyer_email", lambda *a: True)
    assert echeances(paye, FIN - timedelta(days=14)).rappels == 1


# ─────────────────────────── demande de forfait ───────────────────────────

def test_demande_de_forfait_previent_les_admins_et_se_journalise(ctx, courrier):
    r = ctx.client.post("/organisations/moi/demande-forfait", json={"plan_code": "pro", "message": "Pour 12 agences"},
                        headers=ctx.H(ctx.ids.cx_x))
    assert r.status_code == 202
    assert sorted(d for d, _s, _c in courrier) == ["admin.p@test.io", "admin.q@test.io"]
    assert "Client X demande le forfait Pro" in courrier[0][1] and "Pour 12 agences" in courrier[0][2]
    (ligne,) = lignes(ctx, action=journal.DEMANDE_FORFAIT)
    assert ligne.details == {"plan_code": "pro"}                           # jamais le message
    again = ctx.client.post("/organisations/moi/demande-forfait", json={"plan_code": "pro"}, headers=ctx.H(ctx.ids.cx_x))
    assert again.status_code == 429 and len(courrier) == 2


def test_demande_de_forfait_reservee_au_cx_manager_et_bornee(ctx, courrier):
    assert ctx.client.post("/organisations/moi/demande-forfait", json={"plan_code": "pro"}, headers=ctx.H(ctx.ids.am_x1)).status_code == 403
    h = ctx.H(ctx.ids.cx_x)
    assert ctx.client.post("/organisations/moi/demande-forfait", json={"plan_code": "gratuit"}, headers=h).status_code == 422
    assert ctx.client.post("/organisations/moi/demande-forfait", json={"plan_code": "pro", "message": "x" * 501}, headers=h).status_code == 422


def test_utilisation_indique_l_echeance_et_l_absence_de_paiement_en_ligne(ctx, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "")
    payer(ctx)
    r = ctx.client.get("/organisations/moi/utilisation", headers=ctx.H(ctx.ids.cx_x))
    assert r.status_code == 200 and r.json()["forfait_paye_jusqu_au"] == FIN.isoformat() and r.json()["paiement_en_ligne"] is False
