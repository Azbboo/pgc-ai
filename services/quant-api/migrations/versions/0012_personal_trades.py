"""Private A-share transaction journal separate from research logs."""

from __future__ import annotations

from alembic import op

revision = "0012_personal_trades"
down_revision = "0011_dual_engine_track"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_trade_journal (
            user_id VARCHAR(64) NOT NULL,
            account VARCHAR(12) NOT NULL CHECK (account IN ('actual','paper')),
            seq BIGINT NOT NULL,
            payload TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, account, seq)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_trade_journal")
