"""Store explicit plan outcomes without personal prompts, account details or amounts."""

from alembic import op

revision = "0029_research_cycles"
down_revision = "0028_data_quality"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS admin_metric_exclusions (
            user_id VARCHAR(64) PRIMARY KEY,
            changed_by VARCHAR(64) NOT NULL,
            recorded_at TIMESTAMP NOT NULL
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_plan_measures (
            user_id VARCHAR(64) NOT NULL,
            plan_id VARCHAR(32) NOT NULL,
            revision INTEGER NOT NULL,
            generation INTEGER NOT NULL,
            scenario INTEGER,
            discovered_at TIMESTAMP,
            confirmed_at TIMESTAMP NOT NULL,
            tracked_at TIMESTAMP,
            recorded_at TIMESTAMP NOT NULL,
            conclusive BOOLEAN,
            observed VARCHAR(12),
            alert_field VARCHAR(12),
            alert_result VARCHAR(12),
            PRIMARY KEY(user_id, plan_id, revision)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_plan_measures_period ON user_plan_measures(recorded_at,user_id)
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_plan_measures")
    op.execute("DROP TABLE IF EXISTS admin_metric_exclusions")
