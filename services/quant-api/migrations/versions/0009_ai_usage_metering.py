"""AI Usage Token, Credits & CNY Cost Metering columns on ai_usage_events.

Revision ID: 0009_ai_usage_metering
Revises: 0008_unified_auction_calib
Create Date: 2026-12-09
"""

from __future__ import annotations

from alembic import op

revision = "0009_ai_usage_metering"
down_revision = "0008_unified_auction_calib"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE ai_usage_events ADD COLUMN IF NOT EXISTS prompt_tokens INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE ai_usage_events ADD COLUMN IF NOT EXISTS completion_tokens INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE ai_usage_events ADD COLUMN IF NOT EXISTS total_tokens INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE ai_usage_events ADD COLUMN IF NOT EXISTS credits_charged INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE ai_usage_events ADD COLUMN IF NOT EXISTS est_cost_cny DOUBLE PRECISION NOT NULL DEFAULT 0.0
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE ai_usage_events DROP COLUMN IF EXISTS est_cost_cny;
        ALTER TABLE ai_usage_events DROP COLUMN IF EXISTS credits_charged;
        ALTER TABLE ai_usage_events DROP COLUMN IF EXISTS total_tokens;
        ALTER TABLE ai_usage_events DROP COLUMN IF EXISTS completion_tokens;
        ALTER TABLE ai_usage_events DROP COLUMN IF EXISTS prompt_tokens
        """
    )
