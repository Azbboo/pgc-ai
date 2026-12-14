"""Member strategy experiments and optional personalized ranking."""

from alembic import op

revision = "0021_strategy_workbench"
down_revision = "0020_sector_journal"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_strategy_experiments (
            user_id VARCHAR(64) NOT NULL,
            experiment_id VARCHAR(32) NOT NULL,
            revision BIGINT NOT NULL,
            label VARCHAR(48) NOT NULL,
            archived BOOLEAN NOT NULL DEFAULT FALSE,
            specification TEXT NOT NULL,
            result TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY (user_id, experiment_id, revision)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_screen_preferences (
            user_id VARCHAR(64) NOT NULL,
            revision BIGINT NOT NULL,
            enabled BOOLEAN NOT NULL,
            exclusions TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY (user_id, revision)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_screen_preferences")
    op.execute("DROP TABLE IF EXISTS user_strategy_experiments")
