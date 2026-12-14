"""Versioned research evaluation runs on fixed public cases."""

from alembic import op

revision = "0030_research_assess"
down_revision = "0029_research_cycles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS admin_research_assessments (
            run_id VARCHAR(36) PRIMARY KEY,
            actor_id VARCHAR(64) NOT NULL,
            version INT NOT NULL DEFAULT 1,
            slot_id INTEGER UNIQUE,
            state VARCHAR(16) NOT NULL,
            submitted_at TIMESTAMP NOT NULL,
            expires_at TIMESTAMP NOT NULL,
            lease_until TIMESTAMP,
            updated_at TIMESTAMP NOT NULL,
            payload TEXT NOT NULL
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_assessment_created ON admin_research_assessments (submitted_at)
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS admin_research_assessments")
