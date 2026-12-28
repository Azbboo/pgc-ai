"""Arrival-time, session, quote and missing-day invariants of the auction workspace."""

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.auction import calibration_service as calibration
from app.domains.auction import history_query_service as history
from app.domains.auction import live_overlay_service as overlay
from app.domains.auction import pipeline_service as pipeline
from app.domains.auction import query_service as matrix
from app.domains.auction.sector_members_helper import load_theme_members_for_date
from app.domains.auction.time_rules import require_run_day
from app.domains.market.sessions import CN
from app.engines.call_auction import dual_scorer
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-04"
STOCK = "600010.SH"


@pytest.fixture
def db():
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    store.execute(
        """INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_vol,auc_amt,auc_pct_chg,kp_nuke_flag)
      VALUES (? ,?, '测试',10,2000,20000,6.7,TRUE)""",
        [DAY, STOCK],
    )
    store.execute(
        """INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,name,is_frozen,created_at,updated_at)
       VALUES ('a',?,?,'测试',TRUE,'2026-12-04 01:25:05','2026-12-04 01:27:00')""",
        [DAY, STOCK],
    )
    store.execute(
        """INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
       VALUES (?,?,'测试',10,12,10,11,9.37,17.4),('2026-12-08',?,'测试',11,13,10,12,11,9.09)""",
        [DAY, STOCK, STOCK],
    )
    yield store
    store.close()


@pytest.fixture
def clock(monkeypatch):
    clock = SimpleNamespace(at=datetime(2026, 12, 4, 9, 19, tzinfo=CN))
    for module in [pipeline, history, overlay, calibration]:
        monkeypatch.setattr(module, "now_cn", lambda: clock.at)
    return clock


def test_pending_and_unsettled_cannot_leak_a_later_quote(db, clock):
    cfg = Settings()
    assert pipeline._resolve_target_trade_date(db, cfg) == DAY
    payload = matrix.get_auction_matrix_payload(db, settings=cfg)
    assert not payload["candidates"] and not payload["overheat_warnings"] and not payload["nuclear_warnings"]
    assert payload["phase"] == "CANCELABLE_0915_0920" and not payload["is_frozen"]
    assert not history.get_auction_dates_payload(db)["dates"]
    assert not history.get_stock_auction_history_payload(db, STOCK, trade_date=DAY)["daily_series"]
    with pytest.raises(HTTPException):
        require_run_day(DAY, True, clock.at)
    with pytest.raises(HTTPException):
        matrix.get_auction_matrix_payload(db, trade_date="2026-12-07")
    clock.at = clock.at.replace(minute=28)
    payload = matrix.get_auction_matrix_payload(db, settings=cfg)
    assert payload["is_frozen"] and history.get_auction_dates_payload(db)["dates"][0]["is_frozen"]
    row = payload["candidates"][0]
    assert row["quote_status"] == "PRE_OPEN" and row["cur_price"] is None
    assert row["spark_5d"][0]["after_auc_pct"] is None
    assert (
        history.get_stock_auction_history_payload(db, STOCK, trade_date=DAY)["daily_series"][-1][
            "close_price"
        ]
        is None
    )
    clock.at = clock.at.replace(hour=15, minute=6)
    assert matrix.get_auction_matrix_payload(db)["candidates"][0]["cur_price"] == 11
    assert pipeline.run_0925_auction_pipeline(db, trade_date=DAY)["unchanged"]


def test_missing_next_open_is_never_substituted(db, clock):
    clock.at = datetime(2026, 12, 9, 16, 0, tzinfo=CN)
    data = history.get_stock_auction_history_payload(db, STOCK, trade_date=DAY)
    assert data["daily_series"][0]["t1_close_pct"] is None
    assert calibration.settle_auction_outcomes(db)["settled"] == 1
    assert db.fetch_scalar("SELECT t1_close_pct FROM auction_ai_outcomes") is None
    assert matrix.get_auction_outcomes_summary(db)["total"] == 0
    db.execute("UPDATE screener_daily_snapshot SET trade_date='2026-12-07' WHERE trade_date='2026-12-08'")
    assert (
        history.get_stock_auction_history_payload(db, STOCK, trade_date=DAY)["daily_series"][0][
            "t1_close_pct"
        ]
        is None
    )
    assert (
        history.get_stock_auction_history_payload(db, STOCK, trade_date="2026-12-07")["daily_series"][0][
            "t1_close_pct"
        ]
        == 20
    )
    assert calibration.settle_auction_outcomes(db)["settled"] == 1
    assert db.fetch_scalar("SELECT t1_close_pct FROM auction_ai_outcomes") == 9.09


def test_recalculation_cannot_be_a_pre_open_archive(db, clock):
    clock.at = clock.at.replace(hour=16)
    db.execute("UPDATE auction_candidates_daily SET updated_at='2026-12-04 01:31:00'")
    payload = matrix.get_auction_matrix_payload(db, trade_date=DAY)
    assert not payload["is_frozen"] and "复算" in payload["phase_label"]
    assert not history.get_auction_dates_payload(db)["dates"][0]["is_frozen"]
    with pytest.raises(HTTPException):
        require_run_day("2026-10-01", True, clock.at)


def test_reconstruction_cannot_borrow_future_members_or_calibrations(db):
    db.execute(
        "INSERT INTO stock_directory(symbol,code,name,industry) VALUES (?,'600010','测试','未来行业')",
        [STOCK],
    )
    db.execute("""INSERT INTO theme_members_cache VALUES ('2026-12-07','A','["600010"]')""")
    db.execute(
        "INSERT INTO theme_daily_flow(trade_date,theme_code,theme_name) VALUES ('2026-12-07','A','后来出现')"
    )
    assert not load_theme_members_for_date(db, DAY)
    assert load_theme_members_for_date(db, "2026-12-07")[0]["symbol"] == STOCK
    assert not history.get_sector_auction_history_payload(db, "A", trade_date="2026-12-07")["series"]
    db.execute("""INSERT INTO auction_calibration_bands(calib_id,as_of_date,band_key,sample_count,band_adjust,updated_at)
        VALUES ('a','2026-12-02','70_80',21,-1,'2026-12-02 07:40:00'),
               ('b','2026-12-03','70_80',27,1,'2026-12-04 04:00:00')""")
    assert calibration.get_latest_calibration_map(db, opening_day=DAY) == {"70_80": -1}
    assert calibration.get_latest_calibration_map(db, opening_day="2026-12-07") == {"70_80": 1}


def test_offline_matrix_never_resolves_external_models(db, monkeypatch):
    monkeypatch.setattr(dual_scorer, "resolve_llm_for_tier", lambda *a, **kw: pytest.fail("offline scoring"))
    result = asyncio.run(
        dual_scorer.score_candidates_dual_async(
            db,
            [{"symbol": STOCK, "hunter_score": 92}],
            trade_date=DAY,
            market_ctx={"emotion_stage": "unknown"},
            is_live_today=False,
        )
    )
    assert result[0]["verdict_tier"] == "WATCH" and result[0]["engine_mode"] == "量化规则视图"


def test_quotes_require_same_day_and_full_symbol(monkeypatch):
    seen = []

    def load(key, loader, **_):
        seen.append(key)
        return loader()

    runtime = SimpleNamespace(single_flight=load)
    rows = [
        {"tradedate": "20261204", "symbol": "600010", "close": 9, "prev_close": 10},
        {"tradedate": "20261203", "symbol": STOCK, "close": 22},
        {"tradedate": "20261204", "symbol": "600010.SZ", "close": 50},
        {"symbol": STOCK, "close": 44},
        {"tradedate": "20261204", "symbol": "600012.SH", "close": 13},
    ]
    monkeypatch.setattr(overlay, "get_redis_runtime", lambda *_: runtime)
    monkeypatch.setattr(
        overlay,
        "get_meoz_adapter",
        lambda *_: SimpleNamespace(query=lambda *a, **kw: rows, close=lambda: None),
    )
    cfg = SimpleNamespace(has_meoz_api_key=lambda: True)
    first = overlay._fetch_fresh_intraday_quotes(cfg, DAY, [STOCK, "600011.SH"])
    second = overlay._fetch_fresh_intraday_quotes(cfg, DAY, [STOCK, "600012.SH"])
    assert seen[0] != seen[1] and set(first) == {STOCK} and len(second) == 2
    assert first[STOCK]["close"] == 9 and round(first[STOCK]["pct_chg"]) == -10


def test_three_observations_require_full_comparable_turnover(db):
    from app.domains.review.auction_service import compute_live_auction_factors

    def evaluate(core="600011.SH"):
        return compute_live_auction_factors(db, dragon_symbol=STOCK, core_symbol=core, trade_date=DAY)

    assert evaluate()["scenario"] is None
    db.execute("UPDATE daily_auction SET auc_vol_ratio=2,auc_amt=25000000 WHERE symbol=?", [STOCK])
    db.execute(
        """INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_vol,auc_amt,auc_pct_chg,auc_vol_ratio)
         VALUES (?, '600011.SH','测试二',12,1000,25000000,3,2)""",
        [DAY],
    )
    partial = evaluate()
    assert partial["high_leader_open"] == "strong" and partial["core_undertake"] == "strong"
    assert partial["est_turnover"] is None and partial["est_turnover_wan_yi"] is None
    assert partial["scenario"] is None and not partial["auto_detected"]
    assert evaluate(STOCK)["core_auc"] is None
    for td in ["2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", DAY]:
        db.execute(
            """
           INSERT INTO daily_auction(trade_date,symbol,m_price,auc_vol,auc_amt,auc_pct_chg)
           SELECT ?,CAST(601000+i AS VARCHAR)||'.SH',10,10000,25000000,2.1 FROM range(1000) AS t(i)
        """,
            [td],
        )
        db.execute(
            """INSERT INTO market_pulse_daily(trade_date,mmdd_label,sh_close,sh_pct,cy_pct,kc50_pct,
          turnover_yi,limit_up_cnt,limit_down_cnt,seal_rate,max_board,sentiment_temp,regime_label,missing_fields_json)
          VALUES (?,'测试',3000,1,1,1,22000,8,4,52,4,30,'启动','[]')""",
            [td],
        )
    full = evaluate()
    assert full["scenario"]["matched_scenario"] == "bull" and full["auto_detected"]
    assert full["est_turnover_wan_yi"] == 2.2 and full["basis"]["history_days"] == 5
    db.execute("UPDATE market_pulse_daily SET turnover_yi=90000 WHERE trade_date>=?", [DAY])
    assert evaluate() == full
    db.execute(
        """UPDATE market_pulse_daily SET missing_fields_json='["amtYi"]' WHERE trade_date='2026-11-27'"""
    )
    assert evaluate()["scenario"] is None
