"""Dual-engine strategy track & multi-horizon evolution columns (ADR-007 Phase 1).

Revision ID: 0011_dual_engine_track
Revises: 0010_research_pool_lifecycle
Create Date: 2026-12-11
"""

from __future__ import annotations

from alembic import op

revision = "0011_dual_engine_track"
down_revision = "0010_research_pool_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE strategy_versions
            ADD COLUMN IF NOT EXISTS strategy_track VARCHAR(16) NOT NULL DEFAULT 'SHORT_TERM';
        ALTER TABLE strategy_evolution_proposals
            ADD COLUMN IF NOT EXISTS strategy_track VARCHAR(16) NOT NULL DEFAULT 'SHORT_TERM';
        ALTER TABLE strategy_evolution_proposals
            ADD COLUMN IF NOT EXISTS eval_horizon VARCHAR(16) NOT NULL DEFAULT 'T1_T3'
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE strategy_evolution_proposals DROP COLUMN IF EXISTS eval_horizon;
        ALTER TABLE strategy_evolution_proposals DROP COLUMN IF EXISTS strategy_track;
        ALTER TABLE strategy_versions DROP COLUMN IF EXISTS strategy_track
        """
    )
