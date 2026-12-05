"""
Base de données des tests : SQLite en mémoire par défaut, PostgreSQL jetable si `TEST_DATABASE_URL` est défini.

Pourquoi : la production tourne sur PostgreSQL. SQLite laisse passer ce que PostgreSQL refuse (clés étrangères non vérifiées par
défaut, longueurs de texte ignorées, dates sans fuseau, comparaisons de types laxistes). Un test vert sur SQLite seul ne prouve donc
pas que l'API fonctionne en production. La même suite tourne sur les deux moteurs, sans modifier les tests (apps/api/README.md,
« Tests sur PostgreSQL »).

Isolation sur PostgreSQL : chaque moteur créé par `creer_moteur_de_test()` travaille dans son PROPRE schéma (`test_<aléa>`),
créé à la demande et supprimé à la fin du test (fixture automatique de conftest.py). Les tests ne se voient pas entre eux et ne
touchent jamais au schéma `public`, où les tests Alembic (`*_postgres.py`) appliquent les migrations.

Garde-fous : la base doit être locale (localhost / 127.0.0.1) et ne jamais être celle de la production (SD-02, conftest.py).
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool, StaticPool

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
SUR_POSTGRESQL = bool(TEST_DATABASE_URL)

PREFIXE_SCHEMA = "test_"
HOTES_LOCAUX = ("localhost", "127.0.0.1")

# Moteurs PostgreSQL créés pendant le test en cours, avec leur schéma : supprimés par nettoyer_bases_du_test().
_moteurs_du_test: list[tuple[Engine, str]] = []
_moteur_admin: Engine | None = None


def sqlite_seulement(raison: str) -> pytest.MarkDecorator:
    """Marque un test qui porte sur SQLite lui-même (infrastructure de test) et n'a pas de sens sur PostgreSQL. La raison
    s'affiche dans le rapport (« SKIPPED … ») : rien n'est ignoré en silence. Ne JAMAIS l'utiliser pour masquer un échec."""
    return pytest.mark.skipif(SUR_POSTGRESQL, reason=f"propre à SQLite : {raison}")


def restaurer_dependance(app, dependance, precedent) -> None:  # type: ignore[no-untyped-def]
    """Remet `app.dependency_overrides` dans l'état d'avant le test. `precedent` vaut None s'il n'y avait aucun remplacement :
    il faut alors RETIRER l'entrée. Y écrire None installerait une dépendance « None » et ferait planter toute requête suivante
    sur l'application (« TypeError: None is not a callable object »), dans un autre test."""
    if precedent is None:
        app.dependency_overrides.pop(dependance, None)
    else:
        app.dependency_overrides[dependance] = precedent


def verifier_base_postgresql_jetable() -> None:
    """Refuse toute adresse qui n'est pas une base locale : les tests créent et suppriment des schémas."""
    if SUR_POSTGRESQL and not any(hote in TEST_DATABASE_URL for hote in HOTES_LOCAUX):
        raise RuntimeError("TEST_DATABASE_URL doit désigner une base PostgreSQL LOCALE et jetable (localhost ou 127.0.0.1).")


def creer_moteur_de_test() -> Engine:
    """
    Moteur vierge pour un test. Sur SQLite : base en mémoire partagée par toutes les sessions du test (StaticPool), comme avant.
    Sur PostgreSQL : schéma neuf, que le moteur utilise seul (`search_path` limité à ce schéma, si bien que `create_all` crée
    les tables dedans et ne peut pas croire existantes celles d'un autre schéma).
    """
    if not SUR_POSTGRESQL:
        return create_engine("sqlite+pysqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})

    verifier_base_postgresql_jetable()
    schema = f"{PREFIXE_SCHEMA}{uuid.uuid4().hex[:16]}"
    with _admin().begin() as connexion:
        connexion.execute(text(f'CREATE SCHEMA "{schema}"'))
    moteur = create_engine(
        TEST_DATABASE_URL,
        # Sans pool : une connexion est rendue dès que la session qui l'utilise se ferme. Certains tests créent des centaines de
        # bases avant d'en libérer une (matrice des rôles) ; un pool garderait une connexion ouverte par base et dépasserait
        # la limite du serveur (max_connections, 100 par défaut).
        poolclass=NullPool,
        # application_name = nom du schéma : permet de fermer d'autorité une connexion oubliée avant de supprimer le schéma.
        connect_args={"options": f"-csearch_path={schema}", "application_name": schema},
    )
    _moteurs_du_test.append((moteur, schema))
    _creer_toutes_les_tables(moteur)
    return moteur


def _creer_toutes_les_tables(moteur: Engine) -> None:
    """
    Crée TOUT le schéma de l'API dans le schéma de test, comme en production (où toutes les tables existent).

    Indispensable sur PostgreSQL : agences, organisations et utilisateurs se référencent en boucle. Créées une par une (ce que
    font beaucoup de tests, avec `checkfirst=True`), la première échoue car sa clé étrangère vise une table encore absente ;
    SQLite l'accepte, PostgreSQL non. `create_all` casse la boucle en ajoutant ces clés après coup (ALTER TABLE). Les créations
    table par table des tests trouvent ensuite les tables présentes et ne font rien.
    """
    import app.models  # noqa: F401 — enregistre tous les modèles dans Base.metadata
    from app.db.session import Base

    Base.metadata.create_all(moteur)


def est_moteur_jetable(moteur: Engine) -> bool:
    """Vrai pour un moteur créé par creer_moteur_de_test() : SQLite en mémoire, ou PostgreSQL limité à un schéma de test."""
    if moteur.dialect.name == "sqlite":
        return moteur.url.database in (None, "", ":memory:")
    return any(m is moteur for m, _ in _moteurs_du_test)


def activer_cles_etrangeres(moteur: Engine) -> None:
    """Vérification des clés étrangères à chaque connexion. Nécessaire sur SQLite (désactivée par défaut) ; PostgreSQL les vérifie
    toujours, il n'y a donc rien à faire."""
    if moteur.dialect.name != "sqlite":
        return

    @event.listens_for(moteur, "connect")
    def _cles_etrangeres(connexion_dbapi, _enregistrement):  # type: ignore[no-untyped-def]
        connexion_dbapi.execute("PRAGMA foreign_keys=ON")


def activer_cles_etrangeres_session(session) -> None:  # type: ignore[no-untyped-def]
    """Même chose pour une session déjà ouverte (PRAGMA sur sa connexion courante). Sans effet sur PostgreSQL."""
    if session.get_bind().dialect.name == "sqlite":
        session.execute(text("PRAGMA foreign_keys=ON"))


def nettoyer_bases_du_test() -> None:
    """Ferme les moteurs PostgreSQL du test et supprime leurs schémas. Appelé après chaque test (conftest.py)."""
    while _moteurs_du_test:
        moteur, schema = _moteurs_du_test.pop()
        moteur.dispose()
        _supprimer_schema(schema)


def supprimer_schemas_orphelins() -> None:
    """Supprime les schémas `test_…` laissés par une exécution interrompue (Ctrl+C, plantage). Appelé au début de la session."""
    with _admin().connect() as connexion:
        orphelins = (
            connexion.execute(text("SELECT nspname FROM pg_namespace WHERE nspname LIKE :motif"), {"motif": f"{PREFIXE_SCHEMA}%"}).scalars().all()
        )
    for schema in orphelins:
        _supprimer_schema(schema)


def _supprimer_schema(schema: str) -> None:
    with _admin().begin() as connexion:
        # Une session que le test n'a pas fermée garderait un verrou et bloquerait DROP SCHEMA : on la ferme d'autorité.
        connexion.execute(
            text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = :schema AND pid <> pg_backend_pid()"),
            {"schema": schema},
        )
        connexion.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))


def _admin() -> Engine:
    """Connexion d'administration (création et suppression des schémas), sans pool : rien ne reste ouvert entre deux usages."""
    global _moteur_admin
    if _moteur_admin is None:
        _moteur_admin = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    return _moteur_admin
