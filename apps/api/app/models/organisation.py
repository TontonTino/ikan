"""
Modèle Organisation — entité cliente de la plateforme IKAN AI (multi-tenant).
"""
import uuid
from datetime import date, datetime

from sqlalchemy import String, Text, Date, DateTime, Boolean, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.services.plan_catalog import PLAN_GRATUIT_ID
from app.services.secteurs import SECTEUR_AUTRE


class Organisation(Base):
    __tablename__ = "organisations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    nom: Mapped[str] = mapped_column(String(255), nullable=False)
    logo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Libellé libre historique, plus de défaut applicatif (voir secteur_code ci-dessous,
    # seule source désormais pour toute décision métier — audit KPI, migration 023).
    secteur_activite: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Code stable de secteur d'activité, liste fermée (app/services/secteurs.py,
    # contrainte CHECK ck_organisations_secteur_code_valide posée par la migration 023).
    # Source unique pour le libellé affiché (libelle_secteur) et pour le pack KPI du
    # secteur (app/services/kpi/packs.py) — jamais secteur_activite ni secteur.
    secteur_code: Mapped[str] = mapped_column(
        String(30), nullable=False, default=SECTEUR_AUTRE, server_default=SECTEUR_AUTRE
    )
    pays_region: Mapped[str | None] = mapped_column(String(100), nullable=True, default="Tunisie / Afrique du Nord")
    email_pro: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Forfait : toute nouvelle organisation démarre en Gratuit (les existantes
    # ont été rattachées explicitement par la migration 006).
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("plans.id"),
        nullable=False,
        default=PLAN_GRATUIT_ID,
        server_default=str(PLAN_GRATUIT_ID),
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("utilisateurs.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=True
    )

    # Facturation Stripe (mode test tant que STRIPE_SECRET_KEY est une clé sk_test_...).
    # Facturation manuelle : dernier jour couvert par les paiements enregistrés (NULL = sans échéance : forfait gratuit, ou forfait
    # attribué hors paiement, par exemple un partenariat). Rappels à J-15 et J-3 ; retour au forfait Gratuit 7 jours après.
    forfait_paye_jusqu_au: Mapped[date | None] = mapped_column(Date, nullable=True)
    dernier_rappel_echeance: Mapped[str | None] = mapped_column(String(10), nullable=True)   # « j15 », « j3 », « expire »
    stripe_customer_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    stripe_subscription_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    payment_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Colonnes héritées (legacy) pour compatibilité
    secteur: Mapped[str | None] = mapped_column(String(100), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    date_creation: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, server_default=func.now())

    def __init__(self, **kwargs):
        if "email_pro" in kwargs and "email" not in kwargs:
            kwargs["email"] = kwargs["email_pro"]
        if "secteur_activite" in kwargs and "secteur" not in kwargs:
            kwargs["secteur"] = kwargs["secteur_activite"]
        super().__init__(**kwargs)

    # Relations
    agences: Mapped[list["Agence"]] = relationship(
        "Agence", back_populates="organisation", cascade="all, delete-orphan", passive_deletes=True
    )
    utilisateurs: Mapped[list["Utilisateur"]] = relationship(
        "Utilisateur", back_populates="organisation", foreign_keys="[Utilisateur.organisation_id]", cascade="all, delete-orphan", passive_deletes=True
    )
    # Lecture seule (aucun back_populates côté Plan) : uniquement pour exposer le
    # forfait courant dans OrganisationRead sans requête séparée.
    plan: Mapped["Plan"] = relationship("Plan", foreign_keys=[plan_id], viewonly=True)

    def __repr__(self) -> str:
        return f"<Organisation {self.nom} ({self.email_pro})>"
