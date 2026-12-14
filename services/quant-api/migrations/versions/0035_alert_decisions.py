"""Preserve member actions on the observed version of an alert."""

from alembic import op

revision = "0035_alert_decisions"
down_revision = "0034_research_receipts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE IF NOT EXISTS user_alert_actions (
        user_id VARCHAR(64) NOT NULL,
        market VARCHAR(8) NOT NULL,
        action_id VARCHAR(32) NOT NULL,
        event_id VARCHAR(32) NOT NULL,
        symbol VARCHAR(32) NOT NULL,
        action VARCHAR(12) NOT NULL,
        observed_at TIMESTAMP NOT NULL,
        hits INTEGER NOT NULL,
        payload TEXT NOT NULL,
        snooze_until TIMESTAMP,
        recorded_at TIMESTAMP NOT NULL,
        PRIMARY KEY (user_id, market, action_id)
    )""")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_alert_actions_symbol ON user_alert_actions (user_id, market, symbol, recorded_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_alert_actions")
