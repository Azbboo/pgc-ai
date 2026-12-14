"""Keep simulated option entry evidence separate from review edits. Deduplicate retries."""

from alembic import op

revision = "0036_simulation_receipts"
down_revision = "0035_alert_decisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Prior notes may already have been edited after close. Never infer the old opening thesis.
    op.execute("ALTER TABLE us_option_positions ADD COLUMN IF NOT EXISTS entry_note VARCHAR(512) DEFAULT ''")
    op.execute("UPDATE us_option_positions SET entry_note = '' WHERE entry_note IS NULL")
    op.execute("ALTER TABLE us_option_positions ALTER COLUMN entry_note SET DEFAULT ''")
    op.execute("ALTER TABLE us_option_positions ALTER COLUMN entry_note SET NOT NULL")
    op.execute("""CREATE TABLE IF NOT EXISTS user_us_position_receipts (
        user_id VARCHAR(64) NOT NULL,
        request_id VARCHAR(32) NOT NULL,
        digest VARCHAR(64) NOT NULL,
        position_ids TEXT NOT NULL,
        created_at TIMESTAMP NOT NULL,
        PRIMARY KEY (user_id, request_id)
    )""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_us_position_receipts")
    op.execute("ALTER TABLE us_option_positions DROP COLUMN IF EXISTS entry_note")
