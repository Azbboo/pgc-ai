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
        op.execute(f"ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS {column} {field}")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_research_notes_direct_share "
        "ON user_research_notes (direct_share_id) WHERE direct_share_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_research_notes_direct_share")
    for column in reversed(_COLUMNS):
        op.execute(f"ALTER TABLE user_research_notes DROP COLUMN IF EXISTS {column}")
