"""A smaller data projection must not change returns, seat identities or industry exposure."""

from app.domains.strategy.compact_rows import BarRow
from app.domains.strategy.portfolio_read import _legacy_groups
from app.domains.strategy.repository import load_market_history_bundle
from app.engines.strategy_arena.evolution import TREND_SKIP_TABLES
from app.engines.strategy_arena.models import MarketHistoryBundle
from app.engines.strategy_arena.signal_prices import step_split_ratio
from tests.test_strategy_tracking import db as db


def test_trend_projection_retains_summary_cap_for_duplicate_seats(db):
    day, sym = "2026-12-21", "600010.SH"
    db.execute("INSERT INTO screener_daily_snapshot VALUES (?, ?, '样本', 10,11,9.9,11,10,10,1000,10,1)", [day, sym])
    db.execute("""INSERT INTO intel_lhb_summary(trade_date, symbol, name, buy_yi, sell_yi, net_yi, close, pct_chg)
                  VALUES (?, ?, '样本', .6, 0, .6, 11, 10)""", [day, sym])
    for idx in (1, 2):
        db.execute("""INSERT INTO intel_lhb_seats(trade_date, symbol, side, seat_idx, seat_name, buy_yi, sell_yi, net_yi)
                      VALUES (?, ?, 'BUY', ?, '机构专用', .6, 0, .6)""", [day, sym, idx])
    full = load_market_history_bundle(db, use_cache=False, eval_days=1)
    trend = load_market_history_bundle(db, use_cache=False, eval_days=1, skip_tables=TREND_SKIP_TABLES)
    assert trend.lhb_by_date == {}
    assert full.seat_profiles_by_date[day][sym]["high_inst_net_yi"] == .6
    assert full.seat_profiles_by_date == trend.seat_profiles_by_date


def test_legacy_concepts_use_only_known_pairs_and_opening_cutoff(db):
    days = ["2026-12-21", "2026-12-22", "2026-12-23"]
    b = MarketHistoryBundle(days, {d: i for i, d in enumerate(days)}, {}, {}, {}, {}, {}, {}, {})
    for day, code in zip(days, ["旧主线", "新主线", "未来"], strict=True):
        db.execute("""INSERT INTO sector_member_map(trade_date, level, sector_code, symbol)
                      VALUES (?, 'CONCEPT', ?, '600001.SH')""", [day, code])
    orders = [dict(trade_date=days[1], symbol="600001.SH", entry_mode=m, factors={})
              for m in ("AUCTION_OPEN", "CLOSE", "CLOSE")]
    _legacy_groups(db, b, orders)
    assert [p["factors"]["risk_themes"] for p in orders] == [["旧主线"], ["新主线"], ["新主线"]]


def test_compact_original_prices_and_materialized_reference_have_identical_split_guards():
    def quote(day, close, prior, pct, factor):
        q = BarRow(day, "600001.SH", "样本", close, close, close, close, prior, pct, 100, 1., factor)
        q.mark_unadjusted_qfq()
        return q

    for prior, pct, factor, expected in [(5., 2., 2., .5), (0., 2., 2., .5), (10., 2., 200., 1.)]:
        a, b = quote("1", 10., 10., 0., 1.), quote("2", 5.1, prior, pct, factor)
        assert step_split_ratio(a, b) == step_split_ratio(dict(a), dict(b)) == expected
        a["close"] = 5.
        assert step_split_ratio(a, b) == step_split_ratio(dict(a), dict(b)) == expected
