"""Freeze and publish post-close watchlists with a single fenced owner."""

from alembic import op

revision = "0038_daily_focus_ai_verdicts"
down_revision = "0037_global_barrage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE daily_focus_ai_runs (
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
)""")
    op.execute("""CREATE TABLE daily_focus_ai_verdicts (
    run_id VARCHAR(36) NOT NULL REFERENCES daily_focus_ai_runs(run_id) ON DELETE RESTRICT,
    symbol VARCHAR(16) NOT NULL CHECK (symbol ~ '^[0-9]{6}[.](SH|SZ|BJ)$'),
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
)""")
    op.execute("""CREATE UNIQUE INDEX uq_focus_active_day ON daily_focus_ai_runs(market,trade_date)
                  WHERE status IN ('QUEUED','RUNNING')""")
    op.execute("""CREATE INDEX ix_focus_published ON daily_focus_ai_runs(market,trade_date,published_at DESC,run_id DESC)
                  WHERE published_at IS NOT NULL""")
    op.execute("""CREATE INDEX ix_focus_queue ON daily_focus_ai_runs(status,created_at)
                  WHERE status='QUEUED'""")


def downgrade() -> None:
    op.drop_table("daily_focus_ai_verdicts")
    op.drop_table("daily_focus_ai_runs")
