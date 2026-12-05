"""
GET /health affiche la version déployée (commit), écrite par scripts/deployer-ec2.sh dans .ikan-version.json.
Le module existe en trois exemplaires (API, YAM, veille) qui doivent rester identiques.
"""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import version_deployee as module

RACINE_DEPOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def cache_vide():
    module.version_deployee.cache_clear()
    yield
    module.version_deployee.cache_clear()


def _ecrire(tmp_path, contenu) -> Path:
    fichier = tmp_path / ".ikan-version.json"
    fichier.write_text(contenu if isinstance(contenu, str) else json.dumps(contenu), encoding="utf-8")
    return fichier


def test_health_affiche_le_commit_deploye(tmp_path, monkeypatch):
    fichier = _ecrire(tmp_path, {"commit": "0123456789abcdef0123456789abcdef01234567", "deploye_le": "2026-12-05T10:00:00Z",
                                 "deploye_par": "github-actions:quelquun"})
    monkeypatch.setenv("IKAN_VERSION_FICHIER", str(fichier))
    from app.main import app

    corps = TestClient(app).get("/health").json()
    assert corps == {"status": "ok", "service": "ikan-api", "commit": "0123456", "deploye_le": "2026-12-05T10:00:00Z"}
    assert "deploye_par" not in corps          # qui a déployé reste interne au serveur


def test_sans_fichier_commit_inconnu(tmp_path, monkeypatch):
    monkeypatch.setenv("IKAN_VERSION_FICHIER", str(tmp_path / "absent.json"))
    assert module.version_deployee() == {"commit": "inconnu", "deploye_le": None}


@pytest.mark.parametrize("contenu", ["pas du json", {"commit": "<script>"}, {"commit": "abc"}, {"deploye_le": "x"}, "[]"])
def test_fichier_invalide_commit_inconnu(tmp_path, monkeypatch, contenu):
    monkeypatch.setenv("IKAN_VERSION_FICHIER", str(_ecrire(tmp_path, contenu)))
    assert module.version_deployee()["commit"] == "inconnu"


def test_les_trois_exemplaires_sont_identiques():
    reference = (RACINE_DEPOT / "apps/api/app/core/version_deployee.py").read_bytes()
    for copie in ("apps/agent/app/config/version_deployee.py", "apps/veille/scraping_service/version_deployee.py"):
        assert (RACINE_DEPOT / copie).read_bytes() == reference, f"{copie} diffère de apps/api/app/core/version_deployee.py"
