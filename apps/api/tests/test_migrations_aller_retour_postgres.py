"""
Migrations réversibles de bout en bout, sur PostgreSQL : appliquer, tout annuler, réappliquer, tout annuler.

Pourquoi : une annulation (`downgrade`) qui oublie un objet laisse la base dans un état que la migration suivante ne sait plus
gérer. Cas réel corrigé : l'annulation de la migration initiale supprimait ses tables mais pas ses 5 types énumérés PostgreSQL
(userrole, sentimenttype, criticitetype, ideastatus, prioritylevel) ; la réapplication échouait alors sur
« type "userrole" already exists ». SQLite n'a pas de types énumérés : seul PostgreSQL révèle ce défaut.

Le test travaille dans une base DÉDIÉE, créée puis supprimée sur le serveur de TEST_DATABASE_URL : il ne touche ni au schéma
`public` utilisé par les autres tests `*_postgres.py`, ni à aucune autre base. Se skippe sans TEST_DATABASE_URL.
"""

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import make_url

from app.core.garde_production import est_base_de_production

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
if not TEST_DATABASE_URL:
    pytest.skip("TEST_DATABASE_URL non défini : base PostgreSQL jetable requise.", allow_module_level=True)

assert not est_base_de_production(TEST_DATABASE_URL), "TEST_DATABASE_URL vise la production : tests arrêtés"
assert "localhost" in TEST_DATABASE_URL or "127.0.0.1" in TEST_DATABASE_URL, "TEST_DATABASE_URL doit être une base LOCALE jetable"

DOSSIER_API = Path(__file__).resolve().parent.parent
DELAI_ALEMBIC_SECONDES = 300


@pytest.fixture()
def base_dediee():
    """Base vide, propre à ce test, supprimée à la fin quoi qu'il arrive."""
    nom = f"aller_retour_{uuid.uuid4().hex[:12]}"
    serveur = sa.create_engine(TEST_DATABASE_URL, isolation_level="AUTOCOMMIT")
    with serveur.connect() as connexion:
        connexion.execute(sa.text(f'CREATE DATABASE "{nom}"'))
    url = make_url(TEST_DATABASE_URL).set(database=nom).render_as_string(hide_password=False)
    try:
        yield url
    finally:
        with serveur.connect() as connexion:
            connexion.execute(sa.text(f'DROP DATABASE IF EXISTS "{nom}" WITH (FORCE)'))
        serveur.dispose()


def _alembic(url: str, *commande: str) -> None:
    """Lance Alembic dans un processus séparé (alembic/env.py lit DATABASE_URL) ; échoue avec la sortie complète si besoin."""
    env = {**os.environ, "DATABASE_URL": url}
    resultat = subprocess.run(
        [sys.executable, "-m", "alembic", *commande],
        check=False,  # le code de retour est vérifié juste après, avec la sortie complète dans le message
        cwd=DOSSIER_API,
        env=env,
        capture_output=True,
        text=True,
        timeout=DELAI_ALEMBIC_SECONDES,
    )
    assert resultat.returncode == 0, f"alembic {' '.join(commande)} a échoué :\n{resultat.stdout}\n{resultat.stderr}"


def _objets_restants(url: str) -> tuple[list[str], list[str]]:
    """Tables (hors alembic_version) et types énumérés encore présents dans le schéma public."""
    moteur = sa.create_engine(url)
    try:
        with moteur.connect() as connexion:
            tables = (
                connexion.execute(
                    sa.text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'alembic_version' ORDER BY 1")
                )
                .scalars()
                .all()
            )
            types = (
                connexion.execute(
                    sa.text(
                        "SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace "
                        "WHERE n.nspname = 'public' AND t.typtype = 'e' ORDER BY 1"
                    )
                )
                .scalars()
                .all()
            )
    finally:
        moteur.dispose()
    return list(tables), list(types)


def test_appliquer_annuler_reappliquer_annuler(base_dediee):
    _alembic(base_dediee, "upgrade", "head")
    _alembic(base_dediee, "downgrade", "base")
    assert _objets_restants(base_dediee) == ([], []), "l'annulation complète doit tout supprimer (tables et types)"

    _alembic(base_dediee, "upgrade", "head")  # échouait : type "userrole" already exists
    _alembic(base_dediee, "downgrade", "base")
    assert _objets_restants(base_dediee) == ([], [])
