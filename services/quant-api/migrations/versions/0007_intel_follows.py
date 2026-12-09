"""User Intel Follows OLTP table (`user_intel_follows`).

Revision ID: 0007_intel_follows
Revises: 0006_lhb_seat_aliases
Create Date: 2026-12-09
"""

from __future__ import annotations

from alembic import op

revision = "0007_intel_follows"
down_revision = "0006_lhb_seat_aliases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_intel_follows (
            follow_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL,
            target_type VARCHAR(16) NOT NULL,
            target_key VARCHAR(128) NOT NULL,
            target_name VARCHAR(128) NOT NULL,
            note VARCHAR(240) NOT NULL DEFAULT '',
            last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE UNIQUE INDEX IF NOT EXISTS ux_user_intel_follows_key
            ON user_intel_follows (user_id, target_type, target_key);
        CREATE INDEX IF NOT EXISTS ix_user_intel_follows_user
            ON user_intel_follows (user_id, target_type, created_at)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS ix_user_intel_follows_user;
        DROP INDEX IF EXISTS ux_user_intel_follows_key;
        DROP TABLE IF EXISTS user_intel_follows
        """
    )
