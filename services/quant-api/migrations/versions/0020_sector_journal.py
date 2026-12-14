"""Immutable personal reviews of sector decisions."""

from alembic import op

revision = "0020_sector_journal"
down_revision = "0019_discovery_workspace"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_sector_reviews (
            user_id VARCHAR(64) NOT NULL,
            trade_date DATE NOT NULL,
            level VARCHAR(16) NOT NULL,
            sector_code VARCHAR(96) NOT NULL,
            revision INTEGER NOT NULL,
            outcome VARCHAR(24) NOT NULL,
            reason VARCHAR(24) NOT NULL,
            note TEXT NOT NULL,
            snapshot TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY (user_id, trade_date, level, sector_code, revision)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_sector_reviews")
