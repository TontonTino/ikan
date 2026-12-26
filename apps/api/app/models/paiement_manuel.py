"""
Facturation manuelle (pilote, décembre 2026) : un paiement reçu hors ligne (virement, Orange Money, Moov Money…) et enregistré
par l'administrateur. Il prolonge la période payée de l'organisation (organisations.forfait_paye_jusqu_au).

Stripe n'encaisse pas pour une entreprise établie au Burkina Faso : en attendant un agrégateur local, l'équipe facture elle-même.
Rien ici n'est un moyen de paiement : seulement la trace d'un paiement déjà reçu (montant, moyen, référence, période).
"""
import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

MOYENS_PAIEMENT = {
    "virement": "Virement bancaire",
    "orange_money": "Orange Money",
    "moov_money": "Moov Money",
    "especes": "Espèces",
    "cheque": "Chèque",
    "autre": "Autre",
}


class PaiementManuel(Base):
    __tablename__ = "paiements_manuels"
    __table_args__ = (
        CheckConstraint("montant_fcfa > 0", name="ck_paiement_montant_positif"),
        CheckConstraint("periode_fin > periode_debut", name="ck_paiement_periode"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organisation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("plans.id"), nullable=False)
    montant_fcfa: Mapped[int] = mapped_column(Integer, nullable=False)
    moyen: Mapped[str] = mapped_column(String(20), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    periode_debut: Mapped[date] = mapped_column(Date, nullable=False)
    periode_fin: Mapped[date] = mapped_column(Date, nullable=False)      # dernier jour couvert
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    saisi_par_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("utilisateurs.id", ondelete="SET NULL"), nullable=True
    )
    cree_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
