"""Private thesis changes, opt-in research defaults and tracking start time."""

from alembic import op

revision = "0022_thesis_history"
down_revision = "0021_strategy_workbench"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_thesis_versions (
            user_id VARCHAR(64) NOT NULL,
            note_id VARCHAR(36) NOT NULL,
            revision INTEGER NOT NULL CHECK (revision>0),
            state VARCHAR(20) NOT NULL,
            reason TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY(user_id,note_id,revision)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_thesis_dates ON user_thesis_versions(user_id,recorded_at)
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_research_preferences (
            user_id VARCHAR(64) NOT NULL,
            revision INTEGER NOT NULL CHECK (revision>0),
            payload TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY(user_id,revision)
        )
        """
    )
    op.execute(
        """
        ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS tracking_since TIMESTAMP
        """
    )


    op.execute("ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS news_checked_at TIMESTAMP")


def downgrade() -> None:
    op.execute("ALTER TABLE user_research_notes DROP COLUMN IF EXISTS news_checked_at")
    op.execute("ALTER TABLE user_research_notes DROP COLUMN IF EXISTS tracking_since")
    op.execute("DROP TABLE IF EXISTS user_research_preferences")
    op.execute("DROP TABLE IF EXISTS user_thesis_versions")
