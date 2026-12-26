"""
Migration 035 (date d'effacement des coordonnées, purge) sur une base Postgres JETABLE (TEST_DATABASE_URL, jamais celle de .env) :
colonne nullable, index PARTIEL (prédicat exact), tête Alembic, upgrade / downgrade / upgrade AVEC des données (aucune ligne perdue,
coordonnées déjà effacées restées effacées), idempotence (SQL de upgrade rejoué) et délai de verrou. Se skippe sans TEST_DATABASE_URL.
"""

import importlib.util
import os
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-migration-035-0123456789")
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
if not TEST_DATABASE_URL:
    pytest.skip("TEST_DATABASE_URL non défini : base Postgres jetable requise (jamais la base de .env).", allow_module_level=True)

import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.garde_production import est_base_de_production

assert not est_base_de_production(TEST_DATABASE_URL), "TEST_DATABASE_URL vise la production : tests arrêtés"
assert "localhost" in TEST_DATABASE_URL or "127.0.0.1" in TEST_DATABASE_URL, "TEST_DATABASE_URL doit être une base LOCALE jetable"

API_DIR = Path(__file__).resolve().parents[1]
FICHIER = API_DIR / "alembic" / "versions" / "035_demande_contact_effacement.py"
REV, REV_PRECEDENTE = "035_demande_contact_effacement", "034_alerte_episodes"
PREFIXE = "MIG035-"


def alembic(*args):
    env = {**os.environ, "DATABASE_URL": TEST_DATABASE_URL, "SECRET_KEY": os.environ["SECRET_KEY"]}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args], cwd=str(API_DIR), env=env, capture_output=True, text=True, timeout=180, check=False
    )


@pytest.fixture()
def pg():
    r = alembic("upgrade", "head")
    assert r.returncode == 0, r.stdout + r.stderr
    moteur = sa.create_engine(TEST_DATABASE_URL)
    yield moteur
    with moteur.begin() as c:
        c.execute(sa.text("DELETE FROM organisations WHERE nom LIKE :p"), {"p": f"{PREFIXE}%"})  # cascade : agences, QR, avis, demandes
    moteur.dispose()
    alembic("upgrade", "head")  # laisse la base à la tête, quoi qu'ait fait le test


def _demande(conn, *, effacee: bool) -> uuid.UUID:
    """Organisation -> agence -> QR -> avis -> demande ; `effacee` : coordonnées déjà effacées (après 035 uniquement)."""
    org, ag, qr, fb, dc = (uuid.uuid4() for _ in range(5))
    conn.execute(
        sa.text("INSERT INTO organisations (id, nom, secteur_activite, active, email_pro) VALUES (:i, :n, 'x', true, :e)"),
        {"i": org, "n": f"{PREFIXE}{org.hex[:6]}", "e": f"mig035-{org.hex[:8]}@test.io"},
    )  # email_pro est unique
    conn.execute(
        sa.text("INSERT INTO agences (id, organisation_id, nom, active, seuil_alerte) VALUES (:i, :o, :n, true, 70)"),
        {"i": ag, "o": org, "n": f"{PREFIXE}{ag.hex[:6]}"},
    )
    conn.execute(
        sa.text("INSERT INTO qr_codes (id, agence_id, code, url, actif) VALUES (:i, :a, :c, 'http://t', true)"),
        {"i": qr, "a": ag, "c": f"{PREFIXE}{qr.hex[:8]}"},
    )
    conn.execute(sa.text("INSERT INTO feedbacks (id, qr_code_id, note, statut_traitement) VALUES (:i, :q, 2, 'nouveau')"), {"i": fb, "q": qr})
    if effacee:
        conn.execute(
            sa.text(
                "INSERT INTO demandes_contact (id, feedback_id, souhaite_etre_rappele, traitee, coordonnees_effacees_le) "
                "VALUES (:i, :f, true, true, now())"
            ),
            {"i": dc, "f": fb},
        )
    else:
        conn.execute(
            sa.text(
                "INSERT INTO demandes_contact (id, feedback_id, nom, telephone, souhaite_etre_rappele, traitee) "
                "VALUES (:i, :f, 'Client', '0600000000', true, false)"
            ),
            {"i": dc, "f": fb},
        )
    return dc


def _index(conn):
    return conn.execute(sa.text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_demandes_contact_a_purger'")).scalar()


def test_la_tete_alembic_est_la_035_et_suit_la_034():
    scripts = ScriptDirectory.from_config(Config(str(API_DIR / "alembic.ini")))
    assert scripts.get_heads() == ["040_facturation_manuelle"]   # la 036 (mode Équipe) suit la 035, puis la 037, la 038 et la 039
    assert scripts.get_revision("036_mode_equipe").down_revision == REV
    assert scripts.get_revision(REV).down_revision == REV_PRECEDENTE


def test_colonne_nullable_et_index_partiel(pg):
    colonnes = {c["name"]: c for c in sa.inspect(pg).get_columns("demandes_contact")}
    assert colonnes["coordonnees_effacees_le"]["nullable"] is True
    assert str(colonnes["coordonnees_effacees_le"]["type"]).startswith("TIMESTAMP")
    with pg.connect() as c:
        definition = _index(c)
    assert "(date_demande)" in definition
    assert "coordonnees_effacees_le IS NULL" in definition
    assert all(f"{col} IS NOT NULL" in definition for col in ("nom", "telephone", "email"))


def test_upgrade_downgrade_upgrade_avec_donnees(pg):
    with pg.begin() as c:
        identifiante, effacee = _demande(c, effacee=False), _demande(c, effacee=True)

    r = alembic("downgrade", REV_PRECEDENTE)
    assert r.returncode == 0, r.stdout + r.stderr
    with pg.connect() as c:
        assert "coordonnees_effacees_le" not in {col["name"] for col in sa.inspect(c).get_columns("demandes_contact")}
        assert _index(c) is None
        lignes = dict(c.execute(sa.text("SELECT id, telephone FROM demandes_contact WHERE id IN (:a, :b)"), {"a": identifiante, "b": effacee}).all())
    assert lignes == {identifiante: "0600000000", effacee: None}, "aucune ligne perdue ; une coordonnée effacée le reste"

    r = alembic("upgrade", "head")
    assert r.returncode == 0, r.stdout + r.stderr
    with pg.connect() as c:
        assert _index(c) is not None
        assert c.execute(sa.text("SELECT coordonnees_effacees_le FROM demandes_contact WHERE id = :i"), {"i": effacee}).scalar() is None, (
            "la date d'effacement est perdue au downgrade (documenté), jamais réinventée"
        )


def test_upgrade_rejouable_sans_erreur(pg):
    spec = importlib.util.spec_from_file_location("m035", FICHIER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with pg.begin() as c:
        module.op = SimpleNamespace(execute=lambda sql: c.execute(sa.text(sql)))
        module.upgrade()  # IF NOT EXISTS : la colonne et l'index existent déjà, aucune erreur


def test_delai_de_verrou_de_5_secondes_a_l_aller_et_au_retour():
    code = FICHIER.read_text(encoding="utf8").split("def upgrade", 1)[1]
    assert code.count("op.execute(\"SET LOCAL lock_timeout = '5s'\")") == 2
    assert "ADD COLUMN IF NOT EXISTS" in code and "CREATE INDEX IF NOT EXISTS" in code
