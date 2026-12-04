"""
Aucune erreur interne n'est renvoyée au client.

Le texte d'une exception peut contenir la requête SQL et ses paramètres (téléphone, e-mail, texte d'un avis), l'adresse
interne d'un service ou le contenu brut d'une réponse tierce. Le gestionnaire global (app/main.py) ne renvoie qu'un message
générique et journalise un message masqué ; les quatre endroits testés ici court-circuitaient ce gestionnaire en recopiant
`str(exception)` dans la réponse :

1. `get_db` (app/db/session.py) : erreur SQLAlchemy -> 500 « Erreur de connexion PostgreSQL: <requête et paramètres> »,
   et la même chaîne écrite en clair dans le journal ;
2. et 3. `POST /veille/ingest` et `POST /veille/facebook/scrape` : toute exception -> 400 avec son texte (même un bug ou une
   erreur de base, qui ne sont pas des erreurs du client) ;
4. `check_veille_service` (`GET /veille/status`) : texte de l'erreur réseau (adresse interne) et corps brut d'une réponse
   tierce renvoyés tels quels.
"""

import asyncio
import logging
import os
from types import SimpleNamespace
from typing import Annotated
from uuid import uuid4

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-erreurs-internes-0123456789abcdef")

import httpx
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import get_current_active_user
from app.api.v1.endpoints import veille
from app.core.config import settings
from app.db import session as module_session
from app.db.session import get_db
from app.main import global_exception_handler
from app.models.enums import UserRole
from app.services import veille_service
from tests.test_veille_facebook import _page, micro  # noqa: F401  (fixture réutilisée)

TELEPHONE = "+22670112233"
EMAIL = "awa.client@exemple.bf"
ADRESSE_INTERNE = "10.20.30.40"
MESSAGE_GENERIQUE = {"detail": "Une erreur interne est survenue."}


def _erreur_sql() -> OperationalError:
    """Erreur SQLAlchemy réaliste : son texte embarque la requête ET ses paramètres."""
    return OperationalError(
        "SELECT * FROM demandes_contact WHERE telephone = %(t)s OR email = %(e)s",
        {"t": TELEPHONE, "e": EMAIL},
        Exception("server closed the connection unexpectedly"),
    )


def _client_avec_gestionnaire_global(app: FastAPI) -> TestClient:
    """Même gestionnaire d'exceptions qu'en production ; les erreurs 500 deviennent des réponses, pas des exceptions de test."""
    app.add_exception_handler(Exception, global_exception_handler)
    return TestClient(app, raise_server_exceptions=False)


def _aucune_donnee_interne(texte: str) -> None:
    for fragment in (TELEPHONE, EMAIL, "SELECT", "demandes_contact", ADRESSE_INTERNE, "Traceback"):
        assert fragment not in texte, f"« {fragment} » exposé : {texte}"


# ── 1. get_db ────────────────────────────────────────────────────────────────


def _app_route_qui_echoue(exception: Exception) -> TestClient:
    app = FastAPI()

    @app.get("/echec")
    def echec(db: Annotated[Session, Depends(get_db)]) -> None:
        raise exception

    return _client_avec_gestionnaire_global(app)


def test_get_db_erreur_sql_message_generique_sans_requete_ni_parametres(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR):
        res = _app_route_qui_echoue(_erreur_sql()).get("/echec")

    assert res.status_code == 500
    assert res.json() == MESSAGE_GENERIQUE
    _aucune_donnee_interne(res.text)
    journal = "\n".join(r.getMessage() for r in caplog.records)
    assert "OperationalError" in journal, "l'erreur doit rester journalisée, avec son type"
    assert TELEPHONE not in journal and EMAIL not in journal, f"donnée personnelle en clair dans le journal : {journal}"


def test_get_db_n_intercepte_pas_les_erreurs_http_voulues() -> None:
    from fastapi import HTTPException

    res = _app_route_qui_echoue(HTTPException(status_code=404, detail="Avis introuvable")).get("/echec")
    assert res.status_code == 404
    assert res.json() == {"detail": "Avis introuvable"}


def test_get_db_ferme_la_session_meme_en_cas_d_erreur(monkeypatch: pytest.MonkeyPatch) -> None:
    fermetures = []

    class SessionEspion:
        def close(self) -> None:
            fermetures.append(True)

    monkeypatch.setattr(module_session, "SessionLocal", SessionEspion)
    res = _app_route_qui_echoue(_erreur_sql()).get("/echec")
    assert res.status_code == 500
    assert fermetures == [True]


def test_get_db_echec_de_fermeture_journalise_sans_masquer_l_erreur_d_origine(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    class SessionQuiNeSeFermePas:
        def close(self) -> None:
            raise RuntimeError("connexion déjà perdue")

    monkeypatch.setattr(module_session, "SessionLocal", SessionQuiNeSeFermePas)
    with caplog.at_level(logging.WARNING):
        res = _app_route_qui_echoue(_erreur_sql()).get("/echec")

    assert res.status_code == 500
    assert res.json() == MESSAGE_GENERIQUE
    journal = "\n".join(r.getMessage() for r in caplog.records)
    assert "RuntimeError" in journal, "l'échec de fermeture ne doit pas être avalé en silence"
    assert "OperationalError" in journal, "l'erreur d'origine doit rester celle qui est journalisée et traitée"


# ── 2. POST /veille/ingest ───────────────────────────────────────────────────


def _client_veille(organisation_id: object = None) -> TestClient:
    user = SimpleNamespace(id=uuid4(), role=UserRole.CX_MANAGER, active=True, agence_id=None, organisation_id=organisation_id or uuid4())
    app = FastAPI()
    app.include_router(veille.router, prefix="/veille")
    app.dependency_overrides[get_current_active_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: SimpleNamespace()
    return _client_avec_gestionnaire_global(app)


def test_ingest_erreur_inattendue_500_generique_et_non_400_avec_le_texte(monkeypatch: pytest.MonkeyPatch) -> None:
    def ingestion_qui_echoue(**_: object) -> None:
        raise _erreur_sql()

    monkeypatch.setattr(veille, "ingest_mentions", ingestion_qui_echoue)
    res = _client_veille().post("/veille/ingest", json={"items": [{"text": "Bon accueil"}]})

    assert res.status_code == 500, "une erreur de base n'est pas une erreur du client (400)"
    assert res.json() == MESSAGE_GENERIQUE
    _aucune_donnee_interne(res.text)


@pytest.mark.parametrize(
    "item,champ",
    [
        ({"text": 123}, "text"),
        ({"raw_text": ["liste"]}, "raw_text"),
        ({"text": "ok", "plateforme": 42}, "plateforme"),
        ({"text": "ok", "type_contenu": "x" * 21}, "type_contenu"),  # colonne String(20)
        ({"text": "ok", "plateforme": "p" * 31}, "plateforme"),  # colonne String(30)
    ],
)
def test_ingest_item_mal_forme_refuse_en_422_avant_toute_ecriture(monkeypatch: pytest.MonkeyPatch, item: dict, champ: str) -> None:
    appels = []
    monkeypatch.setattr(veille, "ingest_mentions", lambda **kw: appels.append(kw))
    res = _client_veille().post("/veille/ingest", json={"items": [item]})

    assert res.status_code == 422, res.text
    assert champ in res.text
    assert "attribute" not in res.text, "aucun message interne Python (« object has no attribute … »)"
    assert appels == [], "rien ne doit atteindre la base"


def test_ingest_champs_supplementaires_conserves(monkeypatch: pytest.MonkeyPatch) -> None:
    """Le contrat d'entrée reste ouvert : les autres champs d'un item (permalink, source_id…) passent tels quels."""
    recu: dict = {}

    def ingestion(**kw: object) -> dict:
        recu.update(kw)
        return {"ingested_count": 1, "duplicate_count": 0, "ignored_empty_count": 0}

    monkeypatch.setattr(veille, "ingest_mentions", ingestion)
    item = {"text": "Réseau lent", "permalink": "https://www.facebook.com/1/posts/2", "source_id": "1_2", "type": "commentaire"}
    res = _client_veille().post("/veille/ingest", json={"items": [item]})

    assert res.status_code == 200, res.text
    assert recu["items"] == [item]


# ── 3. POST /veille/facebook/scrape ──────────────────────────────────────────


def test_scrape_erreur_inattendue_a_l_ingestion_500_generique(micro, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    org = uuid4()
    commentaire = {"source_id": "111_1", "target_url": "https://www.facebook.com/111", "text": "Attente trop longue"}
    micro(pages=[_page(str(org), page_id="111")], feedback=[commentaire])

    def ingestion_qui_echoue(**_: object) -> None:
        raise _erreur_sql()

    monkeypatch.setattr(veille, "ingest_mentions", ingestion_qui_echoue)
    res = _client_veille(org).post("/veille/facebook/scrape", json={"auto_ingest": True})

    assert res.status_code == 500
    assert res.json() == MESSAGE_GENERIQUE
    _aucune_donnee_interne(res.text)


# ── 4. check_veille_service (GET /veille/status, GET /veille/facebook/status) ─


def _verifier_service(monkeypatch: pytest.MonkeyPatch, transport: httpx.MockTransport) -> dict:
    vrai_async_client = httpx.AsyncClient
    monkeypatch.setattr(settings, "VEILLE_SERVICE_URL", f"http://{ADRESSE_INTERNE}:8002")
    monkeypatch.setattr(veille_service.httpx, "AsyncClient", lambda **kw: vrai_async_client(transport=transport, **kw))
    return asyncio.run(veille_service.check_veille_service())


def test_service_injoignable_sans_adresse_interne(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"All connection attempts failed to http://{ADRESSE_INTERNE}:8002/health", request=request)

    with caplog.at_level(logging.WARNING):
        etat = _verifier_service(monkeypatch, httpx.MockTransport(refuse))

    assert etat["status"] == "offline"
    _aucune_donnee_interne(str(etat))
    assert any("ConnectError" in r.getMessage() for r in caplog.records), "l'échec doit rester journalisé côté serveur"


def test_service_en_erreur_sans_corps_brut(monkeypatch: pytest.MonkeyPatch) -> None:
    corps = f"Traceback (most recent call last): db=postgres://u:p@{ADRESSE_INTERNE}/veille"
    etat = _verifier_service(monkeypatch, httpx.MockTransport(lambda r: httpx.Response(500, text=corps)))

    assert etat["status"] == "error"
    assert etat["code"] == 500
    _aucune_donnee_interne(str(etat))


def test_service_inconnu_sur_le_port_sans_sa_reponse_brute(monkeypatch: pytest.MonkeyPatch) -> None:
    reponse = {"service": "autre-chose", "config": f"redis://{ADRESSE_INTERNE}:6379"}
    etat = _verifier_service(monkeypatch, httpx.MockTransport(lambda r: httpx.Response(200, json=reponse)))

    assert etat["status"] == "error"
    _aucune_donnee_interne(str(etat))


def test_service_en_ligne_inchange(monkeypatch: pytest.MonkeyPatch) -> None:
    sante = {"status": "ok", "service": veille_service.VEILLE_SERVICE_IDENTITY}
    etat = _verifier_service(monkeypatch, httpx.MockTransport(lambda r: httpx.Response(200, json=sante)))
    assert etat == {"status": "online", "details": sante}
