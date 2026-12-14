"""Keep explicitly addressed summaries invisible to older circle-only readers."""

from alembic import op

revision = "0016_research_sharing"
down_revision = "0015_research_tracking"
branch_labels = None
depends_on = None

_COLUMNS = {
    "direct_share_id": "VARCHAR(36)",
    "direct_title": "VARCHAR(80)",
    "direct_summary": "VARCHAR(300)",
    "direct_at": "TIMESTAMP",
    "direct_members": "VARCHAR[]",
    "direct_handles": "VARCHAR[]",
    "share_archive": "TEXT",
}


def upgrade() -> None:
    for column, field in _COLUMNS.items():
        op.execute(f"ALTER TABLE user_research_notes ADD COLUMN {column} {field}")


def downgrade() -> None:
    for column in reversed(_COLUMNS):
        op.execute(f"ALTER TABLE user_research_notes DROP COLUMN {column}")
