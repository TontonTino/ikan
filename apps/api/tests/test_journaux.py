"""
Journaux de l'API : configuration centrale (app/core/journaux.py) et planification des tâches (app/services/planificateur.py).

Exigences vérifiées :
- une ligne JSON par événement en production (horodatage UTC, niveau, journal, message, identifiant de requête) ;
- niveaux standard en majuscules : l'alarme CloudWatch « ikan-erreurs-repetees » compte les lignes contenant ERROR, CRITICAL
  ou Traceback (infra/aws/surveillance.yaml) — le format ne doit pas la rendre muette ;
- aucune adresse e-mail ni numéro de téléphone en clair, y compris dans les traces d'exception ;
- identifiant de requête (X-Request-ID) : repris s'il est valide, créé sinon, renvoyé dans la réponse, présent dans les
  journaux de la requête, y compris celui d'une erreur 500 ;
- tâches planifiées : plus aucun print ; un échec de planification est journalisé en ERROR avec le nom de la tâche, sans
  empêcher les autres tâches d'être planifiées.
"""

import io
import json
import logging
import os
import re

os.environ.setdefault("SECRET_KEY", "test-secret-key-for-journaux-0123456789abcdef0123")

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import journaux
from app.core.config import Settings
from app.core.masquage_acces_http import installer_masquage_acces_http

# Importé ici, avant toute fixture : le chargement de app.main configure les journaux (sortie standard). L'importer pendant
# un test remplacerait la configuration que ce test vient d'installer.
from app.main import global_exception_handler
from app.services import planificateur

EMAIL = "awa.client@exemple.bf"
TELEPHONE = "+22670112233"


@pytest.fixture()
def configuration_restauree():
    """configurer_journaux() modifie la configuration globale : on la remet en l'état après le test."""
    racine = logging.getLogger()
    etat = (
        racine.level,
        list(racine.handlers),
        {n: (logging.getLogger(n).handlers[:], logging.getLogger(n).propagate) for n in ("uvicorn", "uvicorn.error", "uvicorn.access")},
    )
    yield
    racine.setLevel(etat[0])
    racine.handlers[:] = etat[1]
    for nom, (handlers, propagate) in etat[2].items():
        logging.getLogger(nom).handlers[:] = handlers
        logging.getLogger(nom).propagate = propagate


def _formater(formateur: logging.Formatter, niveau: int, message: str, *args, exc_info=None, nom="ikan.test") -> str:
    enregistrement = logging.LogRecord(nom, niveau, __file__, 1, message, args, exc_info)
    journaux.AjoutContexte().filter(enregistrement)
    return formateur.format(enregistrement)


def _exc_info(exception: Exception):
    try:
        raise exception
    except type(exception):
        import sys

        return sys.exc_info()


# ── Format JSON ──────────────────────────────────────────────────────────────


def test_json_une_ligne_avec_les_champs_attendus():
    ligne = _formater(journaux.FormateurJSON(), logging.INFO, "Tâche %s planifiée", "alertes_quota")
    assert "\n" not in ligne
    evenement = json.loads(ligne)
    assert set(evenement) == {"timestamp", "level", "logger", "message", "request_id"}
    assert evenement["level"] == "INFO"
    assert evenement["logger"] == "ikan.test"
    assert evenement["message"] == "Tâche alertes_quota planifiée"
    assert evenement["request_id"] == "-"  # hors requête
    assert evenement["timestamp"].endswith("Z") and "T" in evenement["timestamp"]  # ISO 8601, UTC


def test_json_erreur_compatible_avec_l_alarme_cloudwatch():
    ligne = _formater(journaux.FormateurJSON(), logging.ERROR, "Échec", exc_info=_exc_info(RuntimeError("panne")))
    assert "\n" not in ligne, "une trace sur plusieurs lignes serait comptée plusieurs fois par CloudWatch"
    assert "ERROR" in ligne and "Traceback" in ligne
    evenement = json.loads(ligne)
    assert evenement["exception"]["type"] == "RuntimeError"
    assert "Traceback" in evenement["exception"]["trace"]
    assert "CRITICAL" in _formater(journaux.FormateurJSON(), logging.CRITICAL, "Arrêt")


@pytest.mark.parametrize("formateur", [journaux.FormateurJSON(), journaux.FormateurTexte()], ids=["json", "texte"])
def test_aucune_donnee_personnelle_en_clair(formateur):
    ligne = _formater(
        formateur,
        logging.ERROR,
        "Contact %s / %s",
        EMAIL,
        TELEPHONE,
        exc_info=_exc_info(ValueError(f"[parameters: {{'e': '{EMAIL}', 't': '{TELEPHONE}'}}]")),
    )
    assert EMAIL not in ligne and TELEPHONE not in ligne, ligne


def test_texte_lisible_avec_niveau_et_identifiant_de_requete():
    ligne = _formater(journaux.FormateurTexte(), logging.WARNING, "Attention")
    assert "WARNING" in ligne and "[-]" in ligne and "ikan.test" in ligne and "Attention" in ligne


# ── Configuration ────────────────────────────────────────────────────────────


def test_format_par_defaut_selon_l_environnement():
    assert Settings(SECRET_KEY="x" * 40, APP_ENV="production", ALLOWED_ORIGINS="https://a.bf").format_journaux == "json"
    assert Settings(SECRET_KEY="x" * 40, APP_ENV="development").format_journaux == "texte"
    assert Settings(SECRET_KEY="x" * 40, APP_ENV="development", LOG_FORMAT="json").format_journaux == "json"


@pytest.mark.parametrize("champ,valeur", [("LOG_LEVEL", "BAVARD"), ("LOG_FORMAT", "xml")])
def test_valeurs_de_configuration_invalides_refusees(champ, valeur):
    with pytest.raises(ValueError):
        Settings(SECRET_KEY="x" * 40, **{champ: valeur})


def test_configuration_centrale_json_niveau_et_uvicorn(configuration_restauree):
    sortie = io.StringIO()
    journaux.configurer_journaux("json", "WARNING", flux=sortie)

    logging.getLogger("ikan.essai").info("ignoré : sous le niveau")
    logging.getLogger("ikan.essai").warning("retenu")
    logging.getLogger("uvicorn.error").warning("message d'uvicorn")

    lignes = [json.loads(l) for l in sortie.getvalue().splitlines()]
    assert [e["message"] for e in lignes] == ["retenu", "message d'uvicorn"]
    assert lignes[1]["logger"] == "uvicorn.error"


def test_masquage_de_la_recherche_conserve_dans_le_journal_d_acces(configuration_restauree):
    sortie = io.StringIO()
    journaux.configurer_journaux("json", "INFO", flux=sortie)
    installer_masquage_acces_http()
    logging.getLogger("uvicorn.access").info('%s - "%s %s HTTP/%s" %d', "1.2.3.4", "GET", "/api/v1/feedbacks?q=secret", "1.1", 200)
    assert "secret" not in sortie.getvalue() and "q=***" in sortie.getvalue()


# ── Identifiant de requête ───────────────────────────────────────────────────


@pytest.fixture()
def application(configuration_restauree):
    sortie = io.StringIO()
    journaux.configurer_journaux("json", "INFO", flux=sortie)
    app = FastAPI()
    journal = logging.getLogger("ikan.route")

    @app.get("/ok")
    def ok():
        journal.info("traitement")
        return {"ok": True}

    @app.get("/panne")
    def panne():
        raise RuntimeError("panne")

    app.add_exception_handler(Exception, global_exception_handler)
    journaux.installer_identifiant_requete(app)
    return TestClient(app, raise_server_exceptions=False), sortie


def _evenements(sortie: io.StringIO) -> list[dict]:
    return [json.loads(l) for l in sortie.getvalue().splitlines()]


def test_identifiant_cree_renvoye_et_journalise(application):
    client, sortie = application
    reponse = client.get("/ok")
    rid = reponse.headers["X-Request-ID"]
    assert journaux.identifiant_valide(rid)
    assert [e["request_id"] for e in _evenements(sortie) if e["message"] == "traitement"] == [rid]


def test_identifiant_valide_fourni_par_l_appelant_repris(application):
    client, _ = application
    assert client.get("/ok", headers={"X-Request-ID": "nginx-7f3a.42_b"}).headers["X-Request-ID"] == "nginx-7f3a.42_b"


@pytest.mark.parametrize("valeur", ["", "a" * 65, "abc def", "abc\r\nSet-Cookie: x=1", "\xe9" * 4, "<script>"])
def test_identifiant_invalide_remplace(application, valeur):
    client, _ = application
    # Envoyé en octets bruts (latin-1), comme le ferait un client malveillant : httpx refuserait un str non ASCII.
    rid = client.get("/ok", headers={"X-Request-ID": valeur.encode("latin-1")}).headers["X-Request-ID"]
    assert rid != valeur and journaux.identifiant_valide(rid)


def test_deux_requetes_deux_identifiants(application):
    client, _ = application
    assert client.get("/ok").headers["X-Request-ID"] != client.get("/ok").headers["X-Request-ID"]


def test_erreur_500_meme_identifiant_dans_la_reponse_et_le_journal(application):
    client, sortie = application
    reponse = client.get("/panne")
    assert reponse.status_code == 500
    rid = reponse.headers["X-Request-ID"]
    erreurs = [e for e in _evenements(sortie) if e["level"] == "ERROR"]
    assert erreurs and all(e["request_id"] == rid for e in erreurs)


def test_hors_requete_identifiant_par_defaut(application):
    client, sortie = application
    client.get("/ok")
    logging.getLogger("ikan.tache").info("après la requête")
    assert _evenements(sortie)[-1]["request_id"] == "-"


# ── Planification des tâches ─────────────────────────────────────────────────


class PlanificateurFactice:
    def __init__(self, refuser=(), demarrage_impossible=False):
        self.taches, self.running, self._refuser, self._panne = {}, False, set(refuser), demarrage_impossible

    def add_job(self, fonction, declencheur, id, **options):
        if id in self._refuser:
            raise ValueError(f"déclencheur invalide pour {id}")
        self.taches[id] = (fonction, declencheur, options)

    def start(self):
        if self._panne:
            raise RuntimeError("thread impossible")
        self.running = True


def test_toutes_les_taches_planifiees_et_journalisees_sans_print(caplog, capsys):
    planif = PlanificateurFactice()
    with caplog.at_level(logging.INFO, logger="ikan.planificateur"):
        planifiees = planificateur.planifier_taches(planif)

    attendues = ["purge_coordonnees", "purge_textes", "degradation_paiement_echoue", "alertes_quota", "echeances_forfaits", "syntheses_hebdo", "reprise_analyses_ia"]
    assert planifiees == attendues and list(planif.taches) == attendues and planif.running
    assert planif.taches["reprise_analyses_ia"][2] == {"replace_existing": True, "max_instances": 1, "coalesce": True}
    messages = [r.getMessage() for r in caplog.records]
    assert all(any(i in m for m in messages) for i in attendues)
    assert capsys.readouterr().out == "", "plus aucun print"


def test_echec_de_planification_journalise_en_erreur_sans_bloquer_les_autres(caplog):
    planif = PlanificateurFactice(refuser={"alertes_quota"})
    with caplog.at_level(logging.INFO, logger="ikan.planificateur"):
        planifiees = planificateur.planifier_taches(planif)

    assert planifiees == ["purge_coordonnees", "purge_textes", "degradation_paiement_echoue", "echeances_forfaits", "syntheses_hebdo", "reprise_analyses_ia"]
    erreurs = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(erreurs) == 1
    assert "alertes_quota" in erreurs[0].getMessage() and erreurs[0].exc_info is not None
    assert planif.running, "le planificateur démarre quand même pour les tâches planifiées"


def test_echec_d_import_d_une_tache_journalise_avec_son_nom(caplog, monkeypatch):
    def import_impossible():
        raise ImportError("module absent")

    taches = (planificateur.TachePlanifiee("tache_cassee", "essai", import_impossible), *planificateur.TACHES)
    with caplog.at_level(logging.ERROR, logger="ikan.planificateur"):
        planifiees = planificateur.planifier_taches(PlanificateurFactice(), taches)
    assert "tache_cassee" not in planifiees and len(planifiees) == len(planificateur.TACHES)
    assert any("tache_cassee" in r.getMessage() for r in caplog.records)


def test_planificateur_non_demarre_journalise_clairement(caplog):
    with caplog.at_level(logging.ERROR, logger="ikan.planificateur"):
        planificateur.planifier_taches(PlanificateurFactice(demarrage_impossible=True))
    assert any("aucune tâche planifiée ne s'exécutera" in r.getMessage() for r in caplog.records)


# ── Masquage : pas de faux positifs ──────────────────────────────────────────
# Le masquage s'applique désormais à CHAQUE ligne de journal : il ne doit pas effacer ce qui n'est pas un téléphone (vu en
# démarrage réel : la date ISO du journal des accès refusés devenait « [téléphone masqué]T15:47 »).


@pytest.mark.parametrize(
    "texte",
    [
        "2026-12-05",
        "2026-12-05T15:47:22.579Z",
        "horodatage 2026-12-05T15:47:22+00:00",
        "2026-12-05T15:51:08.884591+00:00",  # format réel de datetime.isoformat() (microsecondes)
        "du 2026-01-01 au 2026-12-31",
        "192.168.100.200",
        "10.0.30.40:8000",
        "adresse 172.16.254.1 refusée",
    ],
)
def test_dates_et_adresses_ip_non_masquees(texte):
    from app.utils.masquage import masquer_contacts

    assert masquer_contacts(texte) == texte


@pytest.mark.parametrize(
    "telephone",
    [
        "+226 70 12 34 56",
        "0022670123456",
        "70123456",
        "70-12-34-56",
        "70.12.34.56",
        "06 12 34 56 78",
        "(+226) 70 12 34 56",
    ],
)
def test_telephones_toujours_masques(telephone):
    from app.utils.masquage import masquer_contacts

    masque = masquer_contacts(f"rappeler le {telephone} demain")
    # Au plus l'indicatif (« 226 ») peut rester visible : il n'identifie personne. Le numéro d'abonné, lui, disparaît.
    assert "[téléphone masqué]" in masque and len(re.sub(r"\D", "", masque)) <= 3, masque


def test_cas_ambigu_tranche_en_faveur_de_la_protection():
    """« 70.12.34.56 » : numéro burkinabè à points OU adresse IPv4 ; rien ne permet de trancher, on masque."""
    from app.utils.masquage import masquer_contacts

    assert masquer_contacts("appeler le 70.12.34.56") == "appeler le [téléphone masqué]"


def test_date_du_journal_des_acces_refuses_conservee():
    message = '{"evenement": "acces_refuse", "horodatage": "2026-12-05T15:51:08.884591+00:00", "ip": "192.168.100.200"}'
    ligne = json.loads(_formater(journaux.FormateurJSON(), logging.WARNING, "%s", message))
    assert ligne["message"] == message
