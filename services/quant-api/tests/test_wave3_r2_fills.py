"""Point-in-time versions and executable orders at the shared-book boundary."""

import json

from app.domains.strategy.performance import get_strategy_history_payload, get_strategy_performance_payload
from app.domains.strategy.repository import _persist_version_picks_and_outcomes, list_strategy_versions
from app.domains.strategy.settlement import prepare_pick
from app.engines.strategy_arena import get_exit_profile, simulate_trade_exit_on_bundle
from app.engines.strategy_arena.registry import ranked_scan
from app.engines.strategy_arena.scoring import score_day
from tests.test_global_portfolio import fixture, run
from tests.test_strategy_dna_v2 import SYM, TD, market
from tests.test_strategy_tracking import db as db

DIP = "trend_core_dip_v2"


def test_p0_4_as_of_uses_historical_activation_for_leaderboard_history_and_portfolio(db):
    start, switch = "2026-12-23", "2026-12-24"
    activation = "2026-12-24T01:00:00Z"
    db.execute("DELETE FROM strategy_versions WHERE strategy_id='first_board'")
    for tag, state, sym, since, until in [
        ("v2.1", "ARCHIVED", "600001.SH", "2026-12-01T00:00:00Z", activation),
        ("v2.2", "ACTIVE", "600002.SH", activation, None),
    ]:
        vid = "first_board@" + tag
        window = {"from": since, "to": until}
        db.execute("""INSERT INTO strategy_versions (version_id, strategy_id, strategy_name, version_tag, status,
                    params_json,summary_json,created_at,promoted_at)
                    VALUES (?, 'first_board','首板',?,?,'{}',?,?,?)""",
                   [vid, tag, state, json.dumps({"activation_windows": [window]}), since, since])
        db.execute("""INSERT INTO strategy_daily_picks (trade_date,version_id,strategy_id,symbol,name,
                    rank_idx,score,grade,entry_close,industry,factors_json)
                    VALUES ('2026-12-22',?,'first_board',?,'样本',1,92,'S',10,'银行','{}')""", [vid, sym])
        for day in ("2026-12-22", start, switch):
            price = 10 if day < start else (9.5 if state == "ARCHIVED" else 10.5)
            db.execute("""INSERT INTO screener_daily_snapshot VALUES
                          (?,?,'样本',?,?,?,?,10,0,100,2,1)""", [day, sym, price, price, price, price])
    for day, tag in [(switch, "v2.2"), (start, "v2.1"), (switch, "v2.2")]:
        payload = get_strategy_performance_payload(db, strategy_id="first_board", as_of=day)
        rows = [r for r in payload["leaderboard"] if r["strategy_id"] == "first_board"]
        assert [r["version_tag"] for r in rows] == [tag]
        assert (payload["global_portfolio"]["total_return_pct"] > 0) == (tag == "v2.2")
        row, = get_strategy_history_payload(db, strategy_id="first_board", as_of=day)["items"]
        assert row["symbol"] == ("600001.SH" if tag == "v2.1" else "600002.SH")


def trade_book():
    b, rows, states = fixture()
    for bars in b.bars_by_sym.values():
        for bar in bars.values():
            bar.update(vol=100., amount_yi=2.)
    return b, rows, states


def test_p0_5_unbuyable_cannot_enter_or_boost_a_peer_without_limit_pool():
    b, rows, states = trade_book()
    sym = rows[0]["symbol"]
    b.bars_by_sym[sym]["01"].update(open=10.2, high=11, close=11, pct_chg=10)
    b.bars_by_sym[sym]["02"].update(close=11.55, prev_close=11)
    assert not b.limits_by_date
    for status in ("UNBUYABLE", "PENDING"):
        rows[0]["outcome_status"] = status
        out = run(b, rows[:1], states)
        assert all(not p["holdings"] and p["nav"] == 1 for p in out["equity_curve"])
    rows[1]["industry"] = rows[2]["industry"] = rows[3]["industry"] = "银行"
    veto = dict(rows[3], strategy_id="vol_breakout", outcome_status="UNBUYABLE")
    assert run(b, rows[1:4]+[veto], states)["equity_curve"][0]["holdings"] == [r["symbol"] for r in rows[1:3]]


def test_p0_6_no_purchases_sales_or_reductions_while_halted():
    b, rows, states = trade_book()
    sym = rows[0]["symbol"]
    bars = b.bars_by_sym[sym]
    bars["02"].update(vol=0, amount_yi=0)
    states["02"]["gross_cap"] = 0.
    path = run(b, rows[:1], states)["equity_curve"]
    assert [p["holdings"] for p in path[:3]] == [[sym], [sym], []]
    assert path[1]["nav"] == path[0]["nav"]
    states["02"]["gross_cap"] = 1.
    assert not run(b, [dict(rows[0], trade_date="02")], states)["equity_curve"][1]["holdings"]
    for key in ("vol", "amount_yi"):
        bars["02"].pop(key)
    bars["02"].update(high=15, low=5)
    assert simulate_trade_exit_on_bundle(b, sym, "01", 10, get_exit_profile("first_board"))["exit_trade_date"] == "03"
    fills = []
    simulate_trade_exit_on_bundle(b, sym, "01", 10, get_exit_profile(DIP), fills=fills)
    assert fills == [("03", 1., 10.)]  # No halted fill. The breached stop executes on resumption.
    bars["02"].update(vol=1, high=10, low=10)
    assert simulate_trade_exit_on_bundle(b, sym, "01", 10, get_exit_profile("first_board"))["exit_trade_date"] == "02"


def test_p1_3_insufficient_history_round_trip_preserves_zero_exposure(db):
    b = market(DIP)
    b.dates = b.dates[-15:]
    b.date_to_idx = {day: i for i, day in enumerate(b.dates)}
    b.evaluation_days = 1
    version = next(v for v in list_strategy_versions(db, "ACTIVE") if v["strategy_id"] == DIP)
    pick, = ranked_scan(b, TD, {DIP: version}, {})[DIP]
    assert pick["insufficient_history"]
    _persist_version_picks_and_outcomes(db, b, version, force_rescan=True)
    row, = db.fetchall_dicts("SELECT * FROM strategy_daily_picks WHERE version_id=?", [version["version_id"]])
    prepare_pick(row, version, b)
    states = {d: {"gross_cap": 1., "track_weights": {"trend_large": 1.}} for d in b.dates}
    assert run(b, [row], states)["equity_curve"][-1]["exposure"] == 0.
    assert json.loads(row["factors_json"])["insufficient_history"] is True
    assert row["factors"]["insufficient_history"]


def test_p1_4_industry_whitespace_cannot_change_concentration():
    b, rows, states = trade_book()
    for row, value in zip(rows, ["银行", "银行", " 银行 ", "   ", "   ", "   "], strict=False):
        row["factors"]["risk_industry"] = value
    actual = run(b, rows[:6], states)["equity_curve"][0]["holdings"]
    assert actual == [rows[i]["symbol"] for i in (0, 1, 3, 4, 5)]
    bundle = market()
    bundle.industry_map[SYM] = " 银行 "
    picks = {"first_board": [dict(symbol=SYM, score=70)]}
    score_day(bundle, TD, picks, {})
    assert picks["first_board"][0]["factors"]["risk_industry"] == "银行"
