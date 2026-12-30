"""Offline response fixtures for the three previously empty data feeds."""

from unittest.mock import Mock

import pytest

from app.config import Settings
from app.connectors import intel_sources
from app.connectors.finance_history import disclosures, published_rows
from app.connectors.meoz_adapter import MeoZAdapter, MeoZError, MeoZForbiddenError
from app.domains.intel import sync_service as sync
from app.domains.market.directory_service import ensure_starter_directory
from app.domains.screener import dual_engine_hydrator as dual
from app.domains.screener.fundamental_sector_hydrator import hydrate_stock_fundamental_risk
from app.utils.market_symbols import normalize_symbol
from tests.test_strategy_tracking import db as db

DAY = "2026-12-17"


@pytest.mark.parametrize(
    "codes,market",
    [
        ("515170 510300 600410 900901", "SH"),
        ("159928 160001 180001 000001 300001 200001", "SZ"),
        ("430001 830001 920001", "BJ"),
    ],
)
def test_fund_and_stock_markets(codes, market):
    for code in codes.split():
        assert normalize_symbol(code) == normalize_symbol(f"{market}{code}") == f"{code}.{market}"


def test_etf_code_precedence_and_forbidden_early_stop(db):
    adapter = Mock()
    adapter.fetch_etf_daily.return_value = [{"symbol": "159928", "close": 2}]
    adapter.fetch_etf_share_size.side_effect = [
        [{"code": "159928", "symbol": "其他", "share": 2000, "share_chg": 100}],
        MeoZForbiddenError("denied", 403),
    ]
    assert dual.hydrate_etf_daily_flow(db, adapter, [DAY, "2026-12-18", "2026-12-21"]) == 1
    assert adapter.fetch_etf_daily.call_count == 2
    assert db.fetchall_tuples("SELECT etf_symbol, share_wan, est_net_inflow_yi FROM etf_daily_flow") == [
        ("159928.SZ", 2000, 0.02)
    ]


def test_daily_etf_denial_does_not_request_shares(db, monkeypatch):
    # Stop on the first denial even if the cache write cannot be read back.
    runtime = Mock()
    runtime.get_json.return_value = None
    runtime.set_json.return_value = False
    monkeypatch.setattr(dual, "get_redis_runtime", lambda settings: runtime)
    adapter = Mock()
    adapter.fetch_etf_daily.side_effect = MeoZForbiddenError("denied", 403)
    assert not dual.hydrate_etf_daily_flow(db, adapter, [DAY, "2026-12-18"])
    assert adapter.fetch_etf_daily.call_count == 1
    adapter.fetch_etf_share_size.assert_not_called()


@pytest.mark.parametrize("status", [400, 422])
def test_etf_rejected_request_logs_once_per_window(db, caplog, status):
    adapter = Mock()
    adapter.fetch_etf_daily.side_effect = MeoZError("bad params", status)
    adapter.fetch_etf_share_size.return_value = []
    dual.hydrate_etf_daily_flow(db, adapter, [DAY, "2026-12-18"])
    assert sum("etf_daily" in r.message and r.levelname == "WARNING" for r in caplog.records) == 1


@pytest.mark.parametrize(
    "suffix,api",
    [
        ("indicator", "finance_indicator"),
        ("forecast", "finance_forecast"),
        ("disclosure", "finance_disclosure_date"),
        ("holder_number", "finance_holder_number"),
    ],
)
def test_finance_quarter_fallback_and_pagination(suffix, api):
    adapter = object.__new__(MeoZAdapter)
    adapter.query = Mock(side_effect=[[], [{"roe": 1}] * 2000, [{"roe": 0}]])
    rows = getattr(adapter, f"fetch_finance_{suffix}_batch")("2026-02-12")
    assert len(rows) == 2001 and rows[-1]["roe"] == 0
    assert [c.kwargs["params"] for c in adapter.query.call_args_list] == [
        {"period": p, "limit": 2000, "offset": o}
        for p, o in (("20251231", 0), ("20250930", 0), ("20250930", 2000))
    ]
    assert all(c.args == (api,) and c.kwargs["force_history"] for c in adapter.query.call_args_list)


def test_finance_new_fields_zero_values_and_legacy_aliases(db, caplog):
    adapter = Mock()
    adapter.fetch_st_stocks.return_value = []
    adapter.fetch_suspended_stocks.return_value = []
    adapter.fetch_finance_disclosure_batch.side_effect = MeoZError("bad", 422)
    adapter.fetch_finance_forecast_batch.return_value = []
    adapter.fetch_finance_indicator_batch.return_value = [
        dict(ann_date="20261210",
            symbol="600410",
            period="20260930",
            equity_roe=0,
            roe=7,
            inc_revenue_rate=8,
            inc_net_profit_rate=-2,
        ),
        dict(ann_date="20261210", symbol="600411", net_roe=2, or_yoy=3, netprofit_yoy=0),
        dict(ann_date="20261210", symbol="600412", du_return_on_equity=5),
    ]
    adapter.fetch_finance_holder_number_batch.return_value = [dict(ann_date="20261210", symbol="600410", shareholder=1234)]
    assert hydrate_stock_fundamental_risk(db, adapter, DAY) == 3
    assert db.fetchall_tuples("""SELECT roe_pct,rev_yoy_pct,net_profit_yoy_pct,holder_num
                                FROM stock_fundamental_risk ORDER BY symbol""") == [
        (0, 8, -2, 1234),
        (2, 3, 0, None),
        (5, None, None, None),
    ]
    assert "finance_disclosure_date" in caplog.text and "422" in caplog.text


def test_st_only_rows_do_not_skip_finance_and_full_sector_window(db, monkeypatch):
    db.execute(
        "INSERT INTO stock_fundamental_risk(as_of_date,symbol,is_st_official) VALUES (?, '600410.SH',TRUE)",
        [DAY],
    )
    finance, refresh = Mock(return_value=3), Mock(return_value=2)
    monkeypatch.setattr(dual, "hydrate_stock_fundamental_risk", finance)
    monkeypatch.setattr(dual, "refresh_sector_universe", refresh)
    monkeypatch.setattr(dual, "hydrate_sector_member_map", Mock(return_value=0))
    dual.hydrate_dual_engine_wide_tables(db, None, [DAY], latest_td=DAY)
    finance.assert_called_once()
    db.execute("UPDATE stock_fundamental_risk SET roe_pct=0")
    dual.hydrate_dual_engine_wide_tables(db, None, [DAY] * 250, latest_td=DAY, full_history=True)
    finance.assert_called_once()
    assert refresh.call_args.kwargs["days"] == 250


def test_official_hot_feeds_and_independent_postmarket_refresh(db, monkeypatch):
    ensure_starter_directory(db)
    db.execute("INSERT INTO intel_lhb_summary(trade_date,symbol,name) VALUES (?, '600410.SH','样本')", [DAY])
    adapter = Mock()
    adapter.query.side_effect = [
        [{"s": "600410", "rank": 1, "value": 923.1}],
        [{"symbol": "300502", "name": "新易盛", "heat_score": 24}],
        [{"s": "603366", "n": "日出东方", "pc": 1}],
    ]
    cfg = Settings()
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: True)
    monkeypatch.setattr(intel_sources, "get_meoz_adapter", lambda settings: adapter)
    monkeypatch.setattr(sync, "_last_postmarket_date", DAY)
    monkeypatch.setattr(sync, "_last_intraday_sync_ts", float("inf"))
    monkeypatch.setattr(sync, "_latest_db_trade_date", lambda *args: DAY)
    monkeypatch.setattr(sync._taoguba_adapter, "fetch_hot_ranks", Mock(return_value=[]))
    monkeypatch.setattr(sync.MeoZIntelFetcher, "fetch_theme_reasons_and_news", Mock(return_value=[]))
    monkeypatch.setattr(sync.MeoZIntelFetcher, "fetch_lhb_bundle", Mock(return_value=([], [])))
    monkeypatch.setattr(sync.MeoZIntelFetcher, "fetch_anomaly_forecasts", Mock(return_value=[]))
    monkeypatch.setattr("app.domains.review.panoramic.helpers._load_hotmoney_seat_dict", lambda cfg: [])
    result = sync.sync_postmarket_intel(db, cfg, DAY)
    assert result["intraday"]["hot_count"] == 3
    assert [c.kwargs["params"] for c in adapter.query.call_args_list] == [
        {"type": "wc&renqi", "tradedate": "20261217"},
        {"type": "dfcf&guba"},
        {"type": "xq&resou"},
    ]
    assert db.fetchall_tuples("SELECT name, heat_score FROM intel_hot_ranks ORDER BY rank_num") == [
        ("华胜天成", 923.1),
        ("新易盛", 24),
        ("日出东方", 0),
    ]
    assert not hasattr(intel_sources, "FupanlaPublicAdapter")
    assert not sync.sync_postmarket_intel(db, cfg, DAY)["lhb_complete"]
    assert sync.MeoZIntelFetcher.fetch_lhb_bundle.call_count == 2


def test_hotstock_caches_forbidden(monkeypatch):
    adapter = Mock()
    adapter.query.side_effect = MeoZForbiddenError("denied", 403)
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: True)
    monkeypatch.setattr(intel_sources, "get_meoz_adapter", lambda settings: adapter)
    fetcher = intel_sources.MeoZIntelFetcher(Settings())
    assert not fetcher.fetch_hot_stocks(DAY)
    assert not fetcher.fetch_hot_stocks(DAY)
    assert adapter.query.call_count == 1
    adapter.close.assert_called_once()


def test_etf_gap_only_uses_earlier_shares(db):
    adapter = Mock()
    adapter.fetch_etf_daily.return_value = [{"symbol": "159928", "close": 2}]
    adapter.fetch_etf_share_size.return_value = [{"code": "159928", "share": 200}]
    db.execute("""INSERT INTO etf_daily_flow(trade_date,etf_symbol,share_wan) VALUES
               ('2026-12-16','159928.SZ',150), ('2026-12-18','159928.SZ',400)""")
    assert dual.hydrate_etf_daily_flow(db, adapter, [DAY]) == 1
    assert db.fetch_scalar("SELECT share_chg_wan FROM etf_daily_flow WHERE trade_date=?", [DAY]) == 50


def test_report_date_precedes_legacy_period_keys_and_other_financial_sources(db):
    adapter = Mock()
    adapter.fetch_finance_indicator_batch.return_value = [
        dict(ann_date="20261101", symbol="600410", report_date="20260930", period="20260630", equity_roe=7),
        dict(ann_date="20261101", symbol="600411", end_date="20260630", net_roe=1),
        dict(ann_date="20261101", symbol="600412", report_period="20260331", roe=2),
        dict(ann_date="20261101", symbol="600413", period="20251231", roe=3),
    ]
    adapter.fetch_finance_holder_number_batch.return_value = [
        dict(ann_date="20261101", symbol="600410", report_date="20260630", shareholder=1200),
        dict(ann_date="20261101", symbol="600414", report_date="20260930", shareholder=800),
    ]
    adapter.fetch_finance_forecast_batch.return_value = [
        dict(ann_date="20261101", symbol="600415", report_date="20260930", type="预增")
    ]
    adapter.fetch_finance_disclosure_batch.return_value = [
        dict(symbol="600416", report_date="20260930", actual_date="20261024")
    ]
    assert hydrate_stock_fundamental_risk(db, adapter, DAY) == 7
    assert db.fetchall_tuples("SELECT report_period FROM stock_fundamental_risk ORDER BY symbol") == [
        (period,)
        for period in ("20260930", "20260630", "20260331", "20251231", "20260930", "20260930", "20260930")
    ]
    assert (
        str(
            db.fetch_scalar(
                "SELECT next_disclosure_date FROM stock_fundamental_risk WHERE symbol='600416.SH'"
            )
        )
        == "2026-10-24"
    )


def test_sparse_quarter_merges_both_snapshots_oldest_first_and_replaces_whole_stock(db):
    adapter = object.__new__(MeoZAdapter)

    def query(api, *, params, **kwargs):
        if api not in {"finance_indicator", "finance_holder_number"}:
            return []
        assert kwargs["force_history"] and params["limit"] == 2000 and params["offset"] == 0
        if params["period"] == "20260930":
            return [dict(ann_date="20261008", code="600410", report_date="20260930", equity_roe=0, shareholder=1400)]
        assert params["period"] == "20260630"
        return [
            dict(ann_date="20261008",
                symbol="600410.SH",
                report_date="20260630",
                equity_roe=7,
                inc_revenue_rate=9,
                shareholder=900,
                chg_pct=1,
            ),
            dict(ann_date="20261008",
                symbol="600411",
                report_date="20260630",
                equity_roe=4,
                inc_revenue_rate=8,
                shareholder=800,
                chg_pct=2,
            ),
        ]

    adapter.query = Mock(side_effect=query)
    assert hydrate_stock_fundamental_risk(db, adapter, "2026-10-09") == 2
    for kind in ("finance_indicator", "finance_holder_number"):
        assert [
            call.kwargs["params"]["period"] for call in adapter.query.call_args_list if call.args[0] == kind
        ] == ["20260930", "20260630"]
    assert db.fetchall_tuples("""SELECT symbol,report_period,roe_pct,rev_yoy_pct,holder_num,holder_num_chg_pct
                                 FROM stock_fundamental_risk ORDER BY symbol""") == [
        ("600410.SH", "20260930", 0, None, 1400, None),
        ("600411.SH", "20260630", 4, 8, 800, 2),
    ]


@pytest.mark.parametrize(
    "suffix,count", [("indicator", 1000), ("holder_number", 1000), ("forecast", 1)]
)
def test_full_snapshot_or_sparse_event_feed_does_not_fetch_another_period(suffix, count):
    adapter = object.__new__(MeoZAdapter)
    adapter.query = Mock(return_value=[{"symbol": "600410", "ann_date": "20261016"}] * count)
    assert len(getattr(adapter, f"fetch_finance_{suffix}_batch")(DAY)) == count
    adapter.query.assert_called_once()


@pytest.mark.parametrize(
    "revisions,expected",
    [
        ([("2", "20261023"), ("1", "20261007")], "2026-10-23"),
        ([("2", "20261023"), ("10", "20261012")], "2026-10-12"),
        ([(None, "20261023"), (None, "20261007")], "2026-10-07"),
    ],
)
def test_disclosure_revision_precedence_is_numeric_with_legacy_order_fallback(db, revisions, expected):
    adapter = Mock()
    adapter.fetch_finance_disclosure_batch.return_value = [
        dict(symbol="600410", report_date="20260930", revision_no=number, pre_date=day)
        for number, day in revisions
    ]
    assert hydrate_stock_fundamental_risk(db, adapter, DAY) == 1
    assert str(db.fetch_scalar("SELECT next_disclosure_date FROM stock_fundamental_risk")) == expected


@pytest.mark.parametrize("key", ["announce_date", "m_anntime", "first_ann_date", "declareDate"])
def test_native_publication_fields_cannot_expose_a_later_amendment(key):
    row = {"symbol": "600410", "report_date": "20260930", key: "2026-10-28 18:30:00"}
    assert published_rows([row], "20261028") == {"600410.SH": row}
    assert not published_rows([row], "20261027")
    assert not published_rows([dict(row, announce_date="20261223")], "20261222")


@pytest.mark.parametrize("newest_first", [True, False])
def test_native_finance_rows_keep_actual_disclosure_when_latest_revision_is_blank(db, newest_first):
    adapter = Mock()
    base = dict(symbol="600410", report_date="20260930", announce_date="20261028")
    adapter.fetch_finance_indicator_batch.return_value = [dict(base, m_anntime="20261028190000", equity_roe=11)]
    adapter.fetch_finance_forecast_batch.return_value = [dict(base, first_ann_date="20261020", type="预增")]
    adapter.fetch_finance_holder_number_batch.return_value = [dict(base, declareDate="2026-10-28", shareholder=1234)]
    report = dict(symbol="600411", report_date="20260930")
    versions = [
        dict(report, revision_no=2, announce_date="20261029", actual_date=None, pre_date="20261030"),
        dict(report, revision_no=1, announce_date="20261028", actual_date="20261028"),
    ]
    if not newest_first:
        versions.reverse()
    adapter.fetch_finance_disclosure_batch.return_value = versions
    adapter.fetch_finance_indicator_batch.return_value.append(dict(report, equity_roe=7))
    evidence = disclosures(versions, "20261222")
    assert evidence["600411.SH", "20260930"]["revision_no"] == 2
    assert evidence["600411.SH", "20260930"]["actual_date"] == "20261028"
    assert all(r["actual_date"] is None for r in versions if r["revision_no"] == 2)
    assert hydrate_stock_fundamental_risk(db, adapter, "2026-12-22") == 2
    assert db.fetchall_tuples("""SELECT symbol,roe_pct,forecast_type,holder_num,CAST(next_disclosure_date AS VARCHAR)
                                 FROM stock_fundamental_risk ORDER BY symbol""") == [
        ("600410.SH", 11, "预增", 1234, None),
        ("600411.SH", 7, "", None, "2026-10-28"),
    ]


@pytest.mark.parametrize("future", [{"actual_date": "20261223"}, {"announce_date": "20261223"}])
def test_disclosure_fallback_requires_visible_actual_date(future):
    report = dict(symbol="600410", report_date="20260930")
    older = dict(report, revision_no=1, actual_date="20261028", announce_date="20261028")
    evidence = disclosures([dict(report, revision_no=2, pre_date="20261020"), older | future], "20261222")
    assert not published_rows([report], "20261222", evidence)


@pytest.mark.parametrize("suffix", ["indicator", "forecast", "holder_number", "disclosure"])
def test_full_native_quarter_does_not_page_the_previous_period(suffix):
    adapter = object.__new__(MeoZAdapter)
    rows = [
        dict(symbol=str(600000 + i), report_date="20260930", announce_date="20261028",
             revision_no=rev, actual_date="20261028" if rev == 1 else None, pre_date="20261030")
        for i in range(1000) for rev in (2, 1)
    ]
    adapter.query = Mock(side_effect=[rows, []])
    result = getattr(adapter, f"fetch_finance_{suffix}_batch")("2026-12-22")
    assert len(published_rows(result, "20261222")) == 1000
    assert [call.kwargs["params"] for call in adapter.query.call_args_list] == [
        {"period": "20260930", "limit": 2000, "offset": offset} for offset in (0, 2000)
    ]
