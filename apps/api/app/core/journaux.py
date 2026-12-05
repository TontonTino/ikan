"""
Journaux de l'API : UNE configuration centrale, appelée une seule fois au chargement de l'application (app/main.py).

Chaque événement, d'où qu'il vienne (code de l'API, uvicorn, APScheduler, SQLAlchemy), passe par le même gestionnaire :

- format `json` (défaut en production) : une ligne JSON par événement, lisible par CloudWatch Logs Insights,
  {"timestamp", "level", "logger", "message", "request_id", ["exception": {"type", "trace"}]} ;
- format `texte` (défaut ailleurs) : une ligne lisible, « 2026-12-05T15:41:00Z INFO [request_id] journal : message ».

Règles :
- niveaux standard en anglais et en MAJUSCULES (INFO, WARNING, ERROR, CRITICAL) : l'alarme CloudWatch « ikan-erreurs-repetees »
  compte les lignes qui contiennent ERROR, CRITICAL ou Traceback (infra/aws/surveillance.yaml) ;
- une trace d'exception tient sur UNE ligne en JSON (sinon chaque ligne de la trace serait un événement distinct) ;
- aucune adresse e-mail ni aucun numéro de téléphone en clair : `masquer_contacts` est appliqué au message ET à la trace,
  dernier filet de sécurité quel que soit le code qui journalise ;
- identifiant de requête : repris de l'en-tête X-Request-ID s'il est sûr, créé sinon, renvoyé dans la réponse et ajouté à
  chaque événement émis pendant la requête (« - » en dehors d'une requête, par exemple dans une tâche planifiée).
"""

from __future__ import annotations

import json
import logging
import logging.config
import re
import sys
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, TextIO

from app.utils.masquage import masquer_contacts

ENTETE_ID_REQUETE = "X-Request-ID"
ID_HORS_REQUETE = "-"
# Identifiant accepté tel quel : court, et uniquement des caractères sans danger dans un en-tête HTTP ou un journal
# (pas d'espace, pas de retour à la ligne : aucune injection d'en-tête ni de fausse ligne de journal).
_ID_SUR = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

ID_REQUETE: ContextVar[str] = ContextVar("id_requete", default=ID_HORS_REQUETE)

FORMATS = ("json", "texte")
NIVEAUX = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
# Journaux tiers ramenés au gestionnaire commun (au lieu de leurs propres sorties, dans leur propre format).
JOURNAUX_TIERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


def identifiant_valide(valeur: str) -> bool:
    """Vrai si l'identifiant de requête peut être repris tel quel (en-tête et journal)."""
    return bool(_ID_SUR.match(valeur))


def _horodatage(enregistrement: logging.LogRecord) -> str:
    """ISO 8601 en UTC, à la milliseconde : « 2026-12-05T15:41:00.123Z »."""
    moment = datetime.fromtimestamp(enregistrement.created, tz=UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(enregistrement.msecs):03d}Z"


class AjoutContexte(logging.Filter):
    """Ajoute l'identifiant de la requête en cours à chaque événement (posé sur le gestionnaire : vaut pour tous les journaux)."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = ID_REQUETE.get()
        return True


class FormateurJSON(logging.Formatter):
    """Une ligne JSON par événement, données personnelles masquées."""

    def format(self, record: logging.LogRecord) -> str:
        evenement: dict[str, Any] = {
            "timestamp": _horodatage(record),
            "level": record.levelname,
            "logger": record.name,
            "message": masquer_contacts(record.getMessage()),
            "request_id": getattr(record, "request_id", ID_HORS_REQUETE),
        }
        if record.exc_info and record.exc_info[0] is not None:
            evenement["exception"] = {
                "type": record.exc_info[0].__name__,
                "trace": masquer_contacts(self.formatException(record.exc_info)),
            }
        return json.dumps(evenement, ensure_ascii=False)


class FormateurTexte(logging.Formatter):
    """Une ligne lisible par événement (développement), données personnelles masquées ; la trace suit sur les lignes suivantes."""

    def format(self, record: logging.LogRecord) -> str:
        ligne = f"{_horodatage(record)} {record.levelname} [{getattr(record, 'request_id', ID_HORS_REQUETE)}] {record.name} : {record.getMessage()}"
        if record.exc_info and record.exc_info[0] is not None:
            ligne += "\n" + self.formatException(record.exc_info)
        return masquer_contacts(ligne)


def configurer_journaux(format_journaux: str, niveau: str, flux: TextIO | None = None) -> None:
    """
    Installe la configuration centrale. `flux` : sortie standard par défaut (systemd → journald → rsyslog → CloudWatch).
    Les journaux existants sont conservés (disable_existing_loggers=False) ; ceux d'uvicorn rejoignent le gestionnaire commun
    et gardent leurs filtres (ex. masquage de la recherche dans le journal d'accès, app/core/masquage_acces_http.py).
    """
    if format_journaux not in FORMATS:
        raise ValueError(f"Format de journaux inconnu : {format_journaux!r} (attendu : {', '.join(FORMATS)})")
    if niveau not in NIVEAUX:
        raise ValueError(f"Niveau de journaux inconnu : {niveau!r} (attendu : {', '.join(NIVEAUX)})")

    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "filters": {"contexte": {"()": AjoutContexte}},
            "formatters": {"principal": {"()": FormateurJSON if format_journaux == "json" else FormateurTexte}},
            "handlers": {
                "sortie": {
                    "class": "logging.StreamHandler",
                    "stream": flux or sys.stdout,
                    "filters": ["contexte"],
                    "formatter": "principal",
                }
            },
            "root": {"level": niveau, "handlers": ["sortie"]},
            "loggers": {nom: {"handlers": [], "propagate": True, "level": "NOTSET"} for nom in JOURNAUX_TIERS},
        }
    )


class IdentifiantRequete:
    """
    Middleware ASGI : fixe l'identifiant de la requête pour toute sa durée et le renvoie dans l'en-tête X-Request-ID.
    Installé juste sous les en-têtes de sécurité (installer_identifiant_requete), il enveloppe le gestionnaire des erreurs 500 :
    le journal d'une erreur 500 et sa réponse portent le même identifiant.
    """

    def __init__(self, app: Any) -> None:
        self.app = app  # nom conventionnel ASGI (Starlette) : permet de parcourir la pile

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        recu = dict(scope.get("headers") or []).get(ENTETE_ID_REQUETE.lower().encode(), b"").decode("latin-1")
        identifiant = recu if identifiant_valide(recu) else uuid.uuid4().hex
        jeton = ID_REQUETE.set(identifiant)

        async def envoyer(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                entetes = [(k, v) for k, v in message.get("headers", []) if k.lower() != ENTETE_ID_REQUETE.lower().encode()]
                message = {**message, "headers": [*entetes, (ENTETE_ID_REQUETE.encode(), identifiant.encode())]}
            await send(message)

        try:
            await self.app(scope, receive, envoyer)
        finally:
            ID_REQUETE.reset(jeton)


def installer_identifiant_requete(app: Any) -> None:
    """Enveloppe la pile de l'application, gestionnaire des erreurs 500 compris (même technique que les en-têtes de sécurité,
    app/core/entetes_securite.py). À appeler AVANT installer_entetes_securite : les en-têtes de sécurité restent le middleware
    le plus extérieur (SD-11, tests/test_entetes_securite_ordre.py)."""
    construire = app.build_middleware_stack
    app.build_middleware_stack = lambda: IdentifiantRequete(construire())
