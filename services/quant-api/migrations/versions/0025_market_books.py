"""Versioned member books, dated currency references and separate US execution records."""

from alembic import op

revision = "0025_market_books"
down_revision = "0024_research_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_capital_events (
            user_id VARCHAR(64) NOT NULL,
            revision BIGINT NOT NULL CHECK (revision > 0),
            payload TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, revision)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_us_journal (
            user_id VARCHAR(64) NOT NULL,
            book_id VARCHAR(32) NOT NULL,
            seq BIGINT NOT NULL CHECK (seq > 0),
            payload TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, book_id, seq)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_us_journal")
    op.execute("DROP TABLE IF EXISTS user_capital_events")
