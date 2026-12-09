"""Notable Trader / KOL Stock Reviews & Scorecard OLTP tables.

Revision ID: 0005_kol_reviews
Revises: 0004_unified_trading_intel_agent
Create Date: 2026-12-09
"""

from __future__ import annotations

from alembic import op

revision = "0005_kol_reviews"
down_revision = "0004_unified_trading_intel_agent"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS kol_authors (
            author_id VARCHAR(36) PRIMARY KEY,
            display_name VARCHAR(64) NOT NULL,
            tier VARCHAR(8) NOT NULL DEFAULT 'A',
            school_tag VARCHAR(48) NOT NULL DEFAULT '',
            platform_handles_json VARCHAR NOT NULL DEFAULT '{}',
            bio VARCHAR(400) NOT NULL DEFAULT '',
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_kol_authors_active_tier
            ON kol_authors (is_active, tier);

        CREATE TABLE IF NOT EXISTS stock_kol_reviews (
            review_id VARCHAR(36) PRIMARY KEY,
            trade_date DATE NOT NULL,
            symbol VARCHAR(32) NOT NULL,
            stock_name VARCHAR(32) NOT NULL DEFAULT '',
            author_id VARCHAR(36),
            author_name VARCHAR(64) NOT NULL,
            author_tier VARCHAR(8) NOT NULL DEFAULT 'B',
            source_platform VARCHAR(32) NOT NULL DEFAULT '',
            source_url VARCHAR(512) NOT NULL DEFAULT '',
            content_hash VARCHAR(64) NOT NULL,
            published_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            stance VARCHAR(16) NOT NULL DEFAULT 'DIVERGE',
            summary_text VARCHAR(600) NOT NULL DEFAULT '',
            key_levels_text VARCHAR(240) NOT NULL DEFAULT '',
            raw_excerpt VARCHAR(1200) NOT NULL DEFAULT '',
            is_ai_simulated BOOLEAN NOT NULL DEFAULT FALSE,
            crosscheck_grade VARCHAR(24) NOT NULL DEFAULT '',
            crosscheck_note VARCHAR(300) NOT NULL DEFAULT '',
            entry_close DOUBLE PRECISION,
            t1_close_pct DOUBLE PRECISION,
            t3_close_pct DOUBLE PRECISION,
            outcome_status VARCHAR(16) NOT NULL DEFAULT 'PENDING',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE UNIQUE INDEX IF NOT EXISTS ux_stock_kol_reviews_content_hash
            ON stock_kol_reviews (content_hash);
        CREATE INDEX IF NOT EXISTS ix_stock_kol_reviews_symbol_date
            ON stock_kol_reviews (symbol, trade_date, published_at);
        CREATE INDEX IF NOT EXISTS ix_stock_kol_reviews_author_outcome
            ON stock_kol_reviews (author_id, outcome_status, trade_date);

        CREATE TABLE IF NOT EXISTS kol_scorecards (
            author_id VARCHAR(36) PRIMARY KEY,
            window_days INTEGER NOT NULL DEFAULT 30,
            total_calls INTEGER NOT NULL DEFAULT 0,
            verified_calls INTEGER NOT NULL DEFAULT 0,
            t1_win_rate DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            t1_avg_pct DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            t3_avg_pct DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            noodle_rate DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            reliability_tag VARCHAR(24) NOT NULL DEFAULT '样本积累中',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS kol_scorecards;
        DROP INDEX IF EXISTS ix_stock_kol_reviews_author_outcome;
        DROP INDEX IF EXISTS ix_stock_kol_reviews_symbol_date;
        DROP INDEX IF EXISTS ux_stock_kol_reviews_content_hash;
        DROP TABLE IF EXISTS stock_kol_reviews;
        DROP INDEX IF EXISTS ix_kol_authors_active_tier;
        DROP TABLE IF EXISTS kol_authors
        """
    )
