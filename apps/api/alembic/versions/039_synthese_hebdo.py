"""Synthèse hebdomadaire par e-mail (IA-07).

- utilisateurs.synthese_hebdo_active : vrai par défaut (le chef d'agence et le CX Manager la reçoivent ; désactivable).
- syntheses_hebdo_envois : une ligne par (destinataire, semaine), unique, pour ne jamais envoyer deux fois.

Idempotente (IF NOT EXISTS). DOWNGRADE : retire la table et la colonne (aucune donnée d'avis n'y est stockée).

Revision ID: 039_synthese_hebdo
Revises: 038_mdp_a_changer_source
"""

from alembic import op

revision = "039_synthese_hebdo"
down_revision = "038_mdp_a_changer_source"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE utilisateurs ADD COLUMN IF NOT EXISTS synthese_hebdo_active BOOLEAN NOT NULL DEFAULT true")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS syntheses_hebdo_envois (
            id UUID PRIMARY KEY,
            utilisateur_id UUID NOT NULL REFERENCES utilisateurs(id) ON DELETE CASCADE,
            semaine DATE NOT NULL,
            statut VARCHAR(10) NOT NULL,
            cree_le TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_synthese_hebdo_utilisateur_semaine UNIQUE (utilisateur_id, semaine)
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_syntheses_hebdo_envois_utilisateur_id ON syntheses_hebdo_envois (utilisateur_id)")


def downgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DROP TABLE IF EXISTS syntheses_hebdo_envois")
    op.execute("ALTER TABLE utilisateurs DROP COLUMN IF EXISTS synthese_hebdo_active")
