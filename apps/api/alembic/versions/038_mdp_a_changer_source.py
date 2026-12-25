"""Mot de passe à changer à la connexion suivante (AD-04) ; origine du sentiment d'une analyse (AD-05).

utilisateurs.doit_changer_mot_de_passe : vrai quand le mot de passe a été défini par un autre compte (création ou réinitialisation par
un administrateur ou un CX Manager). FAUX pour tous les comptes existants : aucun accès existant ne change.

Idempotente (IF NOT EXISTS). DOWNGRADE : retire la colonne (les comptes concernés retrouvent un accès complet avec le mot de passe
temporaire) et la colonne source_sentiment.

analyses_ia.source_sentiment : « regle » (lexique) ou « modele » (mode d'analyse hybride, avis douteux relu par le modèle). Toutes les
analyses existantes ont été faites par les règles : « regle ».

Revision ID: 038_mdp_a_changer_source
Revises: 037_roles_equipe_direction
"""

from alembic import op

revision = "038_mdp_a_changer_source"
down_revision = "037_roles_equipe_direction"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        "ALTER TABLE utilisateurs ADD COLUMN IF NOT EXISTS doit_changer_mot_de_passe BOOLEAN NOT NULL DEFAULT false"
    )
    op.execute("ALTER TABLE analyses_ia ADD COLUMN IF NOT EXISTS source_sentiment VARCHAR(10) NOT NULL DEFAULT 'regle'")


def downgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE analyses_ia DROP COLUMN IF EXISTS source_sentiment")
    op.execute("ALTER TABLE utilisateurs DROP COLUMN IF EXISTS doit_changer_mot_de_passe")
