"""
Point d'entrée principal de l'API IKAN AI.
"""
import logging
import traceback

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from apscheduler.schedulers.background import BackgroundScheduler

from app.core.config import settings
from app.core.journaux import configurer_journaux, installer_identifiant_requete

# Journaux : configurés AVANT tout le reste, pour que les messages émis au chargement des modules suivent déjà le format
# commun (app/core/journaux.py).
configurer_journaux(settings.format_journaux, settings.LOG_LEVEL)
from app.core.body_limit import LimiteCorpsPublic
from app.core.cors import appliquer_cors
from app.core.csrf import ProtectionCSRF
from app.core.garde_production import refuser_si_production
from app.core.version_deployee import version_deployee
from app.core.entetes_securite import installer_entetes_securite
from app.core.erreurs_validation import installer_erreurs_validation
from app.core.journal_acces import installer_journal_acces
from app.core.masquage_acces_http import installer_masquage_acces_http
from app.utils.masquage import masquer_contacts
from app.api.v1.router import api_router
from app.db.session import engine, Base, SessionLocal
import app.models.organisation
import app.models.agence
import app.models.utilisateur
import app.models.qr_code
import app.models.feedback
import app.models.analyse_ia
import app.models.suggestion
import app.models.demande_contact
import app.models.historique_action
import app.models.system_settings

logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Plateforme SaaS de Feedback Client — IKAN AI",
    version="1.0.0",
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url=f"{settings.API_V1_STR}/docs",
    redoc_url=f"{settings.API_V1_STR}/redoc",
)

scheduler = BackgroundScheduler()

# Journal des 401/403 (SD-10) : un seul point, voir app/core/journal_acces.py.
installer_journal_acces(app)
# Le journal d'accès d'uvicorn ne doit pas contenir les termes recherchés (?q=…).
installer_masquage_acces_http()
# Les 422 ne renvoient jamais les valeurs saisies (mots de passe) : voir app/core/erreurs_validation.py.
installer_erreurs_validation(app)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    # Ni l'objet exception ni sa trace complète : le message d'une erreur SQL embarque les paramètres de la requête
    # (texte d'un avis, téléphone, e-mail). On garde le type, un message masqué et les emplacements dans le code.
    emplacements = " <- ".join(
        f"{f.filename.rsplit('/', 1)[-1].rsplit(chr(92), 1)[-1]}:{f.lineno}" for f in traceback.extract_tb(exc.__traceback__)[-4:]
    )
    logger.error(
        "Erreur non gérée pendant %s %s : %s (%s) [%s]",
        request.method,
        request.url.path,
        type(exc).__name__,
        masquer_contacts(str(exc))[:200],
        emplacements,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Une erreur interne est survenue."},
    )

@app.on_event("startup")
def on_startup():
    """Planifie les jobs quotidiens. Le démarrage ne touche JAMAIS à la structure de la base (SD-03) : le schéma ne vient que de
    `alembic upgrade head`, lancé AVANT le démarrage (voir scripts/deployer-ec2.sh), et la commande échoue si la migration échoue."""

    # SD-02 : hors APP_ENV=production (Render), refuse de démarrer contre la base de production protégée. Aucune connexion ouverte.
    refuser_si_production(settings.DATABASE_URL, "démarrage de l'API", app_env=settings.APP_ENV)
    # Démonstration publique : jamais contre la base de production, même avec APP_ENV=production (entrée sans mot de passe).
    from app.core.demo import verifier_demarrage as verifier_demarrage_demo
    verifier_demarrage_demo()

    # Aucun seed au démarrage, dans AUCUN environnement : le démarrage ne crée ni ne supprime jamais
    # d'utilisateurs, d'agences ni d'organisations. Les données de démonstration se chargent à la main,
    # en local uniquement : `python seed.py` (voir apps/api/README.md et seed.py).

    # Tâches planifiées : déclarées et planifiées dans app/services/planificateur.py (un échec est journalisé en ERROR avec le
    # nom de la tâche, sans empêcher les autres).
    from app.services.planificateur import planifier_taches
    planifier_taches(scheduler)

_origines_cors = settings.allowed_origins_list
# Ligne de démarrage : origines publiques uniquement, aucun secret.
logger.info("CORS : APP_ENV=%s, origines autorisées : %s", settings.APP_ENV, ", ".join(_origines_cors))
# Plafond de taille du corps des envois publics (POST /feedbacks, /feedbacks/{id}/nps). Ajouté AVANT le CORS : le CORS
# l'enveloppe, donc un refus 413 porte les en-têtes CORS et reste lisible par le navigateur.
app.add_middleware(LimiteCorpsPublic)
# CSRF (SD-08) : posé APRÈS le plafond de corps et AVANT le CORS, pour qu'un refus 403 porte lui aussi les en-têtes CORS.
app.add_middleware(ProtectionCSRF)
appliquer_cors(app, _origines_cors)
# En-têtes de sécurité (SD-11) : enveloppe la pile complète, donc aussi les réponses d'erreur 500.
# Identifiant de requête (X-Request-ID) : enveloppe le gestionnaire des erreurs 500 (le journal d'une erreur et sa réponse
# portent le même identifiant). Posé AVANT les en-têtes de sécurité, qui restent ainsi le middleware le plus extérieur.
installer_identifiant_requete(app)
installer_entetes_securite(app)

# Inclusion des routes
app.include_router(api_router, prefix=settings.API_V1_STR)

# Webhook Stripe — hors /api/v1 (URL fixe à enregistrer telle quelle dans Stripe),
# public, authentifié uniquement par la signature Stripe (voir app/api/webhooks_stripe.py).
from app.api.webhooks_stripe import router as webhooks_stripe_router
app.include_router(webhooks_stripe_router, prefix="/webhooks", tags=["Webhooks"])


@app.on_event("shutdown")
def arreter_scheduler():
    if scheduler.running:
        scheduler.shutdown(wait=False)


@app.get("/")
def root():
    return {
        "name": settings.PROJECT_NAME,
        "version": "1.0.0",
        "docs": f"{settings.API_V1_STR}/docs",
    }


@app.get("/health")
def health_check():
    # Version déployée (commit) : on sait toujours ce qui est en ligne (scripts/deployer-ec2.sh la vérifie après chaque déploiement).
    return {"status": "ok", "service": "ikan-api", **version_deployee()}
