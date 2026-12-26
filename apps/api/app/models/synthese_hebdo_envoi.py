"""
IA-07 — trace des synthèses hebdomadaires envoyées : une ligne par (destinataire, semaine).

La contrainte d'unicité empêche un double envoi, même si plusieurs processus de l'API exécutent la tâche en même temps : la ligne
est réservée AVANT l'envoi (statut « en_cours »), confirmée après (« envoyee »), supprimée si l'envoi échoue (nouvel essai au
passage suivant). Aucune donnée d'avis n'est stockée ici : seulement qui, quelle semaine, quand.
"""
import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

STATUT_EN_COURS = "en_cours"
STATUT_ENVOYEE = "envoyee"


class SyntheseHebdoEnvoi(Base):
    __tablename__ = "syntheses_hebdo_envois"
    __table_args__ = (UniqueConstraint("utilisateur_id", "semaine", name="uq_synthese_hebdo_utilisateur_semaine"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    utilisateur_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("utilisateurs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    semaine: Mapped[date] = mapped_column(Date, nullable=False)          # lundi de la semaine résumée
    statut: Mapped[str] = mapped_column(String(10), nullable=False, default=STATUT_EN_COURS)
    cree_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
