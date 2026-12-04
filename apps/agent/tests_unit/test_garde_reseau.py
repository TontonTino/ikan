"""
Le garde-fou de conftest.py empêche tout appel réel au modèle (ou à WhatsApp) pendant les tests,
même quand le code applicatif rattrape l'erreur pour passer en mode dégradé.
"""
import os

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:1/ikanai_test_unit")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-garde-reseau-0123456789")
os.environ.setdefault("WEBHOOK_SECRET", "test-webhook-secret-garde-reseau")

import pytest
import requests

pytest_plugins = ["pytester"]

_RACINE_AGENT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def test_un_appel_requests_direct_est_bloque(_bloquer_appels_reseau):
    with pytest.raises(Exception) as erreur:
        requests.post("https://api.groq.com/openai/v1/chat/completions", json={}, timeout=1)
    assert type(erreur.value).__name__ == "AppelReseauInterditEnTest"
    assert not isinstance(erreur.value, requests.RequestException)  # sinon le code applicatif l'avalerait
    _bloquer_appels_reseau.clear()  # tentative volontaire : ne pas faire échouer CE test


def test_un_test_qui_oublie_le_faux_llm_echoue_meme_si_l_erreur_est_avalee(pytester):
    """Cas réel : le mode dégradé rattrape l'erreur réseau, mais le test doit quand même échouer."""
    pytester.makeconftest(open(os.path.join(_RACINE_AGENT, "conftest.py"), encoding="utf-8").read())
    pytester.makepyfile(
        """
        import requests

        def test_oubli_du_faux_llm():
            try:
                requests.post("https://api.groq.com/openai/v1/chat/completions", json={}, timeout=1)
            except Exception:
                pass  # comme le mode dégradé de YAM
        """
    )
    resultat = pytester.runpytest_inprocess("-q", "-p", "no:cacheprovider")
    resultat.assert_outcomes(passed=1, errors=1)  # le corps « passe », le garde-fou le fait échouer au démontage
    resultat.stdout.fnmatch_lines(["*Appel(s) réseau réel(s) tenté(s)*api.groq.com*"])


def test_un_monkeypatch_explicite_reste_possible(monkeypatch, _bloquer_appels_reseau):
    """Les tests du provider remplacent requests.post eux-mêmes : le garde-fou ne les gêne pas."""
    from app.providers import llm_provider

    monkeypatch.setattr(llm_provider.requests, "post", lambda *a, **k: "réponse simulée")
    assert llm_provider.requests.post("https://api.groq.com") == "réponse simulée"
    assert _bloquer_appels_reseau == []
