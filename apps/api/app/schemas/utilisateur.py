"""
Schémas Pydantic pour les utilisateurs.
"""
import uuid
from datetime import datetime
from pydantic import BaseModel, EmailStr, field_validator
from app.models.enums import UserRole
from app.schemas.mot_de_passe import verifier_mot_de_passe


class UtilisateurCreate(BaseModel):
    nom: str
    prenom: str
    email: EmailStr
    password: str
    role: UserRole
    organisation_id: uuid.UUID | None = None
    agence_id: uuid.UUID | None = None

    @field_validator("role", mode="before")
    @classmethod
    def normalize_role(cls, v):
        if isinstance(v, str):
            clean = v.strip().lower().replace(" ", "_").replace("-", "_")
            return clean
        return v

    @field_validator("password")
    @classmethod
    def _mot_de_passe_valide(cls, valeur: str) -> str:
        return verifier_mot_de_passe(valeur)


class UtilisateurUpdate(BaseModel):
    nom: str | None = None
    prenom: str | None = None
    email: EmailStr | None = None
    password: str | None = None
    agence_id: uuid.UUID | None = None
    active: bool | None = None

    @field_validator("password")
    @classmethod
    def _mot_de_passe_valide(cls, valeur: str | None) -> str | None:
        # Absent = inchangé. Un mot de passe vide ou trop court explicite est refusé (il était ignoré en silence).
        return valeur if valeur is None else verifier_mot_de_passe(valeur)


class UtilisateurResponse(BaseModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    agence_id: uuid.UUID | None
    nom: str
    prenom: str
    email: str
    role: UserRole
    role_secondaire: UserRole | None = None   # second rôle cumulé (chef d'unité) : le menu affiche les deux sections
    active: bool
    date_creation: datetime
    organisation_nom: str | None = None
    organisation_logo: str | None = None
    agence_nom: str | None = None

    model_config = {"from_attributes": True}

