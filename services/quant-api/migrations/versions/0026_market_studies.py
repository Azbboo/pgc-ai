"""Per-member immutable cross-market observations and dated reviews."""

from alembic import op

revision = "0026_market_studies"
down_revision = "0025_market_books"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE user_market_studies (
            user_id VARCHAR(128) NOT NULL,
            study_id VARCHAR(32) NOT NULL,
            revision INTEGER NOT NULL CHECK(revision>0),
            us_symbol VARCHAR(16) NOT NULL,
            cn_symbol VARCHAR(12) NOT NULL,
            action VARCHAR(16) NOT NULL,
            payload TEXT NOT NULL,
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY(user_id, study_id, revision)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX idx_market_study_owner ON user_market_studies(user_id, recorded_at)
        """
    )


def downgrade() -> None:
    op.drop_table("user_market_studies")
