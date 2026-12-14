"""Order personal plan edits by commit revision across windows and time zones."""

from alembic import op

revision = "0031_book_revision"
down_revision = "0030_research_assess"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE user_risk_book ADD COLUMN revision BIGINT DEFAULT 0")
    op.execute("ALTER TABLE user_risk_book ALTER COLUMN revision SET NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE user_risk_book DROP COLUMN revision")
