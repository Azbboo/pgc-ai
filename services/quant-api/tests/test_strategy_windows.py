"""Exercise the historical cutoffs with real in-memory tables and deterministic daily quotes."""

from datetime import date, timedelta
from unittest.mock import Mock

import pytest

from app.domains.screener import day_batches, snapshot_service
from app.domains.screener.wide_table_hydrator import hydrate_daily_valuation, hydrate_unified_emotion_daily
from app.domains.strategy.repository import load_market_history_bundle
from app.engines.strategy_arena import STRATEGY_BY_ID, evaluate_strategy_on_date
from tests.test_strategy_tracking import db as db

DATES = [str(date(2025, 10, 1) + timedelta(days=i)) for i in range(250)]
SYM = "600001.SH"


def test_wide_table_fetch_writes_before_submitting_the_next_fifteen(monkeypatch):
    written = []
    collect = Mock()
    monkeypatch.setattr(day_batches.gc, "collect", collect)

    def fetch(day, **kwargs):
        assert len(written) >= DATES.index(day) // 15 * 15
        return [{"symbol": SYM, "roe": 1}]

    adapter = Mock(fetch_valuation=fetch)
    db = Mock(read_only=False)
    db.executemany.side_effect = lambda sql, rows: written.extend(str(r[0]) for r in rows)
    assert hydrate_daily_valuation(db, adapter, DATES) == 250
    assert written == DATES and collect.call_count == 17


@pytest.mark.parametrize("force", [False, True])
def test_incremental_refresh_always_covers_last_day_and_real_gaps(monkeypatch, force):
    dates = DATES[:4]
    db, settings, adapter = Mock(read_only=False), Mock(), Mock()
    db.fetchall_dicts.return_value = [{"trade_date": d} for d in dates if d != dates[1]]
    db.fetch_scalar.return_value = 1
    adapter.query.return_value = []
    monkeypatch.setattr(snapshot_service, "get_recent_real_trade_dates", lambda **kw: dates)
    monkeypatch.setattr(snapshot_service, "_should_refresh_latest_td", lambda *a: (False, True))
    monkeypatch.setattr(snapshot_service, "get_meoz_adapter", lambda cfg: adapter)
    monkeypatch.setattr(snapshot_service, "get_redis_runtime", Mock())
    monkeypatch.setattr(snapshot_service, "save_batch", Mock())
    monkeypatch.setattr(snapshot_service, "_last_today_sync_meta", {})
    for name in (
        "hydrate_unified_emotion_daily",
        "hydrate_daily_valuation",
        "hydrate_daily_auction",
        "hydrate_theme_daily_flow",
        "hydrate_theme_kpl_members",
        "hydrate_dual_engine_wide_tables",
    ):
        monkeypatch.setattr(snapshot_service, name, Mock())
    snapshot_service.ensure_screener_window(db, days=250, force=force, settings=settings, refresh_latest=True)
    expected = dates if force else [dates[1], dates[-1]]
    for endpoint in ("daily", "limit_pool"):
        assert sorted(
            call.kwargs["params"]["tradedate"]
            for call in adapter.query.call_args_list
            if call.args[0] == endpoint
        ) == [d.replace("-", "") for d in expected]
    assert snapshot_service.hydrate_daily_auction.call_args.args[2] == expected
    assert snapshot_service.hydrate_daily_valuation.call_args.args[2] == expected


def test_emotion_requests_all_250_sessions(db):
    adapter = Mock()
    adapter.query.return_value = []
    adapter.fetch_emoindic_daily.return_value = []
    hydrate_unified_emotion_daily(db, adapter, DATES, [DATES[-1]])
    adapter.fetch_emoindic_daily.assert_called_once_with(recentdays=250)


def populate(db):
    db.executemany(
        "INSERT INTO screener_daily_snapshot VALUES (?,?,'样本股份',10,10.14,9.86,10,10,0,100,10,1)",
        [(d, sym) for d in DATES[-185:] for sym in (SYM, "600002.SH", "600003.SH")],
    )
    db.execute(
        """UPDATE screener_daily_snapshot SET open=10.02, high=10.42, low=9.99, close=10.4, vol=110,
                  pct_chg=4 WHERE trade_date=? AND symbol=?""",
        [DATES[-120], SYM],
    )
    for table, columns, values in (
        (
            "limit_pool_history",
            "symbol,name,limit_type,is_break,limit_times,amount_yi,first_time,fd_amount_yi",
            "symbol,name,'u',false,1,10,'09:45',2",
        ),
        ("daily_valuation", "symbol,circ_mv_yi,turnover_rate", "symbol,200,3"),
        (
            "daily_auction",
            "symbol,auc_amt,m_price,auc_pct_chg,auc_vol,auc_vol_ratio",
            "symbol,15e7,10.3,3,15000000,3",
        ),
        ("daily_auction_fd_frames", "symbol,ztwme_0925", "symbol,100"),
        ("daily_auction_tick_features", "symbol,tick_count", "symbol,3"),
        ("stock_capital_flow_daily", "symbol,main_net_yi,source_flags", "symbol,.6,'l2'"),
        (
            "sector_member_map",
            "symbol,level,sector_code,sector_name",
            "symbol,'SUPER','SUPER_FIN_PROP','金融地产'",
        ),
        (
            "sector_universe_daily",
            "level,sector_code,sector_name,lifecycle_stage,parent_sector_id",
            "'SUPER','SUPER_FIN_PROP','金融地产','EMERGING','lag1-v1:SUPER_FIN_PROP'",
        ),
        ("theme_daily_flow", "theme_code,theme_name,mf_net_yi,above_ma10", "'T1','主线',5,true"),
        ("index_benchmark_daily", "symbol,close,pct_chg", "'000300.SH',3000,0"),
        ("etf_daily_flow", "etf_symbol,super_sector_id,est_net_inflow_yi", "'159928.SZ','SUPER_FIN_PROP',2"),
        ("intel_lhb_summary", "symbol,name,buy_yi,net_yi", "symbol,name,.4,.4"),
        (
            "intel_lhb_seats",
            "symbol,seat_name,side,seat_idx,buy_yi,net_yi",
            "symbol,'机构专用','BUY',1,.4,.4",
        ),
        ("intel_hot_ranks", "symbol,name,code,source,rank_num", "symbol,name,'600001','taoguba',2"),
    ):
        db.execute(
            f"""INSERT INTO {table}(trade_date,{columns})
                        SELECT trade_date,{values} FROM screener_daily_snapshot WHERE symbol=?""",
            [SYM],
        )
    db.execute(
        "INSERT INTO theme_kpl_members(trade_date,theme_code,theme_name,symbol) VALUES (?,'T1','主线',?)",
        [DATES[-130], SYM],
    )
    db.execute("DELETE FROM limit_pool_history WHERE trade_date<>?", [DATES[-185]])


def test_full_and_trimmed_every_signal_and_score_are_identical(db):
    populate(db)
    full = load_market_history_bundle(db, max_days=185, as_of=DATES[-1])
    lean = load_market_history_bundle(db, max_days=185, eval_days=120, as_of=DATES[-1])
    assert lean is not full and len(lean.dates) == 185 and lean.evaluation_dates == DATES[-120:]
    assert full.bars_by_sym == lean.bars_by_sym and full.limits_by_date == lean.limits_by_date
    for key, buffer in (
        ("auction", 0),
        ("auction_tick_features", 0),
        ("fd_frames", 0),
        ("hot", 1),
        ("capital_flow", 0),
        ("theme_flow", 0),
        ("sector_universe", 0),
        ("symbol_sectors", 1),
        ("valuation", 2),
        ("lhb", 2),
        ("seat_profiles", 2),
        ("etf_flow", 5),
        ("benchmark", 20),
    ):
        field = key + "_by_date"
        assert set(getattr(lean, field)) == set(DATES[-120 - buffer :]), key
        for day in lean.evaluation_dates:
            assert getattr(lean, field)[day] == getattr(full, field)[day], (key, day)
    assert DATES[-130] in lean.auction_themes_by_date
    hits = set()
    assert len(STRATEGY_BY_ID) == 17
    for day in lean.evaluation_dates:
        for sid, spec in STRATEGY_BY_ID.items():
            args = sid, spec["default_params"], day
            expected = evaluate_strategy_on_date(full, *args)
            assert evaluate_strategy_on_date(lean, *args) == expected, (sid, day)
            if expected:
                hits.add(sid)
    assert "consumer_dividend_rotation" in hits


def test_nonempty_first_evaluation_session_uses_prior_benchmark_etf_and_auction_inputs(db):
    populate(db)
    td = DATES[-120]
    db.execute("UPDATE screener_daily_snapshot SET vol=160 WHERE trade_date=? AND symbol=?", [td, SYM])
    db.execute("UPDATE screener_daily_snapshot SET high=11 WHERE trade_date=? AND symbol=?", [DATES[-121], SYM])
    db.execute("UPDATE daily_auction SET auc_to_pre_vol_pct=5,open_bid_pct=.5 WHERE trade_date=?", [td])
    db.execute("UPDATE index_benchmark_daily SET close=3100 WHERE trade_date=?", [DATES[-140]])
    db.execute("UPDATE sector_universe_daily SET etf_net_5d_yi=NULL")
    db.execute("DELETE FROM theme_kpl_members")
    full = load_market_history_bundle(db, max_days=185, as_of=DATES[-1])
    lean = load_market_history_bundle(db, max_days=185, eval_days=120, as_of=DATES[-1])
    for sid in ("sector_resonance_trend", "r08_weak_to_strong", "auction_hunter"):
        args = sid, STRATEGY_BY_ID[sid]["default_params"], td
        expected = evaluate_strategy_on_date(full, *args)
        assert [pick["symbol"] for pick in expected] == [SYM], sid
        assert evaluate_strategy_on_date(lean, *args) == expected, sid
        if sid == "sector_resonance_trend":
            assert expected[0]["factors"]["rs_20d_pct"] == 7.23
            assert expected[0]["factors"]["etf_net_5d_yi"] == 10


def test_missing_break_count_remains_null_through_snapshot_and_both_history_loaders(db, monkeypatch):
    from app.domains.strategy.bundle_loader import load_performance_bundle

    td = DATES[-1]
    adapter = Mock()
    rows = [
        dict(symbol=f"60000{n}.SH", tradedate=td, type="u", **attrs)
        for n, attrs in enumerate(({}, {"open_times": None}, {"open_times": 0}, {"open_times": 1}), 1)
    ]
    adapter.query.side_effect = lambda api, **kwargs: rows if api == "limit_pool" else []
    db.executemany(
        "INSERT INTO screener_daily_snapshot VALUES (?,?,'样本',10,11,10,11,10,10,100,10,1)",
        [(td, row["symbol"]) for row in rows],
    )
    monkeypatch.setattr(snapshot_service, "get_recent_real_trade_dates", lambda **kw: [td])
    monkeypatch.setattr(snapshot_service, "_should_refresh_latest_td", lambda *args: (False, True))
    monkeypatch.setattr(snapshot_service, "get_meoz_adapter", lambda cfg: adapter)
    for name in ("hydrate_unified_emotion_daily", "hydrate_daily_valuation", "hydrate_daily_auction",
                 "hydrate_theme_daily_flow", "hydrate_theme_kpl_members", "hydrate_dual_engine_wide_tables"):
        monkeypatch.setattr(snapshot_service, name, Mock())
    snapshot_service.ensure_screener_window(db, settings=Mock())
    syms = [row["symbol"] for row in rows]
    for bundle in (load_market_history_bundle(db, max_days=1, as_of=td),
                   load_performance_bundle(db, dates=[td], symbols=set(syms))):
        assert [bundle.limits_by_date[td][sym]["open_times"] for sym in syms] == [None, None, 0, 1]
