"""
Point d'entrée FastAPI de l'agent IA IKAN AI — service indépendant, port 8001.

Lancement local : uvicorn app.main:app --reload --port 8001
"""
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.endpoints import agent_router, webhook_router
from app.config.garde_production import refuser_si_production
from app.config.settings import settings
from app.config.version_deployee import version_deployee

# Les loggers app.* (ex. replis Veille de qa_service) propagent vers la racine : sans handler
# racine, uvicorn n'affiche leurs WARNING que via le « lastResort » de Python, sans niveau ni nom.
# basicConfig n'agit que si la racine n'a encore aucun handler (sortie stderr, lue par Render).
logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Agent IA conversationnel IKAN AI — Q&A managers, brouillons d'action, alertes automatiques.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(agent_router)
app.include_router(webhook_router)


@app.on_event("startup")
def on_startup():
    """SD-02 : hors APP_ENV=production (Render), refuse de démarrer contre la base de production protégée (aucune connexion ouverte)."""
    refuser_si_production(settings.DATABASE_URL, "démarrage de l'agent YAM", app_env=settings.APP_ENV)


@app.get("/health", tags=["Santé"])
def health():
    # Version déployée (commit), vérifiée par scripts/deployer-ec2.sh après chaque déploiement.
    return {"status": "ok", "service": "ikanai-agent", **version_deployee()}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host=settings.APP_HOST, port=settings.APP_PORT, reload=settings.DEBUG)
