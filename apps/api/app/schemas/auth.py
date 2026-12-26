"""
Schémas Pydantic pour l'authentification.
"""
from pydantic import BaseModel, EmailStr, Field, field_validator
from app.models.enums import UserRole
from app.schemas.mot_de_passe import verifier_mot_de_passe
import uuid


class LoginRequest(BaseModel):
    email: EmailStr
    password: str | None = None
    mot_de_passe: str | None = None


class UserPublic(BaseModel):
    id: uuid.UUID
    nom: str
    prenom: str
    email: str
    role: UserRole
    role_secondaire: UserRole | None = None   # second rôle cumulé (chef d'unité) : le menu affiche les deux sections
    organisation_id: uuid.UUID
    agence_id: uuid.UUID | None = None
    organisation_nom: str | None = None
    organisation_logo: str | None = None
    agence_nom: str | None = None
    # Pertinent uniquement pour role=cx_manager (délai avant qu'un avis négatif non traité
    # devienne une alerte pour ce compte) — présent pour tous les rôles par simplicité de
    # schéma, ignoré/masqué ailleurs.
    delai_alerte_negatif_heures: int = 24
    # AD-04 : vrai après une création ou une réinitialisation par un autre compte ; le dashboard affiche alors l'écran
    # « Choisissez votre mot de passe » et rien d'autre.
    doit_changer_mot_de_passe: bool = False
    # IA-07 : reçoit la synthèse hebdomadaire par e-mail (chef d'agence, CX Manager).
    synthese_hebdo_active: bool = True

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    message: str
    user: UserPublic
    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str = "bearer"


class AgentTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int  # secondes


class UpdateMeRequest(BaseModel):
    """Modification de son propre profil — jamais role/organisation_id/agence_id,
    ces champs n'existent volontairement pas dans ce schéma (même envoyés, ignorés)."""
    nom: str | None = Field(default=None, min_length=1, max_length=150)
    prenom: str | None = Field(default=None, min_length=1, max_length=150)
    email: EmailStr | None = None
    # Réservé au CX Manager (vérifié dans update_me). Bornes : 1 h à 168 h (une semaine).
    delai_alerte_negatif_heures: int | None = Field(default=None, ge=1, le=168)
    # IA-07 : réservé aux destinataires de la synthèse (chef d'agence, CX Manager), vérifié dans update_me.
    synthese_hebdo_active: bool | None = None

    @field_validator("synthese_hebdo_active")
    @classmethod
    def _choix_non_vide(cls, valeur: bool | None) -> bool | None:
        if valeur is None:
            raise ValueError("Choisissez de recevoir ou non la synthèse hebdomadaire.")
        return valeur

    @field_validator("delai_alerte_negatif_heures")
    @classmethod
    def _delai_non_vide(cls, valeur: int | None) -> int | None:
        # None explicite serait écrit en base dans une colonne NOT NULL : refusé à la validation (422).
        if valeur is None:
            raise ValueError("Le délai d'alerte ne peut pas être vide.")
        return valeur


class ChangerMotDePasseRequest(BaseModel):
    ancien_mot_de_passe: str
    # Règle commune à la création et à la modification d'un compte : app/schemas/mot_de_passe.py (l'égalité avec l'e-mail est
    # contrôlée par l'endpoint, qui connaît l'adresse du compte).
    nouveau_mot_de_passe: str

    @field_validator("nouveau_mot_de_passe")
    @classmethod
    def _mot_de_passe_valide(cls, valeur: str) -> str:
        return verifier_mot_de_passe(valeur)


class DemoInfo(BaseModel):
    """Démonstration publique : rôles proposés à l'entrée (valeurs de UserRole)."""
    roles: list[str]


class EntreeDemoRequest(BaseModel):
    """Entrée dans la démonstration : seuls les rôles CX Manager et Agency Manager existent (l'Admin n'y est jamais proposé)."""
    role: UserRole

    @field_validator("role")
    @classmethod
    def _pas_d_admin(cls, valeur: UserRole) -> UserRole:
        if valeur == UserRole.ADMIN:
            raise ValueError("Ce rôle n'est pas proposé dans la démonstration.")
        return valeur
