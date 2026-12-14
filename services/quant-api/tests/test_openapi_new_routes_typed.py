"""Guard all current and future operations without requiring git history at test time."""

from app.main import create_app

# Frozen exceptions from main (c61d842), including the original file and stream responses.
# Only legacy method + path pairs are exempt. A new verb on an old URL is checked.
LEGACY = frozenset(
    """\
GET /api/v1/admin/logs/export
GET /api/v1/admin/ops/agent-config
PUT /api/v1/admin/ops/agent-config
POST /api/v1/admin/ops/agent-trigger
POST /api/v1/agents/daily-review
POST /api/v1/agents/diagnose
POST /api/v1/agents/diagnose/stream
GET /api/v1/agents/history
POST /api/v1/agents/sentinel-brief
GET /api/v1/auction/dates
GET /api/v1/auction/matrix
GET /api/v1/auction/outcomes
POST /api/v1/auction/run
GET /api/v1/auction/sector-history/{theme_code}
GET /api/v1/auction/stock-history/{symbol}
GET /api/v1/auction/traces/{symbol}
GET /api/v1/deduction/auction-live-factors
GET /api/v1/echelon/board-ladder
GET /api/v1/echelon/safety-space
POST /api/v1/echelon/safety-space/simulate
GET /api/v1/intel/authors/scorecard
GET /api/v1/intel/clips
POST /api/v1/intel/clips/parse
DELETE /api/v1/intel/clips/{clip_id}
GET /api/v1/intel/follows
POST /api/v1/intel/follows
GET /api/v1/intel/follows/feed
POST /api/v1/intel/follows/mark-read
DELETE /api/v1/intel/follows/{follow_id}
GET /api/v1/intel/hot-ranks
GET /api/v1/intel/lhb/daily
GET /api/v1/intel/news
POST /api/v1/intel/refresh
GET /api/v1/intel/stock/{symbol}
GET /api/v1/kol/authors
POST /api/v1/kol/authors
DELETE /api/v1/kol/authors/{author_id}
GET /api/v1/kol/authors/{author_id}
PATCH /api/v1/kol/authors/{author_id}
POST /api/v1/kol/backfill-scorecards
POST /api/v1/kol/clips/public
GET /api/v1/kol/rankings
GET /api/v1/kol/reviews/recent
POST /api/v1/kol/stocks/batch-badges
POST /api/v1/kol/stocks/{symbol}/refresh
GET /api/v1/kol/stocks/{symbol}/reviews
POST /api/v1/kol/sync
GET /api/v1/market/auction-scan
GET /api/v1/market/broken-board-auction
GET /api/v1/market/drill-pack
GET /api/v1/market/emotion-minute
GET /api/v1/market/fundamentals/{symbol}
GET /api/v1/market/index-history
GET /api/v1/market/kline-markers/{symbol}
GET /api/v1/market/kline/{symbol}
GET /api/v1/market/limit-radar
GET /api/v1/market/search
POST /api/v1/market/sync-directory
GET /api/v1/monitor/rules
POST /api/v1/monitor/rules
DELETE /api/v1/monitor/rules/{rule_id}
PATCH /api/v1/monitor/rules/{rule_id}
GET /api/v1/research-pool
POST /api/v1/research-pool/add
POST /api/v1/research-pool/audit
POST /api/v1/research-pool/reanalyze
DELETE /api/v1/research-pool/{pool_id}
POST /api/v1/research-pool/{pool_id}/transition
PATCH /api/v1/research-pool/{symbol}/meta
GET /api/v1/review/daily-summary
POST /api/v1/review/diffusion-ai-deepdive
GET /api/v1/review/hardware-anatomy
GET /api/v1/review/holdings/stock/{symbol}
GET /api/v1/review/holdings/stocks
GET /api/v1/review/holdings/trader
GET /api/v1/review/holdings/traders
GET /api/v1/review/hotmoney-panoramic
POST /api/v1/review/panoramic-tracks
POST /api/v1/review/panoramic-tracks/generate
DELETE /api/v1/review/panoramic-tracks/public/{track_key}
POST /api/v1/review/panoramic-tracks/publish
DELETE /api/v1/review/panoramic-tracks/{track_key}
GET /api/v1/review/seat-dossier
GET /api/v1/review/seats/aliases
POST /api/v1/review/seats/aliases
DELETE /api/v1/review/seats/aliases/{alias_id}
PATCH /api/v1/review/seats/aliases/{alias_id}
POST /api/v1/review/seats/backfill
GET /api/v1/review/seats/emerging
GET /api/v1/review/seats/leaderboard
GET /api/v1/screener/first-board-pullback
GET /api/v1/screener/first-boards
POST /api/v1/screener/refresh
GET /api/v1/screener/volume
GET /api/v1/strategy/arena
GET /api/v1/strategy/evolution
POST /api/v1/strategy/evolution/proposals/{proposal_id}/action
POST /api/v1/strategy/evolution/run
GET /api/v1/strategy/history
GET /api/v1/strategy/performance
POST /api/v1/strategy/versions/{version_id}/retire
POST /api/v1/strategy/versions/{version_id}/rollback
POST /api/v1/system/import-snapshot
POST /api/v1/system/reseed
GET /api/v1/system/status
POST /api/v1/system/sync
GET /api/v1/theme-radar/board
GET /api/v1/theme-radar/{theme_symbol}/detail
GET /api/v1/themes/anomalies
GET /api/v1/themes/mainlines/compare
GET /api/v1/themes/resonance
GET /api/v1/themes/resonance/{sector_code}/history
GET /api/v1/themes/resonance/{sector_code}/members
GET /api/v1/trading-agent/atlas-overlays
GET /api/v1/trading-agent/briefings/latest
POST /api/v1/trading-agent/chat/stream
GET /api/v1/trading-agent/feed
GET /api/v1/trading-agent/ledger
GET /api/v1/trading-agent/memories
PATCH /api/v1/trading-agent/memories/{memory_id}
POST /api/v1/trading-agent/missions/stream
POST /api/v1/trading-agent/picks/{pick_id}/action
GET /api/v1/trading-agent/profile
PUT /api/v1/trading-agent/profile
GET /api/v1/trading-agent/proposals
POST /api/v1/trading-agent/proposals/{proposal_id}/resolve
GET /api/v1/trading-agent/review-picks
GET /api/v1/trading-agent/runs
GET /api/v1/trading-agent/runs/{run_id}
GET /api/v1/trading-agent/stock/{symbol}/verdict
GET /api/v1/us/events/{symbol}
DELETE /api/v1/us/monitor/rules/{rule_id}
DELETE /api/v1/us/positions/{position_id}
DELETE /api/v1/us/strategies/{strategy_id}
GET /api/v1/user/risk-book
PUT /api/v1/user/risk-book
POST /api/v1/user/slots/{slot_idx}/convert-log
""".splitlines()
)


def _typed(schema, models):
    if "$ref" in schema:
        return _typed(models[schema["$ref"].rsplit("/", 1)[-1]], models)
    if schema.get("type") == "array":
        return _typed(schema.get("items", {}), models)
    for union in ("anyOf", "oneOf", "allOf"):
        if union in schema:
            return all(_typed(branch, models) for branch in schema[union])
    return bool(schema.get("properties")) or schema.get("type") in {
        "boolean",
        "integer",
        "number",
        "string",
        "null",
    }


def test_all_new_success_responses_have_typed_schema():
    contract = create_app().openapi()
    models = contract["components"]["schemas"]
    missing = []
    for path, methods in contract["paths"].items():
        for method, operation in methods.items():
            key = f"{method.upper()} {path}"
            if key in LEGACY or "responses" not in operation:
                continue
            for status, response in operation["responses"].items():
                if status not in {"200", "201"}:
                    continue
                schema = response.get("content", {}).get("application/json", {}).get("schema", {})
                if not _typed(schema, models):
                    missing.append((key, status))
    assert not missing, missing
