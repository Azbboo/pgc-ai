"""Opening batch, independent reader snapshot, causal clocks and batch-scoped refusal handling."""

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.auction import hot_cache, input_rows, pipeline_service, query_service, stage_runner
from app.domains.auction import live_overlay_service as overlay
from app.domains.auction.time_rules import frozen_at_call
from app.domains.market.sessions import CN
from app.engines.call_auction import dual_scorer, llm_transport
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import INTRADAY_EVENTS_CHANNEL, auction_frozen_matrix_key
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-04"
SYMS = [f"60000{i}.SH" for i in range(1, 6)]
SYM = SYMS[0]


@pytest.fixture
def desk(monkeypatch, legacy_auction):
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v5")
    yield from make_desk(monkeypatch)


def make_desk(monkeypatch):
    cfg = Settings()
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    clock = SimpleNamespace(at=datetime(2026, 12, 4, 9, 25, 5, tzinfo=CN))
    adapter = Mock()
    adapter.fetch_daily_auc.return_value = [
        {
            "tradedate": DAY,
            "symbol": s,
            "name": "样本股",
            "m_price": 10.5 if s in SYMS[1:3] else 10.3,
            "auc_pct_chg": 5 if s in SYMS[1:3] else 3,  # two leaders validate the small sector
            "auc_amt": 1.5e8,
            "auc_vol_ratio": 3,
            "auc_to_pre_vol_pct": 5,
            "auc_vol": 10000,
            "auc_turnover_rate": 0.35,
        }
        for s in SYMS
    ]
    for fn in ("fetch_auc_kp", "fetch_auc_kp_down", "fetch_daily_auc_fd", "fetch_theme_auc_kp"):
        getattr(adapter, fn).return_value = []
    members = [{"theme_code": "T", "theme_name": "测试板块", "symbol": s} for s in SYMS]
    db.executemany(
        """INSERT INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, amount_yi)
        VALUES ('2026-12-03', ?, '样本股', 10, 11, 10, 10, 10, 0, 10)""",
        [(s,) for s in SYMS],
    )
    for module in (input_rows, pipeline_service, overlay):
        monkeypatch.setattr(module, "now_cn", lambda: clock.at)
    for module in (input_rows, overlay):
        monkeypatch.setattr(module, "load_theme_members_for_date", lambda *_: members)
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: True)
    monkeypatch.setattr(input_rows, "get_meoz_adapter", lambda _: adapter)
    monkeypatch.setattr(pipeline_service, "fetch_auction_tick_evolution_batch", lambda *_a, **_kw: {})
    monkeypatch.setattr(dual_scorer, "resolve_llm_for_tier", lambda *a, **kw: ("", "", None))
    rt = get_redis_runtime(cfg)
    monkeypatch.setattr(rt, "publish_event", Mock())
    try:
        yield db, cfg, clock, adapter, rt
    finally:
        db.close()


def test_pending_hot_matrix_on_reader_before_snapshot_and_sector_premium(desk, monkeypatch):
    db, cfg, clock, adapter, rt = desk
    result = stage_runner.run_0925_quant_freeze(db, cfg)
    assert result["candidate_count"] == 5 and result["theme_count"] == 1
    assert db.fetch_scalar("SELECT COUNT(*) FROM auction_ai_score_traces") == 5
    key = auction_frozen_matrix_key(" " + DAY)
    assert key == f"pgc:auction:frozen_matrix:v2:{DAY}"
    hot = rt.get_json(key)
    assert hot["ai_status"] == "pending" and hot["matched_auctions"][SYM] == 3
    assert rt.publish_event.call_args.args[0]["type"] == "auction_matrix_ready"
    assert rt.publish_event.call_args.kwargs["channel"] == INTRADAY_EVENTS_CHANNEL
    assert not hot_cache.save_hot_auction_matrix(cfg, DAY, {**hot, "candidates": [], "themes": []})
    assert hot_cache.load_hot_auction_matrix(cfg, DAY) == hot
    assert (
        query_service.get_auction_matrix_payload(db, settings=cfg)["ai_status_label"]
        == "量化秒出 · AI 评分中"
    )
    clock.at = clock.at.replace(minute=31)
    monkeypatch.setattr(
        overlay, "_fetch_fresh_intraday_quotes", lambda *_: {SYM: {"close": 11.33, "pct_chg": 13.3}}
    )
    from app.infra.oltp_store import DualLayerStorageClient

    reader = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        # The reader has a stale analytical snapshot but shares the committed candidate ledger.
        data = query_service.get_auction_matrix_payload(DualLayerStorageClient(reader, db), settings=cfg, sector="T")
        assert data["is_frozen"] and data["ai_status"] == "degraded"
        row = next(c for c in data["candidates"] if c["symbol"] == SYM)
        assert row["cur_price"] == 11.33 and row["after_auc_pct"] == 10
        assert data["sector_board"][0]["after_auc_premium"] == 10.3
        assert "trace_payload" not in row and "similar_cases" not in row
        adapter.fetch_daily_auc.assert_called_once()
    finally:
        reader.close()


def test_single_flight_until_freeze_and_no_future_cache(desk):
    db, cfg, clock, adapter, rt = desk
    for _ in range(2):
        data = query_service.get_auction_matrix_payload(db, settings=cfg)
        assert data["candidates"] and not data["is_frozen"] and data["ai_status"] == "pending"
        assert data["phase_label"] == "09:25 实时量化 · 等待定格"
        assert data["ai_status_label"] == "量化秒出 · 等待定格"
    adapter.fetch_daily_auc.assert_called_once()
    assert rt.get_json(f"pgc:auction:live_fallback:v5:auction-v5:{DAY}")
    assert db.fetch_scalar("SELECT count(*) FROM daily_auction") == 0
    clock.at = clock.at.replace(second=15)
    stage_runner.run_0925_quant_freeze(db, cfg)
    clock.at = clock.at.replace(second=10)
    assert not query_service.get_auction_matrix_payload(db, settings=cfg)["is_frozen"]


@pytest.mark.parametrize("recover", [True, False])
def test_enrich_exact_batch_with_no_second_fetch(desk, monkeypatch, recover):
    db, cfg, clock, adapter, rt = desk
    stage_runner.run_0925_quant_freeze(db, cfg)
    original = hot_cache.load_hot_auction_matrix(cfg, DAY)
    assert query_service.get_auction_matrix_payload(db, settings=cfg)["ai_status"] == "pending"
    if recover:
        rt.delete_key(auction_frozen_matrix_key(DAY))
        assert stage_runner.run_0925_quant_freeze(db, cfg)["unchanged"]
        assert hot_cache.load_hot_auction_matrix(cfg, DAY)["ai_status"] == "pending"
    clock.at = clock.at.replace(minute=26)

    async def score(db, rows, **kwargs):
        assert [c["brief"] for c in rows] == [c["brief"] for c in original["candidates"]]
        assert kwargs["samples"] == 3 and kwargs["is_live_today"]

        async def caller(*args):
            return {"pro_score": 92, "k3_risk": 16}

        return await dual_scorer.score_candidates_dual_async(db, rows, **kwargs, llm_caller=caller)

    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", score)
    result = stage_runner.run_0925_ai_enrichment(db, cfg)
    assert result["ai_status"] == "ready"
    assert rt.publish_event.call_args.args[0]["type"] == "auction_ai_ready"
    rows = db.fetchall_dicts("SELECT updated_at,pro_score,is_frozen FROM auction_candidates_daily")
    assert all(
        r["pro_score"] == 92 and r["is_frozen"] and frozen_at_call(DAY, r["updated_at"], clock.at)
        for r in rows
    )
    assert hot_cache.load_hot_auction_matrix(cfg, DAY)["ai_status_label"] == "AI 双通道已就绪"
    clock.at = clock.at.replace(minute=25, second=20)
    assert query_service.get_auction_matrix_payload(db, settings=cfg)["ai_status"] != "ready"
    clock.at = clock.at.replace(minute=27)
    rt.delete_key(auction_frozen_matrix_key(DAY))
    assert query_service.get_auction_matrix_payload(db, settings=cfg)["ai_status"] == "ready"
    adapter.fetch_daily_auc.assert_called_once()


@pytest.mark.parametrize("case", ["late_start", "late_response", "no_route", "late_commit"])
def test_no_late_or_degraded_overwrite(desk, monkeypatch, case):
    db, cfg, clock, adapter, rt = desk
    stage_runner.run_0925_quant_freeze(db, cfg)

    def stored():
        return (
            db.fetchall_dicts("SELECT * FROM auction_candidates_daily ORDER BY symbol"),
            db.fetchall_dicts("SELECT * FROM auction_ai_score_traces ORDER BY symbol"),
        )

    before = stored()
    late = clock.at.replace(minute=29, second=55)
    if case == "late_start":
        clock.at = late
        monkeypatch.setattr(stage_runner, "score_candidates_dual_async", Mock(side_effect=AssertionError()))
    if case in ("late_response", "late_commit"):

        async def score(db, rows, **kw):
            if case == "late_response":
                clock.at = late
            return [{**row, "engine_mode": "大模型双通道", "pro_score": 99} for row in rows]

        monkeypatch.setattr(stage_runner, "score_candidates_dual_async", score)
    if case == "late_commit":
        original = stage_runner.write_scores

        def slow_write(*args):
            original(*args)
            clock.at = late

        monkeypatch.setattr(stage_runner, "write_scores", slow_write)
    assert stage_runner.run_0925_ai_enrichment(db, cfg)["ai_status"] == "degraded"
    after = stored()
    assert after[0] == before[0] and frozen_at_call(DAY, before[0][0]["updated_at"], clock.at)
    for old, new in zip(before[1], after[1], strict=True):
        original = json.loads(old.pop("model_routing_json"))
        routing = json.loads(new.pop("model_routing_json"))
        assert new == old and original.items() <= routing.items()
        assert routing["ai_degraded_reason"] == ("no_route" if case == "no_route" else "timeout")
    assert hot_cache.load_hot_auction_matrix(cfg, DAY)["ai_status_label"] == "AI 通道受限 · 量化定格"
    assert rt.publish_event.call_args.args[0]["engine_mode"] == "量化规则视图"


@pytest.mark.parametrize("independent,blocked", [(False, False), (True, False), (True, True)])
async def test_forbidden_short_circuits_pool_and_independent_backup(monkeypatch, independent, blocked):
    calls = []

    def routes(tier, **kw):
        return ("https://example.invalid", "backup" if tier == "fallback" and independent else "main", "test")

    async def post(url, **kwargs):
        model = kwargs["json"]["model"]
        calls.append(model)
        await asyncio.sleep(0)
        code = 403 if model == "main" else (401 if blocked else 200)
        return httpx.Response(
            code,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": '{"pro_score":88,"k3_risk":22}'}}]},
        )

    client = SimpleNamespace(post=post, aclose=AsyncMock())
    factory = Mock(return_value=client)
    monkeypatch.setattr(llm_transport.httpx, "AsyncClient", factory)
    monkeypatch.setattr(dual_scorer, "resolve_llm_for_tier", routes)
    monkeypatch.setattr(dual_scorer, "should_degrade_llm_for_budget", lambda *a, **kw: (False, ""))
    monkeypatch.setattr(dual_scorer, "record_background_llm_usage", Mock())
    rows = await dual_scorer.score_candidates_dual_async(
        Mock(),
        [{"symbol": f"{600000 + i}.SH"} for i in range(15)],
        trade_date=DAY,
        market_ctx={},
    )
    factory.assert_called_once()
    client.aclose.assert_awaited_once()
    assert calls.count("main") == 2
    if independent and not blocked:
        assert all(r["engine_mode"] == "大模型双通道" and r["pro_score"] == 88 for r in rows)
        assert all(r["trace_payload"]["model_routing_json"]["failover"] for r in rows)
    else:
        assert len(calls) == (4 if independent else 2)
        assert all(r["ai_degraded_reason"] == "gateway_forbidden" for r in rows)


@pytest.mark.parametrize("code", [429, 502, None])
async def test_temporary_failures_retry_once(monkeypatch, code):
    async def fail(*_):
        if code is None:
            raise httpx.ReadTimeout("timeout")
        httpx.Response(code, request=httpx.Request("POST", "https://example.invalid")).raise_for_status()

    caller = AsyncMock(side_effect=fail)
    sleep = AsyncMock()
    monkeypatch.setattr(asyncio, "sleep", sleep)
    breaker = llm_transport.AuctionLlmCircuitBreaker(("", "", None), caller)
    assert await breaker.request(("", "main", None), "", "", 0.2, {}) is None
    sleep.assert_awaited_once_with(0.6)
    assert caller.await_count == 2 and breaker.temporary


def test_cache_rejects_mismatched_malformed_and_unavailable(desk, monkeypatch):
    db, cfg, clock, adapter, rt = desk
    stage_runner.run_0925_quant_freeze(db, cfg, expect_ai=False)
    key = auction_frozen_matrix_key(DAY)
    good = rt.get_json(key)
    assert good["ai_status"] == "quant_only"
    for invalid in (
        {"trade_date": "2026-12-03"},
        {"recorded_at_utc": "2026-12-04T01:30:00Z"},
        {"candidates": ["bad"]},
        {"ai_status": "other"},
        {"matched_auctions": {SYM: "NaN"}},
    ):
        rt.set_json(key, {**good, **invalid})
        assert hot_cache.load_hot_auction_matrix(cfg, DAY) is None
    monkeypatch.setattr(rt, "get_json", Mock(side_effect=ConnectionError))
    assert hot_cache.load_hot_auction_matrix(cfg, DAY) is None
    assert query_service.get_auction_matrix_payload(db, settings=cfg)["ai_status"] == "quant_only"


async def test_single_channel_keeps_missing_samples_empty(monkeypatch):
    monkeypatch.setattr(dual_scorer, "resolve_llm_for_tier", lambda tier, **kw: ("", tier, None))

    async def caller(url, key, model, *_):
        if model == "risk":
            return {"k3_risk": "not a number"}
        return {"pro_score": 90}

    rows = await dual_scorer.score_candidates_dual_async(
        Mock(), [{"symbol": SYM, "hunter_score": 70}], trade_date=DAY, market_ctx={}, llm_caller=caller
    )
    assert hot_cache.format_ai_status_label("ready", rows[0]["engine_mode"]) == "AI 单通道已就绪"
    assert rows[0]["trace_payload"]["k3_samples_json"] == []
    assert rows[0]["k3_risk"] == 22


def test_manual_freeze_populates_hot_quant_snapshot_without_model(desk):
    db, cfg, _, adapter, rt = desk
    result = pipeline_service.run_0925_auction_pipeline(db, cfg, trade_date=DAY, run_dual_ai=False)
    assert result["is_frozen"] and result["ai_status"] == "quant_only"
    assert hot_cache.load_hot_auction_matrix(cfg, DAY)["ai_status_label"] == "量化规则定格"
    assert pipeline_service.run_0925_auction_pipeline(db, cfg, trade_date=DAY)["unchanged"]
    adapter.fetch_daily_auc.assert_called_once()


def test_concurrent_manual_does_not_duplicate_scheduler_batch(desk):
    db, cfg, _, adapter, rt = desk
    lock = f"pgc:auction:lock:FREEZE_0925_QUANT:{DAY}"
    assert rt.acquire_single_flight(lock)
    assert pipeline_service.run_0925_auction_pipeline(db, cfg, trade_date=DAY)["skipped"] == "locked"
    assert not rt.acquire_single_flight(lock)
    adapter.fetch_daily_auc.assert_not_called()
    rt.release_single_flight(lock)


def test_temporary_scoring_failure_remains_pending_until_retry(desk, monkeypatch):
    db, cfg, _, adapter, rt = desk
    stage_runner.run_0925_quant_freeze(db, cfg)

    async def fail(db, head, **kwargs):
        return [{**r, "ai_degraded_reason": "temporary"} for r in head]

    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", fail)
    assert stage_runner.run_0925_ai_enrichment(db, cfg) == {"ok": False, "reason": "temporary"}
    assert hot_cache.load_hot_auction_matrix(cfg, DAY)["ai_status"] == "pending"
    assert rt.publish_event.call_count == 1


def test_tick_quota_does_not_skip_other_strategies_when_priority_list_is_long():
    def row(i, strategy):
        return {
            "symbol": f"{600000 + i}.SH",
            "strategy_id": strategy,
            "hunter_score": 95 - i / 10,
            "sector_score": 12,
        }

    priority = [row(i, "r08_weak_to_strong") for i in range(70)]
    others = [row(70, "r03_leader_relay"), row(71, "auction_hunter"), row(72, "r09_anti_nuke")]
    batch = pipeline_service._tick_shortlist(priority, [others[0]], [others[1]], [others[2]])
    assert len(batch) == len(set(batch)) == 60
    assert {r["symbol"] for r in priority[:25] + others} <= set(batch)


@pytest.mark.parametrize("alias", [True, False])
async def test_route_identity_and_consecutive_auth_refusals(monkeypatch, alias):
    route = ("HTTPS://EXAMPLE.invalid:443/v1/", "main", "sample")
    backup = ("https://example.invalid/v1" if alias else "https://example.invalid/V1", "main", "sample")
    assert (llm_transport.route_id(route) == llm_transport.route_id(backup)) is alias
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    responses = iter([401, None, 403, 403, 401, 403])
    calls = []

    async def fail(url, *_):
        calls.append(url)
        status = next(responses)
        if not status:
            raise httpx.ReadTimeout("timeout")
        httpx.Response(status, request=httpx.Request("POST", url)).raise_for_status()

    breaker = llm_transport.AuctionLlmCircuitBreaker(backup, fail)
    routing = {}
    for _ in range(2):
        await breaker.request(route, "", "", 0, routing)
    assert not breaker.forbidden and len(calls) == 3
    for _ in range(10):
        await breaker.request(route, "", "", 0, routing)
    assert breaker.forbidden and len(calls) == (4 if alias else 6)
    assert bool(routing.get("failover")) is not alias


async def test_concurrent_refusals_after_success_stay_open():
    calls = []
    route = ("https://example.invalid", "main", "sample")

    async def fail(url, *_):
        calls.append(url)
        if len(calls) == 1:
            return {"pro_score": 88}
        await asyncio.sleep(0.001)
        httpx.Response(401, request=httpx.Request("POST", url)).raise_for_status()

    breaker = llm_transport.AuctionLlmCircuitBreaker(route, fail)
    assert await breaker.request(route, "", "", 0, {})
    await asyncio.gather(*(breaker.request(route, "", "", 0, {}) for _ in range(30)))
    assert breaker.forbidden and 3 <= len(calls) <= 5


@pytest.mark.parametrize("mixed", [True, False])
def test_independent_failure_recovery_and_sanitized_diagnostics(desk, monkeypatch, mixed):
    db, cfg, clock, adapter, rt = desk
    stage_runner.run_0925_quant_freeze(db, cfg)
    monkeypatch.setattr(dual_scorer, "resolve_llm_for_tier", lambda tier, **kw: (
        "https://example.invalid", tier, None if mixed and tier == "fallback" else "sample"
    ))

    async def fail(url, key, model, *_):
        if mixed and model == "risk":
            raise httpx.ConnectError("unavailable")
        httpx.Response(403, request=httpx.Request("POST", url)).raise_for_status()

    async def score(db, head, **kw):
        return await dual_scorer.score_candidates_dual_async(db, head, **kw, llm_caller=fail)

    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", score)
    if mixed:
        assert stage_runner.run_0925_ai_enrichment(db, cfg) == {"ok": False, "reason": "temporary"}
        assert rt.get_json(auction_frozen_matrix_key(DAY))["ai_status"] == "pending"
        clock.at = clock.at.replace(minute=29, second=46)
    result = stage_runner.run_0925_ai_enrichment(db, cfg)
    assert result["ai_status"] == "degraded"
    hot = rt.get_json(auction_frozen_matrix_key(DAY))
    routing = json.loads(db.fetch_scalar("SELECT model_routing_json FROM auction_ai_score_traces LIMIT 1"))
    expected = "temporary" if mixed else "gateway_forbidden"
    assert hot["ai_degraded_reason"] == routing["ai_degraded_reason"] == expected
    assert hot["failover"] == bool(routing.get("failover")) == (not mixed)
    assert routing["channels"]["pro"]["primary"]["forbidden"]
    assert routing["channels"]["risk"]["primary"]["temporary"] == mixed
    assert "sample" not in json.dumps(routing)


@pytest.mark.parametrize(("risk", "gate", "veto"), [
    ({"k3_risk": 21, "veto": "false"}, True, False),
    ({"k3_risk": 21, "veto": "true"}, True, True),
    ({"k3_risk": 21, "veto": False}, False, True),
    ({"k3_risk": "bad", "veto": True}, True, False),
    ({"k3_risk": "bad", "veto": "false"}, True, False),
    ({"k3_risk": 21, "veto": "FALSE"}, True, False),
])
async def test_veto_requires_valid_risk_sample_and_explicit_boolean(monkeypatch, risk, gate, veto):
    monkeypatch.setattr(dual_scorer, "resolve_llm_for_tier", lambda tier, **kw: ("", tier, None))

    async def caller(url, key, model, *_):
        return risk if model == "risk" else {"pro_score": 90}

    row, = await dual_scorer.score_candidates_dual_async(
        Mock(), [{"symbol": SYM, "hunter_score": 70, "gate_passed": gate}],
        trade_date=DAY, market_ctx={}, llm_caller=caller,
    )
    assert row["dual_veto"] is veto
    if risk["k3_risk"] == "bad" or risk["veto"] == "FALSE":
        assert row["k3_risk"] == 22 and row["trace_payload"]["k3_samples_json"] == []
