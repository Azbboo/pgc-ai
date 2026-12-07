"""Unified Intelligence Collection, Stock-Picking Funnel & Trading Agent OLTP tables.

Consolidates ADR-004 (3-layer intel collection, hybrid funnel, atlas/theme/watch/review linkage,
S-grade silent auto-sync) and ADR-005 (5-persona arbitration, ReAct tool-calling, 4-node daily
briefs, HITL proposals, T+1/T+3 decision ledger, anti-drift episodic memories).

Revision ID: 0004_unified_trading_intel_agent
Revises: 0003_user_admin_membership_audit
Create Date: 2026-12-03
"""

from __future__ import annotations

from alembic import op

revision = "0004_unified_trading_intel_agent"
down_revision = "0003_user_admin_membership_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Backward-compatible extensions on existing user_watchlists & user_battle_plan_meta
    op.execute(
        """
        ALTER TABLE user_watchlists ADD COLUMN IF NOT EXISTS origin_type VARCHAR(16) NOT NULL DEFAULT 'MANUAL';
        ALTER TABLE user_watchlists ADD COLUMN IF NOT EXISTS agent_pick_id VARCHAR(36);
        ALTER TABLE user_watchlists ADD COLUMN IF NOT EXISTS added_trade_date DATE;
        CREATE INDEX IF NOT EXISTS ix_user_watchlists_origin ON user_watchlists (user_id, origin_type, group_name)
        """
    )

    op.execute(
        """
        ALTER TABLE user_battle_plan_meta ADD COLUMN IF NOT EXISTS origin_type VARCHAR(16) NOT NULL DEFAULT 'MANUAL';
        ALTER TABLE user_battle_plan_meta ADD COLUMN IF NOT EXISTS agent_run_id VARCHAR(36);
        ALTER TABLE user_battle_plan_meta ADD COLUMN IF NOT EXISTS agent_pick_id VARCHAR(36);
        CREATE INDEX IF NOT EXISTS ix_battle_plan_meta_origin ON user_battle_plan_meta (user_id, origin_type, plan_status)
        """
    )

    # 2. Multi-source intelligence archive, catalysts & hybrid funnel picks (ADR-004)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS intel_raw_items (
            item_id VARCHAR(64) PRIMARY KEY,
            market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
            trade_date DATE NOT NULL,
            source_tier VARCHAR(16) NOT NULL DEFAULT 'PUBLIC_FEED',
            source_name VARCHAR(32) NOT NULL DEFAULT '',
            category VARCHAR(24) NOT NULL DEFAULT 'FLASH',
            title VARCHAR(256) NOT NULL,
            summary VARCHAR(1500) NOT NULL DEFAULT '',
            url VARCHAR(512) NOT NULL DEFAULT '',
            content_hash VARCHAR(64) NOT NULL,
            published_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            symbols_json VARCHAR NOT NULL DEFAULT '[]',
            themes_json VARCHAR NOT NULL DEFAULT '[]',
            atlas_tracks_json VARCHAR NOT NULL DEFAULT '[]',
            importance_score INTEGER NOT NULL DEFAULT 0,
            materiality_passed BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_intel_raw_market_date ON intel_raw_items (market, trade_date, published_at);
        CREATE INDEX IF NOT EXISTS ix_intel_raw_content_hash ON intel_raw_items (content_hash);

        CREATE TABLE IF NOT EXISTS intel_agent_catalysts (
            catalyst_id VARCHAR(36) PRIMARY KEY,
            run_id VARCHAR(36) NOT NULL,
            market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
            trade_date DATE NOT NULL,
            title VARCHAR(160) NOT NULL,
            event_type VARCHAR(24) NOT NULL DEFAULT '题材催化',
            strength VARCHAR(16) NOT NULL DEFAULT 'MEDIUM',
            direction VARCHAR(16) NOT NULL DEFAULT 'BULL',
            summary VARCHAR(1000) NOT NULL DEFAULT '',
            themes_json VARCHAR NOT NULL DEFAULT '[]',
            atlas_track_key VARCHAR(48) NOT NULL DEFAULT '',
            atlas_part_id VARCHAR(48) NOT NULL DEFAULT '',
            evidence_item_ids_json VARCHAR NOT NULL DEFAULT '[]',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_intel_cat_run ON intel_agent_catalysts (run_id);
        CREATE INDEX IF NOT EXISTS ix_intel_cat_date_strength ON intel_agent_catalysts (market, trade_date, strength);
        CREATE INDEX IF NOT EXISTS ix_intel_cat_atlas ON intel_agent_catalysts (atlas_track_key, trade_date);

        CREATE TABLE IF NOT EXISTS intel_agent_picks (
            pick_id VARCHAR(36) PRIMARY KEY,
            run_id VARCHAR(36) NOT NULL,
            catalyst_id VARCHAR(36) NOT NULL DEFAULT '',
            market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
            trade_date DATE NOT NULL,
            symbol VARCHAR(32) NOT NULL,
            name VARCHAR(32) NOT NULL DEFAULT '',
            industry VARCHAR(48) NOT NULL DEFAULT '',
            style_mode VARCHAR(24) NOT NULL DEFAULT 'short_mainline',
            grade VARCHAR(12) NOT NULL DEFAULT 'B',
            composite_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            quant_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            catalyst_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            conviction_summary VARCHAR(600) NOT NULL DEFAULT '',
            bull_points_json VARCHAR NOT NULL DEFAULT '[]',
            risk_counterpoints_json VARCHAR NOT NULL DEFAULT '[]',
            quant_facts_json VARCHAR NOT NULL DEFAULT '{}',
            strike_low DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            strike_high DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            stop_price DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            target_price DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            rr_ratio DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            atlas_track_key VARCHAR(48) NOT NULL DEFAULT '',
            atlas_part_id VARCHAR(48) NOT NULL DEFAULT '',
            arbitration_rule_id VARCHAR(48) NOT NULL DEFAULT '',
            auto_sync_eligible BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_intel_picks_run_grade ON intel_agent_picks (run_id, grade, composite_score);
        CREATE INDEX IF NOT EXISTS ix_intel_picks_symbol_date ON intel_agent_picks (market, symbol, trade_date)
        """
    )

    # 3. Unified Trading Agent sessions, runs, daily briefs, proposals, ledger & memories (ADR-005 + ADR-004)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_trading_profiles (
            user_id VARCHAR(36) PRIMARY KEY,
            capital_tier VARCHAR(16) NOT NULL DEFAULT 'MID',
            primary_style VARCHAR(32) NOT NULL DEFAULT 'emotion_cycle',
            preferred_style VARCHAR(24) NOT NULL DEFAULT 'short_mainline',
            max_single_pos_pct DOUBLE PRECISION NOT NULL DEFAULT 25.0,
            max_drawdown_alert_pct DOUBLE PRECISION NOT NULL DEFAULT 10.0,
            enable_intraday_sentinel BOOLEAN NOT NULL DEFAULT TRUE,
            enable_auction_check BOOLEAN NOT NULL DEFAULT TRUE,
            auto_sync_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            sync_watchlist BOOLEAN NOT NULL DEFAULT TRUE,
            sync_research_pool BOOLEAN NOT NULL DEFAULT TRUE,
            sync_review_plan BOOLEAN NOT NULL DEFAULT TRUE,
            watchlist_retention_days INTEGER NOT NULL DEFAULT 3,
            last_synced_run_id VARCHAR(36) NOT NULL DEFAULT '',
            last_synced_trade_date DATE,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS user_agent_sync_log (
            sync_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL,
            trade_date DATE NOT NULL,
            run_id VARCHAR(36) NOT NULL DEFAULT '',
            pick_id VARCHAR(36) NOT NULL DEFAULT '',
            symbol VARCHAR(32) NOT NULL,
            target_module VARCHAR(24) NOT NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE UNIQUE INDEX IF NOT EXISTS ux_user_agent_sync_unique
            ON user_agent_sync_log (user_id, trade_date, symbol, target_module);
        CREATE INDEX IF NOT EXISTS ix_user_agent_sync_status
            ON user_agent_sync_log (user_id, target_module, status);

        CREATE TABLE IF NOT EXISTS agent_daily_briefs (
            brief_id VARCHAR(36) PRIMARY KEY,
            market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
            trade_date DATE NOT NULL,
            slot_kind VARCHAR(24) NOT NULL,
            owner_user_id VARCHAR(36) NOT NULL DEFAULT '',
            run_id VARCHAR(36) NOT NULL DEFAULT '',
            emotion_stage VARCHAR(24) NOT NULL DEFAULT '',
            index_regime VARCHAR(24) NOT NULL DEFAULT '',
            arbitration_rule_id VARCHAR(48) NOT NULL DEFAULT '',
            position_cap_pct INTEGER NOT NULL DEFAULT 50,
            engine_mode VARCHAR(32) NOT NULL DEFAULT '',
            title VARCHAR(160) NOT NULL DEFAULT '',
            summary_md VARCHAR NOT NULL DEFAULT '',
            structured_json VARCHAR NOT NULL DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_agent_briefs_lookup
            ON agent_daily_briefs (market, trade_date, slot_kind, owner_user_id);

        CREATE TABLE IF NOT EXISTS agent_sessions (
            session_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL,
            market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
            asset_class VARCHAR(16) NOT NULL DEFAULT 'EQUITY',
            symbol VARCHAR(32) NOT NULL DEFAULT '',
            title VARCHAR(120) NOT NULL DEFAULT '',
            active_personas_json VARCHAR NOT NULL DEFAULT '[]',
            last_message_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_agent_sessions_user
            ON agent_sessions (user_id, market, last_message_at);

        CREATE TABLE IF NOT EXISTS agent_runs (
            run_id VARCHAR(36) PRIMARY KEY,
            session_id VARCHAR(36) NOT NULL DEFAULT '',
            owner_user_id VARCHAR(36) NOT NULL DEFAULT '',
            market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
            trade_date DATE NOT NULL,
            run_kind VARCHAR(32) NOT NULL,
            style_mode VARCHAR(24) NOT NULL DEFAULT 'short_mainline',
            symbol VARCHAR(32) NOT NULL DEFAULT '',
            query_text VARCHAR(500) NOT NULL DEFAULT '',
            status VARCHAR(16) NOT NULL DEFAULT 'RUNNING',
            engine_mode VARCHAR(32) NOT NULL DEFAULT '',
            model_tier VARCHAR(16) NOT NULL DEFAULT 'ENGINE_B',
            brief_title VARCHAR(160) NOT NULL DEFAULT '',
            brief_summary VARCHAR(2000) NOT NULL DEFAULT '',
            gate_snapshot_json VARCHAR NOT NULL DEFAULT '{}',
            steps_json VARCHAR NOT NULL DEFAULT '[]',
            tool_trace_json VARCHAR NOT NULL DEFAULT '[]',
            personas_debate_json VARCHAR NOT NULL DEFAULT '[]',
            source_stats_json VARCHAR NOT NULL DEFAULT '{}',
            latency_ms INTEGER NOT NULL DEFAULT 0,
            token_in INTEGER NOT NULL DEFAULT 0,
            token_out INTEGER NOT NULL DEFAULT 0,
            error_message VARCHAR(500) NOT NULL DEFAULT '',
            started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            finished_at TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_agent_runs_market_kind
            ON agent_runs (market, trade_date, run_kind);
        CREATE INDEX IF NOT EXISTS ix_agent_runs_owner
            ON agent_runs (owner_user_id, started_at);

        CREATE TABLE IF NOT EXISTS agent_proposals (
            proposal_id VARCHAR(36) PRIMARY KEY,
            run_id VARCHAR(36) NOT NULL DEFAULT '',
            brief_id VARCHAR(36) NOT NULL DEFAULT '',
            user_id VARCHAR(36) NOT NULL DEFAULT '',
            market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
            asset_class VARCHAR(16) NOT NULL DEFAULT 'EQUITY',
            symbol VARCHAR(32) NOT NULL DEFAULT '',
            name VARCHAR(32) NOT NULL DEFAULT '',
            proposal_type VARCHAR(32) NOT NULL,
            title VARCHAR(160) NOT NULL DEFAULT '',
            rationale VARCHAR(1200) NOT NULL DEFAULT '',
            payload_json VARCHAR NOT NULL DEFAULT '{}',
            risk_check_json VARCHAR NOT NULL DEFAULT '{}',
            status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
            target_ref_id VARCHAR(64) NOT NULL DEFAULT '',
            expires_at TIMESTAMP,
            resolved_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_agent_proposals_user_status
            ON agent_proposals (user_id, status, created_at);

        CREATE TABLE IF NOT EXISTS agent_decision_ledger (
            decision_id VARCHAR(36) PRIMARY KEY,
            run_id VARCHAR(36) NOT NULL DEFAULT '',
            proposal_id VARCHAR(36) NOT NULL DEFAULT '',
            pick_id VARCHAR(36) NOT NULL DEFAULT '',
            user_id VARCHAR(36) NOT NULL DEFAULT '',
            market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
            trade_date DATE NOT NULL,
            symbol VARCHAR(32) NOT NULL,
            name VARCHAR(32) NOT NULL DEFAULT '',
            action_verdict VARCHAR(24) NOT NULL,
            primary_persona VARCHAR(32) NOT NULL DEFAULT '',
            arbitration_rule_id VARCHAR(48) NOT NULL DEFAULT '',
            emotion_stage VARCHAR(24) NOT NULL DEFAULT '',
            ref_price DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            stop_price DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            audit_status VARCHAR(16) NOT NULL DEFAULT 'PENDING',
            t1_open_pct DOUBLE PRECISION,
            t1_high_pct DOUBLE PRECISION,
            t1_close_pct DOUBLE PRECISION,
            t3_close_pct DOUBLE PRECISION,
            was_broken_board BOOLEAN,
            verdict_outcome VARCHAR(24) NOT NULL DEFAULT 'PENDING',
            audit_note VARCHAR(300) NOT NULL DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            audited_at TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_agent_ledger_date_status
            ON agent_decision_ledger (market, trade_date, audit_status);
        CREATE INDEX IF NOT EXISTS ix_agent_ledger_user_date
            ON agent_decision_ledger (user_id, trade_date);

        CREATE TABLE IF NOT EXISTS agent_episodic_memories (
            memory_id VARCHAR(36) PRIMARY KEY,
            scope VARCHAR(16) NOT NULL DEFAULT 'PLATFORM',
            user_id VARCHAR(36) NOT NULL DEFAULT '',
            market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
            source_decision_id VARCHAR(36) NOT NULL DEFAULT '',
            lesson_type VARCHAR(24) NOT NULL DEFAULT 'MISTAKE',
            emotion_stage VARCHAR(24) NOT NULL DEFAULT '',
            index_regime VARCHAR(24) NOT NULL DEFAULT '',
            persona_id VARCHAR(32) NOT NULL DEFAULT '',
            pattern_tag VARCHAR(64) NOT NULL DEFAULT '',
            title VARCHAR(120) NOT NULL DEFAULT '',
            lesson_text VARCHAR(500) NOT NULL DEFAULT '',
            weight DOUBLE PRECISION NOT NULL DEFAULT 1.0,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            trade_date DATE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_agent_memories_lookup
            ON agent_episodic_memories (scope, user_id, market, emotion_stage, is_active)
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS ix_agent_memories_lookup;
        DROP TABLE IF EXISTS agent_episodic_memories;
        DROP INDEX IF EXISTS ix_agent_ledger_user_date;
        DROP INDEX IF EXISTS ix_agent_ledger_date_status;
        DROP TABLE IF EXISTS agent_decision_ledger;
        DROP INDEX IF EXISTS ix_agent_proposals_user_status;
        DROP TABLE IF EXISTS agent_proposals;
        DROP INDEX IF EXISTS ix_agent_runs_owner;
        DROP INDEX IF EXISTS ix_agent_runs_market_kind;
        DROP TABLE IF EXISTS agent_runs;
        DROP INDEX IF EXISTS ix_agent_sessions_user;
        DROP TABLE IF EXISTS agent_sessions;
        DROP INDEX IF EXISTS ix_agent_briefs_lookup;
        DROP TABLE IF EXISTS agent_daily_briefs;
        DROP INDEX IF EXISTS ix_user_agent_sync_status;
        DROP INDEX IF EXISTS ux_user_agent_sync_unique;
        DROP TABLE IF EXISTS user_agent_sync_log;
        DROP TABLE IF EXISTS user_trading_profiles;
        DROP INDEX IF EXISTS ix_intel_picks_symbol_date;
        DROP INDEX IF EXISTS ix_intel_picks_run_grade;
        DROP TABLE IF EXISTS intel_agent_picks;
        DROP INDEX IF EXISTS ix_intel_cat_atlas;
        DROP INDEX IF EXISTS ix_intel_cat_date_strength;
        DROP INDEX IF EXISTS ix_intel_cat_run;
        DROP TABLE IF EXISTS intel_agent_catalysts;
        DROP INDEX IF EXISTS ix_intel_raw_content_hash;
        DROP INDEX IF EXISTS ix_intel_raw_market_date;
        DROP TABLE IF EXISTS intel_raw_items
        """
    )
    op.execute(
        """
        DROP INDEX IF EXISTS ix_battle_plan_meta_origin;
        ALTER TABLE user_battle_plan_meta DROP COLUMN IF EXISTS agent_pick_id;
        ALTER TABLE user_battle_plan_meta DROP COLUMN IF EXISTS agent_run_id;
        ALTER TABLE user_battle_plan_meta DROP COLUMN IF EXISTS origin_type
        """
    )
    op.execute(
        """
        DROP INDEX IF EXISTS ix_user_watchlists_origin;
        ALTER TABLE user_watchlists DROP COLUMN IF EXISTS added_trade_date;
        ALTER TABLE user_watchlists DROP COLUMN IF EXISTS agent_pick_id;
        ALTER TABLE user_watchlists DROP COLUMN IF EXISTS origin_type
        """
    )
