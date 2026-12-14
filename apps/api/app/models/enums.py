"""
Enums utilisés dans les modèles IKAN AI.
"""
import enum


class UserRole(str, enum.Enum):
    """Rôles des utilisateurs dans le système."""
    ADMIN = "admin"
    CX_MANAGER = "cx_manager"
    AGENCY_MANAGER = "agency_manager"
    # Mode Équipe et direction (une seule application, chacun ne voit que son domaine) :
    RH = "rh"                    # Équipes : toute l'organisation
    CHEF_UNITE = "chef_unite"    # Équipes : ses unités seulement, sans les commentaires bruts
    DIRECTION = "direction"      # Croisement clients × équipes, tableau de direction, synthèses


# Cumul autorisé (un compte, deux sections de menu) : un rôle « clients » principal + un rôle « équipes » secondaire.
# Ex. le responsable d'une boutique : Agency Manager (avis de sa boutique) et chef d'unité (son équipe).
ROLES_PRINCIPAUX_CUMULABLES = frozenset({UserRole.CX_MANAGER, UserRole.AGENCY_MANAGER})
ROLES_SECONDAIRES = frozenset({UserRole.CHEF_UNITE})


class SentimentType(str, enum.Enum):
    """Type de sentiment détecté dans un commentaire."""
    POSITIF = "positif"
    NEUTRE = "neutre"
    NEGATIF = "negatif"


class CriticiteType(str, enum.Enum):
    """Niveau de criticité d'un feedback."""
    FAIBLE = "faible"
    MOYENNE = "moyenne"
    ELEVEE = "elevee"
    CRITIQUE = "critique"


class IssueEscalationReason(str, enum.Enum):
    """Motif contrôlé d'un événement d'escalade explicite d'Issue."""
    SLA = "sla"
    CRITICITE = "criticite"
    RISQUE_CLIENT = "risque_client"
    DECISION_MANAGERIALE = "decision_manageriale"
    AUTRE = "autre"


class IdeaStatus(str, enum.Enum):
    """Statut d'une suggestion ou idée soumise par un client."""
    NOUVEAU = "nouveau"
    EN_COURS = "en_cours"
    TRAITE = "traite"
    REJETE = "rejete"


class PriorityLevel(str, enum.Enum):
    """Niveau de priorité d'une recommandation."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"
