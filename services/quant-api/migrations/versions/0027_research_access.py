"""History of owner authorization for a server-managed personal research service."""

from alembic import op

revision = "0027_research_access"
down_revision = "0026_market_studies"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_research_access (
            user_id VARCHAR(64) NOT NULL,
            revision INTEGER NOT NULL,
            enabled BOOLEAN NOT NULL,
            service_type VARCHAR(16) NOT NULL,
            route_fingerprint VARCHAR(64),
            recorded_at TIMESTAMP NOT NULL,
            PRIMARY KEY(user_id,revision)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_research_access")
