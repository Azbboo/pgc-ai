"""Research Pool V3 Buy-Point & Defense Lifecycle columns on user_research_pool.

Revision ID: 0010_research_pool_lifecycle
Revises: 0009_ai_usage_metering
Create Date: 2026-12-10
"""

from __future__ import annotations

from alembic import op

revision = "0010_research_pool_lifecycle"
down_revision = "0009_ai_usage_metering"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS lifecycle_stage VARCHAR(16) NOT NULL DEFAULT 'WATCHING';
        ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS entry_mode VARCHAR(24) NOT NULL DEFAULT 'RIGHT_DIP';
        ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS entry_price DOUBLE PRECISION;
        ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS entry_date DATE;
        ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS tp1_price DOUBLE PRECISION NOT NULL DEFAULT 0.0;
        ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS trailing_stop DOUBLE PRECISION NOT NULL DEFAULT 0.0;
        ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS watch_days INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS exit_reason VARCHAR(128) NOT NULL DEFAULT '';
        ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS stage_updated_at TIMESTAMP
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE user_research_pool DROP COLUMN IF EXISTS stage_updated_at;
        ALTER TABLE user_research_pool DROP COLUMN IF EXISTS exit_reason;
        ALTER TABLE user_research_pool DROP COLUMN IF EXISTS watch_days;
        ALTER TABLE user_research_pool DROP COLUMN IF EXISTS trailing_stop;
        ALTER TABLE user_research_pool DROP COLUMN IF EXISTS tp1_price;
        ALTER TABLE user_research_pool DROP COLUMN IF EXISTS entry_date;
        ALTER TABLE user_research_pool DROP COLUMN IF EXISTS entry_price;
        ALTER TABLE user_research_pool DROP COLUMN IF EXISTS entry_mode;
        ALTER TABLE user_research_pool DROP COLUMN IF EXISTS lifecycle_stage
        """
    )
