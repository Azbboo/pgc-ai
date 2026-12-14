"""Record explicit, owner-scoped authorization for postmarket destinations."""

from alembic import op

revision = "0032_advisor_consent"
down_revision = "0031_book_revision"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS user_advisor_profile_versions (
            user_id VARCHAR(64) NOT NULL, revision INTEGER NOT NULL,
            payload TEXT NOT NULL, recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY(user_id,revision)
        )
    """)
    op.execute("ALTER TABLE user_trading_profiles ALTER COLUMN auto_sync_enabled SET DEFAULT FALSE")


def downgrade() -> None:
    op.execute("ALTER TABLE user_trading_profiles ALTER COLUMN auto_sync_enabled SET DEFAULT TRUE")
    op.execute("DROP TABLE IF EXISTS user_advisor_profile_versions")
