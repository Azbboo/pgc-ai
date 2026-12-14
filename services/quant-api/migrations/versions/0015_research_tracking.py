"""Isolate research horizons and preserve a note's dated closing observations."""

from alembic import op

revision = "0015_research_tracking"
down_revision = "0014_research_notes"
branch_labels = None
depends_on = None

_COLUMNS = {
    "horizon": "VARCHAR(12) DEFAULT 'general'",
    "check_history": "TEXT",
    "check_count": "INTEGER DEFAULT 0",
    "check_day": "DATE",
    "checked_at": "TIMESTAMP",
    "check_issue": "VARCHAR(24)",
    "track_generation": "INTEGER DEFAULT 0",
}


def upgrade() -> None:
    for column, field in _COLUMNS.items():
        op.execute(f"ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS {column} {field}")


def downgrade() -> None:
    for column in reversed(_COLUMNS):
        op.execute(f"ALTER TABLE user_research_notes DROP COLUMN IF EXISTS {column}")
