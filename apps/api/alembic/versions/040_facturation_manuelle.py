"""Facturation manuelle (pilote) : paiements enregistrés par l'administrateur, échéance du forfait.

- paiements_manuels : un paiement reçu hors ligne (montant en FCFA, moyen, référence, période couverte).
- organisations.forfait_paye_jusqu_au : dernier jour couvert (NULL pour toutes les organisations existantes : aucune n'expire).
- organisations.dernier_rappel_echeance : dernier rappel envoyé (« j15 », « j3 », « expire »), pour ne pas le répéter.
- changements_plan.source accepte deux nouvelles valeurs : « paiement_manuel » et « echeance » (retour au Gratuit).

Idempotente (IF NOT EXISTS). DOWNGRADE : retire la table et les deux colonnes (l'historique des paiements est perdu ; à exporter
avant si besoin).

Revision ID: 040_facturation_manuelle
Revises: 039_synthese_hebdo
"""

from alembic import op

revision = "040_facturation_manuelle"
down_revision = "039_synthese_hebdo"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE organisations ADD COLUMN IF NOT EXISTS forfait_paye_jusqu_au DATE")
    op.execute("ALTER TABLE organisations ADD COLUMN IF NOT EXISTS dernier_rappel_echeance VARCHAR(10)")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS paiements_manuels (
            id UUID PRIMARY KEY,
            organisation_id UUID NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
            plan_id UUID NOT NULL REFERENCES plans(id),
            montant_fcfa INTEGER NOT NULL,
            moyen VARCHAR(20) NOT NULL,
            reference VARCHAR(100),
            periode_debut DATE NOT NULL,
            periode_fin DATE NOT NULL,
            note TEXT,
            saisi_par_id UUID REFERENCES utilisateurs(id) ON DELETE SET NULL,
            cree_le TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_paiement_montant_positif CHECK (montant_fcfa > 0),
            CONSTRAINT ck_paiement_periode CHECK (periode_fin > periode_debut)
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_paiements_manuels_organisation_id ON paiements_manuels (organisation_id)")
    op.execute("ALTER TABLE changements_plan DROP CONSTRAINT IF EXISTS ck_changements_plan_source")
    op.execute(
        "ALTER TABLE changements_plan ADD CONSTRAINT ck_changements_plan_source "
        "CHECK (source IN ('stripe', 'admin_override', 'auto_downgrade', 'paiement_manuel', 'echeance'))"
    )


def downgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    # Les changements déjà tracés avec les nouvelles sources restent, rangés sous « admin_override » (l'ancienne contrainte).
    op.execute("ALTER TABLE changements_plan DROP CONSTRAINT IF EXISTS ck_changements_plan_source")
    op.execute("UPDATE changements_plan SET source = 'admin_override' WHERE source IN ('paiement_manuel', 'echeance')")
    op.execute(
        "ALTER TABLE changements_plan ADD CONSTRAINT ck_changements_plan_source "
        "CHECK (source IN ('stripe', 'admin_override', 'auto_downgrade'))"
    )
    op.execute("DROP TABLE IF EXISTS paiements_manuels")
    op.execute("ALTER TABLE organisations DROP COLUMN IF EXISTS dernier_rappel_echeance")
    op.execute("ALTER TABLE organisations DROP COLUMN IF EXISTS forfait_paye_jusqu_au")
