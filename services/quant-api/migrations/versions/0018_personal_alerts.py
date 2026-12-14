"""Keep member alert preferences and market-specific notification history."""

from alembic import op

revision = "0018_personal_alerts"
down_revision = "0017_plan_versions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_alert_preferences (
            user_id VARCHAR(64) NOT NULL,
            market VARCHAR(8) NOT NULL,
            revision BIGINT NOT NULL,
            payload TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY (user_id, market, revision)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_alert_history (
            user_id VARCHAR(64) NOT NULL,
            market VARCHAR(8) NOT NULL,
            event_id VARCHAR(32) NOT NULL,
            fingerprint VARCHAR(32) NOT NULL,
            symbol VARCHAR(32) NOT NULL,
            priority SMALLINT NOT NULL,
            payload TEXT NOT NULL,
            first_at TIMESTAMP NOT NULL,
            last_at TIMESTAMP NOT NULL,
            hits INTEGER NOT NULL DEFAULT 1,
            read_at TIMESTAMP,
            snooze_until TIMESTAMP,
            feedback VARCHAR(12),
            PRIMARY KEY (user_id, market, event_id)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_alert_recent ON user_alert_history (user_id, market, last_at)
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_alert_source ON user_alert_history (user_id, market, fingerprint)
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_alert_source")
    op.execute("DROP INDEX IF EXISTS ix_alert_recent")
    op.execute("DROP TABLE IF EXISTS user_alert_history")
    op.execute("DROP TABLE IF EXISTS user_alert_preferences")
