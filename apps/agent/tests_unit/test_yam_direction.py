"""
DG-04 — YAM pour la Direction : chiffres agrégés seulement, contrôle des nombres, accès réservé.

Tests UNITAIRES sans base ni fournisseur IA : l'API principale et le LLM sont des doublures.

  python -m pytest tests_unit/test_yam_direction.py
"""
import os
import uuid
from types import SimpleNamespace

import pytest

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:1/ikanai_test_unit")  # jamais connectée
os.environ.setdefault("SECRET_KEY", "test-secret-key-direction-0123456789abcdef")
os.environ.setdefault("WEBHOOK_SECRET", "test-webhook-secret-direction")
os.environ.setdefault("GROQ_API_KEY", "test-key-never-used")

from fastapi.testclient import TestClient  # noqa: E402

from app.agent import direction  # noqa: E402
from app.api import deps  # noqa: E402
from app.main import app  # noqa: E402
from app.models.enums import UserRole  # noqa: E402
from app.providers import llm_provider  # noqa: E402

TABLEAU = {
    "seuil": 5,
    "mois": [{"cle": f"2026-{m:02d}", "libelle": lib} for m, lib in
             zip(range(7, 13), ["juil. 2026", "août 2026", "sept. 2026", "oct. 2026", "nov. 2026", "déc. 2026"])],
    "mois_courant": "déc. 2026",
    "sante": {"clients": {"serie": [3.9, 3.9, 3.8, 3.8, 3.7, 3.6], "note": 3.6, "note_precedente": 3.7, "avis_mois": 412, "avis_6_mois": 2380},
              "equipes": {"serie": [3.7, 3.7, 3.6, 3.6, 3.5, 3.5], "moral": 3.5, "moral_precedent": 3.5, "enps": 14}},
    "fiabilite": {"participation": 72, "reponses": 305, "effectif": 420, "niveau": "solide"},
    "priorites": [{"id": "z1", "nom": "Boutiques Bobo-Dioulasso", "quadrant": "priorite", "alerte_moral": "baisse",
                   "moral": 3.1, "satisfaction": 3.2, "cause_employes": "Outils et systèmes", "cause_clients": "Application mobile"}],
    "actions": {"equipes": {"total": 5, "faites": 1, "en_cours": 2, "a_faire": 2, "en_retard": 1},
                "clients": {"total": 9, "terminees": 4, "en_cours": 5, "en_retard": 2}, "retours_publies": 3},
    "synthese": ["En déc. 2026, la satisfaction des clients est de 3,6/5 et le moral des équipes de 3,5/5."],
}
CROISEMENT = {"unites": [{
    "id": "z1", "nom": "Boutiques Bobo-Dioulasso", "agences": ["Agence Bobo Centre"], "quadrant": "priorite",
    "moral": [3.6, 3.5, 3.4, 3.3, 3.2, 3.1], "satisfaction": [3.7, 3.6, 3.5, 3.4, 3.3, 3.2],
    "employes": {"theme": "Outils et systèmes", "mentions": 9, "reponses": 41},
    "clients": {"theme": "application_mobile", "mentions": 23, "avis": 120},
}, {
    "id": "z2", "nom": "Direction juridique", "agences": [], "quadrant": None,
    "moral": [None] * 6, "satisfaction": [None] * 6, "employes": None, "clients": None,
}]}


class LLMScripte:
    """Renvoie les réponses prévues, dans l'ordre, et garde ce qu'on lui a envoyé."""

    def __init__(self, *reponses):
        self.reponses = list(reponses)
        self.recu = []

    def __call__(self, system_prompt, user_prompt, *, messages_history=None, max_tokens=400):
        self.recu.append(user_prompt if messages_history is None else messages_history[-1]["content"])
        return self.reponses.pop(0)


@pytest.fixture()
def faits(monkeypatch):
    monkeypatch.setattr(direction, "recuperer_faits", lambda jeton: (TABLEAU, CROISEMENT))


# ── Fiche de faits ─────────────────────────────────────────────────────────────────────────────────

def test_la_fiche_ne_contient_que_des_agregats():
    fiche = direction.fiche_de_faits(TABLEAU, CROISEMENT)
    assert "3,6 sur 5" in fiche and "72 %" in fiche and "Boutiques Bobo-Dioulasso" in fiche
    assert "Outils et systèmes" in fiche and "application mobile" in fiche
    # Une zone masquée garde ses tirets : rien n'est reconstitué.
    assert "Direction juridique (agences : —) : non classée (données insuffisantes). Moral : — ; — ; — ; — ; — ; —" in fiche
    # Aucun identifiant technique n'est transmis au modèle.
    assert "z1" not in fiche and "mentions" not in fiche


def test_controle_des_nombres():
    fiche = direction.fiche_de_faits(TABLEAU, CROISEMENT)
    assert direction.nombres_inconnus("Bobo est à 3,1 sur 5, contre 3,6 il y a six mois.", fiche) == set()
    assert direction.nombres_inconnus("La satisfaction est de 3.6 sur 5.", fiche) == set()        # point ou virgule
    assert direction.nombres_inconnus("3 zones, 2 actions en retard.", fiche) == set()            # petits entiers tolérés
    assert direction.nombres_inconnus("Le moral a chuté de 17 %.", fiche) == {"17"}
    assert direction.nombres_inconnus("Bobo est à 2,9.", fiche) == {"2,9"}


# ── Réponse ────────────────────────────────────────────────────────────────────────────────────────

def test_reponse_appuyee_sur_les_faits(faits, monkeypatch):
    llm = LLMScripte("Bobo baisse : le moral est passé de 3,6 à 3,1 sur 5 ; les employés citent « Outils et systèmes ».")
    monkeypatch.setattr(llm_provider, "generate_text", llm)
    r = direction.repondre("Pourquoi Bobo baisse-t-il ?", "jeton")
    assert r["controle"] == "ok" and "3,1" in r["reponse"]
    assert "Pourquoi Bobo baisse-t-il ?" in llm.recu[0] and "FICHE DE FAITS" in llm.recu[0]


def test_un_chiffre_invente_est_corrige_une_fois(faits, monkeypatch):
    llm = LLMScripte("Le moral de Bobo a chuté de 17 %.", "Le moral de Bobo est passé de 3,6 à 3,1 sur 5.")
    monkeypatch.setattr(llm_provider, "generate_text", llm)
    r = direction.repondre("Pourquoi Bobo baisse-t-il ?", "jeton")
    assert r["controle"] == "ok" and "17" not in r["reponse"]
    assert "17" in llm.recu[1]                                   # la correction nomme le nombre refusé


def test_sinon_repli_sur_la_synthese_calculee(faits, monkeypatch):
    monkeypatch.setattr(llm_provider, "generate_text", LLMScripte("Chute de 17 %.", "Toujours 17 %."))
    r = direction.repondre("Pourquoi Bobo baisse-t-il ?", "jeton")
    assert r["controle"] == "repli" and "17" not in r["reponse"]
    assert TABLEAU["synthese"][0] in r["reponse"]


def test_les_faits_sont_demandes_avec_le_jeton_de_l_appelant(monkeypatch):
    appels = []

    def faux_get(url, headers, timeout):
        appels.append((url, headers["Authorization"]))
        return SimpleNamespace(status_code=200, json=lambda: TABLEAU if url.endswith("/tableau") else CROISEMENT)

    monkeypatch.setattr(direction.requests, "get", faux_get)
    direction.recuperer_faits("JETON-DG")
    assert [u.rsplit("/api/v1", 1)[1] for u, _ in appels] == ["/direction/tableau", "/equipe/croisement"]
    assert {a for _, a in appels} == {"Bearer JETON-DG"}


def test_un_refus_de_l_api_n_est_jamais_contourne(monkeypatch):
    monkeypatch.setattr(direction.requests, "get", lambda url, headers, timeout: SimpleNamespace(status_code=403, json=dict))
    with pytest.raises(direction.ErreurFaits):
        direction.recuperer_faits("jeton")


# ── Accès ──────────────────────────────────────────────────────────────────────────────────────────

def _client_avec(role):
    utilisateur = SimpleNamespace(id=uuid.uuid4(), organisation_id=uuid.uuid4(), role=role, agence_id=None)
    app.dependency_overrides[deps.get_current_user] = lambda: utilisateur
    return TestClient(app)


@pytest.fixture(autouse=True)
def _nettoyer():
    yield
    app.dependency_overrides.clear()


def test_seule_la_direction_accede_a_yam_direction(faits, monkeypatch):
    monkeypatch.setattr(llm_provider, "generate_text", LLMScripte("Le moral est de 3,5 sur 5."))
    for role in (UserRole.CX_MANAGER, UserRole.AGENCY_MANAGER, UserRole.RH, UserRole.ADMIN):
        r = _client_avec(role).post("/agent/direction/ask", json={"question": "Ça va ?"}, headers={"Authorization": "Bearer x"})
        assert r.status_code == 403, role
    r = _client_avec(UserRole.DIRECTION).post("/agent/direction/ask", json={"question": "Ça va ?"}, headers={"Authorization": "Bearer x"})
    assert r.status_code == 200, r.text
    assert r.json()["intention"] == "direction" and r.json()["donnees"]["controle"] == "ok"


def test_la_direction_n_accede_pas_aux_avis_un_par_un():
    r = _client_avec(UserRole.DIRECTION).post("/agent/ask", json={"question": "Montre-moi les avis"}, headers={"Authorization": "Bearer x"})
    assert r.status_code == 403


def test_question_bornee_et_champs_inattendus_refuses():
    c = _client_avec(UserRole.DIRECTION)
    assert c.post("/agent/direction/ask", json={"question": "x" * 1001}).status_code == 422
    assert c.post("/agent/direction/ask", json={"question": "Ça va ?", "organisation_id": str(uuid.uuid4())}).status_code == 422


def test_api_principale_indisponible(monkeypatch):
    def panne(jeton):
        raise direction.ErreurFaits("injoignable")
    monkeypatch.setattr(direction, "recuperer_faits", panne)
    r = _client_avec(UserRole.DIRECTION).post("/agent/direction/ask", json={"question": "Ça va ?"})
    assert r.status_code == 502
