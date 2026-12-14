"""Keep remaining membership durations across upgrades."""

from __future__ import annotations

from alembic import op

revision = "0013_membership_resume"
down_revision = "0012_personal_trades"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE user_memberships ADD COLUMN IF NOT EXISTS resume_json TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE user_memberships DROP COLUMN IF EXISTS resume_json")
