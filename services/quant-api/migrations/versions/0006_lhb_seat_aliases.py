"""Dragon-Tiger List Hot-Money Seat Aliases OLTP table (`lhb_seat_aliases`).

Revision ID: 0006_lhb_seat_aliases
Revises: 0005_kol_reviews
Create Date: 2026-12-09
"""

from __future__ import annotations

from alembic import op

revision = "0006_lhb_seat_aliases"
down_revision = "0005_kol_reviews"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS lhb_seat_aliases (
            alias_id VARCHAR(36) PRIMARY KEY,
            seat_pattern VARCHAR(128) NOT NULL,
            normalized_pattern VARCHAR(128) NOT NULL,
            trader_name VARCHAR(64) NOT NULL,
            tier VARCHAR(8) NOT NULL DEFAULT 'A',
            style_tag VARCHAR(48) NOT NULL DEFAULT '',
            min_wan DOUBLE PRECISION NOT NULL DEFAULT 1000.0,
            typical_wan DOUBLE PRECISION NOT NULL DEFAULT 2500.0,
            shared_branch_risk BOOLEAN NOT NULL DEFAULT FALSE,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            source VARCHAR(16) NOT NULL DEFAULT 'BUILTIN',
            note VARCHAR(300) NOT NULL DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE UNIQUE INDEX IF NOT EXISTS ux_lhb_seat_aliases_norm
            ON lhb_seat_aliases (normalized_pattern);
        CREATE INDEX IF NOT EXISTS ix_lhb_seat_aliases_trader
            ON lhb_seat_aliases (trader_name, is_active)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS ix_lhb_seat_aliases_trader;
        DROP INDEX IF EXISTS ux_lhb_seat_aliases_norm;
        DROP TABLE IF EXISTS lhb_seat_aliases
        """
    )
