"""Immutable quality reports and tracked exceptions."""

from alembic import op

revision = "0028_data_quality"
down_revision = "0027_research_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS admin_quality_runs (
            run_id VARCHAR(36) PRIMARY KEY,
            actor_id VARCHAR(36) NOT NULL,
            captured_at TIMESTAMP NOT NULL,
            payload TEXT NOT NULL
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_admin_quality_runs_time ON admin_quality_runs (captured_at)
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS admin_quality_cases (
            case_id VARCHAR(36) PRIMARY KEY,
            check_key VARCHAR(64) NOT NULL,
            first_run VARCHAR(36) NOT NULL REFERENCES admin_quality_runs(run_id),
            last_run VARCHAR(36) NOT NULL REFERENCES admin_quality_runs(run_id),
            opened_by VARCHAR(36) NOT NULL,
            opened_at TIMESTAMP NOT NULL,
            reviewed_at TIMESTAMP,
            reviewed_by VARCHAR(36),
            revision INTEGER NOT NULL DEFAULT 1,
            state VARCHAR(16) NOT NULL,
            active_key VARCHAR(64) UNIQUE
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS admin_quality_cases")
    op.execute("DROP TABLE IF EXISTS admin_quality_runs")
