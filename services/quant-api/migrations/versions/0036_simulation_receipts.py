"""Keep simulated option entry evidence separate from review edits. Deduplicate retries."""

from alembic import op

revision = "0036_simulation_receipts"
down_revision = "0035_alert_decisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Prior notes may already have been edited after close. Never infer the old opening thesis.
    op.execute("ALTER TABLE us_option_positions ADD COLUMN entry_note VARCHAR(512) NOT NULL DEFAULT ''")
    op.execute("""CREATE TABLE user_us_position_receipts (
        user_id VARCHAR(64) NOT NULL,
        request_id VARCHAR(32) NOT NULL,
        digest VARCHAR(64) NOT NULL,
        position_ids TEXT NOT NULL,
        created_at TIMESTAMP NOT NULL,
        PRIMARY KEY (user_id, request_id)
    )""")


def downgrade() -> None:
    op.drop_table("user_us_position_receipts")
    op.drop_column("us_option_positions", "entry_note")
