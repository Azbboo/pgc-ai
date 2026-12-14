"""Keep the last acknowledged daily observation on each private research note."""

from alembic import op

revision = "0034_research_receipts"
down_revision = "0033_memory_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE user_research_notes ADD COLUMN check_read_count INTEGER DEFAULT 0")


def downgrade() -> None:
    op.drop_column("user_research_notes", "check_read_count")
