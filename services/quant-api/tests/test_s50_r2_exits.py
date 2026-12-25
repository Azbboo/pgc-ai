"""Opening settlement, exact lower limits and incremental outcome updates."""
import json
from copy import deepcopy
from dataclasses import replace

import pytest

from app.domains.strategy import activation, performance, repository
from app.engines.strategy_arena import compute_pick_outcome
from tests.test_hotmoney_resonance_v2 import BUY, DAYS, SELL, SID, SIGNAL, SYM
from tests.test_s50_settlement import VER, ledger, save
from tests.test_s50_settlement import db as db
from tests.test_s50_settlement import market as market

RESUME = DAYS[23]


def cut(b, last):
    dates = b.dates[:b.date_to_idx[last]+1]
    return replace(b, dates=dates, date_to_idx={d: i for i, d in enumerate(dates)})


def lower(b, sale=10):
    b.bars_by_sym[SYM][SELL].update(open=10.3, high=10.4, low=9.45, close=9.45, pct_chg=-10, prev_close=10.50)
    b.bars_by_sym[SYM][RESUME].update(open=9.7, low=9.5, high=10.1, close=sale, prev_close=9.45,
                                       pct_chg=round(100*(sale/9.45-1), 2))


def test_default_reconstructs_legacy_sales_without_altering_the_old_record(db, market):
    save(db, market)
    db.execute("UPDATE strategy_daily_picks SET factors_json='{}'")
    db.execute("UPDATE strategy_pick_outcomes SET split_trail_ret_pct=NULL, exit_reason=NULL")
    for opts in ({}, {"as_of": DAYS[-1]}):
        result = ledger(db, **opts)
        row, = result["items"]
        assert row["primary_pct"] == 5.57 and row["next_close_pct"] == 5.88
        assert row["outcome_status"] == "COMPLETE" and row["exit_trade_date"] == SELL
        assert result["summary"]["verified"] == ledger(db, outcome_filter="WIN", **opts)["total"] == 1
        card = performance.get_strategy_performance_payload(db, strategy_id=SID, **opts)
        if not opts:
            assert all(r["strategy_id"] != SID for r in card["leaderboard"])
            continue
        item = next(r for r in card["leaderboard"] if r["strategy_id"] == SID)
        assert (item["verified_picks"], item["avg_close_pct"]) == (1, 5.57)
    assert db.fetch_scalar("SELECT split_trail_ret_pct FROM strategy_pick_outcomes") is None


@pytest.mark.parametrize("symbol,limit", [("600001.SH", 9.45), ("300001.SZ", 8.4), ("920001.BJ", 7.35)])
@pytest.mark.parametrize("ratio", [1, .431])
@pytest.mark.parametrize("opened,step", [(False, 0), (True, 0), (True, .01)])
def test_limit_to_the_cent(market, symbol, limit, ratio, opened, step):
    bars = market.bars_by_sym[symbol] = market.bars_by_sym[SYM]
    market.auction_by_date[BUY][symbol] = market.auction_by_date[BUY][SYM]
    close = round(limit + step, 2)
    bars[SELL].update(open=10.5 if opened else close, high=10.5 if opened else close, low=close, close=close,
                      prev_close=10.50, pct_chg=round((close/10.5-1)*100, 2))
    bars[RESUME].update(open=close, low=close, high=close+.3, close=close+.2, prev_close=close)
    for d in (BUY, SELL, RESUME):
        bar = bars[d]
        bar["qfq_ratio"] = ratio
        for key in ("open", "high", "low", "close", "prev_close"):
            bar["raw_"+key] = bar[key]
            bar[key] *= ratio
    for last in (SELL, RESUME):
        out = compute_pick_outcome(cut(market, last), symbol, SIGNAL, 0, strategy_id=SID, entry_mode="NEXT_OPEN")
        assert out.get("exit_trade_date") == (SELL if step else RESUME if last == RESUME else None)
        if limit == 9.45 and step:
            assert out["split_trail_ret_pct"] == -7.53


@pytest.mark.parametrize("sale,net,flag", [(10, -2.25, False), (9.77, -4.5, True)])
def test_realized_loss_only_in_detail_filter_and_both_summaries(db, market, sale, net, flag):
    lower(market, sale)
    save(db, market)
    for end in (SELL, RESUME, None):
        expected = flag and end != SELL
        result = ledger(db, as_of=end)
        row, = result["items"]
        assert row["primary_pct"] == (None if end == SELL else net)
        assert row["is_big_noodle"] is expected
        assert result["summary"]["noodles"] == ledger(db, as_of=end, outcome_filter="NOODLE")["total"] == int(expected)
        card = performance.get_strategy_performance_payload(db, strategy_id=SID, as_of=end)
        if end is None:
            assert all(r["strategy_id"] != SID for r in card["leaderboard"] + card["heatmap"])
            continue
        score = next(r for r in card["leaderboard"] if r["strategy_id"] == SID)
        assert score["verified_picks"] == int(end != SELL)
        assert score["big_noodle_rate"] == 100 * expected
        cells = next(r["cells"] for r in card["heatmap"] if r["strategy_id"] == SID)
        stage = next(r for r in cells if r["stage_key"] == row["emotion_stage"])
        assert stage["count"] == int(end != SELL) and stage["noodle_rate"] == 100 * expected


def state(db):
    return db.fetchall_tuples("""SELECT p.entry_close, p.factors_json, o.* FROM strategy_daily_picks p
                            JOIN strategy_pick_outcomes o USING(version_id, trade_date, symbol)""")


def refresh(db, b, force=False):
    return repository._persist_version_picks_and_outcomes(db, b, VER, force_rescan=force)["metrics"]


def test_completed_sale_is_monotonic_until_explicit_rescan(db, market):
    lower(market)
    save(db, market)
    partial = cut(market, RESUME)
    assert refresh(db, cut(market, SELL), True)["verified_picks"] == 0
    assert refresh(db, partial)["verified_picks"] == 1
    first = state(db)
    assert refresh(db, partial)["verified_picks"] == 1
    assert state(db) == first
    broken = deepcopy(partial)
    del broken.bars_by_sym[SYM][RESUME]
    broken.bars_by_date[RESUME] = []
    assert refresh(db, broken)["verified_picks"] == 1
    assert state(db) == first
    assert ledger(db)["items"][0]["exit_trade_date"] == RESUME
    assert refresh(db, market)["verified_picks"] == 1
    assert db.fetch_scalar("SELECT t20_close_pct FROM strategy_pick_outcomes") is not None
    filled = state(db)
    refresh(db, partial)
    assert state(db) == filled
    assert refresh(db, broken, True)["verified_picks"] == 0
    assert db.fetch_scalar("SELECT outcome_status FROM strategy_pick_outcomes") == "PENDING"


def test_unbuyable_is_final_and_pending_can_advance(db, market):
    save(db, market)
    refresh(db, cut(market, SIGNAL), True)
    market.bars_by_sym[SYM][BUY].update(open=11, prev_close=10)
    refresh(db, cut(market, BUY))
    assert ledger(db)["items"][0]["outcome_status"] == "UNBUYABLE"
    first = state(db)
    market.bars_by_sym[SYM][BUY].update(open=10.2)
    refresh(db, market)
    assert state(db) == first


def test_no_execution_from_a_fixed_close_alone(db, market):
    save(db, market)
    db.execute("UPDATE strategy_daily_picks SET factors_json='{}'")
    db.execute("UPDATE strategy_pick_outcomes SET split_trail_ret_pct=NULL, exit_reason=NULL")
    db.execute("DELETE FROM screener_daily_snapshot WHERE symbol=? AND trade_date>=?", [SYM, SELL])
    db.execute("INSERT INTO screener_daily_snapshot VALUES (?,'600008.SH','同业',10,10,10,10,10,0,100,10,1)", [SELL])
    for cutoff in (None, SELL):
        report = ledger(db, as_of=cutoff)
        assert report["items"][0]["primary_pct"] is None and report["summary"]["verified"] == 0


def test_realized_loss_boundary_and_half_cent_lower_limit():
    from app.engines.call_auction.seal_state_machine import is_locked_lower, limit_price
    from app.engines.strategy_arena.outcomes import is_big_loss

    assert is_big_loss(-4) and not is_big_loss(-3.99) and not is_big_loss(None)
    assert limit_price(SYM, 10.05, lower=True) == 9.05
    bar = dict(prev_close=10.05, low=9.05, close=9.05, open=9.10, high=9.20)
    assert is_locked_lower(SYM, bar, at_close=True) and not is_locked_lower(SYM, bar)


def test_pending_does_not_count_if_newer_quotes_arrive_before_verification(db, market):
    lower(market, 9.77)
    save(db, market)
    refresh(db, cut(market, SELL), True)
    assert ledger(db)["summary"]["verified"] == 0
    # Use the original roster, retaining the default pending-settlement path.
    roster = activation.at_close(repository.list_strategy_versions(db), SELL, db)
    card = performance._scorecard(db, roster, 45, SID, None)
    row = next(r for r in card["leaderboard"] if r["strategy_id"] == SID)
    assert (row["verified_picks"], row["big_noodle_rate"]) == (0, 0)
    assert all(not c["count"] for h in card["heatmap"] if h["strategy_id"] == SID for c in h["cells"])


def test_realized_net_survives_missing_close_entry_quotes(market):
    from app.engines.strategy_arena import simulate_dual_track_metrics

    pick = dict(symbol=SYM, trade_date=SIGNAL, entry_mode="CLOSE", entry_close=10, rank_idx=1, score=80,
                emotion_stage="start", next_close_pct=-10, next_trade_date=BUY,
                outcome_status="COMPLETE", exit_trade_date=SELL, split_trail_ret_pct=-2.25)
    others = [dict(pick, outcome_status=s, exit_trade_date=None, split_trail_ret_pct=None)
              for s in ("PENDING", "UNBUYABLE")]
    empty = replace(market, bars_by_sym={}, bars_by_date={})
    result = simulate_dual_track_metrics(empty, [pick, *others], strategy_id="first_board")
    assert (result["verified_picks"], result["avg_close_pct"], result["big_noodle_rate"]) == (1, -2.25, 0)
    cell = next(c for c in result["stage_matrix"] if c["stage_key"] == "start")
    assert (cell["count"], cell["noodle_rate"]) == (1, 0)


def test_short_incremental_summary_hides_future_execution_and_observations(db, market):
    save(db, market)
    original = state(db)
    for day in (SIGNAL, BUY, SELL):
        result = repository._persist_version_picks_and_outcomes(db, cut(market, day), VER)
        pick, = result["picks"]
        assert pick["t3_close_pct"] is None and pick["max_dd_20d_pct"] is None
        assert result["metrics"]["verified_picks"] == int(day == SELL)
        assert result["metrics"]["avg_t3_pct"] == result["metrics"]["avg_t20_pct"] == 0
        factors = json.loads(pick["factors_json"])
        if day < BUY:
            assert pick["entry_close"] is factors["entry_price"] is factors["close_price"] is None
            assert factors["t0_o2c_pct"] is None
        if day < SELL:
            assert factors["exit_trade_date"] is None
            assert pick["next_close_pct"] is None and pick["outcome_status"] == "PENDING"
            assert pick["split_trail_ret_pct"] is None and pick["exit_trade_date"] is None
        assert state(db) == original


def test_legacy_close_never_substitutes_for_a_missing_locked_sale(market):
    from app.domains.strategy.settlement import prepare_pick
    from app.engines.strategy_arena import simulate_dual_track_metrics

    del market.bars_by_sym[SYM][BUY]
    row = dict(symbol=SYM, trade_date=SIGNAL, entry_close=10, next_trade_date=BUY, next_close_pct=-10,
               emotion_stage="start", rank_idx=1, score=80, outcome_status="COMPLETE")
    metrics = simulate_dual_track_metrics(market, [row.copy()], strategy_id="first_board")
    assert (metrics["verified_picks"], metrics["avg_close_pct"]) == (1, 7.68)
    prepare_pick(row, {"strategy_id": "first_board"}, market)
    assert not row.get("_archived_settlement") and row["next_close_pct"] is None


def test_missing_sale_preserves_fill_only_after_saved_day_and_buy_rejection(market):
    from app.domains.strategy.settlement import prepare_pick

    del market.bars_by_sym[SYM][SELL]
    row = dict(symbol=SYM, trade_date=SIGNAL, entry_close=10, factors_json='{"exit_trade_date":"' + SELL + '"}',
               outcome_status="COMPLETE", split_trail_ret_pct=5.57, exit_reason="原始平仓")
    early = row.copy()
    prepare_pick(early, VER, cut(market, BUY))
    assert early["outcome_status"] == "PENDING" and early["primary_pct"] is None
    rejected = dict(row, outcome_status="UNBUYABLE")
    prepare_pick(rejected, VER, market)
    assert rejected["outcome_status"] == "UNBUYABLE" and rejected["primary_pct"] is None
    prepare_pick(row, VER, market)
    assert (row["exit_trade_date"], row["primary_pct"], row["exit_reason"]) == (SELL, 5.57, "原始平仓")


def test_restored_intermediate_quote_realigns_mature_horizons(db, market):
    market.bars_by_sym[SYM][DAYS[24]].update(close=11.37)
    gap = deepcopy(market)
    del gap.bars_by_sym[SYM][RESUME]
    save(db, gap)
    old, = db.fetchall_tuples("SELECT t3_close_pct,split_trail_ret_pct FROM strategy_pick_outcomes")
    refresh(db, market)
    new, = db.fetchall_tuples("SELECT t3_close_pct,split_trail_ret_pct FROM strategy_pick_outcomes")
    assert old[0] != new[0] == round((11.37/10.2-1)*100, 2)
    assert old[1] == new[1]


@pytest.mark.parametrize("future_close", [9.77, 11.37])
def test_repaired_sale_day_recomputes_only_visible_horizons(db, market, future_close):
    signal, buy, sale, resume = DAYS[19:23]  # October 20–23, followed by the weekend.
    cutoff, future = "2026-10-26", "2026-10-27"
    market.seat_profiles_by_date = {signal: market.seat_profiles_by_date[SIGNAL]}
    market.auction_by_date = {buy: market.auction_by_date[BUY]}
    bars = market.bars_by_sym[SYM]
    for actual, source in ((buy, BUY), (sale, SELL), (resume, RESUME)):
        bars[actual].update(bars[source], trade_date=actual)
    for weekend in ("2026-10-24", "2026-10-25"):
        del bars[weekend], market.bars_by_date[weekend]
    market.dates = sorted(bars)
    market.date_to_idx = {day: n for n, day in enumerate(market.dates)}
    bars[cutoff]["close"] = 10.50
    bars[future]["close"] = future_close
    gap = deepcopy(market)
    del gap.bars_by_sym[SYM][sale]
    save(db, gap)
    assert db.fetch_scalar("SELECT t3_close_pct FROM strategy_pick_outcomes") == round((future_close / 10.2 - 1) * 100, 2)
    result = repository._persist_version_picks_and_outcomes(db, cut(market, cutoff), VER)
    pick, = result["picks"]
    assert pick["exit_trade_date"] == resume
    assert pick["t3_close_pct"] == result["metrics"]["avg_t3_pct"] == 2.94
    assert db.fetch_scalar("SELECT t3_close_pct FROM strategy_pick_outcomes") == 2.94


@pytest.mark.parametrize("peer_quote", [True, False])
def test_missing_purchase_bar_keeps_confirmed_sale_only_when_visible(db, market, peer_quote):
    save(db, market)
    db.execute("DELETE FROM screener_daily_snapshot WHERE symbol=? AND trade_date=?", [SYM, BUY])
    if peer_quote:
        db.execute("INSERT INTO screener_daily_snapshot VALUES (?,'600008.SH','同业',10,10,10,10,10,0,100,10,1)", [BUY])
    assert ledger(db, as_of=BUY)["items"][0]["primary_pct"] is None
    row, = ledger(db, as_of=SELL)["items"]
    assert (row["outcome_status"], row["exit_trade_date"], row["primary_pct"]) == ("COMPLETE", SELL, 5.57)
    card = performance.get_strategy_performance_payload(db, strategy_id=SID, as_of=SELL)
    strategy = next(x for x in card["leaderboard"] if x["strategy_id"] == SID)
    assert (strategy["verified_picks"], strategy["avg_close_pct"]) == (1, 5.57)
