"""Mode Équipe : écoute anonyme des employés (tables séparées des avis clients).

Crée six tables, toutes NOUVELLES : aucune table existante n'est modifiée, aucun indicateur du mode Client n'est touché.
 - equipe_unites : unités d'écoute (direction, zone, plateau, région), avec un code public pour l'affiche QR ;
 - equipe_unite_agences : rattachement d'une unité aux agences de la même zone (croisement employés × clients) ;
 - equipe_reponses : réponses au baromètre, SANS heure, IP, identifiant ni lien vers une autre table que l'unité ;
 - equipe_idees : boîte à idées permanente (texte déjà masqué, semaine seulement) ;
 - equipe_actions : plan d'action ;
 - equipe_retours : retours publiés aux employés (« Vous avez dit, nous faisons »).

YAM ne lit aucune de ces tables (apps/agent/app/models/readonly.py inchangé).
Idempotente (IF NOT EXISTS). DOWNGRADE : supprime les six tables et leurs données.

Revision ID: 036_mode_equipe
Revises: 035_demande_contact_effacement
"""

from alembic import op

revision = "036_mode_equipe"
down_revision = "035_demande_contact_effacement"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS equipe_unites (
            id UUID PRIMARY KEY,
            organisation_id UUID NOT NULL REFERENCES organisations (id) ON DELETE CASCADE,
            parent_id UUID REFERENCES equipe_unites (id) ON DELETE CASCADE,
            nom VARCHAR(150) NOT NULL,
            groupe VARCHAR(60) NOT NULL,
            metier VARCHAR(30) NOT NULL DEFAULT 'premiere_ligne',
            effectif INTEGER NOT NULL DEFAULT 0,
            ordre INTEGER NOT NULL DEFAULT 0,
            code VARCHAR(40) NOT NULL,
            date_creation TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            CONSTRAINT ck_equipe_unites_effectif CHECK (effectif >= 0),
            CONSTRAINT uq_equipe_unites_code UNIQUE (code)
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_equipe_unites_organisation_id ON equipe_unites (organisation_id)")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS equipe_unite_agences (
            unite_id UUID NOT NULL REFERENCES equipe_unites (id) ON DELETE CASCADE,
            agence_id UUID NOT NULL REFERENCES agences (id) ON DELETE CASCADE,
            PRIMARY KEY (unite_id, agence_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS equipe_reponses (
            id UUID PRIMARY KEY,
            unite_id UUID NOT NULL REFERENCES equipe_unites (id) ON DELETE CASCADE,
            semaine DATE NOT NULL,
            metier VARCHAR(30) NOT NULL,
            q1 SMALLINT NOT NULL, q2 SMALLINT NOT NULL, q3 SMALLINT NOT NULL,
            q4 SMALLINT NOT NULL, q5 SMALLINT NOT NULL, q6 SMALLINT NOT NULL,
            enps SMALLINT,
            commentaire TEXT,
            theme_commentaire VARCHAR(60),
            CONSTRAINT ck_equipe_reponses_q1 CHECK (q1 BETWEEN 1 AND 5),
            CONSTRAINT ck_equipe_reponses_q2 CHECK (q2 BETWEEN 1 AND 5),
            CONSTRAINT ck_equipe_reponses_q3 CHECK (q3 BETWEEN 1 AND 5),
            CONSTRAINT ck_equipe_reponses_q4 CHECK (q4 BETWEEN 1 AND 5),
            CONSTRAINT ck_equipe_reponses_q5 CHECK (q5 BETWEEN 1 AND 5),
            CONSTRAINT ck_equipe_reponses_q6 CHECK (q6 BETWEEN 1 AND 5),
            CONSTRAINT ck_equipe_reponses_enps CHECK (enps IS NULL OR (enps >= 0 AND enps <= 10))
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_equipe_reponses_unite_id ON equipe_reponses (unite_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_equipe_reponses_semaine ON equipe_reponses (semaine)")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS equipe_idees (
            id UUID PRIMARY KEY,
            unite_id UUID NOT NULL REFERENCES equipe_unites (id) ON DELETE CASCADE,
            semaine DATE NOT NULL,
            theme VARCHAR(60) NOT NULL,
            texte TEXT NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_equipe_idees_unite_id ON equipe_idees (unite_id)")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS equipe_actions (
            id UUID PRIMARY KEY,
            organisation_id UUID NOT NULL REFERENCES organisations (id) ON DELETE CASCADE,
            titre VARCHAR(200) NOT NULL,
            origine VARCHAR(300) NOT NULL,
            responsable VARCHAR(120) NOT NULL,
            echeance DATE,
            statut VARCHAR(20) NOT NULL DEFAULT 'a_faire',
            date_creation TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            CONSTRAINT ck_equipe_actions_statut CHECK (statut IN ('a_faire', 'en_cours', 'fait'))
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_equipe_actions_organisation_id ON equipe_actions (organisation_id)")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS equipe_retours (
            id UUID PRIMARY KEY,
            organisation_id UUID NOT NULL REFERENCES organisations (id) ON DELETE CASCADE,
            vous_avez_dit VARCHAR(300) NOT NULL,
            nous_faisons VARCHAR(300) NOT NULL,
            etat VARCHAR(80) NOT NULL DEFAULT 'En cours',
            ordre INTEGER NOT NULL DEFAULT 0,
            date_publication TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_equipe_retours_organisation_id ON equipe_retours (organisation_id)")


def downgrade():
    for table in ("equipe_retours", "equipe_actions", "equipe_idees", "equipe_reponses", "equipe_unite_agences", "equipe_unites"):
        op.execute(f"DROP TABLE IF EXISTS {table}")
