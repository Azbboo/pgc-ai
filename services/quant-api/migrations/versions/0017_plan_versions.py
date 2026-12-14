"""Store confirmed plan versions and reviews without rewriting the original."""

from alembic import op

revision = "0017_plan_versions"
down_revision = "0016_research_sharing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_plan_versions (
            user_id VARCHAR(64) NOT NULL,
            plan_id VARCHAR(32) NOT NULL,
            revision BIGINT NOT NULL,
            symbol VARCHAR(16) NOT NULL,
            action VARCHAR(16) NOT NULL,
            payload TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY (user_id, plan_id, revision)
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_plan_versions")
