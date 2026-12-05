"""
COUPLAGE YAM ↔ API : les modèles de app/models/readonly.py doivent correspondre au schéma que produisent RÉELLEMENT
les migrations Alembic de l'API (apps/api/alembic), et les migrations propres à YAM doivent s'appliquer par-dessus.

Ce test échoue dès qu'un changement de colonne dans l'API casserait une lecture de YAM. Il ne fait pas partie de la
suite YAM ordinaire, car il a besoin des dépendances de l'API (installées dans un autre environnement) :

  SCHEMA_API_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/ikanai_schema_api_test \
  API_PYTHON=/chemin/vers/venv-api/bin/python \
  python -m pytest -q tests_couplage

Garde-fous : base locale (localhost/127.0.0.1) dont le nom contient « test », sinon refus AVANT toute connexion.
Le schéma `public` de cette base est entièrement recréé : ne jamais la faire pointer vers une base contenant des données.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import pytest

URL = os.environ.get("SCHEMA_API_DATABASE_URL", "")
API_PYTHON = os.environ.get("API_PYTHON", sys.executable)

_hote = urlparse(URL)
if not URL or _hote.hostname not in {"localhost", "127.0.0.1"} or "test" not in (_hote.path or "").lower():
    raise RuntimeError(
        "Test de couplage arrêté : SCHEMA_API_DATABASE_URL doit désigner une base PostgreSQL LOCALE "
        "(localhost/127.0.0.1) dont le nom contient 'test'. Aucune connexion n'a été faite."
    )

# Lus à l'import de app.* : à poser avant. Valeurs factices, aucun secret.
os.environ.setdefault("DATABASE_URL", URL)
os.environ.setdefault("SECRET_KEY", "test-secret-key-couplage-schema-0123456789abcdef")
os.environ.setdefault("WEBHOOK_SECRET", "test-webhook-secret-couplage")

from sqlalchemy import create_engine, select, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.models.readonly import ReadOnlyBase  # noqa: E402
from tests_couplage.comparaison_schema import comparer, lire_schema_reel  # noqa: E402

DOSSIER_AGENT = Path(__file__).resolve().parents[1]
DOSSIER_API = DOSSIER_AGENT.parent / "api"


def _migrer(python: str, dossier: Path) -> None:
    env = {
        **os.environ,
        "DATABASE_URL": URL,
        "APP_ENV": "development",
        "SECRET_KEY": os.environ["SECRET_KEY"],
        "WEBHOOK_SECRET": os.environ["WEBHOOK_SECRET"],
        "PYTHONPATH": str(dossier),
    }
    resultat = subprocess.run(
        [python, "-m", "alembic", "upgrade", "head"], cwd=dossier, env=env, capture_output=True, text=True, timeout=300,
    )
    if resultat.returncode != 0:
        pytest.fail(f"Migrations Alembic en échec dans {dossier.name} :\n{resultat.stderr[-3000:]}", pytrace=False)


@pytest.fixture(scope="module")
def engine():
    moteur = create_engine(URL)
    with moteur.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    _migrer(API_PYTHON, DOSSIER_API)        # schéma réel de l'API, tel qu'en production
    _migrer(sys.executable, DOSSIER_AGENT)  # tables propres à YAM, par-dessus
    yield moteur
    moteur.dispose()


def test_readonly_py_correspond_au_schema_des_migrations_de_l_api(engine):
    ecarts = comparer(ReadOnlyBase.metadata, lire_schema_reel(engine, ReadOnlyBase.metadata.tables))
    assert not ecarts, (
        "app/models/readonly.py ne correspond plus au schéma de l'API. Mettez le modèle à jour (ou la migration), "
        "puis vérifiez le code de YAM qui lit ces colonnes :\n  - " + "\n  - ".join(map(str, ecarts))
    )


@pytest.mark.parametrize("modele", sorted(ReadOnlyBase.registry.mappers, key=lambda m: m.class_.__name__),
                         ids=lambda m: m.class_.__name__)
def test_chaque_modele_readonly_s_interroge_sur_le_vrai_schema(engine, modele):
    """Filet de sécurité pratique : le SELECT exact que générera SQLAlchemy s'exécute sur le vrai schéma."""
    with Session(engine) as session:
        session.execute(select(modele.class_).limit(1)).all()


def test_les_migrations_de_yam_s_appliquent_sur_le_schema_de_l_api(engine):
    with engine.connect() as conn:
        tables = set(conn.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        )).scalars())
    assert {"actions_agent", "conversations", "conversation_turns", "alembic_version_agent"} <= tables
