"""
Routeur principal de l'API v1 — regroupe tous les endpoints.
"""
from fastapi import APIRouter

from app.api.v1.endpoints import (
    auth,
    organisations,
    agences,
    utilisateurs,
    qr_codes,
    feedbacks,
    suggestions,
    analyses,
    recommandations,
    dashboard,
    alertes,
    system,
    admin_facturation,
    journal,
    veille,
    issues,
    kpis,
    secteurs,
    direction,
    equipe,
)

api_router = APIRouter()

api_router.include_router(auth.router, prefix="/auth", tags=["Authentification"])
api_router.include_router(organisations.router, prefix="/organisations", tags=["Organisations"])
api_router.include_router(agences.router, prefix="/agences", tags=["Agences"])
api_router.include_router(utilisateurs.router, prefix="/utilisateurs", tags=["Utilisateurs"])
api_router.include_router(qr_codes.router, prefix="/qr-codes", tags=["QR Codes"])
api_router.include_router(feedbacks.router, prefix="/feedbacks", tags=["Feedbacks"])
api_router.include_router(suggestions.router, prefix="/suggestions", tags=["Suggestions"])
api_router.include_router(analyses.router, prefix="/analyses", tags=["Analyses IA"])
api_router.include_router(recommandations.router, prefix="/recommandations", tags=["Recommandations"])
api_router.include_router(dashboard.router, prefix="/dashboard", tags=["Dashboard"])
api_router.include_router(alertes.router, prefix="/alertes", tags=["Alertes"])
api_router.include_router(system.router, prefix="/system", tags=["Système"])
api_router.include_router(admin_facturation.router, prefix="/admin/facturation", tags=["Admin — Facturation"])
api_router.include_router(journal.router, prefix="/admin", tags=["Admin — Journal d'audit"])
api_router.include_router(veille.router, prefix="/veille", tags=["Veille & Réseaux"])
api_router.include_router(issues.router, prefix="/issues", tags=["Issues"])
api_router.include_router(kpis.router, prefix="/kpis", tags=["KPI"])
api_router.include_router(secteurs.router, prefix="/secteurs", tags=["Secteurs"])
api_router.include_router(equipe.router, prefix="/equipe", tags=["Mode Équipe"])
api_router.include_router(direction.router, prefix="/direction", tags=["Direction"])
