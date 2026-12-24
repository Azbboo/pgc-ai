"""Reproduce repricing, truncated history and version drift through production entry points."""

import json
from datetime import date, timedelta

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.strategy import performance, repository
from app.domains.strategy.bundle_loader import apply_dynamic_qfq_to_bars
from app.engines.strategy_arena import LEGACY_V1_PARAMS, backtest, evolution
from app.engines.strategy_arena.exit_risk import effective_hard_stop_pct, signal_atr_fraction
from app.storage.duckdb_client import DuckDBClient
from tests.strategy_activation_samples import activate_fixture_versions
from tests.test_strategy_dna_v2 import DAYS, SYM, market, picks
from tests.test_strategy_wave2_exits import DIP, VOL, simulate, until


def test_later_ex_date_cannot_invent_a_fifth_day_ma_break():
    b = market()
    bars = b.bars_by_sym[SYM]
    previous = 10.24
    for i, close in enumerate([10.24] * 16 + [10.] * 5 + [9.95, 9.75]):
        bars[DAYS[i]].update(open=close, high=close+.1, low=close-.1,
                             close=close, prev_close=9.75 if i == 22 else previous)
        previous = close
    apply_dynamic_qfq_to_bars(b.bars_by_sym, DAYS[:22])
    before = simulate(until(b, 21))
    assert before is None
    apply_dynamic_qfq_to_bars(b.bars_by_sym, DAYS[:23])
    assert bars[DAYS[20]]["close"] == pytest.approx(10 * 9.75 / 9.95)
    assert simulate(until(b, 21)) == simulate(until(b, 22)) == before


def test_none_atr_keeps_profile_floor():
    assert effective_hard_stop_pct(.075, None, SYM) == .075


def test_selection_freezes_unrounded_signal_atr_in_percentage_points():
    b = market(VOL)
    pick, = picks(b, VOL)
    atr = signal_atr_fraction(b, SYM, len(DAYS) - 1)
    assert pick["factors"]["atr_14_pct"] == pytest.approx(100 * atr, abs=1e-12)


@pytest.mark.parametrize(("frozen", "suspended"), [(False, False), (False, True), (True, False)])
def test_pending_exit_does_not_depend_on_requested_history_length(frozen, suspended):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        version = next(v for v in repository.ensure_default_strategy_versions(db)
                       if v["strategy_id"] == DIP and v["status"] == "ACTIVE")
        activate_fixture_versions(db)
        days = [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(80)]
        # Legacy rows need the full preceding history. An archived value takes
        # precedence even if an amended history now suggests a much tighter stop.
        high, low = (10.3, 10.18) if frozen else (10.55, 9.93)
        db.executemany(
            """INSERT INTO screener_daily_snapshot
            VALUES (?, ?,'样本股份',10.24,?,?,10.24,10.24,0,100,10,1)""",
            [(d, "600002.SH" if suspended and d in days[-70:-56] else SYM,
              high, 9.42 if d == days[-50] else low) for d in days],
        )
        db.execute(
            """INSERT INTO strategy_daily_picks
            (trade_date,version_id,strategy_id,symbol,name,industry,rank_idx,score,grade,entry_close,
             pct_chg,amount_yi,emotion_stage,emotion_temp,sector_zt_count,factors_json,reason_brief)
            VALUES (?,?,?,?,'样本股份','银行',1,85,'A',10.24,0,10,'start',58,0,?,'回踩')""",
            [days[-51], version["version_id"], DIP, SYM, json.dumps({"atr_14_pct": 6.0} if frozen else {})],
        )
        results = []
        for n in (60, 65):
            row, = performance.get_strategy_history_payload(db, strategy_id=DIP, days=n, as_of=days[-1])["items"]
            board = performance.get_strategy_performance_payload(db, window_days=n, strategy_id=DIP, as_of=days[-1])
            assert board["start_date"] == days[-n]
            score = next(r for r in board["leaderboard"] if r["version_id"] == version["version_id"])
            results.append((row["exit_reason"], row["split_trail_ret_pct"], score["avg_close_pct"]))
        assert results == [("TIME", -.30, -.30)] * 2
    finally:
        db.close()


def test_blocked_stage_mutation_retains_v1_in_full_and_training_metrics(monkeypatch):
    b = market()
    b.evaluation_days = 24
    day = DAYS[-15]
    # Fifth close occurs before the training cutoff. The v1 holding period
    # is not over, so neither segment may mark the trade closed.
    for d in DAYS[-15:]:
        close = 10.19 if d == DAYS[-10] else 10.24
        b.bars_by_sym[SYM][d].update(open=10.24, high=10.3, low=10.1, close=close, prev_close=10.24)

    def scan(_bundle, _sid, _params, td, **kwargs):
        return [dict(symbol=SYM, price=10.24, rank_idx=1, score=85, grade="A", industry="银行")] if td == day else []

    monkeypatch.setattr(backtest, "evaluate_strategy_on_date", scan)
    params = LEGACY_V1_PARAMS[VOL]
    mutation = {**params, "blocked_stages": ["ebb"]}
    monkeypatch.setattr(evolution, "generate_bounded_mutations", lambda *_: [("阶段过滤", mutation, [])])
    observed = {}

    def gate(**metrics):
        observed.update(metrics)
        return False, 0, {}

    monkeypatch.setattr(evolution, "evaluate_is_oos_gate", gate)
    rows, full = backtest.backtest_strategy_params(b, VOL, params, version_tag="v1.0")
    assert full["verified_picks"] == 0
    evolution.build_attribution_and_proposal(b, VOL, VOL+"@v1.0", "v1.0", params, rows * 12, full)
    assert observed["cand_full"]["verified_picks"] == 0
    assert observed["cand_is"]["verified_picks"] == 0
    assert observed["cand_is"]["avg_close_pct"] == 0
    # The split API may be given only the full run's rows, without separate version metadata.
    mutated, _ = backtest.backtest_strategy_params(b, VOL, mutation, version_id=VOL+"@v1.0")
    segment, _ = evolution._split_is_oos_metrics(b, mutated, split_date=DAYS[-1], max_daily_picks=3, strategy_id=VOL)
    assert segment["verified_picks"] == 0
