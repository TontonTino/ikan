"""
Chaque identifiant de révision Alembic tient dans la colonne alembic_version.version_num (VARCHAR(32)) : au-delà, la migration
s'exécute puis échoue au moment d'enregistrer sa version, et le déploiement s'arrête (piège rencontré avec la 038).
"""
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

API_DIR = Path(__file__).resolve().parents[1]
LONGUEUR_MAX = 32


def test_identifiants_de_revision_de_32_caracteres_au_plus():
    scripts = ScriptDirectory.from_config(Config(str(API_DIR / "alembic.ini")))
    trop_longs = [r.revision for r in scripts.walk_revisions() if len(r.revision) > LONGUEUR_MAX]
    assert trop_longs == []


def test_une_seule_tete():
    assert len(ScriptDirectory.from_config(Config(str(API_DIR / "alembic.ini"))).get_heads()) == 1
