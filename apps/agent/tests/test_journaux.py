"""
Journaux et messages d'erreur de YAM : les erreurs importantes sont journalisées avec leur cause, et aucune donnée
personnelle ni détail technique n'est renvoyé à l'utilisateur.
"""
import logging
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.agent import action_service, qa_service
from app.db import session as db_session
from app.models.action_agent import ActionAgent
from app.models.enums import StatutActionAgent
from app.providers import llm_provider, whatsapp_provider

from .conftest import token_for

TELEPHONE = "+22670123456"


def test_une_erreur_inattendue_ne_renvoie_aucun_detail_technique_au_client(client, orgs, monkeypatch, caplog):
    def _panne(*args, **kwargs):
        raise RuntimeError(f"panne interne, client {TELEPHONE}")

    monkeypatch.setattr(qa_service, "repondre_question", _panne)
    with caplog.at_level(logging.ERROR):
        r = client.post("/agent/ask", json={"question": "alertes"}, headers=token_for(orgs.a.cx))

    assert r.status_code == 500
    assert TELEPHONE not in r.text and "panne interne" not in r.text and "PostgreSQL" not in r.text
    assert r.json()["detail"] == db_session.MESSAGE_ERREUR_INTERNE
    erreurs = [rec for rec in caplog.records if rec.levelno >= logging.ERROR and rec.name == "app.db.session"]
    assert erreurs and erreurs[0].exc_info is not None, "l'erreur doit être journalisée AVEC sa trace"
    assert "DB CONNECTION" not in erreurs[0].getMessage(), "une erreur quelconque n'est pas une panne de base"


def test_les_parametres_sql_n_apparaissent_pas_dans_les_messages_d_erreur(schema):
    """SQLAlchemy ajoute par défaut TOUS les paramètres de la requête à chaque erreur SQL (« [parameters: …] ») :
    questions des managers, réponses, téléphones finiraient dans les journaux. Limite connue : un message produit par
    PostgreSQL lui-même (ex. « la clé (x)=(…) existe déjà ») peut encore citer une valeur."""
    with pytest.raises(SQLAlchemyError) as erreur:
        with db_session.engine.connect() as conn:
            conn.execute(text("SELECT CAST(:valeur AS text), 1 / 0"), {"valeur": TELEPHONE})
    assert "division by zero" in str(erreur.value)
    assert TELEPHONE not in str(erreur.value)


def test_un_echec_d_envoi_whatsapp_est_journalise_sans_numero_ni_contenu(db, orgs, monkeypatch, caplog):
    action = orgs.a.actions[0]
    db.query(ActionAgent).filter(ActionAgent.id == action.id).update({"statut": StatutActionAgent.VALIDEE})
    db.commit()

    def _echec(**kwargs):
        raise whatsapp_provider.WhatsAppProviderError(
            f"Échec envoi WhatsApp (HTTP 400) : numéro {kwargs['numero_destinataire']} invalide", status_code=400
        )

    monkeypatch.setattr(whatsapp_provider, "envoyer_message_template", _echec)
    with caplog.at_level(logging.WARNING):
        action_service.envoyer_whatsapp_si_applicable(action.id, orgs.a.org.id, None)

    messages = [rec.getMessage() for rec in caplog.records if rec.levelno >= logging.WARNING]
    assert any("WhatsApp" in m and str(action.id) in m and "400" in m for m in messages), messages
    for m in messages:
        assert "+22670" not in m and "BROUILLON" not in m


def test_une_reponse_groq_mal_formee_n_embarque_pas_son_contenu(monkeypatch):
    class Reponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"inattendu": f"texte généré avec {TELEPHONE}"}

    monkeypatch.setattr(llm_provider.settings, "GROQ_API_KEY", "cle-de-test")
    monkeypatch.setattr(llm_provider.requests, "post", lambda *a, **k: Reponse())
    with pytest.raises(llm_provider.LLMProviderError) as erreur:
        llm_provider.generate_text("s", "u")
    assert TELEPHONE not in str(erreur.value)
    assert "inattendu" in str(erreur.value)  # les clés reçues restent utiles au diagnostic
