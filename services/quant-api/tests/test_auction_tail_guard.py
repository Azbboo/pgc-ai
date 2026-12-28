"""V5 auction score boundaries, tail guards and archive/replay parity."""

import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors import meoz_flagship as flagship
from app.domains.auction import input_rows
from app.domains.auction import live_overlay_service as overlay
from app.domains.auction import pipeline_service as pipeline
from app.domains.auction import query_service as query
from app.domains.market.sessions import CN
from app.domains.strategy.history_loader import _load_market_history_bundle_unlocked
from app.engines.call_auction import (
    TAIL_PATTERN_LABELS,
    apply_tail_guard_to_candidate,
    build_8dim_stock_brief,
    compute_tail_score_adjustment,
    dual_scorer,
    eval_r03_leader_relay_auction,
    eval_r08_weak_to_strong_auction,
    eval_r09_anti_nuke_auction,
    extract_auction_tick_features,
    format_tail_feature_row,
    score_auction_hunter_candidates,
    score_candidates_dual_async,
    strategies,
)
from app.engines.strategy_arena import LEGACY_V1_PARAMS, evaluate_strategy_on_date
from app.storage.duckdb_client import DuckDBClient

SYM = "600001.SH"
DAY = "2026-12-04"
PREV = "2026-12-03"


def ticks(start=3.0, before=5.0, end=3.0, side="s"):
    return [
        {"time": "09:25:00", "auc_pct_chg": end, "um_side": side, "vol": 0, "unmatched_vol": 42},
        {"time": "09:20:00", "auc_pct_chg": start},
        {"time": "09:24:05", "auc_pct_chg": before},
    ]


@pytest.mark.parametrize(("sym", "limit"), [(SYM, 9.7), ("300001.SZ", 19.7), ("688001.SH", 19.7)])
def test_late_limit_break_is_severe_even_without_a_two_point_drop(sym, limit):
    feat = extract_auction_tick_features(sym, ticks(3, limit, limit - 1))
    assert feat["late_smash_zt"] and feat["tail_pattern"] == "SEVERE_DUMP"
    assert compute_tail_score_adjustment(feat) == (-18, True, "09:24涨停尾段砸开")
    assert not extract_auction_tick_features(sym, ticks(3, limit - 0.01, limit - 1))["late_smash_zt"]
    assert not extract_auction_tick_features(sym, ticks(limit, 3, 2))["late_smash_zt"]


@pytest.mark.parametrize(
    ("start", "before", "end", "side", "pattern", "delta"),
    [
        (1, 4, 2, "b", "SEVERE_DUMP", -18),
        (5.5, 2, 2, "s", "SEVERE_DUMP", -18),
        (2, 2.8, 2, "s", "MILD_FADE", -8),
        (3.5, 2, 2, "s", "MILD_FADE", -8),
        (2, 2, 2.8, " B ", "TAIL_SURGE", 6),
        (2, 2, 3.2, "s", "TAIL_SURGE", 6),
        (2, 2, 2.8, "?", "STEADY", 0),
        (3.6, 2, 2.8, "b", "STEADY", 0),
    ],
)
def test_tail_boundaries_and_archive_normalization(start, before, end, side, pattern, delta):
    raw = ticks(start, before, end, side) + [
        {"time": "09:15:00", "auc_pct_chg": 25},
        {"time": "09:24:06", "auc_pct_chg": 1},
        {"time": "09:19:99", "auc_pct_chg": 50},
        {"time": "09:25:01", "auc_pct_chg": -20},
    ]
    feat = extract_auction_tick_features(SYM, raw)
    assert feat["tick_count"] == 5
    assert feat["pct_0924"] == before and feat["peak_pct_0920_0925"] == max(start, before, end)
    assert feat["um_vol_ratio"] == 42 and feat["um_side_0925"] in ("", "b", "s")
    assert feat["tail_pattern"] == pattern and feat["tail_label"] == TAIL_PATTERN_LABELS[pattern]
    assert compute_tail_score_adjustment(feat)[:2] == (delta, delta == -18)
    assert feat == format_tail_feature_row({**feat, "tail_label": "", "tail_summary": "", "trade_date": DAY})
    assert feat["tail_summary"] == f"09:20 {start:+.1f}% → 09:24 {before:+.1f}% → 09:25 {end:+.1f}%"


def test_empty_invalid_and_sparse_observations():
    for raw in ([], [{"time": "09:14:59"}, {"time": "09:25:01"}, {"time": None}, {}]):
        assert extract_auction_tick_features(SYM, raw) == {}
    feat = extract_auction_tick_features(SYM, [{"time": "09:16:01", "auc_pct_chg": -1.33}])
    assert feat["pct_0920"] == feat["pct_0924"] == feat["pct_0925"] == -1.33
    bad = ticks(float("inf"), float("nan"), None)
    bad[0].update(vol=0, unmatched_vol=float("inf"))
    json.dumps(extract_auction_tick_features(SYM, bad), allow_nan=False)
    assert compute_tail_score_adjustment({"tick_count": 0, "tail_pattern": "SEVERE_DUMP"}) == (0, False, "")
    assert not apply_tail_guard_to_candidate({}, None)["tail_pattern"]


def auction_row(**overrides):
    return {
        "symbol": SYM,
        "name": "样本股",
        "auc_pct_chg": 3,
        "auc_amt": 1.5e8,
        "auc_vol_ratio": 3,
        "auc_to_pre_vol_pct": 5,
        "m_price": 10.3,
        "auc_vol": 10000,
        "auc_turnover_rate": 0.35,
        **overrides,
    }


def context(**prev):
    return dict(
        sector_result={},
        fd_map={},
        valuation_map={},
        prev_ctx={
            SYM: {"prev_sector_zt": 3, "prev_amount_yi": 10, "ret_10d": 12, **prev},
        },
    )


def hunter(**fields):
    return score_auction_hunter_candidates([auction_row(**fields)], **context())[0]


def test_hunter_v5_price_volume_and_asymmetric_momentum():
    assert not hunter(auc_pct_chg=7.01)
    assert not hunter(symbol="300001.SZ", auc_pct_chg=14.01)
    assert not hunter(auc_to_pre_vol_pct=12)
    assert hunter(auc_pct_chg=5.5)[0]["hunter_score"] == 94
    for pct in (5.51, 7):
        row = hunter(auc_pct_chg=pct)[0]
        assert row["price_score"] == 10 and row["chg_risk_flag"] and row["hunter_score"] == 74
    assert hunter(symbol="300001.SZ", auc_pct_chg=11)[0]["price_score"] == 30
    assert hunter(open_bid_pct=-1.2)[0]["hunter_score"] == 84
    assert hunter(auc_pct_chg=5, open_bid_pct=-1.2)[0]["hunter_score"] == 80
    assert hunter(auc_pct_chg=4.5, open_bid_pct=-0.5)[0]["hunter_score"] == 89
    assert hunter(auc_pct_chg=5, open_bid_pct=-0.5)[0]["hunter_score"] == 84
    assert hunter(open_bid_pct=1)[0]["hunter_score"] == 96
    assert hunter(auc_pct_chg=0)[0]["price_score"] == 16
    assert not hunter(auc_pct_chg=-0.01)
    assert [strategies._volume_score_composite(v, 3, 2e7) for v in (0, 0.3, 1, 2, 3)] == [6, 12, 19, 25, 30]
    assert [strategies._volume_score_composite(3, p, 2e7) for p in (0, 1.5, 3, 10, 12)] == [
        22,
        29,
        30,
        25,
        16,
    ]
    assert strategies._volume_score_composite(3, 3, 1e7) == 6
    assert [strategies._liquidity_commitment_bonus(a) for a in (4e7, 5e7, 1.5e8)] == [0, 2, 4]


def test_hunter_retains_demoted_candidate_below_entry_threshold_and_does_not_double_count():
    feat = extract_auction_tick_features(SYM, ticks())
    rows = [
        auction_row(auc_pct_chg=7),
        auction_row(symbol="600002.SH", auc_pct_chg=7, open_bid_pct=-0.5),
        auction_row(symbol="600003.SH", m_price=11, auc_pct_chg=10, auc_to_pre_vol_pct=14),
    ]
    picks, locked = score_auction_hunter_candidates(rows, **context(), tick_features_map={SYM: feat})
    assert [p["symbol"] for p in picks] == ["600002.SH", SYM]
    assert locked[0]["symbol"] == "600003.SH"
    row = picks[-1]
    assert row["hunter_grade"] == "B" and row["tail_hard_block"]
    assert row["score"] == row["hunter_score"] == 56
    assert row["tail_warning"] == "尾段砸盘警示(尾60s -2.0%)"
    assert apply_tail_guard_to_candidate(row, feat) == apply_tail_guard_to_candidate(row, None) == row
    mixed = {"strategy_tags": ["r09_anti_nuke", "auction_hunter"], "hunter_score": 80}
    assert apply_tail_guard_to_candidate(mixed, feat)["tail_hard_block"]


@pytest.mark.parametrize(
    ("strategy", "prev"),
    [
        (eval_r08_weak_to_strong_auction, {"prev_is_broken": True}),
        (eval_r03_leader_relay_auction, {"prev_boards": 3}),
    ],
)
def test_relay_and_weak_to_strong_apply_both_adjustments(strategy, prev):
    def run(feat=None, **fields):
        return strategy(
            [auction_row(**fields)], **context(**prev),
            params=LEGACY_V1_PARAMS["r03_leader_relay"] if strategy is eval_r03_leader_relay_auction else None,
            emotion_stage="start",
            tick_features_map={SYM: feat} if feat else None,
        )[0]

    base = run()["score"]
    assert run(open_bid_pct=-1.2)["score"] == pytest.approx(base - 10)
    assert run(auc_to_pre_vol_pct=12)["score"] == run(auc_to_pre_vol_pct=10)["score"] - 8
    assert run(extract_auction_tick_features(SYM, ticks(3, 4, 3)))["score"] == pytest.approx(base - 8)
    surge = run(extract_auction_tick_features(SYM, ticks(2, 2, 3.2)))
    assert surge["score"] == pytest.approx(base + 6)
    assert surge["hunter_grade"] == ("S" if surge["score"] >= 85 else "A")
    dumped = run(extract_auction_tick_features(SYM, ticks()))
    assert dumped["tail_hard_block"] and dumped["score"] == pytest.approx(base - 18)


def test_anti_nuke_keeps_metadata_without_static_or_tail_penalty():
    kwargs = dict(**context(prev_is_broken=True), emotion_stage="start", index_regime="NEUTRAL")
    row = auction_row(auc_pct_chg=-3)
    base = eval_r09_anti_nuke_auction([row], **kwargs)[0]
    for before in (-1, -2):
        feat = extract_auction_tick_features(SYM, ticks(-2, before, -3))
        guarded = eval_r09_anti_nuke_auction(
            [{**row, "open_bid_pct": -2}], **kwargs, tick_features_map={SYM: feat}
        )[0]
        assert guarded["score"] == base["score"] and guarded["tail_pattern"] == feat["tail_pattern"]
        assert not guarded["tail_hard_block"] and not guarded["tail_warning"]
        assert dual_scorer._quant_stat_fallback(guarded, {}, emotion_stage="start")[1] == 22


@pytest.mark.parametrize(
    ("risk", "veto", "tier"), [(15, False, "WATCH"), (75, False, "HIGH_RISK"), (15, True, "HIGH_RISK")]
)
async def test_dual_scorer_cannot_promote_blocked_candidate(monkeypatch, risk, veto, tier):
    cand = apply_tail_guard_to_candidate(
        {**hunter(open_bid_pct=1.21)[0], "gate_passed": True}, extract_auction_tick_features(SYM, ticks())
    )
    cand["brief"] = build_8dim_stock_brief(None, cand, trade_date=DAY, prev_ctx={})
    assert cand["brief"]["auction_metrics"]["open_bid_pct"] == 1.21
    trajectory = cand["brief"]["tail_trajectory"]
    assert trajectory["tail_pattern"] == "SEVERE_DUMP" and trajectory["tail_60s_chg"] == -2
    assert trajectory["tail_summary"] == cand["tail_summary"]
    assert "tail_trajectory" not in build_8dim_stock_brief(None, {}, trade_date=DAY, prev_ctx={})
    assert dual_scorer._quant_stat_fallback(cand, cand["brief"], emotion_stage="start")[1] == 82
    cand["veto_reasons"] = [cand["tail_warning"]]

    async def bullish(_url, _key, model, system, prompts, _temp):
        assert json.loads(prompts)["stock_brief"]["tail_trajectory"] == trajectory
        if model == "pro":
            return {"pro_score": 92, "thesis": "API"}
        assert "SEVERE_DUMP" in system and "r09_anti_nuke" in system
        return {"k3_risk": risk, "veto": veto, "risk_reason": "Redis"}

    monkeypatch.setattr(dual_scorer, "resolve_llm_for_tier", lambda tier, **kwargs: ("", tier, None))
    result = (
        await score_candidates_dual_async(
            None,
            [{**cand, "hunter_grade": "S"}],
            trade_date=DAY,
            market_ctx={"emotion_stage": "start"},
            llm_caller=bullish,
            samples=1,
        )
    )[0]
    assert result["pro_score"] == 92 and result["k3_risk"] == risk
    assert result["verdict_tier"] == tier and result["hunter_grade"] == "B"
    assert result["veto_reasons"].count(cand["tail_warning"]) == 1
    assert "API" not in result["pro_thesis"] and "Redis" not in result["risk_reason"]


def test_offline_mild_and_surge_adjustments():
    def scores(**changes):
        return dual_scorer._quant_stat_fallback({"hunter_score": 75, **changes}, {}, emotion_stage="start")

    assert scores(tail_pattern="TAIL_SURGE")[0] == scores()[0] + 4
    mild = scores(tail_pattern="MILD_FADE")
    assert mild[1] == scores()[1] + 12 and "竞价尾段回落" in mild[-1]


def test_batch_cache_chunking_partial_errors_and_invalid_rows(monkeypatch):
    cache, calls = {}, []
    cfg = SimpleNamespace(has_meoz_api_key=lambda: True)

    def save(key, value, *, ttl_seconds):
        assert ttl_seconds == 15
        cache[key] = value

    rt = SimpleNamespace(get_json=cache.get, set_json=save)
    monkeypatch.setattr(flagship, "get_redis_runtime", lambda cfg: rt)
    monkeypatch.setattr(flagship, "_is_cn_intraday", lambda: True)

    def fake_query(name, *, params, **kwargs):
        assert name == "daily_auc_detail" and params["tradedate"] == "20261204" and params["limit"] >= 500
        calls.append(params["symbols"])
        if len(calls) == 2:
            raise flagship.MeoZError("测试批次不可用")
        rows = []
        for code in params["symbols"].split(","):
            row = {"tradedate": DAY, "symbol": code, "m_price": 10.3, "auc_pct_chg": 3, "time": "09:25:00"}
            rows.extend(
                [
                    row,
                    {**row, "time": "09:20:01"},
                    {**row, "tradedate": PREV},
                    {**row, "m_price": 0},
                    {**row, "time": "09:25:01"},
                    {**row, "auc_pct_chg": "NaN"},
                    {**row, "symbol": "600999.SH"},
                ]
            )
        return rows, True

    monkeypatch.setattr(flagship, "_safe_flagship_query", fake_query)
    cached = ticks()
    cache["pgc:meoz:aucdetail:v3:600002.SH:20261204"] = cached
    syms = ["600001.sh", SYM, "600002.SH", "600003.SH", "600004.SH", "600005.SH", "600006.SH"]
    result = flagship.fetch_auction_tick_evolution_batch(syms, DAY, settings=cfg, chunk_size=2)
    assert calls == ["600001,600003", "600004,600005", "600006"]
    assert set(result) == {SYM, "600002.SH", "600003.SH", "600006.SH"}
    assert result["600002.SH"] == cached and [r["time"] for r in result[SYM]] == ["09:20:01", "09:25:00"]
    assert flagship.fetch_auction_tick_evolution(SYM, DAY, cfg) == result[SYM]
    cfg.has_meoz_api_key = lambda: False
    assert flagship.fetch_auction_tick_evolution_batch(syms, DAY, settings=cfg) == result
    assert len(calls) == 3


@pytest.fixture
def db():
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        yield store
    finally:
        store.close()


@pytest.fixture
def frozen_clock(monkeypatch):
    at = datetime(2026, 12, 4, 9, 25, 30, tzinfo=CN)
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return at.astimezone(tz)

    # These score goldens predate the sector floor and contain no sector constituents.
    monkeypatch.setattr(pipeline, "load_active_auction_params", lambda *a, **kw: LEGACY_V1_PARAMS)
    monkeypatch.setattr(pipeline, "datetime", Frozen)
    for module in (pipeline, overlay, input_rows):
        monkeypatch.setattr(module, "now_cn", lambda: at)
    return at


def test_pipeline_archive_frozen_overlay_and_arena_share_the_same_score(db, frozen_clock, monkeypatch):
    db.executemany(
        """INSERT INTO screener_daily_snapshot (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, amount_yi)
        VALUES (?, ?, '样本股', 10, 11, 10, 10, 10, 0, 10)""",
        [(PREV, SYM), (DAY, SYM)],
    )
    cfg = Settings()
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: True)
    adapter = Mock()
    adapter.fetch_daily_auc.return_value = [auction_row(tradedate=DAY, open_bid_pct=-1.2)]
    for method in ("fetch_auc_kp", "fetch_auc_kp_down", "fetch_daily_auc_fd", "fetch_theme_auc_kp"):
        getattr(adapter, method).return_value = []
    monkeypatch.setattr(input_rows, "get_meoz_adapter", lambda cfg: adapter)
    batch = Mock(return_value={SYM: ticks()})
    monkeypatch.setattr(pipeline, "fetch_auction_tick_evolution_batch", batch)
    result = pipeline.run_0925_auction_pipeline(db, cfg, trade_date=DAY, run_dual_ai=False)
    assert result["is_frozen"] and result["candidate_count"] == 1 and result["core_count"] == 0
    batch.assert_called_once_with([SYM], DAY, settings=cfg)
    record = db.fetchone_dict(
        "SELECT * FROM daily_auction_tick_features WHERE trade_date=? AND symbol=?", [DAY, SYM]
    )
    assert format_tail_feature_row(record) == extract_auction_tick_features(SYM, ticks())
    assert db.fetch_scalar("SELECT hunter_score FROM auction_candidates_daily") == 66
    snapshot = query.get_auction_matrix_payload(db, trade_date=DAY, settings=cfg)
    assert snapshot["is_frozen"]
    cand = snapshot["candidates"][0]
    assert cand["hunter_score"] == 66 and cand["hunter_grade"] == "B" and cand["verdict_tier"] == "HIGH_RISK"
    assert cand["tail_hard_block"] and cand["tail_warning"] in cand["veto_reasons"]
    assert cand["open_bid_pct"] == -1.2 and cand["tail_pattern"] == "SEVERE_DUMP"
    assert cand["tail_summary"] == cand["brief"]["tail_trajectory"]["tail_summary"]
    assert "_tail_guard_applied" not in cand

    bundle = _load_market_history_bundle_unlocked(db, max_days=5, as_of=DAY)
    assert bundle.auction_tick_features_by_date == {DAY: {SYM: format_tail_feature_row(record)}}
    assert bundle.auction_by_date[DAY][SYM]["auc_turnover_rate"] == 0.35
    pick = evaluate_strategy_on_date(bundle, "auction_hunter", LEGACY_V1_PARAMS["auction_hunter"], DAY)[0]
    assert pick["factors"]["open_bid_pct"] == -1.2 and pick["factors"]["tail_pattern"] == "SEVERE_DUMP"
    assert pick["score"] == cand["hunter_score"] and pick["grade"] == "B"
    assert not _load_market_history_bundle_unlocked(db, max_days=5, as_of=PREV).auction_tick_features_by_date
    assert pipeline.run_0925_auction_pipeline(db, cfg, trade_date=DAY)["unchanged"]
    batch.assert_called_once()


def test_loader_ignores_legacy_table_absence_and_bounds_remote_calls(db, monkeypatch):
    cfg = SimpleNamespace(has_meoz_api_key=lambda: True)
    batch = Mock(return_value={SYM: ticks()})
    monkeypatch.setattr(pipeline, "fetch_auction_tick_evolution_batch", batch)
    syms = [f"{600001 + i}.SH" for i in range(70)]

    def load(store=db, live=True, fetch=True):
        return pipeline._load_or_fetch_tick_features(
            store,
            cfg,
            DAY,
            [SYM, *syms],
            persist_olap=True,
            fetch_live_ticks=fetch,
            is_live_today=live,
        )

    assert not load(live=False) and not load(fetch=False)
    batch.assert_not_called()
    readonly = SimpleNamespace(read_only=True, fetchall_dicts=db.fetchall_dicts)
    assert load(readonly)[SYM]["tail_pattern"] == "SEVERE_DUMP"
    batch.assert_called_once_with(syms[:60], DAY, settings=cfg)
    assert db.fetch_scalar("SELECT count(*) FROM daily_auction_tick_features") == 0
    assert load()[SYM]["tick_count"] == 3
    assert load(live=False)[SYM]["tick_count"] == 3
    assert batch.call_count == 2
    db.execute("DROP TABLE daily_auction_tick_features")
    assert not load(live=False)
    assert load()[SYM]["tail_pattern"] == "SEVERE_DUMP"
    db.execute(
        """INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
        VALUES (?,?,'样本股',10,11,10,10,10,0)""",
        [DAY, SYM],
    )
    assert not _load_market_history_bundle_unlocked(db, max_days=5, as_of=DAY).auction_tick_features_by_date


def test_freeze_refreshes_a_cached_preview_without_a_final_tick(monkeypatch):
    class AtFreeze(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 4, 9, 25, 2, tzinfo=CN)

    key = "pgc:meoz:aucdetail:v3:600001.SH:20261204"
    cached = {key: [{"time": "09:24:55", "auc_pct_chg": 6}]}
    rt = SimpleNamespace(get_json_many=lambda keys: cached, set_json=Mock())
    final = dict(symbol=SYM, tradedate=DAY, m_price=10.3, time="09:25:00", auc_pct_chg=3)
    fetch = Mock(return_value=([final], True))
    monkeypatch.setattr(flagship, "datetime", AtFreeze)
    monkeypatch.setattr(flagship, "get_redis_runtime", lambda cfg: rt)
    monkeypatch.setattr(flagship, "_safe_flagship_query", fetch)
    cfg = SimpleNamespace(has_meoz_api_key=lambda: True)
    assert flagship.fetch_auction_tick_evolution_batch([SYM], DAY, settings=cfg)[SYM][-1]["auc_pct_chg"] == 3
    fetch.assert_called_once()
    rt.set_json.assert_called_once()


def test_preview_cannot_see_archive_or_future_ticks(db, monkeypatch):
    db.execute(
        """INSERT INTO daily_auction_tick_features(trade_date,symbol,tail_pattern,tick_count)
                  VALUES (?,?,'SEVERE_DUMP',3)""",
        [DAY, SYM],
    )
    monkeypatch.setattr(pipeline, "now_cn", lambda: datetime(2026, 12, 4, 9, 22, tzinfo=CN))
    monkeypatch.setattr(pipeline, "fetch_auction_tick_evolution_batch", Mock(return_value={SYM: ticks()}))
    cfg = SimpleNamespace(has_meoz_api_key=lambda: True)
    preview = pipeline._load_or_fetch_tick_features(
        db,
        cfg,
        DAY,
        [SYM],
        persist_olap=False,
        fetch_live_ticks=True,
        is_live_today=True,
    )
    assert preview[SYM]["tick_count"] == 1 and preview[SYM]["tail_pattern"] == "STEADY"
    assert db.fetch_scalar("SELECT tail_pattern FROM daily_auction_tick_features") == "SEVERE_DUMP"


def test_local_matrix_fetches_only_today_and_strips_internal_state(db, frozen_clock, monkeypatch):
    for day in (PREV, DAY):
        db.execute(
            """INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_pct_chg,auc_amt,auc_vol,
              auc_vol_ratio,auc_to_pre_vol_pct,open_bid_pct)
            VALUES (?,?,'样本股',10.3,3,150000000,100000,3,5,-1.2)""",
            [day, SYM],
        )
    cfg = Settings()
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: True)
    monkeypatch.setattr(input_rows, "get_meoz_adapter", lambda cfg: pytest.fail("unexpected daily fetch"))
    batch = Mock(return_value={SYM: ticks()})
    monkeypatch.setattr(pipeline, "fetch_auction_tick_evolution_batch", batch)
    for day, expected in ((PREV, 84), (DAY, 66)):
        data = query.get_auction_matrix_payload(db, trade_date=day, settings=cfg)
        row = data["candidates"][0]
        assert not data["is_frozen"] and row["hunter_score"] == expected
        assert "_tail_guard_applied" not in row and row["tail_hard_block"] == (day == DAY)
        assert query.get_redis_runtime(cfg).get_json(f"pgc:auction:localmtx:v5:{day}")
    batch.assert_called_once_with([SYM], DAY, settings=cfg)
    assert db.fetch_scalar("SELECT count(*) FROM daily_auction_tick_features") == 0


def test_matrix_reorders_before_top_30_even_for_priority_strategy(db, frozen_clock, monkeypatch):
    rows = [auction_row(symbol=f"{600001 + i}.SH") for i in range(31)]
    monkeypatch.setattr(pipeline, "_fetch_live_auction_inputs", lambda *a, **kw: (rows, {}, [], [], []))
    monkeypatch.setattr(pipeline, "load_active_auction_params", lambda *a, **kw: {"r03_leader_relay": LEGACY_V1_PARAMS["r03_leader_relay"]})
    prev = {row["symbol"]: {"prev_boards": 3, "prev_sector_zt": 3, "prev_amount_yi": 10, "ret_10d": 12} for row in rows}
    prev[SYM]["prev_is_broken"] = True
    prev[rows[-1]["symbol"]]["prev_boards"] = 4  # Unique to the top relay picks, outside the hunter cut.
    monkeypatch.setattr(pipeline, "_load_prev_context_map", lambda db, td: (PREV, prev))
    loader = Mock(return_value={SYM: extract_auction_tick_features(SYM, ticks())})
    monkeypatch.setattr(pipeline, "_load_or_fetch_tick_features", loader)
    result = pipeline.run_matrix_computation(
        db, Settings(), DAY, is_frozen=False, run_dual_ai=False, samples=1
    )
    assert loader.call_args.args[3][0] == SYM
    assert len(loader.call_args.args[3]) == 31
    assert len(result["candidates"]) == 30 and SYM not in {r["symbol"] for r in result["candidates"]}
