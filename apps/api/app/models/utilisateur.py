"""
Modèle Utilisateur — CX Manager, Agency Manager, Administrateur.
Le client (qui scanne le QR code) n'a PAS de compte — feedbacks anonymes.
"""
import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, String, DateTime, Boolean, ForeignKey, Enum, Integer, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.enums import UserRole


class Utilisateur(Base):
    __tablename__ = "utilisateurs"
    __table_args__ = (
        CheckConstraint("role_secondaire IS NULL OR role_secondaire = 'CHEF_UNITE'", name="ck_utilisateurs_role_secondaire"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organisation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    # L'Agency Manager est rattaché à une agence spécifique
    agence_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agences.id", ondelete="SET NULL"), nullable=True
    )
    nom: Mapped[str] = mapped_column(String(150), nullable=False)
    prenom: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    mot_de_passe_hash: Mapped[str] = mapped_column(String(500), nullable=False)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), nullable=False)
    # Second rôle cumulé (voir ROLES_SECONDAIRES) : le menu affiche les deux sections. Les contrôles « clients » existants ne regardent
    # que `role` ; seuls les contrôles du mode Équipe consultent aussi ce champ (via `roles`).
    role_secondaire: Mapped[UserRole | None] = mapped_column(Enum(UserRole), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("utilisateurs.id", ondelete="SET NULL"), nullable=True
    )
    date_creation: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    derniere_connexion: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Délai (en heures) avant qu'un avis négatif (note <= 2 ou sentiment négatif) non traité devienne une
    # alerte pour CE CX Manager (voir app/api/v1/endpoints/alertes.py). Réglable individuellement par compte,
    # pertinent uniquement pour role=CX_MANAGER — masqué côté frontend pour les autres rôles.
    # Remplace delai_alerte_suggestion_heures (renommage en expand/contract : l'ancienne colonne reste en
    # base, inutilisée, jusqu'à une migration de suppression ultérieure).
    delai_alerte_negatif_heures: Mapped[int] = mapped_column(Integer, default=24, nullable=False)
    # AD-04 : vrai quand le mot de passe a été DÉFINI PAR UN AUTRE compte (création ou réinitialisation par un administrateur ou un
    # CX Manager). Tant qu'il est vrai, le compte ne peut que lire son profil et choisir son propre mot de passe (app/api/deps.py).
    # IA-07 : synthèse hebdomadaire par e-mail (chef d'agence : son agence ; CX Manager : le réseau). Désactivable depuis son profil.
    synthese_hebdo_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)
    doit_changer_mot_de_passe: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)

    # Relations
    organisation: Mapped["Organisation"] = relationship(
        "Organisation", back_populates="utilisateurs", foreign_keys=[organisation_id]
    )
    agence: Mapped["Agence"] = relationship("Agence", back_populates="utilisateurs")
    historique_actions: Mapped[list["HistoriqueAction"]] = relationship(
        "HistoriqueAction", back_populates="utilisateur", cascade="all, delete-orphan"
    )

    @property
    def roles(self) -> frozenset:
        """Rôle principal + rôle cumulé éventuel."""
        return frozenset(r for r in (self.role, self.role_secondaire) if r is not None)

    @property
    def organisation_nom(self) -> str | None:
        return self.organisation.nom if self.organisation else None

    @property
    def organisation_logo(self) -> str | None:
        return self.organisation.logo if self.organisation else None

    @property
    def agence_nom(self) -> str | None:
        return self.agence.nom if self.agence else None

    def __repr__(self) -> str:
        return f"<Utilisateur {self.prenom} {self.nom} ({self.role})>"

