"""Regression checks for historical visibility and partial feed retries, with offline inputs only."""

from unittest.mock import Mock

import pytest

from app.config import Settings
from app.connectors import intel_sources
from app.connectors.meoz_adapter import MeoZAdapter, MeoZError
from app.domains.intel import sync_service as sync
from app.domains.screener import dual_engine_hydrator as dual
from app.domains.screener.fundamental_sector_hydrator import hydrate_stock_fundamental_risk
from tests.test_strategy_tracking import db as db

DAY = "2026-02-06"
SYM = "600410.SH"


@pytest.mark.parametrize("dated", [True, False])
def test_friday_refresh_excludes_saturday_announcement_and_keeps_prior_quarter(db, dated):
    adapter = object.__new__(MeoZAdapter)

    def query(api, *, params, **kwargs):
        current = params.get("period") == "20251231"
        if not params.get("period"):
            return []
        day = "20260207" if current else "20251022"
        base = dict(symbol=SYM, report_date=params["period"])
        if api == "finance_disclosure_date":
            return [dict(base, actual_date=day)]
        if api == "finance_indicator":
            return [dict(base, roe=11 if current else 3, ann_date=day if dated else None)] * (1000 if current else 1)
        if api == "finance_holder_number":
            return [dict(base, shareholder=123 if current else 345, pub_date=day)]
        return [dict(base, type="首亏", notice_date="20260207")]

    adapter.query = Mock(side_effect=query)
    for day, expected in [(DAY, ("20250930", 3, 345, "2025-10-22")),
                          ("2026-02-09", ("20251231", 11, 123, "2026-02-07")),
                          (DAY, ("20250930", 3, 345, "2025-10-22"))]:
        assert hydrate_stock_fundamental_risk(db, adapter, day) == 1
        row, = db.fetchall_tuples("""SELECT report_period,roe_pct,holder_num,CAST(next_disclosure_date AS VARCHAR),
                                    major_risk_flag FROM stock_fundamental_risk WHERE as_of_date=?""", [day])
        assert row[:4] == expected and row[-1] == (day != DAY)


def test_only_actual_date_for_matching_symbol_quarter_and_eligible_revision_is_proof(db):
    adapter = Mock()
    rows = [dict(symbol=f"60041{i}", report_date="20251231", roe=11, type="首亏", shareholder=123) for i in range(5)]
    adapter.fetch_finance_indicator_batch.return_value = [*rows, dict(rows[0], roe=15, f_ann_date="20260208")]
    adapter.fetch_finance_disclosure_batch.return_value = [
        dict(rows[0], revision_no=3, actual_date="20260207"),
        dict(rows[0], revision_no=2, actual_date="20260205"),
        dict(rows[0], revision_no=1, actual_date="20260203"),
        dict(rows[1], pre_date="20260205"),
        dict(rows[2], report_date="20250930", actual_date="20251020"),
        dict(rows[3], actual_date="20260207"),
    ]
    adapter.fetch_finance_holder_number_batch.return_value = [*rows, dict(rows[1], publish_date="20260205")]
    adapter.fetch_finance_forecast_batch.return_value = [*rows, dict(rows[2], ann_date="20260205")]
    hydrate_stock_fundamental_risk(db, adapter, DAY)
    assert db.fetchall_tuples("""SELECT symbol,roe_pct,holder_num,major_risk_flag FROM stock_fundamental_risk
                                 ORDER BY symbol""") == [(SYM, 11, None, False), ("600411.SH", None, 123, False),
                                                        ("600412.SH", None, None, True)]
    assert str(db.fetch_scalar("SELECT next_disclosure_date FROM stock_fundamental_risk WHERE symbol=?", [SYM])) == "2026-02-05"


def test_fundamental_partial_failure_does_not_clear_verified_values_or_risk(db):
    adapter = Mock()
    row = dict(symbol=SYM, report_date="20250930", ann_date="20251101")
    adapter.fetch_st_stocks.return_value = adapter.fetch_suspended_stocks.return_value = [row]
    adapter.fetch_finance_indicator_batch.return_value = [dict(row, roe=11, or_yoy=7, netprofit_yoy=8)]
    adapter.fetch_finance_holder_number_batch.return_value = [dict(row, shareholder=100)]
    adapter.fetch_finance_disclosure_batch.return_value = [dict(row, actual_date="20251101")]
    adapter.fetch_finance_forecast_batch.return_value = [dict(row, type="首亏", p_change_min=-60)]
    failed = [adapter.fetch_st_stocks, adapter.fetch_suspended_stocks, adapter.fetch_finance_indicator_batch,
              adapter.fetch_finance_disclosure_batch, adapter.fetch_finance_forecast_batch]

    def snapshot():
        hydrate_stock_fundamental_risk(db, adapter, DAY)
        return db.fetchone_dict("SELECT * FROM stock_fundamental_risk")

    saved = snapshot()
    assert saved["major_risk_flag"] and saved["is_st_official"] and saved["roe_pct"] == 11
    for call in failed:
        call.side_effect = MeoZError("offline", 500)
    adapter.fetch_finance_holder_number_batch.return_value = [dict(row, shareholder=200)]
    assert snapshot() == dict(saved, holder_num=200)
    for call in failed:
        call.side_effect = None
        call.return_value = []
    adapter.fetch_finance_indicator_batch.return_value = [dict(row, report_date="20251231", ann_date="20260205", roe=9)]
    adapter.fetch_finance_holder_number_batch.side_effect = MeoZError("offline", 500)
    new = snapshot()
    assert not new["is_st_official"] and not new["major_risk_flag"] and not new["is_suspended"]
    assert new["holder_num"] == 200 and new["roe_pct"] == 9 and new["rev_yoy_pct"] is None


def test_etf_share_failure_preserves_values_and_next_success_replaces_them(db):
    adapter = Mock()
    adapter.fetch_etf_daily.return_value = [dict(code="159928", close=2)]
    adapter.fetch_etf_share_size.side_effect = [
        [dict(code="159928", share=220, share_chg=50)], MeoZError("offline", 500),
        [dict(code="159928", share=240, share_chg=70)],
    ]
    for price, expected in [(2, (220, 50, .01)), (3, (220, 50, .01)), (3, (240, 70, .021))]:
        adapter.fetch_etf_daily.return_value[0]["close"] = price
        dual.hydrate_etf_daily_flow(db, adapter, [DAY])
        assert db.fetchall_tuples("SELECT close,share_wan,share_chg_wan,est_net_inflow_yi FROM etf_daily_flow") == [
            (price, *expected)
        ]


@pytest.mark.parametrize("explicit", [None, 70, 0])
def test_etf_gap_recomputes_only_first_derived_successor(db, explicit):
    adapter = Mock()
    adapter.fetch_etf_daily.return_value = [dict(code="159928", close=2)]
    days = [f"2026-12-{n}" for n in (14, 15, 16, 17)]
    sizes = dict(zip(days, (100, 140, 170, 220), strict=True))

    def fetch(day, **kw):
        return [dict(code="159928", share=sizes[day], share_chg=explicit if day == days[2] else None)]

    adapter.fetch_etf_share_size.side_effect = fetch
    dual.hydrate_etf_daily_flow(db, adapter, [days[0], *days[2:]])
    dual.hydrate_etf_daily_flow(db, adapter, [days[1]])
    delta = 30 if explicit is None else explicit
    assert db.fetchall_tuples("SELECT share_chg_wan,est_net_inflow_yi FROM etf_daily_flow ORDER BY trade_date") == [
        (0, 0), (40, .008), (delta, round(delta * 2 / 1e4, 4)), (50, .01)
    ]
    if explicit is None:
        assert db.fetch_scalar("SELECT sum(share_chg_wan) FROM etf_daily_flow") == 120


@pytest.mark.parametrize("source", ["l2", "kp"])
def test_capital_partial_failure_preserves_outflow_and_source_then_recovers(db, source):
    adapter = Mock()
    db.execute("""INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,amount_yi)
        VALUES (?,?,'样本',10,10,10,10,10,0,8)""", [DAY, SYM])
    primary = adapter.fetch_level2_money_flow
    fallback = adapter.fetch_fundflow_kp
    primary.return_value = fallback.return_value = []
    flow = primary if source == "l2" else fallback
    flow.return_value = [dict(symbol=SYM, main_net_amount=-1.2e8, net_elg_amount=-.8e8, net_lg_amount=-.4e8)]
    adapter.fetch_margin_detail.return_value = [dict(symbol=SYM, rzye=1e8)]
    adapter.fetch_northbound_holding.return_value = []

    def snapshot():
        dual.hydrate_stock_capital_flow(db, adapter, [DAY])
        return db.fetchone_dict("SELECT * FROM stock_capital_flow_daily")

    saved = snapshot()
    assert saved["source_flags"] == f"{source},margin" and saved["main_net_yi"] == -1.2
    primary.side_effect = fallback.side_effect = MeoZError("offline", 500)
    adapter.fetch_margin_detail.return_value = [dict(symbol=SYM, rzye=2e8)]
    assert snapshot() == dict(saved, margin_balance_yi=2)
    primary.side_effect = fallback.side_effect = None
    flow.return_value = [dict(symbol=SYM, main_net_amount=1e8)]
    adapter.fetch_margin_detail.side_effect = MeoZError("offline", 500)
    result = snapshot()
    assert result["main_net_yi"] == 1 and result["margin_balance_yi"] == 2 and result["source_flags"] == f"{source},margin"


def test_historical_hot_archive_uses_only_dated_source_and_reports_real_writes(db, monkeypatch):
    cfg, adapter = Settings(), Mock()
    adapter.query.side_effect = [[dict(s="600410", n="样本", rank=1)], []]
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: True)
    monkeypatch.setattr(intel_sources, "get_meoz_adapter", lambda settings: adapter)
    monkeypatch.setattr(sync, "_latest_db_trade_date", lambda *args: "2026-12-18")
    monkeypatch.setattr(sync, "_last_intraday_sync_ts", float("inf"))
    monkeypatch.setattr(sync, "_last_postmarket_date", "")
    monkeypatch.setattr(sync._taoguba_adapter, "fetch_hot_ranks", Mock(side_effect=AssertionError))
    monkeypatch.setattr(sync.MeoZIntelFetcher, "fetch_theme_reasons_and_news", Mock(side_effect=AssertionError))
    monkeypatch.setattr(sync.MeoZIntelFetcher, "fetch_lhb_bundle", Mock(return_value=([], [])))
    monkeypatch.setattr(sync.MeoZIntelFetcher, "fetch_anomaly_forecasts", Mock(return_value=[]))
    monkeypatch.setattr("app.domains.review.panoramic.helpers._load_hotmoney_seat_dict", lambda cfg: [])
    first = sync.sync_postmarket_intel(db, cfg, "2026-12-17")
    assert first["synced"] and first["hot_count"] == first["intraday"]["hot_count"] == 1
    assert db.fetchall_tuples("SELECT CAST(trade_date AS VARCHAR),symbol FROM intel_hot_ranks") == [("2026-12-17", SYM)]
    empty = sync.sync_intraday_intel(db, cfg, trade_date="2026-12-17")
    assert not empty["synced"] and empty["hot_count"] == 0
    assert [call.kwargs["params"] for call in adapter.query.call_args_list] == [
        {"type": "wc&renqi", "tradedate": "20261217"}
    ] * 2


def test_undated_indicator_keeps_previous_verification_if_its_disclosure_feed_fails(db):
    adapter = Mock()
    row = dict(symbol=SYM, report_date="20251231")
    adapter.fetch_finance_indicator_batch.return_value = [dict(row, roe=11)]
    adapter.fetch_finance_disclosure_batch.return_value = [dict(row, actual_date="20260205")]
    adapter.fetch_finance_holder_number_batch.return_value = [dict(row, ann_date="20260205", shareholder=321)]
    hydrate_stock_fundamental_risk(db, adapter, DAY)
    adapter.fetch_finance_disclosure_batch.side_effect = MeoZError("offline", 500)
    adapter.fetch_finance_indicator_batch.return_value = [dict(row, roe=17)]
    hydrate_stock_fundamental_risk(db, adapter, DAY)
    assert db.fetch_scalar("SELECT roe_pct FROM stock_fundamental_risk") == 11


def test_failed_etf_successor_verification_leaves_gap_retryable(db):
    adapter = Mock()
    adapter.fetch_etf_daily.return_value = [dict(code="159928", close=2)]
    adapter.fetch_etf_share_size.side_effect = [
        [dict(code="159928", share=100)], [dict(code="159928", share=170)],
        [dict(code="159928", share=140)], MeoZError("unavailable", 500),
        [dict(code="159928", share=140)], [dict(code="159928", share=170)],
    ]
    dual.hydrate_etf_daily_flow(db, adapter, ["2026-12-14", "2026-12-16"])
    for count in (0, 1):
        assert dual.hydrate_etf_daily_flow(db, adapter, ["2026-12-15"]) == count
        assert db.fetch_scalar("SELECT sum(share_chg_wan) FROM etf_daily_flow") == 70
    assert db.fetch_scalar("SELECT share_chg_wan FROM etf_daily_flow WHERE trade_date='2026-12-16'") == 30


def test_empty_risk_list_clears_flags_but_only_a_reported_row_replaces_metrics(db):
    adapter = Mock()
    row = dict(symbol=SYM, report_date="20250930", ann_date="20251010")
    adapter.fetch_st_stocks.return_value = [row]
    adapter.fetch_finance_indicator_batch.return_value = [dict(row, roe=11)]
    adapter.fetch_finance_holder_number_batch.return_value = [dict(row, shareholder=500)]
    hydrate_stock_fundamental_risk(db, adapter, DAY)
    adapter.fetch_st_stocks.return_value = []
    adapter.fetch_finance_indicator_batch.return_value = []
    adapter.fetch_finance_holder_number_batch.return_value = []
    hydrate_stock_fundamental_risk(db, adapter, DAY)
    sql = "SELECT is_st_official,major_risk_flag,roe_pct,holder_num FROM stock_fundamental_risk"
    assert db.fetchall_tuples(sql) == [(False, False, 11, 500)]
    replacement = dict(row, report_date="20251231", ann_date="20260205")
    adapter.fetch_finance_indicator_batch.return_value = [dict(replacement, roe=None)]
    adapter.fetch_finance_holder_number_batch.return_value = [dict(replacement, shareholder=None)]
    hydrate_stock_fundamental_risk(db, adapter, DAY)
    assert db.fetchall_tuples(sql) == [(False, False, None, None)]
