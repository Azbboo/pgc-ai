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

CREATE TABLE IF NOT EXISTS user_risk_book (
    user_id VARCHAR(32) PRIMARY KEY,
    sop_regime VARCHAR(128),
    sop_theme VARCHAR(128),
    sop_picks_json JSON,
    slots_json JSON NOT NULL,
    trade_logs_json JSON NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ==============================================================================
-- PGC-AI v2.0 Extensions (Multi-User Auth, Intraday Seesaw, Echelon & Sync Audit)
-- ==============================================================================

CREATE TABLE IF NOT EXISTS users (
    user_id VARCHAR(36) PRIMARY KEY,
    username VARCHAR(64) UNIQUE NOT NULL,
    display_name VARCHAR(64) NOT NULL,
    password_hash VARCHAR(256) NOT NULL,
    role VARCHAR(16) DEFAULT 'trader',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_login_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS refresh_tokens (
    token_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    token_hash VARCHAR(128) UNIQUE NOT NULL,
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
    symbol VARCHAR(12) NOT NULL,
    group_name VARCHAR(32) DEFAULT '默认自选',
    sort_order INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, symbol)
);

CREATE TABLE IF NOT EXISTS monitor_rules (
    rule_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    symbol VARCHAR(12) NOT NULL,
    name VARCHAR(32) NOT NULL,
    rule_type VARCHAR(24) NOT NULL,    -- PRICE_BELOW | PRICE_ABOVE | STOP_LOSS | PCT_SURGE | VOL_SPIKE
    threshold DOUBLE NOT NULL,
    note VARCHAR(256) DEFAULT '',
    enabled BOOLEAN DEFAULT TRUE,
    last_triggered_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_messages (
    msg_id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL,
    agent_role VARCHAR(24) NOT NULL,   -- sentinel | analyst | reviewer
    symbol VARCHAR(12) DEFAULT '',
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
