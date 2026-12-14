"""
Mode Équipe — écoute anonyme des employés d'une organisation (cahier des charges « IKAN AI Équipe »).

Les données vivent dans des tables SÉPARÉES de celles des avis clients : aucun indicateur du mode Client n'est touché, et une même
organisation peut écouter à la fois ses clients et ses équipes (c'est ce qui permet de croiser le moral d'une zone avec la
satisfaction de ses clients).

Règles d'anonymat portées par le SCHÉMA lui-même :
 - une réponse ne contient ni nom, ni numéro, ni adresse IP, ni identifiant d'appareil, ni heure : seulement l'unité, le LUNDI de
   la semaine où elle a été donnée (`semaine`), le métier choisi et les valeurs ;
 - aucune colonne ne relie une réponse à une invitation, à un compte ou à une autre réponse ;
 - les commentaires et les idées sont enregistrés APRÈS masquage des noms, numéros et e-mails (app/services/equipe_anonymat.py) :
   le texte d'origine n'est jamais écrit en base.
La lecture des résultats passe toujours par l'agrégation à seuil (app/services/equipe_resultats.py) : aucune route ne renvoie une
réponse seule.
"""
import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, SmallInteger, String, Table, Column, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base

# Métiers du baromètre : 5 questions communes + 3 questions propres au métier (voir app/services/equipe_questionnaire.py).
METIERS = ("premiere_ligne", "siege", "technique")

equipe_unite_agences = Table(
    "equipe_unite_agences",
    Base.metadata,
    Column("unite_id", UUID(as_uuid=True), ForeignKey("equipe_unites.id", ondelete="CASCADE"), primary_key=True),
    Column("agence_id", UUID(as_uuid=True), ForeignKey("agences.id", ondelete="CASCADE"), primary_key=True),
)

# Chefs d'unité : un compte (rôle principal ou cumulé CHEF_UNITE) responsable d'une ou plusieurs unités racines. Il ne voit que
# celles-ci (et leurs sous-unités), toujours agrégées, sans les commentaires bruts.
equipe_unite_chefs = Table(
    "equipe_unite_chefs",
    Base.metadata,
    Column("unite_id", UUID(as_uuid=True), ForeignKey("equipe_unites.id", ondelete="CASCADE"), primary_key=True),
    Column("utilisateur_id", UUID(as_uuid=True), ForeignKey("utilisateurs.id", ondelete="CASCADE"), primary_key=True, index=True),
)


class EquipeUnite(Base):
    """Unité d'écoute (direction, zone de boutiques, plateau, région technique). `parent_id` : sous-unité (une boutique dans sa
    zone), dont les réponses comptent TOUJOURS dans son parent et ne s'affichent seules qu'au-dessus du seuil."""

    __tablename__ = "equipe_unites"
    __table_args__ = (CheckConstraint("effectif >= 0", name="ck_equipe_unites_effectif"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organisation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("equipe_unites.id", ondelete="CASCADE"), nullable=True
    )
    nom: Mapped[str] = mapped_column(String(150), nullable=False)
    groupe: Mapped[str] = mapped_column(String(60), nullable=False)          # « Siège », « Boutiques », « Service client »…
    metier: Mapped[str] = mapped_column(String(30), nullable=False, default="premiere_ligne")
    effectif: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ordre: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Code public de l'affiche QR de l'unité (lien du formulaire employé). Ne désigne que l'unité, jamais une personne.
    code: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)
    date_creation: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    agences = relationship("Agence", secondary=equipe_unite_agences, lazy="selectin")
    chefs = relationship("Utilisateur", secondary=equipe_unite_chefs, lazy="selectin")


class EquipeReponse(Base):
    """Une réponse au baromètre. Volontairement pauvre : ni heure, ni IP, ni identifiant, ni lien vers quoi que ce soit d'autre
    que l'unité. `q1`…`q6` : échelle de 1 à 5 ; `enps` : 0 à 10, facultatif."""

    __tablename__ = "equipe_reponses"
    __table_args__ = tuple(
        CheckConstraint(f"q{i} BETWEEN 1 AND 5", name=f"ck_equipe_reponses_q{i}") for i in range(1, 7)
    ) + (CheckConstraint("enps IS NULL OR (enps >= 0 AND enps <= 10)", name="ck_equipe_reponses_enps"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    unite_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("equipe_unites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    semaine: Mapped[date] = mapped_column(Date, nullable=False, index=True)   # lundi de la semaine, jamais la date exacte
    metier: Mapped[str] = mapped_column(String(30), nullable=False)
    q1: Mapped[int] = mapped_column(SmallInteger, nullable=False)   # se sentir bien au travail
    q2: Mapped[int] = mapped_column(SmallInteger, nullable=False)   # outils qui marchent
    q3: Mapped[int] = mapped_column(SmallInteger, nullable=False)   # reconnaissance
    q4: Mapped[int] = mapped_column(SmallInteger, nullable=False)   # question métier 1
    q5: Mapped[int] = mapped_column(SmallInteger, nullable=False)   # question métier 2
    q6: Mapped[int] = mapped_column(SmallInteger, nullable=False)   # question métier 3
    enps: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    commentaire: Mapped[str | None] = mapped_column(Text, nullable=True)   # déjà masqué
    theme_commentaire: Mapped[str | None] = mapped_column(String(60), nullable=True)


class EquipeIdee(Base):
    """Idée de la boîte à idées permanente. Texte déjà masqué, semaine seulement."""

    __tablename__ = "equipe_idees"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    unite_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("equipe_unites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    semaine: Mapped[date] = mapped_column(Date, nullable=False)
    theme: Mapped[str] = mapped_column(String(60), nullable=False)
    texte: Mapped[str] = mapped_column(Text, nullable=False)


class EquipeAction(Base):
    """Action du plan d'action, toujours rattachée au résultat qui l'a motivée (`origine`)."""

    __tablename__ = "equipe_actions"
    __table_args__ = (CheckConstraint("statut IN ('a_faire', 'en_cours', 'fait')", name="ck_equipe_actions_statut"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organisation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    titre: Mapped[str] = mapped_column(String(200), nullable=False)
    origine: Mapped[str] = mapped_column(String(300), nullable=False)
    responsable: Mapped[str] = mapped_column(String(120), nullable=False)   # une fonction, pas une personne
    # Unité concernée (facultatif) : une action proposée par un chef d'unité est toujours rattachée à l'une de ses unités.
    unite_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("equipe_unites.id", ondelete="SET NULL"), nullable=True, index=True
    )
    echeance: Mapped[date | None] = mapped_column(Date, nullable=True)
    statut: Mapped[str] = mapped_column(String(20), nullable=False, default="a_faire")
    date_creation: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EquipeRetour(Base):
    """Retour publié aux employés : « Vous avez dit, nous faisons »."""

    __tablename__ = "equipe_retours"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organisation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    vous_avez_dit: Mapped[str] = mapped_column(String(300), nullable=False)
    nous_faisons: Mapped[str] = mapped_column(String(300), nullable=False)
    etat: Mapped[str] = mapped_column(String(80), nullable=False, default="En cours")
    ordre: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    date_publication: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
