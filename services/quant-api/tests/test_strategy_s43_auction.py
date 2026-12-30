"""Auction inputs, opening-rank causality and matching live/replay decisions."""

import json
from datetime import datetime
from unittest.mock import Mock

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.auction import input_rows
from app.domains.auction import pipeline_service as pipeline
from app.domains.auction import sector_members_helper as live
from app.domains.strategy import performance, repository
from app.domains.strategy.opportunities import opportunities, resonance
from app.engines.call_auction import (
    dual_scorer,
    eval_r03_leader_relay_auction,
    eval_r08_weak_to_strong_auction,
    eval_r09_anti_nuke_auction,
    score_auction_hunter_candidates,
)
from app.engines.strategy_arena import STRATEGY_BY_ID
from app.engines.strategy_arena.auction_context import prior_board
from app.engines.strategy_arena.evaluators_auction import _prepare_auction_inputs
from app.engines.strategy_arena.models import EvalContext
from app.engines.strategy_arena.stock_dna import (
    compute_stock_dna,
    is_bar_broken_board,
    is_bar_sealed_limit_up,
)
from app.storage.duckdb_client import DuckDBClient
from tests.strategy_activation_samples import seed_retired_fixture
from tests.test_strategy_dna_v2 import AUCTIONS, DAYS, DUMP, PREV, SEALED, SYM, TD, market, picks

HUNTER = "auction_hunter"


@pytest.fixture(autouse=True)
def legacy_matrix(monkeypatch, legacy_auction):
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v5")



@pytest.fixture
def db():
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        yield store
    finally:
        store.close()


def context(b, sid):
    return EvalContext(b, STRATEGY_BY_ID[sid]["default_params"], TD, b.date_to_idx[TD],
                       b.bars_by_date[TD], "start", 58, {}, {}, 70)


@pytest.mark.parametrize("sid", (*AUCTIONS, HUNTER))
def test_opening_ignores_close_emotion_benchmark_and_valuation(sid):
    b = market(sid)
    options = {"min_sector_score": 10} if sid == HUNTER else {}
    b.emotion_by_date[PREV].update(emotion_score=58, index_regime="NEUTRAL")
    b.valuation_by_date[PREV] = {SYM: {"circ_mv_yi": 150}}
    pick, = picks(b, sid, **options)
    assert (pick["emotion_stage"], pick["emotion_temp"]) == ("start", 58)
    assert pick["factors"]["main_net_yi"] is None
    assert pick["sector_zt_count"] == pick["factors"]["prev_sector_zt"]
    b.emotion_by_date[TD].update(emotion_stage="ebb", index_regime="BEAR", emotion_score=8)
    b.valuation_by_date[TD][SYM]["circ_mv_yi"] = 1
    b.benchmark_by_date[TD] = {"000300.SH": {"close": 1}}
    assert picks(b, sid, **options) == [pick]
    b.valuation_by_date.pop(PREV)
    assert picks(b, sid, **options)
    b.valuation_by_date[PREV] = {SYM: {"circ_mv_yi": 1}}
    assert not picks(b, sid, **options)
    if sid in AUCTIONS:
        b.valuation_by_date.clear()
        b.emotion_by_date[PREV]["emotion_stage"] = "ebb"
        assert not picks(b, sid)


def test_hunter_matches_original_scorer_and_only_auction_volume_breaks_ties():
    b = market(HUNTER)
    other = "600002.SH"
    b.auction_by_date[TD][other] = dict(b.auction_by_date[TD][SYM], symbol=other, auc_amt=2e8)
    b.bars_by_sym[other] = {}
    for d in DAYS:
        row = dict(b.bars_by_sym[SYM][d], symbol=other)
        b.bars_by_date[d].append(row)
        b.bars_by_sym[other][d] = row
    b.industry_map[other] = "银行"
    rows, sector, fd, prev, val, _, _ = _prepare_auction_inputs(context(b, HUNTER), hunter=True)
    raw, _ = score_auction_hunter_candidates(rows, sector_result=sector, fd_map=fd, prev_ctx=prev, valuation_map=val)
    expected = [(r["symbol"], r["hunter_score"], r["auc_amt_yi"], r["auc_pct_chg"]) for r in raw]
    assert expected == [(other, 94., 2., 3.), (SYM, 94., 1.5, 3.)]
    for changing in (SYM, other):
        b.bars_by_sym[changing][TD].update(close=80, vol=999, amount_yi=2000, pct_chg=9)
        b.capital_flow_by_date[TD] = {changing: {"main_net_yi": 50.}}
        b.symbol_sectors_by_date[TD] = {changing: [{"level": "SUPER", "sector_code": "SUPER_FIN_PROP"}]}
        b.theme_flow_by_date[TD] = {"银行": {"above_ma10": True, "mf_net_yi": 20}}
        result = picks(b, HUNTER, min_sector_score=10)
        assert [(r["symbol"], r["score"], r["amount_yi"], r["pct_chg"]) for r in result] == expected
        assert [r["rank_idx"] for r in result] == [1, 2]
        assert all(r["factors"]["main_net_yi"] is None for r in result)


@pytest.mark.parametrize("close", [None, 0])
def test_missing_temperature_and_close_survive_persistence_and_history(db, monkeypatch, close):
    b = market(HUNTER)
    b.emotion_by_date.clear()
    b.pulse_by_date.clear()
    b.bars_by_sym[SYM][TD]["close"] = close
    b.evaluation_days = 1
    seed_retired_fixture(db, HUNTER)
    v = next(v for v in repository.list_strategy_versions(db, "RETIRED") if v["strategy_id"] == HUNTER)
    v["params"]["min_sector_score"] = 10
    pick, = picks(b, HUNTER, min_sector_score=10)
    assert pick["factors"]["close_price"] is None and pick["price"] == 10.3
    repository._persist_version_picks_and_outcomes(db, b, v)
    assert db.fetchall_tuples("SELECT emotion_stage, emotion_temp FROM strategy_daily_picks") == [("unknown", None)]
    monkeypatch.setattr(performance, "_ensure_arena_bootstrapped", lambda *a, **kw: DAYS)
    row, = performance.get_strategy_history_payload(db, strategy_id=HUNTER)["items"]
    assert row["t0_o2c_pct"] is None and row["emotion_temp"] is None


@pytest.mark.parametrize("offset,expected", [(5, True), (20, True), (21, False)])
def test_reclaim_is_identical_in_live_and_replay(db, monkeypatch, offset, expected):
    sid = AUCTIONS[0]
    b = market(sid)
    b.bars_by_sym[SYM][PREV].update(close=10.2, high=10.22, pct_chg=2)
    sealed_day = DAYS[-1 - offset]
    b.limits_by_date[sealed_day] = {SYM: SEALED}
    monkeypatch.setattr(live, "prior_session", lambda d: DAYS[DAYS.index(d) - 1])
    db.executemany(
        """INSERT INTO screener_daily_snapshot VALUES (?,?,'测试股份',10,?,9.86,?,10,?,100,10,1)""",
        [(d, SYM, bar["high"], bar["close"], bar["pct_chg"]) for d, bar in b.bars_by_sym[SYM].items() if d < TD],
    )
    db.execute("INSERT INTO limit_pool_history(trade_date,symbol,name) VALUES (?,?,'测试股份')", [sealed_day, SYM])
    prev_day, prev = live.load_prev_context_map(db, TD)
    rows, sector, fd, historical, val, _, _ = _prepare_auction_inputs(context(b, sid))
    assert prev_day == PREV and prev[SYM]["prev_two_day_zt_reclaim"] is expected
    assert historical[SYM]["prev_two_day_zt_reclaim"] is expected
    opened = eval_r08_weak_to_strong_auction(
        rows, prev_ctx=prev, valuation_map=val, sector_result=sector, fd_map=fd,
        emotion_stage="start", params=STRATEGY_BY_ID[sid]["default_params"],
    )
    replay = picks(b, sid)
    assert bool(replay) is expected
    assert [r["score"] for r in opened] == [r["score"] for r in replay]


@pytest.mark.parametrize("sid,scorer,limit", [
    (AUCTIONS[0], eval_r08_weak_to_strong_auction, 25),
    (AUCTIONS[1], eval_r03_leader_relay_auction, 20),
])
def test_tail_guard_precedes_strategy_limit_in_matrix_and_replay(db, monkeypatch, sid, scorer, limit):
    row = market(sid).auction_by_date[TD][SYM]
    rows = [dict(row, symbol=f"{600001 + i}.SH", auc_vol_ratio=0, auc_amt=1.5e8 - i * 1e6) for i in range(limit + 1)]
    prev = {r["symbol"]: {"prev_is_broken": sid == AUCTIONS[0], "prev_amount_yi": 10, "prev_boards": 3, "ret_10d": 12}
            for r in rows}
    monkeypatch.setattr(pipeline, "_fetch_live_auction_inputs", lambda *a, **kw: (rows, {}, [], [], []))
    monkeypatch.setattr(pipeline, "_load_prev_context_map", lambda *a: (PREV, prev))
    monkeypatch.setattr(pipeline, "opening_context", lambda *a: {"emotion_stage": "start"})
    ticks = {SYM: DUMP}
    load = Mock(return_value=ticks)
    monkeypatch.setattr(pipeline, "_load_or_fetch_tick_features", load)
    result = pipeline.run_matrix_computation(db, Settings(), TD, is_frozen=False, run_dual_ai=False, samples=1)
    assert set(load.call_args.args[3]) == set(prev)
    replay = scorer(rows, prev_ctx=prev, valuation_map={}, sector_result={}, fd_map={}, emotion_stage="start",
                    params=STRATEGY_BY_ID[sid]["default_params"], tick_features_map=ticks)
    assert len(replay) == len(result["candidates"]) == limit
    assert {r["symbol"] for r in result["candidates"]} == {r["symbol"] for r in replay} == set(prev) - {SYM}


async def test_observation_only_cannot_issue_core_even_with_bullish_scores(monkeypatch):
    sid = AUCTIONS[2]
    row = market(sid).auction_by_date[TD][SYM]
    cand, = eval_r09_anti_nuke_auction(
        [row], prev_ctx={SYM: {"prev_is_broken": True, "prev_amount_yi": 10}},
        valuation_map={}, sector_result={}, fd_map={}, emotion_stage="start", index_regime="NEUTRAL",
        tick_features_map={SYM: DUMP},
    )
    assert not cand["tail_hard_block"] and cand["tail_pattern"] == "SEVERE_DUMP"

    async def bullish(_url, _key, model, *_):
        return {"pro_score": 98} if model == "pro" else {"k3_risk": 5, "veto": False}

    monkeypatch.setattr(dual_scorer, "resolve_llm_for_tier", lambda tier, **kwargs: ("", tier, None))
    for matched, expected in (([sid], "WATCH"), ([sid, HUNTER], "WATCH"), ([sid, AUCTIONS[0]], "CORE_MEAT")):
        result, = await dual_scorer.score_candidates_dual_async(
            None, [{**cand, "matched_strategies": matched}], trade_date=TD,
            market_ctx={"emotion_stage": "start"}, llm_caller=bullish, samples=1,
        )
        assert result["dual_ai_prob"] > 90 and result["verdict_tier"] == expected


def test_hunter_tail_block_reaches_resonance_and_opportunities():
    b = market(HUNTER)
    b.auction_tick_features_by_date[TD] = {SYM: DUMP}
    hunter, = picks(b, HUNTER, min_sector_score=10)
    assert hunter["factors"]["tail_hard_block"] and "dna_tag" in hunter["factors"]
    scans = {HUNTER: [hunter], "vol_breakout": picks(market(), "vol_breakout")}
    meta = [dict(strategy_id=k, name=k, short_name=k, stage_blocked=False, is_observation_demoted=False,
                 tracking={"guard": {"level": "normal", "weight": 1.}}) for k in scans]
    assert not resonance(scans, meta, "start")[0]
    blocked, = opportunities({HUNTER: [hunter]}, meta, "start")
    assert blocked["selection_blocked"] and blocked["core_paused"]


def test_limit_pool_overrules_near_limit_close_without_double_counting():
    b = market()
    bar = b.bars_by_sym[SYM][PREV]
    bar.update(prev_close=10, high=11, close=10.99)
    broken = {**SEALED, "is_break": True}
    b.limits_by_date[PREV] = {SYM: broken}
    assert is_bar_broken_board(SYM, bar, broken) and not is_bar_sealed_limit_up(SYM, bar, broken)
    dna = compute_stock_dna(b, SYM, b.date_to_idx[TD])
    assert (dna["broken_cnt_40d"], dna["zt_cnt_40d"]) == (1, 0)
    state = prior_board(b, SYM, b.date_to_idx[TD])
    assert state["prev_is_broken"] and state["prev_was_duanban"] and not state["prev_boards"]
    bar["close"] = 10.2
    assert is_bar_sealed_limit_up(SYM, bar, SEALED) and not is_bar_broken_board(SYM, bar, SEALED)


PEERS = tuple(f"60001{i}.SH" for i in range(1, 6))


def _theme_market(sid):
    members = {s: [("BANK", "银行")] for s in (SYM, *PEERS)}
    b = market(sid, members=members)
    for i, sym in enumerate(PEERS):
        chg = 7.0 if i < 4 else 1.0
        b.auction_by_date[TD][sym] = dict(
            symbol=sym, name="银行同业", m_price=10 + chg / 10, auc_pct_chg=chg, auc_vol=18000000, auc_vol_ratio=5,
            auc_to_pre_vol_pct=5., auc_amt=2e8, auc_net=1.9e8 if i < 4 else 0.,
        )
    return b


@pytest.mark.parametrize("sid", (*AUCTIONS, HUNTER))
def test_opening_rank_uses_latest_nonempty_prior_theme_snapshot(sid):
    b = _theme_market(sid)
    baseline = picks(b, sid)
    candidate = next(p for p in baseline if p["symbol"] == SYM)
    assert candidate["factors"]["sector_score"] == 15
    b.symbol_themes_by_date[DAYS[-3]] = {SYM: [("OLD", "早期题材")]}
    b.symbol_themes_by_date[TD] = {SYM: [("NEW", "收盘新增")]}
    assert picks(b, sid) == baseline
    b.symbol_themes_by_date[TD] = {s: [("NEW", "收盘新增")] for s in PEERS}
    assert picks(b, sid) == baseline
    b.symbol_themes_by_date[DAYS[-3]] = b.symbol_themes_by_date.pop(PREV)
    b.symbol_themes_by_date[PREV] = {}
    assert picks(b, sid) == baseline


@pytest.mark.parametrize("prior_source", ["cache", "kpl"])
@pytest.mark.parametrize("td,previous", [(TD, PREV), ("2026-11-16", "2026-11-13")])
def test_matrix_and_backfill_ignore_same_day_membership_from_both_tables(db, prior_source, monkeypatch, td, previous):
    now = datetime.fromisoformat(f"{td}T09:25:30+08:00")
    for module in (input_rows, live, pipeline):
        monkeypatch.setattr(module, "now_cn", lambda: now)

    rows = _theme_market(HUNTER).auction_by_date[TD]
    db.executemany(
        """INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_pct_chg,auc_vol_ratio,
             auc_to_pre_vol_pct,auc_amt,auc_net,auc_vol) VALUES (?,?,?,?,?,?,?,?,?,10000)""",
        [(td, s, r["name"], r["m_price"], r["auc_pct_chg"], r["auc_vol_ratio"],
          r["auc_to_pre_vol_pct"], r["auc_amt"], r.get("auc_net", 0)) for s, r in rows.items()],
    )

    def snapshot(source, day, code, members):
        if source == "kpl":
            db.executemany(
                "INSERT INTO theme_kpl_members(trade_date,theme_code,symbol,theme_name) VALUES (?,?,?,'银行')",
                [(day, code, s) for s in members],
            )
        else:
            db.execute("INSERT INTO theme_daily_flow(trade_date,theme_code,theme_name) VALUES (?,?,'银行')", [day, code])
            db.execute("INSERT INTO theme_members_cache VALUES (?,?,?)", [day, code, json.dumps(list(members))])

    def matrix():
        return pipeline.run_matrix_computation(
            db, Settings(), td, is_frozen=False, run_dual_ai=False, samples=1, fetch_remote=False,
        )

    snapshot(prior_source, previous, "BANK", rows)
    original = matrix()
    theme, = original["themes"]
    assert (theme["stock_count"], theme["strong_cnt"], theme["sector_score"]) == (6, 4, 18)
    assert any(r["symbol"] == SYM and r["sector_score"] == 15 for r in original["candidates"])
    if td == "2026-11-16":
        snapshot(prior_source, "2026-11-15", "SUNDAY", PEERS)
        assert matrix() == original
    snapshot("cache", td, "NEW_CACHE", PEERS)
    assert matrix() == original
    snapshot("kpl", td, "NEW_KPL", [SYM])
    assert live.load_theme_members_for_date(db, td)[0]["theme_code"] == "NEW_KPL"
    assert matrix() == original
    assert live.backfill_theme_auction_daily(db)["backfilled_days"] == 1
    assert db.fetchall_tuples("SELECT theme_code,stock_count,strong_cnt,sector_score FROM theme_auction_daily") == [
        ("BANK", 6, 4, 18)
    ]
