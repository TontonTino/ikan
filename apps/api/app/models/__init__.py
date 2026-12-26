"""
Modèles SQLAlchemy de la plateforme IKAN AI.
Tous les modèles sont importés ici pour faciliter la découverte par Alembic.
"""
from app.models.enums import (
    UserRole,
    SentimentType,
    CriticiteType,
    IdeaStatus,
    PriorityLevel,
    IssueEscalationReason,
)
from app.models.plan import Plan, PlanFeature
from app.models.organisation import Organisation
from app.models.agence import Agence
from app.models.utilisateur import Utilisateur
from app.models.qr_code import QRCode
from app.models.feedback import Feedback
from app.models.suggestion import Suggestion, HistoriqueSuggestion
from app.models.analyse_ia import AnalyseIA
from app.models.recommandation import Recommandation
from app.models.historique_action import HistoriqueAction
from app.models.journal_audit import JournalAudit
from app.models.alerte_episode import AlerteEpisode
from app.models.demande_contact import DemandeContact
from app.models.system_settings import SystemSettings
from app.models.historique_feedback import HistoriqueFeedback
from app.models.reponse_client import ReponseClient
from app.models.categorie import Categorie
from app.models.mention_veille import MentionVeille
from app.models.issue import Issue
from app.models.issue_escalation import IssueEscalation
from app.models.action_corrective import ActionCorrective
from app.models.historique_issue import HistoriqueIssue
from app.models.alerte_quota_envoyee import AlerteQuotaEnvoyee
from app.models.synthese_hebdo_envoi import SyntheseHebdoEnvoi
from app.models.paiement_manuel import PaiementManuel
from app.models.changement_plan import ChangementPlan
from app.models.stripe_event_traite import StripeEventTraite
from app.models.equipe import EquipeUnite, EquipeReponse, EquipeIdee, EquipeAction, EquipeRetour

__all__ = [
    "EquipeUnite",
    "EquipeReponse",
    "EquipeIdee",
    "EquipeAction",
    "EquipeRetour",
    # Enums
    "UserRole",
    "SentimentType",
    "CriticiteType",
    "IdeaStatus",
    "PriorityLevel",
    "IssueEscalationReason",
    # Modèles
    "Plan",
    "PlanFeature",
    "Organisation",
    "Agence",
    "Utilisateur",
    "QRCode",
    "Feedback",
    "Suggestion",
    "HistoriqueSuggestion",
    "AnalyseIA",
    "Recommandation",
    "HistoriqueAction",
    "JournalAudit",
    "AlerteEpisode",
    "DemandeContact",
    "SystemSettings",
    "HistoriqueFeedback",
    "ReponseClient",
    "Categorie",
    "MentionVeille",
    "Issue",
    "IssueEscalation",
    "ActionCorrective",
    "HistoriqueIssue",
    "AlerteQuotaEnvoyee",
    "SyntheseHebdoEnvoi",
    "PaiementManuel",
    "ChangementPlan",
    "StripeEventTraite",
]
