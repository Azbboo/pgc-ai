"""Unified Call-Auction Candidates, AI Score Traces, Outcomes & Calibration OLTP tables.

Revision ID: 0008_unified_auction_and_calibration
Revises: 0007_intel_follows
Create Date: 2026-12-09
"""

from __future__ import annotations

from alembic import op

revision = "0008_unified_auction_and_calibration"
down_revision = "0007_intel_follows"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS auction_candidates_daily (
            candidate_id VARCHAR(64) PRIMARY KEY,
            trade_date DATE NOT NULL,
            symbol VARCHAR(32) NOT NULL,
            name VARCHAR(64) NOT NULL DEFAULT '',
            strategy_tags_json VARCHAR NOT NULL DEFAULT '[]',
            hunter_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            hunter_grade VARCHAR(8) NOT NULL DEFAULT 'B',
            sector_name VARCHAR(128) NOT NULL DEFAULT '',
            sector_score INTEGER NOT NULL DEFAULT 10,
            peer_rank INTEGER NOT NULL DEFAULT 99,
            seal_state VARCHAR(16) NOT NULL DEFAULT 'none',
            chg_risk_flag BOOLEAN NOT NULL DEFAULT FALSE,
            gate_passed BOOLEAN NOT NULL DEFAULT TRUE,
            veto_reasons_json VARCHAR NOT NULL DEFAULT '[]',
            dual_ai_prob DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            dual_ai_raw DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            pro_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            k3_risk DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            dual_veto BOOLEAN NOT NULL DEFAULT FALSE,
            verdict_tier VARCHAR(24) NOT NULL DEFAULT 'CORE_MEAT',
            is_frozen BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE UNIQUE INDEX IF NOT EXISTS ux_auction_candidates_date_sym
            ON auction_candidates_daily (trade_date, symbol);
        CREATE INDEX IF NOT EXISTS ix_auction_candidates_rank
            ON auction_candidates_daily (trade_date, gate_passed, dual_ai_prob);

        CREATE TABLE IF NOT EXISTS auction_ai_score_traces (
            trace_id VARCHAR(64) PRIMARY KEY,
            trade_date DATE NOT NULL,
            symbol VARCHAR(32) NOT NULL,
            briefs_json VARCHAR NOT NULL DEFAULT '{}',
            market_ctx_json VARCHAR NOT NULL DEFAULT '{}',
            fewshot_ids_json VARCHAR NOT NULL DEFAULT '[]',
            pro_samples_json VARCHAR NOT NULL DEFAULT '[]',
            k3_samples_json VARCHAR NOT NULL DEFAULT '[]',
            pro_median DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            k3_median DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            band_adjust DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            ai_raw DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            ai_prob DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            model_routing_json VARCHAR NOT NULL DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_auction_traces_date_sym
            ON auction_ai_score_traces (trade_date, symbol);

        CREATE TABLE IF NOT EXISTS auction_ai_outcomes (
            outcome_id VARCHAR(64) PRIMARY KEY,
            trade_date DATE NOT NULL,
            symbol VARCHAR(32) NOT NULL,
            entry_strategy VARCHAR(32) NOT NULL DEFAULT 'auction_hunter',
            ai_prob DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            hunter_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            sector_score INTEGER NOT NULL DEFAULT 10,
            t0_o2c_pct DOUBLE PRECISION,
            t1_open_pct DOUBLE PRECISION,
            t1_high_pct DOUBLE PRECISION,
            t1_close_pct DOUBLE PRECISION,
            is_t0_zt BOOLEAN NOT NULL DEFAULT FALSE,
            is_big_meat BOOLEAN NOT NULL DEFAULT FALSE,
            feature_vector_json VARCHAR NOT NULL DEFAULT '{}',
            audited_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE UNIQUE INDEX IF NOT EXISTS ux_auction_outcomes_date_sym
            ON auction_ai_outcomes (trade_date, symbol);
        CREATE INDEX IF NOT EXISTS ix_auction_outcomes_meat
            ON auction_ai_outcomes (trade_date, is_big_meat);

        CREATE TABLE IF NOT EXISTS auction_calibration_bands (
            calib_id VARCHAR(64) PRIMARY KEY,
            as_of_date DATE NOT NULL,
            band_key VARCHAR(24) NOT NULL,
            sample_count INTEGER NOT NULL DEFAULT 0,
            empirical_win_rate DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            band_adjust DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            dynamic_factor_weights_json VARCHAR NOT NULL DEFAULT '{}',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE UNIQUE INDEX IF NOT EXISTS ux_auction_calib_date_band
            ON auction_calibration_bands (as_of_date, band_key)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS ux_auction_calib_date_band;
        DROP TABLE IF EXISTS auction_calibration_bands;
        DROP INDEX IF EXISTS ix_auction_outcomes_meat;
        DROP INDEX IF EXISTS ux_auction_outcomes_date_sym;
        DROP TABLE IF EXISTS auction_ai_outcomes;
        DROP INDEX IF EXISTS ix_auction_traces_date_sym;
        DROP TABLE IF EXISTS auction_ai_score_traces;
        DROP INDEX IF EXISTS ix_auction_candidates_rank;
        DROP INDEX IF EXISTS ux_auction_candidates_date_sym;
        DROP TABLE IF EXISTS auction_candidates_daily
        """
    )
