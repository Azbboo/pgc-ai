"""Source timestamps, personal discovery receipts and versioned workspace choices."""

from alembic import op

revision = "0019_discovery_workspace"
down_revision = "0018_personal_alerts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS intel_release_times (
            item_id VARCHAR(64) NOT NULL,
            content_hash VARCHAR(64) NOT NULL,
            released_at TIMESTAMP NOT NULL,
            first_seen TIMESTAMP NOT NULL,
            PRIMARY KEY (item_id, content_hash)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_discovery_decisions (
            user_id VARCHAR(64) NOT NULL,
            market VARCHAR(8) NOT NULL,
            event_id VARCHAR(32) NOT NULL,
            revision BIGINT NOT NULL,
            choice VARCHAR(16) NOT NULL,
            comment_text TEXT NOT NULL,
            snapshot TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY (user_id, market, event_id, revision)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_discovery_decisions ON user_discovery_decisions(user_id, market, recorded_at)
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_workspace_profiles (
            user_id VARCHAR(64) NOT NULL,
            market VARCHAR(8) NOT NULL,
            profile_id VARCHAR(32) NOT NULL,
            revision BIGINT NOT NULL,
            payload TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY (user_id, market, profile_id, revision)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_workspace_profiles")
    op.execute("DROP TABLE IF EXISTS user_discovery_decisions")
    op.execute("DROP TABLE IF EXISTS intel_release_times")
