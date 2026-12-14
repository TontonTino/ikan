"""Rôles RH, chef d'unité et direction ; cumul d'un second rôle ; chefs d'unité rattachés à leurs unités.

Une seule application, chacun ne voit que son domaine :
 - userrole : trois valeurs nouvelles (RH, CHEF_UNITE, DIRECTION) ; les valeurs existantes ne changent pas ;
 - utilisateurs.role_secondaire : second rôle cumulé, limité par contrainte à CHEF_UNITE (le responsable d'une boutique est aussi
   le chef de son équipe) ; NULL pour tous les comptes existants, donc aucun accès existant ne change ;
 - equipe_unite_chefs : quel compte dirige quelle unité (périmètre du chef d'unité) ;
 - equipe_actions.unite_id : unité concernée par une action (facultatif).

Idempotente (IF NOT EXISTS). DOWNGRADE : retire la table, les deux colonnes et la contrainte ; les trois valeurs d'énumération restent
(PostgreSQL ne sait pas en retirer une) mais ne sont alors plus utilisées par le code — désactiver d'abord les comptes RH, chef d'unité
et direction.

Revision ID: 037_roles_equipe_direction
Revises: 036_mode_equipe
"""

from alembic import op

revision = "037_roles_equipe_direction"
down_revision = "036_mode_equipe"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    for valeur in ("RH", "CHEF_UNITE", "DIRECTION"):
        op.execute(f"ALTER TYPE userrole ADD VALUE IF NOT EXISTS '{valeur}'")
    op.execute("ALTER TABLE utilisateurs ADD COLUMN IF NOT EXISTS role_secondaire userrole")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_utilisateurs_role_secondaire') THEN
                ALTER TABLE utilisateurs ADD CONSTRAINT ck_utilisateurs_role_secondaire
                    CHECK (role_secondaire IS NULL OR role_secondaire::text = 'CHEF_UNITE');
            END IF;
        END $$;
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS equipe_unite_chefs (
            unite_id UUID NOT NULL REFERENCES equipe_unites (id) ON DELETE CASCADE,
            utilisateur_id UUID NOT NULL REFERENCES utilisateurs (id) ON DELETE CASCADE,
            PRIMARY KEY (unite_id, utilisateur_id)
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_equipe_unite_chefs_utilisateur_id ON equipe_unite_chefs (utilisateur_id)")
    op.execute("ALTER TABLE equipe_actions ADD COLUMN IF NOT EXISTS unite_id UUID REFERENCES equipe_unites (id) ON DELETE SET NULL")
    op.execute("CREATE INDEX IF NOT EXISTS ix_equipe_actions_unite_id ON equipe_actions (unite_id)")


def downgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DROP INDEX IF EXISTS ix_equipe_actions_unite_id")
    op.execute("ALTER TABLE equipe_actions DROP COLUMN IF EXISTS unite_id")
    op.execute("DROP TABLE IF EXISTS equipe_unite_chefs")
    op.execute("ALTER TABLE utilisateurs DROP CONSTRAINT IF EXISTS ck_utilisateurs_role_secondaire")
    op.execute("ALTER TABLE utilisateurs DROP COLUMN IF EXISTS role_secondaire")
