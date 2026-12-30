-- PGC-AI DuckDB Time-Series & User Discipline Repository DDL
-- Rolling 20-Trading-Day Window + Historical Partition Archive

CREATE TABLE IF NOT EXISTS market_pulse_daily (
    trade_date DATE PRIMARY KEY,
    mmdd_label VARCHAR(8) NOT NULL,
    sh_close DOUBLE NOT NULL,
    sh_pct DOUBLE NOT NULL,
    cy_pct DOUBLE NOT NULL,
    kc50_pct DOUBLE NOT NULL,
    turnover_yi DOUBLE NOT NULL,
    limit_up_cnt INTEGER NOT NULL,
    limit_down_cnt INTEGER NOT NULL,
    seal_rate DOUBLE NOT NULL,
    max_board INTEGER NOT NULL,
    consec_board_total INTEGER DEFAULT 0,
    promotion_rate DOUBLE DEFAULT 0.0,
    sentiment_temp INTEGER NOT NULL,
    regime_label VARCHAR(128) NOT NULL
);

-- NULL identifies legacy records, [] identifies a checked day with all fields available.
ALTER TABLE market_pulse_daily ADD COLUMN IF NOT EXISTS missing_fields_json VARCHAR;

CREATE TABLE IF NOT EXISTS daily_quotes (
    trade_date DATE NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    name VARCHAR(32) NOT NULL,
    open DOUBLE NOT NULL,
    high DOUBLE NOT NULL,
    low DOUBLE NOT NULL,
    close DOUBLE NOT NULL,
    prev_close DOUBLE NOT NULL,
    pct_chg DOUBLE NOT NULL,
    turnover_yi DOUBLE NOT NULL,
    turnover_rate DOUBLE DEFAULT 0.0,
    vol_mult_5d DOUBLE NOT NULL,
    ma5 DOUBLE NOT NULL,
    ma10 DOUBLE NOT NULL,
    ma20 DOUBLE NOT NULL,
    boll_up DOUBLE NOT NULL,
    boll_low DOUBLE NOT NULL,
    dev_10d_pct DOUBLE DEFAULT 0.0,
    dev_30d_pct DOUBLE DEFAULT 0.0,
    consec_boards INTEGER DEFAULT 0,
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS intraday_vwap_bars (
    trade_date DATE NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    minute_label VARCHAR(8) NOT NULL,
    price DOUBLE NOT NULL,
    vwap_price DOUBLE NOT NULL,
    vol_ratio DOUBLE DEFAULT 1.0,
    PRIMARY KEY (trade_date, symbol, minute_label)
);
ALTER TABLE intraday_vwap_bars ADD COLUMN IF NOT EXISTS import_batch VARCHAR(40);

CREATE TABLE IF NOT EXISTS sector_anomalies (
    trade_date DATE NOT NULL,
    event_id VARCHAR(32) NOT NULL,
    event_time VARCHAR(8) NOT NULL,
    theme_id VARCHAR(24) NOT NULL,
    sector_name VARCHAR(64) NOT NULL,
    anomaly_kind VARCHAR(16) NOT NULL, -- IGNITE | BLEED | LAGGARD | ROTATION
    sector_gain_pct DOUBLE NOT NULL,
    zt_count INTEGER DEFAULT 0,
    igniter_symbol VARCHAR(12),
    headline VARCHAR(256) NOT NULL,
    detail_note VARCHAR(512),
    source_url VARCHAR(512),
    PRIMARY KEY (trade_date, event_id)
);

CREATE TABLE IF NOT EXISTS theme_rotation_daily (
    trade_date DATE NOT NULL,
    theme_id VARCHAR(24) NOT NULL,
    theme_name VARCHAR(64) NOT NULL,
    heat_score INTEGER NOT NULL, -- -2 (Ebbing Crash) to +3 (Mainline Climax)
    sector_gain_pct DOUBLE DEFAULT 0.0,
    net_inflow_yi DOUBLE DEFAULT 0.0,
    zt_count VARCHAR(32),
    catalyst_note VARCHAR(256),
    igniters_json JSON,
    assists_json JSON,
    laggards_json JSON,
    dip_linkage_rule VARCHAR(512),
    source_url VARCHAR(512),
    PRIMARY KEY (trade_date, theme_id)
);

CREATE TABLE IF NOT EXISTS stock_selection_pool (
    trade_date DATE NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    name VARCHAR(32) NOT NULL,
    pool_role VARCHAR(16) NOT NULL, -- PICK | REJECT | WATCH_META
    lenses_json JSON NOT NULL,      -- ["LEADER", "PULLBACK", "REF"]
    niche_desc VARCHAR(128) NOT NULL,
    drv_tag VARCHAR(32) NOT NULL,
    short_tag VARCHAR(24) NOT NULL,
    drv_class VARCHAR(16) NOT NULL,
    strike_low DOUBLE DEFAULT 0.0,
    strike_high DOUBLE DEFAULT 0.0,
    trig_price DOUBLE DEFAULT 0.0,
    stop_price DOUBLE DEFAULT 0.0,
    target_price DOUBLE DEFAULT 0.0,
    ref_cost_price DOUBLE DEFAULT 0.0,
    pb_checks_json JSON NOT NULL,
    fund_pct INTEGER NOT NULL,
    pos_pct INTEGER NOT NULL,
    meta_pct INTEGER NOT NULL,
    meta_note VARCHAR(256),
    why_pick VARCHAR(512) NOT NULL,
    play_note VARCHAR(512) NOT NULL,
    intraday_note VARCHAR(256),
    source_url VARCHAR(512),
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS user_trade_journal (
    user_id VARCHAR(64) NOT NULL,
    account VARCHAR(12) NOT NULL CHECK (account IN ('actual','paper')),
    seq BIGINT NOT NULL,
    payload TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, account, seq)
);

CREATE TABLE IF NOT EXISTS user_risk_book (
    user_id VARCHAR(36) PRIMARY KEY,
    sop_regime VARCHAR(128),
    sop_theme VARCHAR(128),
    sop_picks_json JSON,
    slots_json JSON NOT NULL,
    trade_logs_json JSON NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    revision BIGINT NOT NULL DEFAULT 0
);
ALTER TABLE user_risk_book ADD COLUMN IF NOT EXISTS revision BIGINT DEFAULT 0;
UPDATE user_risk_book SET revision = 0 WHERE revision IS NULL;
ALTER TABLE user_risk_book ALTER COLUMN revision SET DEFAULT 0;
ALTER TABLE user_risk_book ALTER COLUMN revision SET NOT NULL;

-- ==============================================================================
-- PGC-AI v2.0 Extensions (Multi-User Auth, Intraday Seesaw, Echelon & Sync Audit)
-- ==============================================================================

CREATE TABLE IF NOT EXISTS users (
    user_id VARCHAR(36) PRIMARY KEY,
    username VARCHAR(64) UNIQUE NOT NULL,
    display_name VARCHAR(64) NOT NULL,
    password_hash VARCHAR(256) NOT NULL,
    role VARCHAR(16) DEFAULT 'trader',
    email VARCHAR(128),
    phone VARCHAR(32),
    status VARCHAR(16) DEFAULT 'active',
    disabled_reason VARCHAR(256),
    disabled_at TIMESTAMP,
    token_version INTEGER DEFAULT 1,
    must_change_password BOOLEAN DEFAULT FALSE,
    last_active_at TIMESTAMP,
    admin_note VARCHAR(512),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_login_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS refresh_tokens (
    token_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    token_hash VARCHAR(128) UNIQUE NOT NULL,
    session_id VARCHAR(36),
    ip_address VARCHAR(64),
    user_agent VARCHAR(256),
    device_label VARCHAR(96),
    last_seen_at TIMESTAMP,
    revoke_reason VARCHAR(64),
    expires_at TIMESTAMP NOT NULL,
    revoked_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS theme_intraday_bars (
    trade_date DATE NOT NULL,
    minute_label VARCHAR(8) NOT NULL,
    theme_id VARCHAR(24) NOT NULL,
    theme_name VARCHAR(64) NOT NULL,
    gain_pct DOUBLE NOT NULL,
    net_inflow_yi DOUBLE DEFAULT 0.0,
    PRIMARY KEY (trade_date, minute_label, theme_id)
);

CREATE TABLE IF NOT EXISTS echelon_ladder_daily (
    trade_date DATE NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    name VARCHAR(32) NOT NULL,
    theme_id VARCHAR(24) NOT NULL,
    theme_name VARCHAR(64) NOT NULL,
    board_count INTEGER NOT NULL,
    tier_role VARCHAR(16) NOT NULL,
    drv_class VARCHAR(16) NOT NULL,
    drv_label VARCHAR(32) NOT NULL,
    seal_time VARCHAR(8),
    seal_amount_yi DOUBLE DEFAULT 0.0,
    pct_chg DOUBLE NOT NULL,
    turnover_yi DOUBLE DEFAULT 0.0,
    promotion_status VARCHAR(16) NOT NULL,
    note VARCHAR(256),
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS sync_job_runs (
    job_id VARCHAR(36) PRIMARY KEY,
    source_mode VARCHAR(16) NOT NULL,
    target_trade_date DATE,
    manifest_revision VARCHAR(128),
    status VARCHAR(16) NOT NULL,
    summary_json JSON,
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    finished_at TIMESTAMP
);

-- ==============================================================================
-- PGC-AI v3.0 Trading Workstation Extensions (5000+ Directory, Watchlist, Monitor Rules, AI Agents)
-- ==============================================================================

CREATE TABLE IF NOT EXISTS stock_directory (
    symbol VARCHAR(12) PRIMARY KEY,
    code VARCHAR(8) NOT NULL,
    name VARCHAR(32) NOT NULL,
    cnspell VARCHAR(16) DEFAULT '',
    industry VARCHAR(64) DEFAULT '',
    market VARCHAR(24) DEFAULT '',
    exchange VARCHAR(12) DEFAULT '',
    list_status VARCHAR(4) DEFAULT 'L',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Industry changes as observed by the directory sync, UTC. Unchanged daily refreshes
-- retain the original observation time. Historical read paths never backdate a revision.
CREATE TABLE IF NOT EXISTS stock_industry_history (
    symbol VARCHAR(12) NOT NULL,
    observed_at TIMESTAMP NOT NULL,
    industry VARCHAR(64) NOT NULL,
    PRIMARY KEY (symbol, observed_at)
);

CREATE TABLE IF NOT EXISTS kline_cache (
    symbol VARCHAR(12) NOT NULL,
    period VARCHAR(12) NOT NULL,       -- day | week | month
    trade_date DATE NOT NULL,
    open DOUBLE NOT NULL,
    high DOUBLE NOT NULL,
    low DOUBLE NOT NULL,
    close DOUBLE NOT NULL,
    prev_close DOUBLE NOT NULL,
    pct_chg DOUBLE NOT NULL,
    vol DOUBLE DEFAULT 0.0,
    amount_yi DOUBLE DEFAULT 0.0,
    PRIMARY KEY (symbol, period, trade_date)
);

CREATE TABLE IF NOT EXISTS user_watchlists (
    user_id VARCHAR(36) NOT NULL,
    market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
    asset_class VARCHAR(16) NOT NULL DEFAULT 'EQUITY',
    symbol VARCHAR(32) NOT NULL,
    group_name VARCHAR(32) DEFAULT '默认自选',
    sort_order INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, market, symbol)
);

CREATE TABLE IF NOT EXISTS monitor_rules (
    rule_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
    asset_class VARCHAR(16) NOT NULL DEFAULT 'EQUITY',
    symbol VARCHAR(32) NOT NULL,
    underlying_symbol VARCHAR(16),
    name VARCHAR(32) NOT NULL,
    rule_type VARCHAR(24) NOT NULL,    -- PRICE_BELOW | PRICE_ABOVE | STOP_LOSS | PCT_SURGE | VOL_SPIKE | OPTION_* | GEX_*
    threshold DOUBLE NOT NULL,
    note VARCHAR(256) DEFAULT '',
    meta_json VARCHAR,
    enabled BOOLEAN DEFAULT TRUE,
    last_triggered_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_messages (
    msg_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
    asset_class VARCHAR(16) NOT NULL DEFAULT 'EQUITY',
    agent_role VARCHAR(24) NOT NULL,   -- sentinel | analyst | reviewer
    symbol VARCHAR(32) DEFAULT '',
    role VARCHAR(16) NOT NULL,         -- user | assistant
    content VARCHAR NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ==============================================================================
-- PGC-AI v4.0 Full-Market Real Screener, Limit-Pool History, Research Pool & Theme Members
-- ==============================================================================

CREATE TABLE IF NOT EXISTS screener_daily_snapshot (
    trade_date DATE NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    name VARCHAR(32) NOT NULL,
    open DOUBLE NOT NULL,
    high DOUBLE NOT NULL,
    low DOUBLE NOT NULL,
    close DOUBLE NOT NULL,
    prev_close DOUBLE NOT NULL,
    pct_chg DOUBLE NOT NULL,
    vol DOUBLE DEFAULT 0.0,
    amount_yi DOUBLE DEFAULT 0.0,
    adj_factor DOUBLE DEFAULT 1.0,
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS limit_pool_history (
    trade_date DATE NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    name VARCHAR(32) NOT NULL,
    limit_type VARCHAR(8) DEFAULT 'u',     -- u (涨停) | d (跌停)
    is_break BOOLEAN DEFAULT FALSE,
    limit_times INTEGER DEFAULT 1,
    fd_amount_yi DOUBLE DEFAULT 0.0,
    first_time VARCHAR(12) DEFAULT '',
    open_times INTEGER DEFAULT 0,
    close DOUBLE DEFAULT 0.0,
    pct_chg DOUBLE DEFAULT 0.0,
    amount_yi DOUBLE DEFAULT 0.0,
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS theme_members_cache (
    trade_date DATE NOT NULL,
    theme_symbol VARCHAR(32) NOT NULL,
    symbols_json JSON NOT NULL,
    PRIMARY KEY (trade_date, theme_symbol)
);

CREATE TABLE IF NOT EXISTS user_research_pool (
    pool_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    name VARCHAR(32) NOT NULL,
    source_tag VARCHAR(32) DEFAULT '手动加入',
    ai_grade VARCHAR(12) DEFAULT 'A',      -- S | A | B | AVOID
    pattern_label VARCHAR(128) DEFAULT '',
    ai_summary_json JSON NOT NULL,
    strike_low DOUBLE DEFAULT 0.0,
    strike_high DOUBLE DEFAULT 0.0,
    stop_price DOUBLE DEFAULT 0.0,
    target_price DOUBLE DEFAULT 0.0,
    rr_ratio DOUBLE DEFAULT 0.0,
    lifecycle_stage VARCHAR(16) NOT NULL DEFAULT 'WATCHING',
    entry_mode VARCHAR(24) NOT NULL DEFAULT 'RIGHT_DIP',
    entry_price DOUBLE,
    entry_date DATE,
    tp1_price DOUBLE NOT NULL DEFAULT 0.0,
    trailing_stop DOUBLE NOT NULL DEFAULT 0.0,
    watch_days INTEGER NOT NULL DEFAULT 0,
    exit_reason VARCHAR(128) NOT NULL DEFAULT '',
    stage_updated_at TIMESTAMP,
    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    analyzed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ==============================================================================
-- PGC-AI v5.0 Intelligence, Hot-Money LHB, Popularity Crowding & Forum Clip Layer
-- ==============================================================================

CREATE TABLE IF NOT EXISTS intel_hot_ranks (
    trade_date DATE NOT NULL,
    source VARCHAR(24) NOT NULL,           -- meoz_hot | taoguba | fupanla | composite
    symbol VARCHAR(12) NOT NULL,
    code VARCHAR(8) NOT NULL,
    name VARCHAR(32) NOT NULL,
    rank_num INTEGER NOT NULL,
    rank_change INTEGER DEFAULT 0,
    heat_score DOUBLE DEFAULT 0.0,
    heat_tag VARCHAR(64) DEFAULT '',
    source_label VARCHAR(32) DEFAULT '人气综合',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date, source, symbol)
);

CREATE TABLE IF NOT EXISTS intel_lhb_summary (
    trade_date DATE NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    name VARCHAR(32) NOT NULL,
    reason VARCHAR(256) DEFAULT '',
    close DOUBLE DEFAULT 0.0,
    pct_chg DOUBLE DEFAULT 0.0,
    buy_yi DOUBLE DEFAULT 0.0,
    sell_yi DOUBLE DEFAULT 0.0,
    net_yi DOUBLE DEFAULT 0.0,
    seat_profile VARCHAR(32) DEFAULT '多空博弈',
    profile_note VARCHAR(512) DEFAULT '',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS intel_lhb_seats (
    trade_date DATE NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    side VARCHAR(8) NOT NULL,              -- BUY | SELL
    seat_idx INTEGER NOT NULL,
    seat_name VARCHAR(128) NOT NULL,
    hot_money_tag VARCHAR(64) DEFAULT '',
    seat_category VARCHAR(24) DEFAULT 'NORMAL', -- HOT_MONEY | INSTITUTION | NORTHBOUND | RETAIL_QUANT | NORMAL
    buy_yi DOUBLE DEFAULT 0.0,
    sell_yi DOUBLE DEFAULT 0.0,
    net_yi DOUBLE DEFAULT 0.0,
    PRIMARY KEY (trade_date, symbol, side, seat_idx)
);

CREATE TABLE IF NOT EXISTS intel_catalyst_news (
    news_id VARCHAR(64) PRIMARY KEY,
    trade_date DATE NOT NULL,
    pub_time VARCHAR(24) DEFAULT '',
    source VARCHAR(32) DEFAULT '盘中快讯',
    title VARCHAR(256) NOT NULL,
    summary VARCHAR(1024) DEFAULT '',
    symbols_json JSON NOT NULL,
    themes_json JSON NOT NULL,
    sentiment_tag VARCHAR(24) DEFAULT '中性催化',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS intel_anomaly_watch (
    trade_date DATE NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    name VARCHAR(32) NOT NULL,
    anomaly_type VARCHAR(64) DEFAULT '异动监控',
    dev_10d_pct DOUBLE DEFAULT 0.0,
    dev_30d_pct DOUBLE DEFAULT 0.0,
    room_to_trigger_pct DOUBLE DEFAULT 100.0,
    risk_level VARCHAR(16) DEFAULT 'SAFE', -- SAFE | WATCH | DANGER
    forecast_note VARCHAR(256) DEFAULT '',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS intel_clips (
    clip_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    trade_date DATE NOT NULL,
    source_platform VARCHAR(32) DEFAULT '淘股吧',
    author_name VARCHAR(64) DEFAULT '未署名博主',
    title VARCHAR(160) DEFAULT '',
    raw_text VARCHAR DEFAULT '',
    has_image BOOLEAN DEFAULT FALSE,
    ai_summary VARCHAR DEFAULT '',
    overall_stance VARCHAR(24) DEFAULT '中性观察',
    crowding_warning VARCHAR(256) DEFAULT '',
    parse_engine VARCHAR(32) DEFAULT '内置规则引擎',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS intel_clip_mentions (
    mention_id VARCHAR(36) PRIMARY KEY,
    clip_id VARCHAR(36) NOT NULL,
    user_id VARCHAR(36) NOT NULL,
    trade_date DATE NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    name VARCHAR(32) NOT NULL,
    stance VARCHAR(16) DEFAULT 'BULL',     -- BULL | BEAR | PULLBACK | WATCH
    logic_note VARCHAR(512) DEFAULT '',
    mention_price DOUBLE DEFAULT 0.0,
    cross_grade VARCHAR(24) DEFAULT '分歧观察', -- 共振关注 | 一致防坑 | 分歧观察 | 高位回避
    cross_reason VARCHAR(512) DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ==============================================================================
-- PGC-AI v7.0 Strategy Arena, Multi-Horizon Verification, Self-Evolving Agent & Unified Battle Plan
-- ==============================================================================

CREATE TABLE IF NOT EXISTS strategy_versions (
    version_id VARCHAR(48) PRIMARY KEY,
    strategy_id VARCHAR(32) NOT NULL,          -- vol_breakout | first_board | first_board_pullback | mainline_leader_dip | weak_to_strong | hotmoney_resonance
    strategy_name VARCHAR(64) NOT NULL,
    version_tag VARCHAR(24) NOT NULL,          -- v1.0 | v1.1 | shadow-...
    parent_version_id VARCHAR(48) DEFAULT '',
    status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE', -- ACTIVE | SHADOW | ARCHIVED
    strategy_track VARCHAR(16) NOT NULL DEFAULT 'SHORT_TERM', -- SHORT_TERM | TREND_ROTATION
    params_json JSON NOT NULL,
    summary_json JSON NOT NULL,
    change_note VARCHAR(512) DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    promoted_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS strategy_daily_picks (
    trade_date DATE NOT NULL,
    version_id VARCHAR(48) NOT NULL,
    strategy_id VARCHAR(32) NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    name VARCHAR(32) NOT NULL,
    industry VARCHAR(64) DEFAULT '',
    rank_idx INTEGER DEFAULT 1,
    score DOUBLE DEFAULT 60.0,
    grade VARCHAR(12) DEFAULT 'A',
    entry_close DOUBLE DEFAULT 0.0,
    pct_chg DOUBLE DEFAULT 0.0,
    amount_yi DOUBLE DEFAULT 0.0,
    emotion_stage VARCHAR(16) DEFAULT 'start',
    emotion_temp INTEGER DEFAULT 55,
    sector_zt_count INTEGER DEFAULT 0,
    factors_json JSON NOT NULL,
    reason_brief VARCHAR(512) DEFAULT '',
    PRIMARY KEY (trade_date, version_id, symbol)
);

CREATE TABLE IF NOT EXISTS strategy_pick_outcomes (
    trade_date DATE NOT NULL,
    version_id VARCHAR(48) NOT NULL,
    strategy_id VARCHAR(32) NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    next_trade_date DATE,
    next_open_pct DOUBLE,
    next_high_pct DOUBLE,
    next_close_pct DOUBLE,
    t3_max_pct DOUBLE,
    t3_close_pct DOUBLE,
    t5_max_pct DOUBLE,
    t5_close_pct DOUBLE,
    t10_max_pct DOUBLE,
    t10_close_pct DOUBLE,
    t20_max_pct DOUBLE,
    t20_close_pct DOUBLE,
    max_dd_20d_pct DOUBLE,
    split_trail_ret_pct DOUBLE,
    exit_reason VARCHAR(32) DEFAULT '',
    is_big_noodle BOOLEAN DEFAULT FALSE,
    outcome_status VARCHAR(16) DEFAULT 'PENDING', -- PENDING | PARTIAL | COMPLETE
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date, version_id, symbol)
);

CREATE TABLE IF NOT EXISTS strategy_evolution_proposals (
    proposal_id VARCHAR(48) PRIMARY KEY,
    trade_date DATE NOT NULL,
    strategy_id VARCHAR(32) NOT NULL,
    strategy_name VARCHAR(64) NOT NULL,
    strategy_track VARCHAR(16) NOT NULL DEFAULT 'SHORT_TERM',
    eval_horizon VARCHAR(16) NOT NULL DEFAULT 'T1_T3',
    base_version_id VARCHAR(48) NOT NULL,
    proposed_version_tag VARCHAR(24) NOT NULL,
    title VARCHAR(160) NOT NULL,
    diagnosis_text VARCHAR NOT NULL,
    diff_items_json JSON NOT NULL,
    proposed_params_json JSON NOT NULL,
    baseline_metrics_json JSON NOT NULL,
    proposed_metrics_json JSON NOT NULL,
    attribution_json JSON NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'PROPOSED', -- PROPOSED | SHADOW | ADOPTED | DISMISSED
    shadow_version_id VARCHAR(48) DEFAULT '',
    engine_mode VARCHAR(32) DEFAULT '量化归因引擎',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    resolved_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_battle_plan_meta (
    user_id VARCHAR(36) NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    plan_status VARCHAR(16) DEFAULT 'READY',   -- WATCH | READY | EXECUTED | AUDITED
    planned_pct INTEGER DEFAULT 15,
    source_strategy VARCHAR(48) DEFAULT '',
    added_trade_date DATE,
    alerts_mounted BOOLEAN DEFAULT FALSE,
    ma5 DOUBLE DEFAULT 0.0,
    ma10 DOUBLE DEFAULT 0.0,
    peak_chip DOUBLE DEFAULT 0.0,
    audit_t1_open_pct DOUBLE,
    audit_t1_high_pct DOUBLE,
    audit_t1_close_pct DOUBLE,
    audit_t3_close_pct DOUBLE,
    audit_note VARCHAR(256) DEFAULT '',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, symbol)
);

-- ==============================================================================
-- PGC-AI Phase U1 Multi-Market & US Options OLTP Extensions (Mirrors Alembic 0002)
-- ==============================================================================

-- Note: DuckDBClient.init_schema() also migrates legacy 0001 user_watchlists PK
-- from (user_id, symbol) to (user_id, market, symbol) with symbol VARCHAR(32).
ALTER TABLE user_watchlists ADD COLUMN IF NOT EXISTS market VARCHAR(8) DEFAULT 'CN_A';
ALTER TABLE user_watchlists ADD COLUMN IF NOT EXISTS asset_class VARCHAR(16) DEFAULT 'EQUITY';

ALTER TABLE monitor_rules ADD COLUMN IF NOT EXISTS market VARCHAR(8) DEFAULT 'CN_A';
ALTER TABLE monitor_rules ADD COLUMN IF NOT EXISTS asset_class VARCHAR(16) DEFAULT 'EQUITY';
ALTER TABLE monitor_rules ADD COLUMN IF NOT EXISTS underlying_symbol VARCHAR(16);
ALTER TABLE monitor_rules ADD COLUMN IF NOT EXISTS meta_json VARCHAR;
ALTER TABLE monitor_rules ALTER COLUMN symbol TYPE VARCHAR(32);

ALTER TABLE agent_messages ADD COLUMN IF NOT EXISTS market VARCHAR(8) DEFAULT 'CN_A';
ALTER TABLE agent_messages ADD COLUMN IF NOT EXISTS asset_class VARCHAR(16) DEFAULT 'EQUITY';
ALTER TABLE agent_messages ALTER COLUMN symbol TYPE VARCHAR(32);

CREATE TABLE IF NOT EXISTS us_universe_symbols (
    symbol VARCHAR(16) PRIMARY KEY,
    name_cn VARCHAR(64) NOT NULL,
    sector VARCHAR(64) DEFAULT '',
    asset_class VARCHAR(16) DEFAULT 'EQUITY',
    enabled BOOLEAN DEFAULT TRUE,
    sort_order INTEGER DEFAULT 0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS us_option_strategies (
    strategy_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    underlying VARCHAR(16) NOT NULL,
    strategy_name VARCHAR(64) NOT NULL,
    strategy_type VARCHAR(32) NOT NULL,
    legs_json VARCHAR NOT NULL,
    notes VARCHAR(512) DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS us_option_positions (
    position_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    strategy_group_id VARCHAR(36) DEFAULT '',
    underlying VARCHAR(16) NOT NULL,
    contract_symbol VARCHAR(32) NOT NULL,
    option_type VARCHAR(4) NOT NULL,
    strike DOUBLE NOT NULL,
    expiration DATE NOT NULL,
    side VARCHAR(8) NOT NULL,
    contracts INTEGER DEFAULT 1,
    entry_price DOUBLE NOT NULL,
    close_price DOUBLE,
    status VARCHAR(16) DEFAULT 'OPEN',
    opened_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    closed_at TIMESTAMP,
    review_note VARCHAR(512) DEFAULT '',
    entry_note VARCHAR(512) NOT NULL DEFAULT ''
);

-- ==============================================================================
-- PGC-AI ADR-003 User Admin, Membership, Announcements, AI Telemetry & Audit (Mirrors Alembic 0003)
-- ==============================================================================

ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(128);
ALTER TABLE users ADD COLUMN IF NOT EXISTS phone VARCHAR(32);
ALTER TABLE users ADD COLUMN IF NOT EXISTS status VARCHAR(16) DEFAULT 'active';
ALTER TABLE users ADD COLUMN IF NOT EXISTS disabled_reason VARCHAR(256);
ALTER TABLE users ADD COLUMN IF NOT EXISTS disabled_at TIMESTAMP;
ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER DEFAULT 1;
ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN DEFAULT FALSE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_active_at TIMESTAMP;
ALTER TABLE users ADD COLUMN IF NOT EXISTS admin_note VARCHAR(512);
CREATE INDEX IF NOT EXISTS ix_users_status ON users (status);
CREATE INDEX IF NOT EXISTS ix_users_last_active_at ON users (last_active_at);

ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS session_id VARCHAR(36);
ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS ip_address VARCHAR(64);
ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS user_agent VARCHAR(256);
ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS device_label VARCHAR(96);
ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMP;
ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS revoke_reason VARCHAR(64);
CREATE INDEX IF NOT EXISTS ix_refresh_tokens_session_id ON refresh_tokens (session_id);

CREATE TABLE IF NOT EXISTS login_events (
    event_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36),
    username VARCHAR(64) NOT NULL,
    outcome VARCHAR(16) NOT NULL,
    failure_reason VARCHAR(32),
    ip_address VARCHAR(64) DEFAULT '',
    device_label VARCHAR(96) DEFAULT '',
    user_agent VARCHAR(256) DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_login_events_user_created ON login_events (user_id, created_at);
CREATE INDEX IF NOT EXISTS ix_login_events_created ON login_events (created_at);

CREATE TABLE IF NOT EXISTS audit_logs (
    log_id VARCHAR(36) PRIMARY KEY,
    category VARCHAR(24) NOT NULL,
    action VARCHAR(64) NOT NULL,
    actor_user_id VARCHAR(36),
    actor_username VARCHAR(64) DEFAULT '',
    target_user_id VARCHAR(36),
    resource_type VARCHAR(48) DEFAULT '',
    resource_id VARCHAR(64) DEFAULT '',
    outcome VARCHAR(24) NOT NULL DEFAULT 'SUCCESS',
    ip_address VARCHAR(64) DEFAULT '',
    latency_ms INTEGER,
    detail_json VARCHAR,
    before_json VARCHAR,
    after_json VARCHAR,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_audit_logs_cat_created ON audit_logs (category, created_at);
CREATE INDEX IF NOT EXISTS ix_audit_logs_actor_created ON audit_logs (actor_user_id, created_at);
CREATE INDEX IF NOT EXISTS ix_audit_logs_target_created ON audit_logs (target_user_id, created_at);
CREATE INDEX IF NOT EXISTS ix_audit_logs_created ON audit_logs (created_at);

CREATE TABLE IF NOT EXISTS membership_plans (
    plan_code VARCHAR(24) PRIMARY KEY,
    name VARCHAR(64) NOT NULL,
    tier_rank INTEGER NOT NULL DEFAULT 0,
    description VARCHAR(256) NOT NULL DEFAULT '',
    quotas_json VARCHAR NOT NULL,
    features_json VARCHAR NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_memberships (
    user_id VARCHAR(36) PRIMARY KEY,
    plan_code VARCHAR(24) NOT NULL DEFAULT 'free',
    status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
    starts_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP,
    source VARCHAR(24) NOT NULL DEFAULT 'DEFAULT',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
ALTER TABLE user_memberships ADD COLUMN IF NOT EXISTS resume_json VARCHAR;
CREATE INDEX IF NOT EXISTS ix_user_memberships_plan_status ON user_memberships (plan_code, status);

CREATE TABLE IF NOT EXISTS membership_ledger (
    ledger_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    action VARCHAR(32) NOT NULL,
    from_plan VARCHAR(24),
    to_plan VARCHAR(24) NOT NULL,
    delta_days INTEGER NOT NULL DEFAULT 0,
    expires_after TIMESTAMP,
    source VARCHAR(24) NOT NULL DEFAULT 'SYSTEM',
    ref_code_id VARCHAR(36),
    order_id VARCHAR(64),
    payment_channel VARCHAR(32),
    amount_cents INTEGER,
    operator_user_id VARCHAR(36),
    note VARCHAR(256) NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_membership_ledger_user_created ON membership_ledger (user_id, created_at);

CREATE TABLE IF NOT EXISTS redemption_codes (
    code_id VARCHAR(36) PRIMARY KEY,
    code_hash VARCHAR(128) UNIQUE NOT NULL,
    code_prefix VARCHAR(24) DEFAULT '',
    code_display VARCHAR(48) DEFAULT '',
    code_type VARCHAR(16) NOT NULL,
    batch_no VARCHAR(48) NOT NULL DEFAULT '',
    plan_code VARCHAR(24),
    duration_days INTEGER NOT NULL DEFAULT 0,
    max_uses INTEGER NOT NULL DEFAULT 1,
    used_count INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
    expires_at TIMESTAMP,
    created_by VARCHAR(36),
    note VARCHAR(256) NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_redemption_codes_batch_status ON redemption_codes (batch_no, status);
CREATE INDEX IF NOT EXISTS ix_redemption_codes_type_status ON redemption_codes (code_type, status);

CREATE TABLE IF NOT EXISTS user_quota_overrides (
    override_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    quota_key VARCHAR(48) NOT NULL,
    override_value_json VARCHAR NOT NULL,
    expires_at TIMESTAMP,
    reason VARCHAR(256) NOT NULL DEFAULT '',
    operator_user_id VARCHAR(36),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_user_quota_overrides_user_key ON user_quota_overrides (user_id, quota_key);

CREATE TABLE IF NOT EXISTS announcements (
    announcement_id VARCHAR(36) PRIMARY KEY,
    title VARCHAR(160) NOT NULL,
    content VARCHAR NOT NULL,
    kind VARCHAR(16) NOT NULL DEFAULT 'INBOX',
    severity VARCHAR(16) NOT NULL DEFAULT 'INFO',
    target_plans_json VARCHAR NOT NULL DEFAULT '[]',
    status VARCHAR(16) NOT NULL DEFAULT 'DRAFT',
    starts_at TIMESTAMP,
    ends_at TIMESTAMP,
    created_by VARCHAR(36),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_announcements_status_starts ON announcements (status, starts_at);

CREATE TABLE IF NOT EXISTS announcement_reads (
    user_id VARCHAR(36) NOT NULL,
    announcement_id VARCHAR(36) NOT NULL,
    read_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, announcement_id)
);

CREATE TABLE IF NOT EXISTS platform_settings (
    setting_key VARCHAR(64) PRIMARY KEY,
    value_json VARCHAR NOT NULL,
    updated_by VARCHAR(36),
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ai_usage_events (
    usage_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36),
    agent_role VARCHAR(32) NOT NULL,
    symbol VARCHAR(32) DEFAULT '',
    engine_mode VARCHAR(32) NOT NULL DEFAULT '',
    model_name VARCHAR(80) NOT NULL DEFAULT '',
    status VARCHAR(24) NOT NULL DEFAULT 'OK',
    latency_ms INTEGER,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    credits_charged INTEGER NOT NULL DEFAULT 0,
    est_cost_cny DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_ai_usage_events_created ON ai_usage_events (created_at);
CREATE INDEX IF NOT EXISTS ix_ai_usage_events_user_created ON ai_usage_events (user_id, created_at);

-- ==============================================================================
-- PGC-AI ADR-004 + ADR-005 Unified Trading & Intelligence Agent Layer (Mirrors Alembic 0004)
-- ==============================================================================

ALTER TABLE user_watchlists ADD COLUMN IF NOT EXISTS origin_type VARCHAR(16) DEFAULT 'MANUAL';
ALTER TABLE user_watchlists ADD COLUMN IF NOT EXISTS agent_pick_id VARCHAR(36);
ALTER TABLE user_watchlists ADD COLUMN IF NOT EXISTS added_trade_date DATE;
CREATE INDEX IF NOT EXISTS ix_user_watchlists_origin ON user_watchlists (user_id, origin_type, group_name);

ALTER TABLE user_battle_plan_meta ADD COLUMN IF NOT EXISTS origin_type VARCHAR(16) DEFAULT 'MANUAL';
ALTER TABLE user_battle_plan_meta ADD COLUMN IF NOT EXISTS agent_run_id VARCHAR(36);
ALTER TABLE user_battle_plan_meta ADD COLUMN IF NOT EXISTS agent_pick_id VARCHAR(36);
CREATE INDEX IF NOT EXISTS ix_battle_plan_meta_origin ON user_battle_plan_meta (user_id, origin_type, plan_status);

CREATE TABLE IF NOT EXISTS intel_raw_items (
    item_id VARCHAR(64) PRIMARY KEY,
    market VARCHAR(8) DEFAULT 'CN_A',
    trade_date DATE NOT NULL,
    source_tier VARCHAR(16) DEFAULT 'PUBLIC_FEED',
    source_name VARCHAR(32) DEFAULT '',
    category VARCHAR(24) DEFAULT 'FLASH',
    title VARCHAR(256) NOT NULL,
    summary VARCHAR(1500) DEFAULT '',
    url VARCHAR(512) DEFAULT '',
    content_hash VARCHAR(64) NOT NULL,
    published_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    symbols_json VARCHAR DEFAULT '[]',
    themes_json VARCHAR DEFAULT '[]',
    atlas_tracks_json VARCHAR DEFAULT '[]',
    importance_score INTEGER DEFAULT 0,
    materiality_passed BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_intel_raw_market_date ON intel_raw_items (market, trade_date, published_at);
CREATE INDEX IF NOT EXISTS ix_intel_raw_content_hash ON intel_raw_items (content_hash);

CREATE TABLE IF NOT EXISTS intel_agent_catalysts (
    catalyst_id VARCHAR(36) PRIMARY KEY,
    run_id VARCHAR(36) NOT NULL,
    market VARCHAR(8) DEFAULT 'CN_A',
    trade_date DATE NOT NULL,
    title VARCHAR(160) NOT NULL,
    event_type VARCHAR(24) DEFAULT '题材催化',
    strength VARCHAR(16) DEFAULT 'MEDIUM',
    direction VARCHAR(16) DEFAULT 'BULL',
    summary VARCHAR(1000) DEFAULT '',
    themes_json VARCHAR DEFAULT '[]',
    atlas_track_key VARCHAR(48) DEFAULT '',
    atlas_part_id VARCHAR(48) DEFAULT '',
    evidence_item_ids_json VARCHAR DEFAULT '[]',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_intel_cat_run ON intel_agent_catalysts (run_id);
CREATE INDEX IF NOT EXISTS ix_intel_cat_date_strength ON intel_agent_catalysts (market, trade_date, strength);
CREATE INDEX IF NOT EXISTS ix_intel_cat_atlas ON intel_agent_catalysts (atlas_track_key, trade_date);

CREATE TABLE IF NOT EXISTS intel_agent_picks (
    pick_id VARCHAR(36) PRIMARY KEY,
    run_id VARCHAR(36) NOT NULL,
    catalyst_id VARCHAR(36) DEFAULT '',
    market VARCHAR(8) DEFAULT 'CN_A',
    trade_date DATE NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    name VARCHAR(32) DEFAULT '',
    industry VARCHAR(48) DEFAULT '',
    style_mode VARCHAR(24) DEFAULT 'short_mainline',
    grade VARCHAR(12) DEFAULT 'B',
    composite_score DOUBLE DEFAULT 0.0,
    quant_score DOUBLE DEFAULT 0.0,
    catalyst_score DOUBLE DEFAULT 0.0,
    conviction_summary VARCHAR(600) DEFAULT '',
    bull_points_json VARCHAR DEFAULT '[]',
    risk_counterpoints_json VARCHAR DEFAULT '[]',
    quant_facts_json VARCHAR DEFAULT '{}',
    strike_low DOUBLE DEFAULT 0.0,
    strike_high DOUBLE DEFAULT 0.0,
    stop_price DOUBLE DEFAULT 0.0,
    target_price DOUBLE DEFAULT 0.0,
    rr_ratio DOUBLE DEFAULT 0.0,
    atlas_track_key VARCHAR(48) DEFAULT '',
    atlas_part_id VARCHAR(48) DEFAULT '',
    arbitration_rule_id VARCHAR(48) DEFAULT '',
    auto_sync_eligible BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_intel_picks_run_grade ON intel_agent_picks (run_id, grade, composite_score);
CREATE INDEX IF NOT EXISTS ix_intel_picks_symbol_date ON intel_agent_picks (market, symbol, trade_date);

CREATE TABLE IF NOT EXISTS user_trading_profiles (
    user_id VARCHAR(36) PRIMARY KEY,
    capital_tier VARCHAR(16) DEFAULT 'MID',
    primary_style VARCHAR(32) DEFAULT 'emotion_cycle',
    preferred_style VARCHAR(24) DEFAULT 'short_mainline',
    max_single_pos_pct DOUBLE DEFAULT 25.0,
    max_drawdown_alert_pct DOUBLE DEFAULT 10.0,
    enable_intraday_sentinel BOOLEAN DEFAULT TRUE,
    enable_auction_check BOOLEAN DEFAULT TRUE,
    auto_sync_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    sync_watchlist BOOLEAN DEFAULT TRUE,
    sync_research_pool BOOLEAN DEFAULT TRUE,
    sync_review_plan BOOLEAN DEFAULT TRUE,
    watchlist_retention_days INTEGER DEFAULT 3,
    last_synced_run_id VARCHAR(36) DEFAULT '',
    last_synced_trade_date DATE,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 0032. Existing profiles keep explicit choices. Missing consent never opts in.
UPDATE user_trading_profiles SET auto_sync_enabled = FALSE WHERE auto_sync_enabled IS NULL;
ALTER TABLE user_trading_profiles ALTER COLUMN auto_sync_enabled SET DEFAULT FALSE;
ALTER TABLE user_trading_profiles ALTER COLUMN auto_sync_enabled SET NOT NULL;

CREATE TABLE IF NOT EXISTS user_advisor_profile_versions (
    user_id VARCHAR(64) NOT NULL, revision INTEGER NOT NULL,
    payload TEXT NOT NULL, recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY(user_id,revision)
);

CREATE TABLE IF NOT EXISTS user_agent_sync_log (
    sync_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    trade_date DATE NOT NULL,
    run_id VARCHAR(36) DEFAULT '',
    pick_id VARCHAR(36) DEFAULT '',
    symbol VARCHAR(32) NOT NULL,
    target_module VARCHAR(24) NOT NULL,
    status VARCHAR(16) DEFAULT 'ACTIVE',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_user_agent_sync_unique ON user_agent_sync_log (user_id, trade_date, symbol, target_module);
CREATE INDEX IF NOT EXISTS ix_user_agent_sync_status ON user_agent_sync_log (user_id, target_module, status);

CREATE TABLE IF NOT EXISTS agent_daily_briefs (
    brief_id VARCHAR(36) PRIMARY KEY,
    market VARCHAR(8) DEFAULT 'CN_A',
    trade_date DATE NOT NULL,
    slot_kind VARCHAR(24) NOT NULL,
    owner_user_id VARCHAR(36) DEFAULT '',
    run_id VARCHAR(36) DEFAULT '',
    emotion_stage VARCHAR(24) DEFAULT '',
    index_regime VARCHAR(24) DEFAULT '',
    arbitration_rule_id VARCHAR(48) DEFAULT '',
    position_cap_pct INTEGER DEFAULT 50,
    engine_mode VARCHAR(32) DEFAULT '',
    title VARCHAR(160) DEFAULT '',
    summary_md VARCHAR DEFAULT '',
    structured_json VARCHAR DEFAULT '{}',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_agent_briefs_lookup ON agent_daily_briefs (market, trade_date, slot_kind, owner_user_id);

CREATE TABLE IF NOT EXISTS agent_sessions (
    session_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    market VARCHAR(8) DEFAULT 'CN_A',
    asset_class VARCHAR(16) DEFAULT 'EQUITY',
    symbol VARCHAR(32) DEFAULT '',
    title VARCHAR(120) DEFAULT '',
    active_personas_json VARCHAR DEFAULT '[]',
    last_message_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_agent_sessions_user ON agent_sessions (user_id, market, last_message_at);

CREATE TABLE IF NOT EXISTS agent_runs (
    run_id VARCHAR(36) PRIMARY KEY,
    session_id VARCHAR(36) DEFAULT '',
    owner_user_id VARCHAR(36) DEFAULT '',
    market VARCHAR(8) DEFAULT 'CN_A',
    trade_date DATE NOT NULL,
    run_kind VARCHAR(32) NOT NULL,
    style_mode VARCHAR(24) DEFAULT 'short_mainline',
    symbol VARCHAR(32) DEFAULT '',
    query_text VARCHAR(500) DEFAULT '',
    status VARCHAR(16) DEFAULT 'RUNNING',
    engine_mode VARCHAR(32) DEFAULT '',
    model_tier VARCHAR(16) DEFAULT 'ENGINE_B',
    brief_title VARCHAR(160) DEFAULT '',
    brief_summary VARCHAR(2000) DEFAULT '',
    gate_snapshot_json VARCHAR DEFAULT '{}',
    steps_json VARCHAR DEFAULT '[]',
    tool_trace_json VARCHAR DEFAULT '[]',
    personas_debate_json VARCHAR DEFAULT '[]',
    source_stats_json VARCHAR DEFAULT '{}',
    latency_ms INTEGER DEFAULT 0,
    token_in INTEGER DEFAULT 0,
    token_out INTEGER DEFAULT 0,
    error_message VARCHAR(500) DEFAULT '',
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    finished_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_agent_runs_market_kind ON agent_runs (market, trade_date, run_kind);
CREATE INDEX IF NOT EXISTS ix_agent_runs_owner ON agent_runs (owner_user_id, started_at);

CREATE TABLE IF NOT EXISTS agent_proposals (
    proposal_id VARCHAR(36) PRIMARY KEY,
    run_id VARCHAR(36) DEFAULT '',
    brief_id VARCHAR(36) DEFAULT '',
    user_id VARCHAR(36) DEFAULT '',
    market VARCHAR(8) DEFAULT 'CN_A',
    asset_class VARCHAR(16) DEFAULT 'EQUITY',
    symbol VARCHAR(32) DEFAULT '',
    name VARCHAR(32) DEFAULT '',
    proposal_type VARCHAR(32) NOT NULL,
    title VARCHAR(160) DEFAULT '',
    rationale VARCHAR(1200) DEFAULT '',
    payload_json VARCHAR DEFAULT '{}',
    risk_check_json VARCHAR DEFAULT '{}',
    status VARCHAR(24) DEFAULT 'PENDING',
    target_ref_id VARCHAR(64) DEFAULT '',
    expires_at TIMESTAMP,
    resolved_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_agent_proposals_user_status ON agent_proposals (user_id, status, created_at);

CREATE TABLE IF NOT EXISTS agent_decision_ledger (
    decision_id VARCHAR(36) PRIMARY KEY,
    run_id VARCHAR(36) DEFAULT '',
    proposal_id VARCHAR(36) DEFAULT '',
    pick_id VARCHAR(36) DEFAULT '',
    user_id VARCHAR(36) DEFAULT '',
    market VARCHAR(8) DEFAULT 'CN_A',
    trade_date DATE NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    name VARCHAR(32) DEFAULT '',
    action_verdict VARCHAR(24) NOT NULL,
    primary_persona VARCHAR(32) DEFAULT '',
    arbitration_rule_id VARCHAR(48) DEFAULT '',
    emotion_stage VARCHAR(24) DEFAULT '',
    ref_price DOUBLE DEFAULT 0.0,
    stop_price DOUBLE DEFAULT 0.0,
    audit_status VARCHAR(16) DEFAULT 'PENDING',
    t1_open_pct DOUBLE,
    t1_high_pct DOUBLE,
    t1_close_pct DOUBLE,
    t3_close_pct DOUBLE,
    was_broken_board BOOLEAN,
    verdict_outcome VARCHAR(24) DEFAULT 'PENDING',
    audit_note VARCHAR(300) DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    audited_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_agent_ledger_date_status ON agent_decision_ledger (market, trade_date, audit_status);
CREATE INDEX IF NOT EXISTS ix_agent_ledger_user_date ON agent_decision_ledger (user_id, trade_date);

CREATE TABLE IF NOT EXISTS agent_episodic_memories (
    memory_id VARCHAR(36) PRIMARY KEY,
    scope VARCHAR(16) DEFAULT 'PLATFORM',
    user_id VARCHAR(36) DEFAULT '',
    market VARCHAR(8) DEFAULT 'CN_A',
    source_decision_id VARCHAR(36) DEFAULT '',
    lesson_type VARCHAR(24) DEFAULT 'MISTAKE',
    emotion_stage VARCHAR(24) DEFAULT '',
    index_regime VARCHAR(24) DEFAULT '',
    persona_id VARCHAR(32) DEFAULT '',
    pattern_tag VARCHAR(64) DEFAULT '',
    title VARCHAR(120) DEFAULT '',
    lesson_text VARCHAR(500) DEFAULT '',
    weight DOUBLE DEFAULT 1.0,
    is_active BOOLEAN DEFAULT TRUE,
    trade_date DATE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_agent_memories_lookup ON agent_episodic_memories (scope, user_id, market, emotion_stage, is_active);

-- ==============================================================================
-- PGC-AI Notable Trader / KOL Stock Reviews & Scorecards (Mirrors Alembic 0005)
-- ==============================================================================

CREATE TABLE IF NOT EXISTS kol_authors (
    author_id VARCHAR(36) PRIMARY KEY,
    display_name VARCHAR(64) NOT NULL,
    tier VARCHAR(8) DEFAULT 'A',
    school_tag VARCHAR(48) DEFAULT '',
    platform_handles_json VARCHAR DEFAULT '{}',
    bio VARCHAR(400) DEFAULT '',
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_kol_authors_active_tier ON kol_authors (is_active, tier);

CREATE TABLE IF NOT EXISTS stock_kol_reviews (
    review_id VARCHAR(36) PRIMARY KEY,
    trade_date DATE NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    stock_name VARCHAR(32) DEFAULT '',
    author_id VARCHAR(36),
    author_name VARCHAR(64) NOT NULL,
    author_tier VARCHAR(8) DEFAULT 'B',
    source_platform VARCHAR(32) DEFAULT '',
    source_url VARCHAR(512) DEFAULT '',
    content_hash VARCHAR(64) NOT NULL,
    published_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    stance VARCHAR(16) DEFAULT 'DIVERGE',
    summary_text VARCHAR(600) DEFAULT '',
    key_levels_text VARCHAR(240) DEFAULT '',
    raw_excerpt VARCHAR(1200) DEFAULT '',
    is_ai_simulated BOOLEAN DEFAULT FALSE,
    crosscheck_grade VARCHAR(24) DEFAULT '',
    crosscheck_note VARCHAR(300) DEFAULT '',
    entry_close DOUBLE,
    t1_close_pct DOUBLE,
    t3_close_pct DOUBLE,
    outcome_status VARCHAR(16) DEFAULT 'PENDING',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_stock_kol_reviews_content_hash ON stock_kol_reviews (content_hash);
CREATE INDEX IF NOT EXISTS ix_stock_kol_reviews_symbol_date ON stock_kol_reviews (symbol, trade_date, published_at);
CREATE INDEX IF NOT EXISTS ix_stock_kol_reviews_author_outcome ON stock_kol_reviews (author_id, outcome_status, trade_date);

CREATE TABLE IF NOT EXISTS kol_scorecards (
    author_id VARCHAR(36) PRIMARY KEY,
    window_days INTEGER DEFAULT 30,
    total_calls INTEGER DEFAULT 0,
    verified_calls INTEGER DEFAULT 0,
    t1_win_rate DOUBLE DEFAULT 0.0,
    t1_avg_pct DOUBLE DEFAULT 0.0,
    t3_avg_pct DOUBLE DEFAULT 0.0,
    noodle_rate DOUBLE DEFAULT 0.0,
    reliability_tag VARCHAR(24) DEFAULT '样本积累中',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ==============================================================================
-- PGC-AI Dragon-Tiger Seat Aliases (Mirrors Alembic 0006)
-- ==============================================================================

CREATE TABLE IF NOT EXISTS lhb_seat_aliases (
    alias_id VARCHAR(36) PRIMARY KEY,
    seat_pattern VARCHAR(128) NOT NULL,
    normalized_pattern VARCHAR(128) NOT NULL,
    trader_name VARCHAR(64) NOT NULL,
    tier VARCHAR(8) DEFAULT 'A',
    style_tag VARCHAR(48) DEFAULT '',
    min_wan DOUBLE DEFAULT 1000.0,
    typical_wan DOUBLE DEFAULT 2500.0,
    shared_branch_risk BOOLEAN DEFAULT FALSE,
    is_active BOOLEAN DEFAULT TRUE,
    source VARCHAR(16) DEFAULT 'BUILTIN',
    note VARCHAR(300) DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_lhb_seat_aliases_norm ON lhb_seat_aliases (normalized_pattern);
CREATE INDEX IF NOT EXISTS ix_lhb_seat_aliases_trader ON lhb_seat_aliases (trader_name, is_active);

-- ==============================================================================
-- PGC-AI User Intel Follows & Alerts (Mirrors Alembic 0007)
-- ==============================================================================

CREATE TABLE IF NOT EXISTS user_intel_follows (
    follow_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    target_type VARCHAR(16) NOT NULL,
    target_key VARCHAR(128) NOT NULL,
    target_name VARCHAR(128) NOT NULL,
    note VARCHAR(240) DEFAULT '',
    last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_user_intel_follows_key ON user_intel_follows (user_id, target_type, target_key);
CREATE INDEX IF NOT EXISTS ix_user_intel_follows_user ON user_intel_follows (user_id, target_type, created_at);

-- ==============================================================================
-- PGC-AI ADR-006 Unified Single-Source OLAP Wide Tables (120-Day Rolling Window)
-- ==============================================================================

CREATE TABLE IF NOT EXISTS market_emotion_daily (
    trade_date DATE PRIMARY KEY,
    zt_cnt INTEGER DEFAULT 0,
    dt_cnt INTEGER DEFAULT 0,
    broken_cnt INTEGER DEFAULT 0,
    up_cnt INTEGER DEFAULT 0,
    down_cnt INTEGER DEFAULT 0,
    seal_rate DOUBLE DEFAULT 0.0,
    break_rate DOUBLE DEFAULT 0.0,
    promotion_rate DOUBLE DEFAULT 0.0,
    max_board INTEGER DEFAULT 0,
    deep_retrace_cnt INTEGER DEFAULT 0,
    market_amount_yi DOUBLE DEFAULT 0.0,
    emotion_score INTEGER DEFAULT 50,
    emotion_stage VARCHAR(24) DEFAULT 'ferment',
    stage_label VARCHAR(32) DEFAULT '',
    sh_above_ma10 BOOLEAN DEFAULT TRUE,
    sh_above_ma20 BOOLEAN DEFAULT TRUE,
    cy_above_ma10 BOOLEAN DEFAULT TRUE,
    cy_above_ma20 BOOLEAN DEFAULT TRUE,
    index_regime VARCHAR(16) DEFAULT 'NEUTRAL',
    source_mode VARCHAR(24) DEFAULT 'emoindic_daily',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS daily_valuation (
    trade_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    circ_mv_yi DOUBLE DEFAULT 0.0,
    free_mv_yi DOUBLE DEFAULT 0.0,
    total_mv_yi DOUBLE DEFAULT 0.0,
    turnover_rate DOUBLE DEFAULT 0.0,
    turnover_rate_f DOUBLE DEFAULT 0.0,
    volume_ratio DOUBLE DEFAULT 0.0,
    pe_ttm DOUBLE DEFAULT 0.0,
    pb DOUBLE DEFAULT 0.0,
    ps_ttm DOUBLE DEFAULT 0.0,
    dv_ratio DOUBLE DEFAULT 0.0,
    PRIMARY KEY (trade_date, symbol)
);
CREATE INDEX IF NOT EXISTS ix_daily_valuation_sym ON daily_valuation (symbol, trade_date);

CREATE TABLE IF NOT EXISTS daily_auction (
    trade_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    name VARCHAR(64) DEFAULT '',
    m_price DOUBLE DEFAULT 0.0,
    auc_pct_chg DOUBLE DEFAULT 0.0,
    auc_amt DOUBLE DEFAULT 0.0,
    auc_vol DOUBLE DEFAULT 0.0,
    auc_vol_ratio DOUBLE DEFAULT 0.0,
    auc_to_pre_vol_pct DOUBLE DEFAULT 0.0,
    auc_to_pre_auc_vol_ratio DOUBLE DEFAULT 0.0,
    auc_turnover_rate DOUBLE DEFAULT 0.0,
    open_bid_pct DOUBLE DEFAULT 0.0,
    auc_net DOUBLE DEFAULT 0.0,
    auc_buy DOUBLE DEFAULT 0.0,
    auc_sell DOUBLE DEFAULT 0.0,
    kp_nuke_flag BOOLEAN DEFAULT FALSE,
    PRIMARY KEY (trade_date, symbol)
);
CREATE INDEX IF NOT EXISTS ix_daily_auction_sym ON daily_auction (symbol, trade_date);

CREATE TABLE IF NOT EXISTS daily_auction_fd_frames (
    trade_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    ztwme_0920 DOUBLE DEFAULT 0.0,
    ztwme_0925 DOUBLE DEFAULT 0.0,
    seal_state VARCHAR(16) DEFAULT 'none',
    fd_ratio DOUBLE DEFAULT 0.0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS daily_auction_tick_features (
    trade_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    tail_60s_chg DOUBLE DEFAULT 0.0,
    drop_from_0920_peak DOUBLE DEFAULT 0.0,
    peak_pct_0920_0925 DOUBLE DEFAULT 0.0,
    pct_0920 DOUBLE DEFAULT 0.0,
    pct_0924 DOUBLE DEFAULT 0.0,
    pct_0925 DOUBLE DEFAULT 0.0,
    um_side_0925 VARCHAR(4) DEFAULT '',
    um_vol_ratio DOUBLE DEFAULT 0.0,
    late_smash_zt BOOLEAN DEFAULT FALSE,
    tail_pattern VARCHAR(24) DEFAULT 'STEADY',
    tick_count INTEGER DEFAULT 0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date, symbol)
);
CREATE INDEX IF NOT EXISTS ix_daily_auction_tick_features_sym
    ON daily_auction_tick_features (symbol, trade_date);

CREATE TABLE IF NOT EXISTS theme_kpl_members (
    trade_date DATE NOT NULL,
    theme_code VARCHAR(64) NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    theme_name VARCHAR(128) DEFAULT '',
    source VARCHAR(24) DEFAULT 'kpl',
    PRIMARY KEY (trade_date, theme_code, symbol)
);
CREATE INDEX IF NOT EXISTS ix_theme_kpl_members_sym ON theme_kpl_members (trade_date, symbol);

CREATE TABLE IF NOT EXISTS theme_daily_flow (
    trade_date DATE NOT NULL,
    theme_code VARCHAR(64) NOT NULL,
    theme_name VARCHAR(128) DEFAULT '',
    close_idx DOUBLE,
    pct_chg DOUBLE,
    mf_net_yi DOUBLE,
    amount_yi DOUBLE,
    above_ma10 BOOLEAN,
    zt_cnt INTEGER,
    cum_5d_pct DOUBLE,
    PRIMARY KEY (trade_date, theme_code)
);
CREATE INDEX IF NOT EXISTS ix_theme_daily_flow_name ON theme_daily_flow (trade_date, theme_name);

CREATE TABLE IF NOT EXISTS theme_auction_daily (
    trade_date DATE NOT NULL,
    theme_code VARCHAR(64) NOT NULL,
    theme_name VARCHAR(128) DEFAULT '',
    stock_count INTEGER DEFAULT 0,
    strong_cnt INTEGER DEFAULT 0,
    strong_ratio DOUBLE DEFAULT 0.0,
    auc_net DOUBLE DEFAULT 0.0,
    auc_buy DOUBLE DEFAULT 0.0,
    auc_sell DOUBLE DEFAULT 0.0,
    bs_ratio DOUBLE DEFAULT 0.0,
    out_ratio DOUBLE DEFAULT 0.5,
    avg_vr DOUBLE DEFAULT 0.0,
    avg_chg DOUBLE DEFAULT 0.0,
    sector_score INTEGER DEFAULT 10,
    is_emerging_small BOOLEAN DEFAULT FALSE,
    is_fake_strong BOOLEAN DEFAULT FALSE,
    PRIMARY KEY (trade_date, theme_code)
);

-- ==============================================================================
-- PGC-AI ADR-006 Unified Auction & Calibration OLTP Tables (Mirrors Alembic 0008)
-- ==============================================================================

CREATE TABLE IF NOT EXISTS auction_candidates_daily (
    candidate_id VARCHAR(64) PRIMARY KEY,
    trade_date DATE NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    name VARCHAR(64) DEFAULT '',
    strategy_tags_json VARCHAR DEFAULT '[]',
    hunter_score DOUBLE DEFAULT 0.0,
    hunter_grade VARCHAR(8) DEFAULT 'B',
    sector_name VARCHAR(128) DEFAULT '',
    sector_score INTEGER DEFAULT 10,
    peer_rank INTEGER DEFAULT 99,
    seal_state VARCHAR(16) DEFAULT 'none',
    chg_risk_flag BOOLEAN DEFAULT FALSE,
    gate_passed BOOLEAN DEFAULT TRUE,
    veto_reasons_json VARCHAR DEFAULT '[]',
    dual_ai_prob DOUBLE DEFAULT 0.0,
    dual_ai_raw DOUBLE DEFAULT 0.0,
    pro_score DOUBLE DEFAULT 0.0,
    k3_risk DOUBLE DEFAULT 0.0,
    dual_veto BOOLEAN DEFAULT FALSE,
    verdict_tier VARCHAR(24) DEFAULT 'CORE_MEAT',
    is_frozen BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_auction_candidates_date_sym ON auction_candidates_daily (trade_date, symbol);
CREATE INDEX IF NOT EXISTS ix_auction_candidates_rank ON auction_candidates_daily (trade_date, gate_passed, dual_ai_prob);

CREATE TABLE IF NOT EXISTS auction_ai_score_traces (
    trace_id VARCHAR(64) PRIMARY KEY,
    trade_date DATE NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    briefs_json VARCHAR DEFAULT '{}',
    market_ctx_json VARCHAR DEFAULT '{}',
    fewshot_ids_json VARCHAR DEFAULT '[]',
    pro_samples_json VARCHAR DEFAULT '[]',
    k3_samples_json VARCHAR DEFAULT '[]',
    pro_median DOUBLE DEFAULT 0.0,
    k3_median DOUBLE DEFAULT 0.0,
    band_adjust DOUBLE DEFAULT 0.0,
    ai_raw DOUBLE DEFAULT 0.0,
    ai_prob DOUBLE DEFAULT 0.0,
    model_routing_json VARCHAR DEFAULT '{}',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_auction_traces_date_sym ON auction_ai_score_traces (trade_date, symbol);

CREATE TABLE IF NOT EXISTS auction_ai_outcomes (
    outcome_id VARCHAR(64) PRIMARY KEY,
    trade_date DATE NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    entry_strategy VARCHAR(32) DEFAULT 'auction_hunter',
    ai_prob DOUBLE DEFAULT 0.0,
    hunter_score DOUBLE DEFAULT 0.0,
    sector_score INTEGER DEFAULT 10,
    t0_o2c_pct DOUBLE,
    t1_open_pct DOUBLE,
    t1_high_pct DOUBLE,
    t1_close_pct DOUBLE,
    is_t0_zt BOOLEAN DEFAULT FALSE,
    is_big_meat BOOLEAN DEFAULT FALSE,
    feature_vector_json VARCHAR DEFAULT '{}',
    audited_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_auction_outcomes_date_sym ON auction_ai_outcomes (trade_date, symbol);
CREATE INDEX IF NOT EXISTS ix_auction_outcomes_meat ON auction_ai_outcomes (trade_date, is_big_meat);

CREATE TABLE IF NOT EXISTS auction_calibration_bands (
    calib_id VARCHAR(64) PRIMARY KEY,
    as_of_date DATE NOT NULL,
    band_key VARCHAR(24) NOT NULL,
    sample_count INTEGER DEFAULT 0,
    empirical_win_rate DOUBLE DEFAULT 0.0,
    band_adjust DOUBLE DEFAULT 0.0,
    dynamic_factor_weights_json VARCHAR DEFAULT '{}',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_auction_calib_date_band ON auction_calibration_bands (as_of_date, band_key);

-- ==============================================================================
-- PGC-AI ADR-007 Dual-Engine Sector Discovery & 250-Day QFQ Selection OLAP Tables
-- ==============================================================================

CREATE TABLE IF NOT EXISTS stock_adj_factors (
    trade_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    adj_factor DOUBLE NOT NULL DEFAULT 1.0,
    PRIMARY KEY (trade_date, symbol)
);
CREATE INDEX IF NOT EXISTS ix_stock_adj_factors_sym ON stock_adj_factors (symbol, trade_date);

CREATE TABLE IF NOT EXISTS index_benchmark_daily (
    trade_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    name VARCHAR(32) DEFAULT '',
    close DOUBLE DEFAULT 0.0,
    pct_chg DOUBLE DEFAULT 0.0,
    amount_yi DOUBLE DEFAULT 0.0,
    ma10 DOUBLE DEFAULT 0.0,
    ma20 DOUBLE DEFAULT 0.0,
    ma60 DOUBLE DEFAULT 0.0,
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS etf_daily_flow (
    trade_date DATE NOT NULL,
    etf_symbol VARCHAR(16) NOT NULL,
    etf_name VARCHAR(64) DEFAULT '',
    super_sector_id VARCHAR(32) DEFAULT '',
    sub_sector_name VARCHAR(64) DEFAULT '',
    close DOUBLE DEFAULT 0.0,
    pct_chg DOUBLE DEFAULT 0.0,
    amount_yi DOUBLE DEFAULT 0.0,
    share_wan DOUBLE DEFAULT 0.0,
    share_chg_wan DOUBLE DEFAULT 0.0,
    est_net_inflow_yi DOUBLE DEFAULT 0.0,
    PRIMARY KEY (trade_date, etf_symbol)
);
CREATE INDEX IF NOT EXISTS ix_etf_daily_flow_sector ON etf_daily_flow (super_sector_id, trade_date);

CREATE TABLE IF NOT EXISTS stock_capital_flow_daily (
    trade_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    main_net_yi DOUBLE DEFAULT 0.0,
    super_large_net_yi DOUBLE DEFAULT 0.0,
    large_net_yi DOUBLE DEFAULT 0.0,
    main_net_pct DOUBLE DEFAULT 0.0,
    northbound_hold_yi DOUBLE DEFAULT 0.0,
    northbound_net_yi DOUBLE DEFAULT 0.0,
    margin_balance_yi DOUBLE DEFAULT 0.0,
    margin_net_buy_yi DOUBLE DEFAULT 0.0,
    source_flags VARCHAR(64) DEFAULT '',
    PRIMARY KEY (trade_date, symbol)
);
CREATE INDEX IF NOT EXISTS ix_stock_capflow_sym ON stock_capital_flow_daily (symbol, trade_date);

CREATE TABLE IF NOT EXISTS stock_fundamental_risk (
    as_of_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    report_period VARCHAR(16) DEFAULT '',
    roe_pct DOUBLE,
    rev_yoy_pct DOUBLE,
    net_profit_yoy_pct DOUBLE,
    forecast_type VARCHAR(32) DEFAULT '',
    forecast_profit_min_pct DOUBLE,
    forecast_profit_max_pct DOUBLE,
    next_disclosure_date DATE,
    holder_num INTEGER,
    holder_num_chg_pct DOUBLE,
    is_st_official BOOLEAN DEFAULT FALSE,
    is_suspended BOOLEAN DEFAULT FALSE,
    major_risk_flag BOOLEAN DEFAULT FALSE,
    risk_tags_json VARCHAR DEFAULT '[]',
    PRIMARY KEY (as_of_date, symbol)
);
CREATE INDEX IF NOT EXISTS ix_stock_fund_risk_sym ON stock_fundamental_risk (symbol, as_of_date);

CREATE TABLE IF NOT EXISTS sector_member_map (
    trade_date DATE NOT NULL,
    level VARCHAR(16) NOT NULL,
    sector_code VARCHAR(64) NOT NULL,
    sector_name VARCHAR(128) DEFAULT '',
    parent_sector_id VARCHAR(32) DEFAULT '',
    symbol VARCHAR(16) NOT NULL,
    source VARCHAR(24) DEFAULT '',
    PRIMARY KEY (trade_date, level, sector_code, symbol)
);
CREATE INDEX IF NOT EXISTS ix_sector_member_sym ON sector_member_map (trade_date, symbol, level);

CREATE TABLE IF NOT EXISTS sector_universe_daily (
    trade_date DATE NOT NULL,
    level VARCHAR(16) NOT NULL,
    sector_code VARCHAR(64) NOT NULL,
    sector_name VARCHAR(128) DEFAULT '',
    parent_sector_id VARCHAR(32) DEFAULT '',
    member_count INTEGER DEFAULT 0,
    adv_count INTEGER DEFAULT 0,
    red_ratio_pct DOUBLE DEFAULT 0.0,
    avg_pct DOUBLE DEFAULT 0.0,
    median_pct DOUBLE DEFAULT 0.0,
    rs_1d_pct DOUBLE DEFAULT 0.0,
    rs_5d_pct DOUBLE DEFAULT 0.0,
    rs_20d_pct DOUBLE DEFAULT 0.0,
    amount_yi DOUBLE DEFAULT 0.0,
    vol_ratio_5d DOUBLE DEFAULT 1.0,
    mkt_amt_share_pct DOUBLE DEFAULT 0.0,
    mf_net_yi DOUBLE DEFAULT 0.0,
    mf_net_5d_yi DOUBLE DEFAULT 0.0,
    etf_net_5d_yi DOUBLE DEFAULT 0.0,
    zt_cnt INTEGER DEFAULT 0,
    zt_sub_industries INTEGER DEFAULT 0,
    catalyst_cnt_72h INTEGER DEFAULT 0,
    close_idx DOUBLE DEFAULT 1000.0,
    above_ma10 BOOLEAN DEFAULT FALSE,
    above_ma20 BOOLEAN DEFAULT FALSE,
    rank_today INTEGER DEFAULT 999,
    rank_delta_3d INTEGER DEFAULT 0,
    resonance_score DOUBLE DEFAULT 0.0,
    lifecycle_stage VARCHAR(24) DEFAULT 'NEUTRAL',
    PRIMARY KEY (trade_date, level, sector_code)
);
CREATE INDEX IF NOT EXISTS ix_sector_universe_rank ON sector_universe_daily (trade_date, level, resonance_score);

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

-- 0015. Existing notes remain unclassified until a horizon is explicitly chosen on a new entry.
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS horizon VARCHAR(12) DEFAULT 'general';
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS check_history TEXT;
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS check_count INTEGER DEFAULT 0;
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS check_day DATE;
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS checked_at TIMESTAMP;
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS check_issue VARCHAR(24);
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS track_generation INTEGER DEFAULT 0;

-- 0016. Addressed copies must never populate legacy circle-visible fields.
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS direct_share_id VARCHAR(36);
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS direct_title VARCHAR(80);
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS direct_summary VARCHAR(300);
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS direct_at TIMESTAMP;
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS direct_members VARCHAR[];
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS direct_handles VARCHAR[];
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS share_archive TEXT;

-- 0017. Confirmed plans and signed-off conditions are private, append-only records.
CREATE TABLE IF NOT EXISTS user_plan_versions (
    user_id VARCHAR(64) NOT NULL,
    plan_id VARCHAR(32) NOT NULL,
    revision BIGINT NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    action VARCHAR(16) NOT NULL,
    payload TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY (user_id, plan_id, revision)
);

-- 0018. Keep member alert preferences and market-specific notification history.
CREATE TABLE IF NOT EXISTS user_alert_preferences (
    user_id VARCHAR(64) NOT NULL,
    market VARCHAR(8) NOT NULL,
    revision BIGINT NOT NULL,
    payload TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY (user_id, market, revision)
);

CREATE TABLE IF NOT EXISTS user_alert_history (
    user_id VARCHAR(64) NOT NULL,
    market VARCHAR(8) NOT NULL,
    event_id VARCHAR(32) NOT NULL,
    fingerprint VARCHAR(32) NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    priority SMALLINT NOT NULL,
    payload TEXT NOT NULL,
    first_at TIMESTAMP NOT NULL,
    last_at TIMESTAMP NOT NULL,
    hits INTEGER NOT NULL DEFAULT 1,
    read_at TIMESTAMP,
    snooze_until TIMESTAMP,
    feedback VARCHAR(12),
    PRIMARY KEY (user_id, market, event_id)
);
CREATE INDEX IF NOT EXISTS ix_alert_recent ON user_alert_history (user_id, market, last_at);
CREATE INDEX IF NOT EXISTS ix_alert_source ON user_alert_history (user_id, market, fingerprint);

-- 0019. Source timestamps, personal discovery receipts and versioned workspace choices.
CREATE TABLE IF NOT EXISTS intel_release_times (
    item_id VARCHAR(64) NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    released_at TIMESTAMP NOT NULL,
    first_seen TIMESTAMP NOT NULL,
    PRIMARY KEY (item_id, content_hash)
);
CREATE TABLE IF NOT EXISTS user_discovery_decisions (
    user_id VARCHAR(64) NOT NULL,
    market VARCHAR(8) NOT NULL,
    event_id VARCHAR(32) NOT NULL,
    revision BIGINT NOT NULL,
    choice VARCHAR(16) NOT NULL,
    comment_text TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY (user_id, market, event_id, revision)
);
CREATE INDEX IF NOT EXISTS ix_discovery_decisions ON user_discovery_decisions(user_id, market, recorded_at);
CREATE TABLE IF NOT EXISTS user_workspace_profiles (
    user_id VARCHAR(64) NOT NULL,
    market VARCHAR(8) NOT NULL,
    profile_id VARCHAR(32) NOT NULL,
    revision BIGINT NOT NULL,
    payload TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY (user_id, market, profile_id, revision)
);

-- 0020. Immutable personal reviews of sector decisions.
CREATE TABLE IF NOT EXISTS user_sector_reviews (
    user_id VARCHAR(64) NOT NULL,
    trade_date DATE NOT NULL,
    level VARCHAR(16) NOT NULL,
    sector_code VARCHAR(96) NOT NULL,
    revision INTEGER NOT NULL,
    outcome VARCHAR(24) NOT NULL,
    reason VARCHAR(24) NOT NULL,
    note TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY (user_id, trade_date, level, sector_code, revision)
);

-- Append-only analytic close, written exclusively by the quant worker on a verified final publication.
CREATE TABLE IF NOT EXISTS sector_close_archive (
    trade_date DATE NOT NULL,
    level VARCHAR(16) NOT NULL,
    ruleset VARCHAR(32) NOT NULL,
    payload JSON NOT NULL,
    published_at TIMESTAMP NOT NULL,
    PRIMARY KEY (trade_date, level)
);

-- Original end-of-day strategy scans. No backfills from research results.
CREATE TABLE IF NOT EXISTS strategy_close_archive (
    trade_date DATE PRIMARY KEY,
    picks JSON NOT NULL,
    ruleset VARCHAR(32) NOT NULL,
    payload JSON NOT NULL,
    published_at TIMESTAMP NOT NULL
);

-- 0021. Member strategy experiments and optional personalized ranking.
CREATE TABLE IF NOT EXISTS user_strategy_experiments (
    user_id VARCHAR(64) NOT NULL,
    experiment_id VARCHAR(32) NOT NULL,
    revision BIGINT NOT NULL,
    label VARCHAR(48) NOT NULL,
    archived BOOLEAN NOT NULL DEFAULT FALSE,
    specification TEXT NOT NULL,
    result TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY (user_id, experiment_id, revision)
);

CREATE TABLE IF NOT EXISTS user_screen_preferences (
    user_id VARCHAR(64) NOT NULL,
    revision BIGINT NOT NULL,
    enabled BOOLEAN NOT NULL,
    exclusions TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY (user_id, revision)
);

-- 0022. Private thesis changes, opt-in research defaults and tracking start time.
CREATE TABLE IF NOT EXISTS user_thesis_versions (
    user_id VARCHAR(64) NOT NULL,
    note_id VARCHAR(36) NOT NULL,
    revision INTEGER NOT NULL CHECK (revision>0),
    state VARCHAR(20) NOT NULL,
    reason TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY(user_id,note_id,revision)
);
CREATE INDEX IF NOT EXISTS idx_thesis_dates ON user_thesis_versions(user_id,recorded_at);
CREATE TABLE IF NOT EXISTS user_research_preferences (
    user_id VARCHAR(64) NOT NULL,
    revision INTEGER NOT NULL CHECK (revision>0),
    payload TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY(user_id,revision)
);
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS tracking_since TIMESTAMP;
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS news_checked_at TIMESTAMP;

-- 0023. Member library, editable memory and versioned research methods.
CREATE TABLE IF NOT EXISTS user_research_materials (
    user_id VARCHAR(64) NOT NULL,
    material_id VARCHAR(32) NOT NULL,
    revision INTEGER NOT NULL CHECK (revision>0),
    title VARCHAR(140) NOT NULL,
    kind VARCHAR(16) NOT NULL,
    symbol VARCHAR(16),
    archived BOOLEAN NOT NULL DEFAULT FALSE,
    payload TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY(user_id,material_id,revision)
);
CREATE TABLE IF NOT EXISTS user_method_versions (
    user_id VARCHAR(64) NOT NULL,
    method_id VARCHAR(32) NOT NULL,
    revision INTEGER NOT NULL CHECK (revision>0),
    title VARCHAR(140) NOT NULL,
    material_id VARCHAR(32) NOT NULL,
    material_revision INTEGER NOT NULL,
    active BOOLEAN NOT NULL DEFAULT FALSE,
    payload TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY(user_id,method_id,revision)
);
CREATE TABLE IF NOT EXISTS user_research_memories (
    user_id VARCHAR(64) NOT NULL,
    memory_id VARCHAR(32) NOT NULL,
    revision INTEGER NOT NULL CHECK (revision>0),
    category VARCHAR(20) NOT NULL,
    symbol VARCHAR(16),
    content TEXT NOT NULL,
    evidence_kind VARCHAR(16) NOT NULL,
    confirmed_at TIMESTAMP,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY(user_id,memory_id)
);

-- 0024. Member-authorized research queue, run receipts, delivery versions and action history.
CREATE TABLE IF NOT EXISTS user_research_jobs (
    user_id VARCHAR(64) NOT NULL,
    job_id VARCHAR(32) NOT NULL,
    revision INTEGER NOT NULL,
    status VARCHAR(16) NOT NULL,
    priority INTEGER NOT NULL,
    scheduled_at TIMESTAMP NOT NULL,
    expires_at TIMESTAMP NOT NULL,
    lease_until TIMESTAMP,
    attempt_id VARCHAR(32),
    issue VARCHAR(40),
    finished INTEGER NOT NULL DEFAULT 0,
    spent INTEGER NOT NULL DEFAULT 0,
    spec TEXT NOT NULL,
    digest VARCHAR(64) NOT NULL,
    authorized_cost INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    PRIMARY KEY(user_id,job_id)
);
CREATE INDEX IF NOT EXISTS idx_research_poll ON user_research_jobs(status,priority,scheduled_at);
CREATE TABLE IF NOT EXISTS user_research_actions (
    user_id VARCHAR(64) NOT NULL,
    job_id VARCHAR(32) NOT NULL,
    revision INTEGER NOT NULL,
    action VARCHAR(20) NOT NULL,
    status VARCHAR(16) NOT NULL,
    issue VARCHAR(40),
    payload TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY(user_id,job_id,revision)
);
CREATE TABLE IF NOT EXISTS user_research_reports (
    user_id VARCHAR(64) NOT NULL,
    job_id VARCHAR(32) NOT NULL,
    revision INTEGER NOT NULL,
    attempt_id VARCHAR(32) NOT NULL UNIQUE,
    digest VARCHAR(64) NOT NULL,
    cost INTEGER NOT NULL,
    provider VARCHAR(16) NOT NULL,
    captured_at TIMESTAMP NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY(user_id,job_id,revision)
);
CREATE INDEX IF NOT EXISTS idx_research_reuse ON user_research_reports(user_id,digest,recorded_at);
CREATE TABLE IF NOT EXISTS user_research_billing (
    user_id VARCHAR(64) NOT NULL,
    job_id VARCHAR(32) NOT NULL,
    attempt_id VARCHAR(32) NOT NULL UNIQUE,
    provider VARCHAR(16) NOT NULL,
    status VARCHAR(16) NOT NULL,
    reserved INTEGER NOT NULL,
    settled INTEGER NOT NULL DEFAULT 0,
    issue VARCHAR(40),
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    PRIMARY KEY(user_id,job_id,attempt_id)
);

-- 0025. Versioned member books, dated currency references and separate US execution records.
CREATE TABLE IF NOT EXISTS user_capital_events (
    user_id VARCHAR(64) NOT NULL,
    revision BIGINT NOT NULL CHECK (revision > 0),
    payload TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, revision)
);
CREATE TABLE IF NOT EXISTS user_us_journal (
    user_id VARCHAR(64) NOT NULL,
    book_id VARCHAR(32) NOT NULL,
    seq BIGINT NOT NULL CHECK (seq > 0),
    payload TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, book_id, seq)
);

-- 0026. Per-member immutable cross-market observations and dated reviews.
CREATE TABLE IF NOT EXISTS user_market_studies (
    user_id VARCHAR(64) NOT NULL,
    study_id VARCHAR(32) NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>0),
    us_symbol VARCHAR(16) NOT NULL,
    cn_symbol VARCHAR(12) NOT NULL,
    action VARCHAR(16) NOT NULL,
    payload TEXT NOT NULL,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY(user_id, study_id, revision)
);
CREATE INDEX IF NOT EXISTS idx_market_study_owner ON user_market_studies(user_id, recorded_at);

-- 0027. History of owner authorization for a server-managed personal research service.
CREATE TABLE IF NOT EXISTS user_research_access (
    user_id VARCHAR(64) NOT NULL,
    revision INTEGER NOT NULL,
    enabled BOOLEAN NOT NULL,
    service_type VARCHAR(16) NOT NULL,
    route_fingerprint VARCHAR(64),
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY(user_id,revision)
);

-- Worker-only OLAP history. Retain original rows for each verified exchange-code correction.
CREATE TABLE IF NOT EXISTS market_symbol_corrections (
    run_id VARCHAR(36) NOT NULL,
    relation_name VARCHAR NOT NULL,
    trade_date DATE NOT NULL,
    period VARCHAR NOT NULL,
    original_symbol VARCHAR NOT NULL,
    canonical_symbol VARCHAR NOT NULL,
    original_row VARCHAR NOT NULL,
    corrected_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (run_id, relation_name, trade_date, period, original_symbol)
);

-- Dated collection evidence is local to the market writer, alongside the raw observations.
CREATE TABLE IF NOT EXISTS market_feed_receipts (
    receipt_id VARCHAR(36) PRIMARY KEY,
    trade_date DATE NOT NULL,
    requested_at TIMESTAMPTZ NOT NULL,
    received_at TIMESTAMPTZ NOT NULL,
    is_close BOOLEAN NOT NULL,
    submitted INTEGER NOT NULL,
    accepted INTEGER NOT NULL,
    rejected INTEGER NOT NULL,
    conflicts INTEGER NOT NULL,
    missing_fields INTEGER NOT NULL,
    examples VARCHAR NOT NULL
);

-- 0028. Immutable quality reports and tracked exceptions.
CREATE TABLE IF NOT EXISTS admin_quality_runs (
    run_id VARCHAR(36) PRIMARY KEY,
    actor_id VARCHAR(36) NOT NULL,
    captured_at TIMESTAMP NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_admin_quality_runs_time ON admin_quality_runs (captured_at);
CREATE TABLE IF NOT EXISTS admin_quality_cases (
    case_id VARCHAR(36) PRIMARY KEY,
    check_key VARCHAR(64) NOT NULL,
    first_run VARCHAR(36) NOT NULL REFERENCES admin_quality_runs(run_id),
    last_run VARCHAR(36) NOT NULL REFERENCES admin_quality_runs(run_id),
    opened_by VARCHAR(36) NOT NULL,
    opened_at TIMESTAMP NOT NULL,
    reviewed_at TIMESTAMP,
    reviewed_by VARCHAR(36),
    revision INTEGER NOT NULL DEFAULT 1,
    state VARCHAR(16) NOT NULL,
    active_key VARCHAR(64) UNIQUE
);

-- 0029. Store explicit plan outcomes without personal prompts, account details or amounts.
CREATE TABLE IF NOT EXISTS admin_metric_exclusions (
    user_id VARCHAR(64) PRIMARY KEY,
    changed_by VARCHAR(64) NOT NULL,
    recorded_at TIMESTAMP NOT NULL
);
CREATE TABLE IF NOT EXISTS user_plan_measures (
    user_id VARCHAR(64) NOT NULL,
    plan_id VARCHAR(32) NOT NULL,
    revision INTEGER NOT NULL,
    generation INTEGER NOT NULL,
    scenario INTEGER,
    discovered_at TIMESTAMP,
    confirmed_at TIMESTAMP NOT NULL,
    tracked_at TIMESTAMP,
    recorded_at TIMESTAMP NOT NULL,
    conclusive BOOLEAN,
    observed VARCHAR(12),
    alert_field VARCHAR(12),
    alert_result VARCHAR(12),
    PRIMARY KEY(user_id, plan_id, revision)
);
CREATE INDEX IF NOT EXISTS ix_plan_measures_period ON user_plan_measures(recorded_at,user_id);

-- 0030. Versioned research evaluation runs on fixed public cases.
CREATE TABLE IF NOT EXISTS admin_research_assessments (
    run_id VARCHAR(36) PRIMARY KEY,
    actor_id VARCHAR(64) NOT NULL,
    version INT NOT NULL DEFAULT 1,
    slot_id INTEGER UNIQUE,
    state VARCHAR(16) NOT NULL,
    submitted_at TIMESTAMP NOT NULL,
    expires_at TIMESTAMP NOT NULL,
    lease_until TIMESTAMP,
    updated_at TIMESTAMP NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_assessment_created ON admin_research_assessments (submitted_at);

-- 0033. A deleted memory cannot later authorize different content under the same id.
CREATE TABLE IF NOT EXISTS user_issued_memory_keys (
    user_id VARCHAR(64) NOT NULL,
    memory_id VARCHAR(32) NOT NULL,
    PRIMARY KEY (user_id,memory_id)
);
INSERT INTO user_issued_memory_keys (user_id,memory_id)
    SELECT user_id,memory_id FROM user_research_memories
    UNION
    SELECT actor_user_id,resource_id FROM audit_logs
    WHERE resource_type='personal_research' AND action='memory_delete'
      AND actor_user_id IS NOT NULL AND length(resource_id)=32
    ON CONFLICT DO NOTHING;

-- 0034. An acknowledgement follows the private note. Repeated initialization is safe.
ALTER TABLE user_research_notes ADD COLUMN IF NOT EXISTS check_read_count INTEGER DEFAULT 0;
CREATE INDEX IF NOT EXISTS ix_research_notes_owner ON user_research_notes (user_id, created_at);
-- DuckDB has no partial indexes. A unique index also permits multiple unshared (NULL) rows.
CREATE UNIQUE INDEX IF NOT EXISTS ix_research_notes_direct_share ON user_research_notes (direct_share_id);

-- 0035. Save the state a member acted on, even if a later observation changes the inbox row.
CREATE TABLE IF NOT EXISTS user_alert_actions (
    user_id VARCHAR(64) NOT NULL,
    market VARCHAR(8) NOT NULL,
    action_id VARCHAR(32) NOT NULL,
    event_id VARCHAR(32) NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    action VARCHAR(12) NOT NULL,
    observed_at TIMESTAMP NOT NULL,
    hits INTEGER NOT NULL,
    payload TEXT NOT NULL,
    snooze_until TIMESTAMP,
    recorded_at TIMESTAMP NOT NULL,
    PRIMARY KEY (user_id, market, action_id)
);
CREATE INDEX IF NOT EXISTS ix_alert_actions_symbol ON user_alert_actions (user_id, market, symbol, recorded_at);

-- 0036 · simulated US entries and user-scoped submission receipts
ALTER TABLE us_option_positions ADD COLUMN IF NOT EXISTS entry_note VARCHAR(512) DEFAULT '';
UPDATE us_option_positions SET entry_note = '' WHERE entry_note IS NULL;
ALTER TABLE us_option_positions ALTER COLUMN entry_note SET DEFAULT '';
ALTER TABLE us_option_positions ALTER COLUMN entry_note SET NOT NULL;
CREATE TABLE IF NOT EXISTS user_us_position_receipts (
    user_id VARCHAR(64) NOT NULL,
    request_id VARCHAR(32) NOT NULL,
    digest VARCHAR(64) NOT NULL,
    position_ids TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL,
    PRIMARY KEY (user_id, request_id)
);

-- PGC-S39: Intraday strategy trigger timeline & post-trigger tracking (OLAP)
CREATE TABLE IF NOT EXISTS strategy_intraday_signals (
    trade_date DATE NOT NULL,
    strategy_id VARCHAR(32) NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    name VARCHAR(64) DEFAULT '',
    industry VARCHAR(64) DEFAULT '',
    strategy_track VARCHAR(24) DEFAULT 'SHORT_TERM',
    first_seen_at VARCHAR(8) NOT NULL,
    first_price DOUBLE NOT NULL,
    first_pct_chg DOUBLE NOT NULL,
    first_score DOUBLE DEFAULT 0.0,
    first_grade VARCHAR(8) DEFAULT 'B',
    first_signal_tag VARCHAR(64) DEFAULT '',
    first_reason VARCHAR(256) DEFAULT '',
    last_seen_at VARCHAR(8) NOT NULL,
    last_active_at VARCHAR(8) NOT NULL,
    exited_at VARCHAR(8) DEFAULT '',
    hit_count INTEGER DEFAULT 1,
    streak_count INTEGER DEFAULT 1,
    reentry_count INTEGER DEFAULT 0,
    status VARCHAR(16) DEFAULT 'ACTIVE',
    latest_price DOUBLE DEFAULT 0.0,
    latest_pct_chg DOUBLE DEFAULT 0.0,
    peak_price_after DOUBLE DEFAULT 0.0,
    peak_at VARCHAR(8) DEFAULT '',
    trough_price_after DOUBLE DEFAULT 0.0,
    trough_at VARCHAR(8) DEFAULT '',
    max_score DOUBLE DEFAULT 0.0,
    close_price DOUBLE,
    close_pct_chg DOUBLE,
    t1_close_price DOUBLE,
    t1_after_trigger_pct DOUBLE,
    events_json VARCHAR DEFAULT '[]',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date, strategy_id, symbol)
);
CREATE INDEX IF NOT EXISTS ix_strat_intraday_date_strat ON strategy_intraday_signals (trade_date, strategy_id, first_seen_at);
CREATE INDEX IF NOT EXISTS ix_strat_intraday_date_sym ON strategy_intraday_signals (trade_date, symbol);

-- 0037 · Global barrage (OLTP)
CREATE TABLE IF NOT EXISTS barrage_messages (
    message_id VARCHAR(32) PRIMARY KEY,
    channel VARCHAR(8) NOT NULL,
    user_id VARCHAR(64) NOT NULL,
    author_name VARCHAR(64) NOT NULL DEFAULT '',
    is_anonymous BOOLEAN NOT NULL DEFAULT FALSE,
    content VARCHAR(120) NOT NULL,
    stance VARCHAR(16) NOT NULL DEFAULT 'CHAT',
    symbol VARCHAR(32) NOT NULL DEFAULT '',
    symbol_name VARCHAR(64) NOT NULL DEFAULT '',
    symbol_market VARCHAR(8) NOT NULL DEFAULT '',
    mentions_json TEXT NOT NULL DEFAULT '[]',
    like_count INTEGER NOT NULL DEFAULT 0,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE,
    deleted_by VARCHAR(64) NOT NULL DEFAULT '',
    created_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_barrage_msg_channel_ts ON barrage_messages (channel, created_at);
CREATE INDEX IF NOT EXISTS ix_barrage_msg_sym_ts ON barrage_messages (symbol, created_at);

CREATE TABLE IF NOT EXISTS barrage_reactions (
    message_id VARCHAR(32) NOT NULL,
    user_id VARCHAR(64) NOT NULL,
    created_at TIMESTAMP NOT NULL,
    PRIMARY KEY (message_id, user_id)
);

CREATE TABLE IF NOT EXISTS barrage_mutes (
    user_id VARCHAR(64) PRIMARY KEY,
    muted_until TIMESTAMP,
    reason VARCHAR(160) NOT NULL DEFAULT '',
    muted_by VARCHAR(64) NOT NULL DEFAULT '',
    created_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS us_sector_etf_daily (
    trade_date DATE, symbol VARCHAR, name_cn VARCHAR, asset_kind VARCHAR, subtheme_code VARCHAR,
    open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, prev_close DOUBLE, pct_chg DOUBLE, volume DOUBLE,
    ret_5d DOUBLE, ret_20d DOUBLE, vol_ratio_5d DOUBLE, above_ma10 BOOLEAN, above_ma20 BOOLEAN,
    source VARCHAR, updated_at TIMESTAMP, PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS subtheme_daily_pulse (
    trade_date DATE, subtheme_code VARCHAR, subtheme_name VARCHAR, member_count INTEGER,
    adv_count INTEGER, red_ratio_pct DOUBLE, avg_pct DOUBLE, median_pct DOUBLE,
    rs_1d_pct DOUBLE, rs_5d_pct DOUBLE, rs_20d_pct DOUBLE, amount_yi DOUBLE, vol_ratio_5d DOUBLE,
    mf_net_yi DOUBLE, mf_net_5d_yi DOUBLE, zt_cnt INTEGER, strategy_cluster_cnt INTEGER,
    strategy_cluster_symbols_json VARCHAR, catalyst_cnt_72h INTEGER, us_etf_symbol VARCHAR,
    us_trade_date DATE, us_etf_ret_1d DOUBLE, us_etf_ret_5d DOUBLE, us_etf_ret_20d DOUBLE,
    rank_today INTEGER, rank_delta_3d INTEGER, early_ignition_score DOUBLE, stage VARCHAR,
    top_members_json VARCHAR, signal_reasons_json VARCHAR, updated_at TIMESTAMP,
    PRIMARY KEY (trade_date, subtheme_code)
);

CREATE TABLE IF NOT EXISTS daily_focus_ai_runs (
    run_id VARCHAR(36) PRIMARY KEY,
    market VARCHAR(8) NOT NULL DEFAULT 'CN_A' CHECK (market='CN_A'),
    trade_date DATE NOT NULL,
    kind VARCHAR(12) NOT NULL CHECK (kind IN ('AUTO','MANUAL','REPLAY')),
    request_key VARCHAR(96) NOT NULL,
    agent_run_id VARCHAR(36) UNIQUE,
    UNIQUE(market,trade_date,request_key),
    CHECK ((kind='AUTO') = (agent_run_id IS NOT NULL)),
    CHECK (kind<>'AUTO' OR (agent_run_id<>'' AND request_key='AUTO:' || CAST(trade_date AS VARCHAR))),
    CHECK (request_key LIKE kind || ':%' AND length(request_key)>length(kind)+1),
    status VARCHAR(20) NOT NULL CHECK (status IN ('QUEUED','RUNNING','COMPLETED','DEGRADED','BUDGET_CAPPED','FAILED')),
    created_at TIMESTAMP NOT NULL,
    cutoff_at TIMESTAMP NOT NULL,
    started_at TIMESTAMP,
    finished_at TIMESTAMP,
    published_at TIMESTAMP,
    call_started_at TIMESTAMP,
    lease_until TIMESTAMP,
    claim_no INTEGER NOT NULL DEFAULT 0 CHECK (claim_no>=0),
    post_commit_effects_status VARCHAR(12) NOT NULL DEFAULT 'SKIPPED' CHECK (post_commit_effects_status IN ('PENDING','DONE','SKIPPED')),
    CHECK (kind='AUTO' OR post_commit_effects_status='SKIPPED'),
    CHECK (status<>'RUNNING' OR (started_at IS NOT NULL AND lease_until IS NOT NULL)),
    CHECK (status IN ('QUEUED','RUNNING') OR (finished_at IS NOT NULL AND lease_until IS NULL)),
    CHECK ((published_at IS NOT NULL) = (kind IN ('AUTO','MANUAL') AND status IN ('COMPLETED','DEGRADED','BUDGET_CAPPED'))),
    CHECK (published_at IS NULL OR (published_at>=cutoff_at AND published_at>=created_at AND published_at>=finished_at)),
    ruleset_version VARCHAR(64) NOT NULL,
    prompt_version VARCHAR(64) NOT NULL,
    model_used VARCHAR(80) NOT NULL DEFAULT '',
    input_digest VARCHAR(64),
    input_manifest_json TEXT NOT NULL DEFAULT '{}',
    policy_json TEXT NOT NULL DEFAULT '{}',
    mainlines_json TEXT NOT NULL DEFAULT '{}',
    risk_snapshot_json TEXT NOT NULL DEFAULT '{}',
    usage_summary_json TEXT NOT NULL DEFAULT '{}',
    market_mainline_summary VARCHAR(240) NOT NULL DEFAULT '',
    candidate_count SMALLINT NOT NULL DEFAULT 0 CHECK (candidate_count BETWEEN 0 AND 18),
    selected_count SMALLINT NOT NULL DEFAULT 0 CHECK (selected_count BETWEEN 0 AND candidate_count),
    degrade_code VARCHAR(40) NOT NULL DEFAULT '',
    degrade_label VARCHAR(80) NOT NULL DEFAULT '',
    CHECK (status NOT IN ('DEGRADED','BUDGET_CAPPED') OR degrade_code<>''),
    CHECK (published_at IS NULL OR (input_digest IS NOT NULL AND length(input_digest)=64 AND input_manifest_json<>'{}'))
);

CREATE TABLE IF NOT EXISTS daily_focus_ai_verdicts (
    run_id VARCHAR(36) NOT NULL REFERENCES daily_focus_ai_runs(run_id),
    symbol VARCHAR(16) NOT NULL,
    PRIMARY KEY(run_id,symbol),
    name VARCHAR(64) NOT NULL,
    quant_tier CHAR(1) NOT NULL CHECK (quant_tier IN ('A','B','C')),
    quant_rank SMALLINT NOT NULL CHECK (quant_rank BETWEEN 1 AND 18),
    UNIQUE(run_id,quant_tier,quant_rank),
    source_codes_json TEXT NOT NULL DEFAULT '[]',
    eligible_tiers_json TEXT NOT NULL DEFAULT '[]',
    ai_verdict VARCHAR(8) CHECK (ai_verdict IN ('KEEP','PROMOTE','DEMOTE','REJECT')),
    requested_tier CHAR(1) CHECK (requested_tier IN ('A','B','C')),
    final_tier VARCHAR(8) NOT NULL CHECK (final_tier IN ('A','B','C','RESERVE','REJECTED')),
    final_rank SMALLINT,
    CHECK ((final_tier IN ('A','B','C') AND final_rank IS NOT NULL AND final_rank BETWEEN 1 AND 18)
        OR (final_tier IN ('RESERVE','REJECTED') AND final_rank IS NULL)),
    UNIQUE(run_id,final_tier,final_rank),
    CHECK ((COALESCE(ai_verdict,'')='REJECT') = (final_tier='REJECTED')),
    decision_code VARCHAR(40) NOT NULL DEFAULT '',
    mainline_tag VARCHAR(80) NOT NULL DEFAULT '',
    mainline_role VARCHAR(24) CHECK (mainline_role IN ('主线总龙','弹性先锋','容量中军','产业链扩散','低位潜伏','核心观察','伪核心杂毛')),
    catalyst_grade VARCHAR(24) CHECK (catalyst_grade IN ('HARD_EVENT','SECTOR_RESONANCE','DIFFUSION','WEAK_NOISE')),
    verdict_reason VARCHAR(80) NOT NULL DEFAULT '',
    invalidation VARCHAR(40) NOT NULL DEFAULT '',
    evidence_ids_json TEXT NOT NULL DEFAULT '[]',
    quant_facts_json TEXT NOT NULL DEFAULT '{}'
);
