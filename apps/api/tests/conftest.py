"""Configuration commune des tests de l'API."""
import os

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-tests-0123456789abcdef")

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.db.session import Base
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles


# SD-02 : les tests tournent sur SQLite en mémoire et ne doivent JAMAIS toucher la base de production. Deux protections :
# (1) la session échoue d'emblée si une adresse de base de la configuration (.env compris) est celle de la production ;
# (2) toute connexion réelle vers une adresse protégée est refusée avant d'être ouverte (même si un test crée son propre moteur).
from app.core.config import settings as _reglages  # noqa: E402
from app.core.garde_production import est_base_de_production  # noqa: E402

for _nom, _adresse in (("DATABASE_URL (configuration ou .env)", _reglages.DATABASE_URL),
                       ("DATABASE_URL (environnement)", os.environ.get("DATABASE_URL", "")),
                       ("TEST_DATABASE_URL", os.environ.get("TEST_DATABASE_URL", ""))):
    if est_base_de_production(_adresse):
        raise pytest.UsageError(
            f"Tests arrêtés : {_nom} pointe vers la base de PRODUCTION (SD-02). Aucune connexion n'a été ouverte. "
            "Repointez-la vers une base de développement ou retirez-la : les tests n'en ont pas besoin (SQLite en mémoire)."
        )


@event.listens_for(Engine, "do_connect")
def _refuser_connexion_a_la_production(dialect, conn_rec, cargs, cparams):
    if est_base_de_production(f"{cargs} {cparams}"):
        raise AssertionError("Un test a tenté de se connecter à la base de PRODUCTION (SD-02) : connexion refusée avant son ouverture.")


# Journal d'audit (AD-08, SD-13) : les actions tracées écrivent une ligne dans `journal_audit`. Beaucoup de tests ne créent qu'UNE LISTE de
# tables ; après toute création de tables (même partielle), on crée donc aussi celle du journal, sans modifier ces tests.
@event.listens_for(Base.metadata, "after_create")
def _creer_aussi_le_journal_d_audit(metadata, connection, **kw):
    from app.models.journal_audit import JournalAudit

    JournalAudit.__table__.create(bind=connection, checkfirst=True)


# Forfait « Gratuit » (invariant du modèle) : Organisation.plan_id vaut PLAN_GRATUIT_ID par défaut, et la production garantit
# l'existence de ce forfait (migration 006, plan_bootstrap.appliquer_schema_plans). Chaque base de test le contient donc aussi,
# avec les valeurs du catalogue de production, dès la création de la table `plans`. Sans cela, une organisation créée par un
# test référence un forfait absent : SQLite l'accepte (clés étrangères non vérifiées), PostgreSQL le refuse, à juste titre.
def _inserer_forfait_gratuit(table, connection, **kw):
    from app.services.plan_catalog import PLANS

    identifiant, nom, ordre, max_cx, max_agences, max_avis = PLANS["gratuit"]
    connection.execute(table.insert().values(id=identifiant, code="gratuit", nom=nom, ordre=ordre, max_cx_managers=max_cx,
                                             max_agences=max_agences, max_feedbacks_mois=max_avis))


from app.models.plan import Plan as _Plan  # noqa: E402

event.listen(_Plan.__table__, "after_create", _inserer_forfait_gratuit)


@compiles(PG_UUID, "sqlite")
def _uuid_en_texte_sur_sqlite(type_, compiler, **kw):
    """Les modèles déclarent postgresql.UUID, rendu « UUID » sur SQLite : un nom inconnu lui donne l'affinité NUMERIC, et un
    identifiant dont l'écriture hexadécimale ressemble à un nombre (32 chiffres, ou chiffres avec un seul « e ») revient
    converti en flottant. SQLAlchemy stocke l'UUID en 32 caractères hexadécimaux sans tirets : CHAR(32) = affinité texte.
    Ne concerne que les tests (PostgreSQL, utilisé en production, garde son vrai type UUID)."""
    return "CHAR(32)"


@pytest.fixture(autouse=True)
def _compteurs_de_debit_vierges():
    """Les compteurs de limitation de débit sont en mémoire et globaux au processus : sans remise à zéro, les envois
    d'un test compteraient pour le suivant (même adresse « testclient »)."""
    from app.core.rate_limit import limiteur

    limiteur.reinitialiser()
    yield
    limiteur.reinitialiser()


# Tests sur PostgreSQL (tests/base_de_test.py) : si TEST_DATABASE_URL est défini, chaque base créée par un test vit dans son
# propre schéma, supprimé à la fin du test. Sans TEST_DATABASE_URL (SQLite en mémoire), ces deux fixtures ne font rien.
@pytest.fixture(scope="session", autouse=True)
def _schemas_postgresql_orphelins_supprimes():
    from tests import base_de_test

    if base_de_test.SUR_POSTGRESQL:
        base_de_test.verifier_base_postgresql_jetable()
        base_de_test.supprimer_schemas_orphelins()
    yield


@pytest.fixture(autouse=True)
def _bases_postgresql_du_test_supprimees():
    yield
    from tests import base_de_test

    base_de_test.nettoyer_bases_du_test()


@pytest.fixture(autouse=True)
def _aucune_dependance_none_laissee_sur_l_application():
    """Un test qui laisse `dependency_overrides[x] = None` sur l'application réelle fait planter les requêtes des tests suivants
    (« None is not a callable object »), loin de sa cause. Ce contrôle désigne le test fautif lui-même."""
    yield
    import sys

    module = sys.modules.get("app.main")
    if module is not None:
        fautives = [d for d, valeur in module.app.dependency_overrides.items() if valeur is None]
        for dependance in fautives:  # nettoyées aussitôt : seul le test fautif échoue, pas tous ceux qui le suivent
            del module.app.dependency_overrides[dependance]
        noms = [getattr(d, "__name__", repr(d)) for d in fautives]
        assert not noms, f"Ce test a laissé des dépendances remplacées par None sur app.main.app : {noms} (voir restaurer_dependance)"
