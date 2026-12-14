"""Private research notes, revocable circle summaries and snapshot checks."""

from __future__ import annotations

from alembic import op

revision = "0014_research_notes"
down_revision = "0013_membership_resume"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_research_notes (
            note_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(64) NOT NULL,
            symbol VARCHAR(12) NOT NULL,
            title VARCHAR(80) NOT NULL,
            thesis TEXT NOT NULL,
            counter_evidence TEXT NOT NULL,
            evidence TEXT NOT NULL,
            deadline DATE,
            created_at TIMESTAMP NOT NULL,
            share_id VARCHAR(36) UNIQUE,
            share_title VARCHAR(80),
            share_summary VARCHAR(300),
            shared_at TIMESTAMP,
            tracking BOOLEAN,
            track_date DATE,
            track_status VARCHAR(16),
            track_evidence TEXT
        );
        """
    )
    op.create_index("ix_research_notes_owner", "user_research_notes", ["user_id", "created_at"], if_not_exists=True)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS user_research_notes")
