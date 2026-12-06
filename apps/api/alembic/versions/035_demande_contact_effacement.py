"""Purge des coordonnées : date d'effacement des coordonnées d'une demande de contact (`coordonnees_effacees_le`).

Le formulaire promet au client : « [mon numéro] sera conservé N mois ». À l'échéance, la purge (app/services/purge_coordonnees.py)
efface le nom, le téléphone et l'e-mail de la demande, et inscrit ici QUAND elle l'a fait : preuve, demande par demande, que la
promesse a été tenue, et garantie qu'une demande n'est traitée qu'une fois.

- `coordonnees_effacees_le` : colonne NULLABLE, sans valeur par défaut et SANS remplissage des lignes existantes (NULL = coordonnées
  jamais effacées) ;
- index PARTIEL `ix_demandes_contact_a_purger (date_demande) WHERE coordonnees_effacees_le IS NULL AND (nom, telephone ou email
  renseigné)` : ne couvre que les demandes encore identifiantes, celles que la purge examine chaque nuit ; il reste petit.

YAM lit `demandes_contact` (apps/agent/app/models/readonly.py) : la colonne est ADDITIVE et YAM ne la déclare pas, il continue de
fonctionner sans changement (SQLAlchemy ne lit que les colonnes déclarées).

Verrous : ajouter une colonne nullable sans défaut ne réécrit pas la table (PostgreSQL 11 et plus). La création de l'index (non
concurrente : alembic/env.py exécute la migration dans une transaction) bloque brièvement les écritures sur demandes_contact ; la
table est petite. `SET LOCAL lock_timeout` : sans verrou en 5 s, la migration ÉCHOUE (et le déploiement avec elle, l'ancienne version
reste en ligne) au lieu de mettre le trafic en file d'attente.
Idempotente (IF NOT EXISTS) : peut s'exécuter deux fois sans erreur. Additive : le code antérieur ignore la colonne.

DOWNGRADE : supprime l'index puis la colonne. Les DATES d'effacement sont perdues ; les coordonnées déjà effacées, elles, le restent
(rien ne peut les restaurer). Aucun refus.

Revision ID: 035_demande_contact_effacement
Revises: 034_alerte_episodes
"""

from alembic import op

revision = "035_demande_contact_effacement"
down_revision = "034_alerte_episodes"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE demandes_contact ADD COLUMN IF NOT EXISTS coordonnees_effacees_le TIMESTAMP WITH TIME ZONE")
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_demandes_contact_a_purger ON demandes_contact (date_demande)
        WHERE coordonnees_effacees_le IS NULL AND (nom IS NOT NULL OR telephone IS NOT NULL OR email IS NOT NULL)
        """
    )


def downgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("DROP INDEX IF EXISTS ix_demandes_contact_a_purger")
    op.execute("ALTER TABLE demandes_contact DROP COLUMN IF EXISTS coordonnees_effacees_le")
