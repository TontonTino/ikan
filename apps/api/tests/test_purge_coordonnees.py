"""
Purge des coordonnées des demandes de contact (app/services/purge_coordonnees.py, migration 035, scripts/purger_coordonnees.py).

Promesse du formulaire : « [mon numéro] sera conservé N mois ». Vérifié ici, sur une vraie base (SQLite, et PostgreSQL avec
TEST_DATABASE_URL) :
- échéance : durée PROMISE au consentement, sinon durée configurée ; mois calendaires ; effacement à l'échéance exacte ;
- simulation : compte par organisation et par règle, ne modifie RIEN, journalise ce qui serait effacé ;
- réel : efface nom, téléphone et e-mail des seules demandes échues (traitées ou non), garde la demande et l'avis, date l'effacement ;
- idempotence, lots, échec d'un lot annulé sans bloquer les autres organisations ;
- journal d'audit : acteur « système », nombres seulement, aucune coordonnée.
"""

import importlib.util
import logging
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-purge-coordonnees-0123456789abcdef")

import pytest
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401 — enregistre tous les modèles
from app.db.session import Base
from app.models.agence import Agence
from app.models.demande_contact import DemandeContact
from app.models.feedback import Feedback
from app.models.journal_audit import JournalAudit
from app.models.organisation import Organisation
from app.models.qr_code import QRCode
from app.models.system_settings import RETENTION_MOIS_DEFAUT, SystemSettings
from app.services import journal_audit as journal
from app.services import purge_coordonnees as purge
from tests.base_de_test import creer_moteur_de_test

MAINTENANT = datetime(2026, 12, 6, 2, 0, tzinfo=UTC)


# ── Échéance ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "depart,mois,attendu",
    [
        (datetime(2026, 1, 31, tzinfo=UTC), 1, datetime(2026, 2, 28, tzinfo=UTC)),
        (datetime(2028, 1, 31, tzinfo=UTC), 1, datetime(2028, 2, 29, tzinfo=UTC)),  # année bissextile
        (datetime(2026, 12, 15, 9, 30, tzinfo=UTC), 1, datetime(2027, 1, 15, 9, 30, tzinfo=UTC)),
        (datetime(2026, 3, 31, tzinfo=UTC), 24, datetime(2028, 3, 31, tzinfo=UTC)),
        (datetime(2026, 8, 31, tzinfo=UTC), 120, datetime(2036, 8, 31, tzinfo=UTC)),
    ],
)
def test_mois_calendaires(depart, mois, attendu):
    assert purge.ajouter_mois(depart, mois) == attendu


def test_la_duree_promise_au_consentement_prime_sur_la_duree_configuree():
    regle, date = purge.echeance(datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC), 12, 3)
    assert (regle, date) == (purge.REGLE_DUREE_PROMISE, datetime(2027, 1, 2, tzinfo=UTC))


@pytest.mark.parametrize("retention", [None, 0])
def test_sans_consentement_enregistre_la_duree_configuree_s_applique(retention):
    regle, date = purge.echeance(datetime(2026, 1, 1), None, retention, 6)  # date SQLite sans fuseau : lue comme UTC
    assert (regle, date) == (purge.REGLE_SANS_CONSENTEMENT_ENREGISTRE, datetime(2026, 7, 1, tzinfo=UTC))


def test_mode_inconnu_refuse(base):
    with pytest.raises(ValueError):
        purge.purger_coordonnees(base.db, mode="tout_effacer")


# ── Jeu de données ───────────────────────────────────────────────────────────


class Base_:
    """Deux organisations ; des demandes échues, presque échues et récentes."""

    def __init__(self):
        self.moteur = creer_moteur_de_test()
        Base.metadata.create_all(self.moteur)
        self.fabrique = sessionmaker(bind=self.moteur)
        self.db = self.fabrique()
        self.orgs = {}
        self.qr = {}
        for cle in ("a", "b"):
            org = Organisation(id=uuid4(), nom=f"Org {cle.upper()}", active=True)
            agence = Agence(id=uuid4(), organisation_id=org.id, nom=f"Agence {cle}", active=True)
            qr = QRCode(id=uuid4(), agence_id=agence.id, code=f"QR-{cle}", url=f"http://test/{cle}", actif=True)
            self.db.add_all([org, agence, qr])
            self.db.flush()
            self.orgs[cle], self.qr[cle] = org, qr
        self.db.commit()

    def demande(self, org, *, date_demande, consentement=None, retention=None, telephone="+22670112233", email=None, nom="Awa", traitee=False):
        feedback = Feedback(
            id=uuid4(), qr_code_id=self.qr[org].id, note=2, commentaire="Attente", statut_traitement="nouveau", date_soumission=date_demande
        )
        self.db.add(feedback)
        self.db.flush()
        d = DemandeContact(
            id=uuid4(),
            feedback_id=feedback.id,
            nom=nom,
            telephone=telephone,
            email=email,
            souhaite_etre_rappele=True,
            traitee=traitee,
            date_demande=date_demande,
            consentement_contact=True if retention else None,
            consentement_date=consentement,
            consentement_retention_mois=retention,
        )
        self.db.add(d)
        self.db.commit()
        return d.id

    def relire(self, demande_id):
        self.db.expire_all()
        return self.db.get(DemandeContact, demande_id)

    def audits(self, action):
        self.db.expire_all()
        return self.db.query(JournalAudit).filter(JournalAudit.action == action).all()


@pytest.fixture()
def base():
    b = Base_()
    yield b
    b.db.close()


@pytest.fixture()
def scenario(base):
    """a : 2 échues (durée promise de 12 mois, et ancienne demande sans consentement), 1 dans 10 jours, 1 récente ; b : 1 échue."""
    ids = {
        "a_promise_echue": base.demande(
            "a", date_demande=MAINTENANT - timedelta(days=400), consentement=MAINTENANT - timedelta(days=400), retention=12, traitee=True
        ),
        "a_ancienne_echue": base.demande("a", date_demande=MAINTENANT - timedelta(days=800), email="awa@exemple.bf"),
        "a_bientot": base.demande("a", date_demande=MAINTENANT - timedelta(days=355), consentement=MAINTENANT - timedelta(days=355), retention=12),
        "a_recente": base.demande("a", date_demande=MAINTENANT - timedelta(days=10), consentement=MAINTENANT - timedelta(days=10), retention=24),
        "b_email_seul_echue": base.demande("b", date_demande=MAINTENANT - timedelta(days=760), telephone=None, email="b@exemple.bf", nom="Issa"),
    }
    return ids


# ── Simulation ───────────────────────────────────────────────────────────────


def test_simulation_compte_par_organisation_et_par_regle_sans_rien_modifier(base, scenario):
    bilan = purge.purger_coordonnees(base.db, mode=purge.MODE_SIMULATION, maintenant=MAINTENANT)

    a, b = bilan.organisations[base.orgs["a"].id], bilan.organisations[base.orgs["b"].id]
    assert dict(a.a_effacer) == {purge.REGLE_DUREE_PROMISE: 1, purge.REGLE_SANS_CONSENTEMENT_ENREGISTRE: 1}
    assert dict(b.a_effacer) == {purge.REGLE_SANS_CONSENTEMENT_ENREGISTRE: 1}
    assert a.dans_les_prochains_jours == 1 and b.dans_les_prochains_jours == 0
    assert (bilan.total_a_effacer, bilan.total_effacees, bilan.duree_configuree_mois) == (3, 0, RETENTION_MOIS_DEFAUT)
    for demande_id in scenario.values():
        d = base.relire(demande_id)
        assert d.coordonnees_effacees_le is None and (d.telephone or d.email), "la simulation ne modifie rien"


def test_simulation_journalise_par_organisation_sans_aucune_coordonnee(base, scenario):
    purge.purger_coordonnees(base.db, mode=purge.MODE_SIMULATION, maintenant=MAINTENANT)

    lignes = base.audits(journal.PURGE_SIMULEE)
    assert {l.organisation_id for l in lignes} == {base.orgs["a"].id, base.orgs["b"].id}
    ligne_a = next(l for l in lignes if l.organisation_id == base.orgs["a"].id)
    assert ligne_a.acteur_role == journal.ROLE_SYSTEME and ligne_a.resultat == "succes"
    assert ligne_a.details["a_effacer"] == 2 and ligne_a.details["dans_les_prochains_jours"] == 1
    assert ligne_a.details["mode"] == purge.MODE_SIMULATION
    texte = repr([(l.details, l.cible_libelle) for l in lignes])
    for coordonnee in ("+22670112233", "awa@exemple.bf", "b@exemple.bf", "Awa", "Issa"):
        assert coordonnee not in texte
    assert base.audits(journal.COORDONNEES_EFFACEES) == []


def test_simulation_sans_demande_echue_aucune_ligne_d_audit(base):
    base.demande("a", date_demande=MAINTENANT - timedelta(days=5), consentement=MAINTENANT - timedelta(days=5), retention=24)
    bilan = purge.purger_coordonnees(base.db, mode=purge.MODE_SIMULATION, maintenant=MAINTENANT)
    assert bilan.total_a_effacer == 0 and base.audits(journal.PURGE_SIMULEE) == []


# ── Effacement réel ──────────────────────────────────────────────────────────


def test_effacement_des_seules_demandes_echues_en_gardant_la_demande(base, scenario):
    nombre_avant = base.db.query(DemandeContact).count()
    bilan = purge.purger_coordonnees(base.db, mode=purge.MODE_REELLE, maintenant=MAINTENANT)

    assert bilan.total_effacees == 3
    for cle in ("a_promise_echue", "a_ancienne_echue", "b_email_seul_echue"):
        d = base.relire(scenario[cle])
        assert (d.nom, d.telephone, d.email) == (None, None, None)
        assert d.coordonnees_effacees_le.replace(tzinfo=UTC) == MAINTENANT
        assert d.souhaite_etre_rappele is True, "le reste de la demande est conservé (KPI de rappel)"
    assert base.relire(scenario["a_promise_echue"]).traitee is True
    for cle in ("a_bientot", "a_recente"):
        d = base.relire(scenario[cle])
        assert d.telephone == "+22670112233" and d.coordonnees_effacees_le is None
    assert base.db.query(DemandeContact).count() == nombre_avant, "aucune demande supprimée"
    assert base.db.query(Feedback).count() == nombre_avant, "aucun avis supprimé"


def test_une_demande_non_traitee_est_effacee_a_l_echeance(base):
    demande = base.demande("a", date_demande=MAINTENANT - timedelta(days=400), consentement=MAINTENANT - timedelta(days=400), retention=12)
    purge.purger_coordonnees(base.db, mode=purge.MODE_REELLE, maintenant=MAINTENANT)
    assert base.relire(demande).telephone is None


def test_effacement_a_l_echeance_exacte_et_pas_une_seconde_avant(base):
    consentement = datetime(2025, 12, 6, 2, 0, tzinfo=UTC)  # + 12 mois = MAINTENANT
    demande = base.demande("a", date_demande=consentement, consentement=consentement, retention=12)

    purge.purger_coordonnees(base.db, mode=purge.MODE_REELLE, maintenant=MAINTENANT - timedelta(seconds=1))
    assert base.relire(demande).telephone == "+22670112233"
    purge.purger_coordonnees(base.db, mode=purge.MODE_REELLE, maintenant=MAINTENANT)
    assert base.relire(demande).telephone is None


def test_effacement_journalise_par_organisation(base, scenario):
    purge.purger_coordonnees(base.db, mode=purge.MODE_REELLE, maintenant=MAINTENANT)
    lignes = base.audits(journal.COORDONNEES_EFFACEES)
    par_org = {l.organisation_id: l.details for l in lignes}
    assert par_org[base.orgs["a"].id]["effacees"] == 2 and par_org[base.orgs["b"].id]["effacees"] == 1
    assert par_org[base.orgs["a"].id]["par_regle"] == {purge.REGLE_DUREE_PROMISE: 1, purge.REGLE_SANS_CONSENTEMENT_ENREGISTRE: 1}
    assert all(l.acteur_role == journal.ROLE_SYSTEME for l in lignes)
    assert "+22670112233" not in repr([l.details for l in lignes])


def test_deuxieme_passage_n_efface_ni_ne_journalise_rien(base, scenario):
    purge.purger_coordonnees(base.db, mode=purge.MODE_REELLE, maintenant=MAINTENANT)
    lignes_avant = len(base.audits(journal.COORDONNEES_EFFACEES))
    bilan = purge.purger_coordonnees(base.db, mode=purge.MODE_REELLE, maintenant=MAINTENANT + timedelta(days=1))
    assert bilan.total_effacees == 0
    assert len(base.audits(journal.COORDONNEES_EFFACEES)) == lignes_avant


def test_la_duree_configuree_s_applique_aux_demandes_sans_consentement(base):
    base.db.add(SystemSettings(retention_mois=6))
    base.db.commit()
    demande = base.demande("a", date_demande=MAINTENANT - timedelta(days=200))  # 6 mois < 200 jours < 24 mois
    bilan = purge.purger_coordonnees(base.db, mode=purge.MODE_REELLE, maintenant=MAINTENANT)
    assert bilan.duree_configuree_mois == 6 and base.relire(demande).telephone is None


def test_une_duree_promise_plus_longue_que_la_duree_configuree_est_respectee(base):
    base.db.add(SystemSettings(retention_mois=6))
    base.db.commit()
    demande = base.demande("a", date_demande=MAINTENANT - timedelta(days=200), consentement=MAINTENANT - timedelta(days=200), retention=24)
    purge.purger_coordonnees(base.db, mode=purge.MODE_REELLE, maintenant=MAINTENANT)
    assert base.relire(demande).telephone == "+22670112233", "promis 24 mois au client : pas d'effacement à 6 mois"


def test_effacement_par_lots_une_ligne_d_audit_par_lot(base, monkeypatch):
    monkeypatch.setattr(purge, "TAILLE_LOT", 2)
    for _ in range(5):
        base.demande("a", date_demande=MAINTENANT - timedelta(days=800))
    bilan = purge.purger_coordonnees(base.db, mode=purge.MODE_REELLE, maintenant=MAINTENANT)
    lignes = base.audits(journal.COORDONNEES_EFFACEES)
    assert bilan.total_effacees == 5 and sorted(l.details["effacees"] for l in lignes) == [1, 2, 2]


def test_lot_en_echec_annule_journalise_et_sans_effet_sur_les_autres_organisations(base, scenario, monkeypatch, caplog):
    journaliser = journal.journaliser

    def journaliser_sauf_org_a(db, **kw):
        if kw.get("organisation_id") == base.orgs["a"].id:
            raise RuntimeError("écriture impossible")
        return journaliser(db, **kw)

    monkeypatch.setattr(journal, "journaliser", journaliser_sauf_org_a)
    with caplog.at_level(logging.ERROR, logger="ikan.purge_coordonnees"):
        bilan = purge.purger_coordonnees(base.db, mode=purge.MODE_REELLE, maintenant=MAINTENANT)

    assert bilan.organisations_en_echec == [base.orgs["a"].id]
    assert base.relire(scenario["a_promise_echue"]).telephone == "+22670112233", "lot annulé : effacement ET audit, ou rien"
    assert base.relire(scenario["b_email_seul_echue"]).email is None, "l'autre organisation est traitée"
    assert any(str(base.orgs["a"].id) in r.getMessage() for r in caplog.records)


def test_une_demande_effacee_entre_la_recherche_et_l_effacement_n_est_pas_comptee_deux_fois(base, scenario, monkeypatch):
    """Deux processus en parallèle : le second ne ré-efface pas (condition coordonnees_effacees_le IS NULL)."""
    rechercher = purge._rechercher

    def rechercher_puis_concurrent(db, bilan):
        echues = rechercher(db, bilan)
        autre = base.fabrique()
        autre.get(DemandeContact, scenario["b_email_seul_echue"]).coordonnees_effacees_le = MAINTENANT
        autre.commit()
        autre.close()
        return echues

    monkeypatch.setattr(purge, "_rechercher", rechercher_puis_concurrent)
    bilan = purge.purger_coordonnees(base.db, mode=purge.MODE_REELLE, maintenant=MAINTENANT)
    assert bilan.organisations[base.orgs["b"].id].effacees == 0
    assert [l for l in base.audits(journal.COORDONNEES_EFFACEES) if l.organisation_id == base.orgs["b"].id] == []


# ── Tâche planifiée et script ────────────────────────────────────────────────


def test_la_tache_planifiee_suit_purge_mode_simulation_par_defaut(base, scenario, monkeypatch):
    from app.core.config import settings
    from app.db import session as module_session

    assert settings.PURGE_MODE == "simulation", "défaut : simulation"
    monkeypatch.setattr(module_session, "SessionLocal", base.fabrique)
    purge.executer_purge_planifiee()
    assert base.relire(scenario["a_promise_echue"]).telephone == "+22670112233"
    assert len(base.audits(journal.PURGE_SIMULEE)) == 2

    monkeypatch.setattr(settings, "PURGE_MODE", "reelle")
    purge.executer_purge_planifiee()
    assert base.relire(scenario["a_promise_echue"]).telephone is None


def _script():
    chemin = Path(__file__).resolve().parent.parent / "scripts" / "purger_coordonnees.py"
    spec = importlib.util.spec_from_file_location("purger_coordonnees_script", chemin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("arguments,efface", [([], False), (["--executer"], True)])
def test_script_simulation_par_defaut_et_effacement_avec_executer(base, scenario, monkeypatch, capsys, arguments, efface):
    script = _script()
    monkeypatch.setattr(script, "SessionLocal", base.fabrique)
    # Horloge figée sur celle du scénario : sans cela, la demande « bientôt échue » le devient pour de vrai au fil des jours.
    monkeypatch.setattr(script, "purger_coordonnees",
                        lambda db, mode: purge.purger_coordonnees(db, mode=mode, maintenant=MAINTENANT))
    monkeypatch.setattr("sys.argv", ["purger_coordonnees.py", *arguments])
    assert script.main() == 0
    sortie = capsys.readouterr().out
    assert ("EFFACEMENT RÉEL" if efface else "SIMULATION") in sortie and "Org A : 2 échue(s)" in sortie
    assert "+22670112233" not in sortie and "awa@exemple.bf" not in sortie
    assert (base.relire(scenario["a_promise_echue"]).telephone is None) is efface
