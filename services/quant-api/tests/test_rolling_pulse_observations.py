"""A missing observation and a measured zero must remain distinguishable throughout a refresh."""

from __future__ import annotations

import json

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.market.radar_service import get_real_index_history
from app.domains.overview import service
from app.domains.screener.wide_table_hydrator import hydrate_unified_emotion_daily
from app.storage.duckdb_client import DuckDBClient


@pytest.fixture
def db(tmp_path):
    database = DuckDBClient(tmp_path / "pulse.duckdb", DEFAULT_SCHEMA_PATH)
    yield database
    database.close()


def test_single_stock_sample_never_invents_an_index_or_market_amount(db):
    db.execute(
        """INSERT INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES ('2026-11-30', '600410.SH', '样本', 10, 11, 10, 11, 10, 10, 128, 187)"""
    )
    assert hydrate_unified_emotion_daily(db, None, ["2026-11-30"], ["2026-11-30"]) == 1
    day, = service.get_rolling_market_pulse(db, Settings())
    assert day.iso == "2026-11-30"
    assert {"shClose", "shPct", "cyPct", "kcPct", "amtYi", "seal", "promRate", "temp"} <= set(day.missingFields)
    assert day.shClose == day.amtYi == 0 and day.regime == "待补齐"
    assert day.shChg == day.cyChg == day.kcChg == day.amt == "—"
    assert db.fetch_scalar("SELECT index_regime FROM market_emotion_daily") == "NEUTRAL"
    idx, = get_real_index_history(db)
    assert set(idx["missingFields"]) == {"shClose", "shPct", "cyPct", "kcPct", "amtYi"}


def test_zero_rates_survive_wide_refresh_and_incomplete_index(db):
    class Feed:
        def query(self, api, *, params, **kwargs):
            if params["symbols"] == "000001.SH":
                return [{"tradedate": "20261130", "close": 3350, "pct_chg": 0}]
            return []

        def fetch_emoindic_daily(self, **kwargs):
            return [{"tradedate": "20261130", "u5": 0, "d3": 0, "fp108": 100, "l21": 0, "am": 15000e8}]

    hydrate_unified_emotion_daily(db, Feed(), ["2026-11-30"], ["2026-11-30"])
    day, = service.get_rolling_market_pulse(db, Settings())
    assert day.shClose == 3350 and day.amtYi == 15000 and day.shChg == "+0.00%"
    assert day.seal == day.promRate == day.dt == day.zt == 0
    assert set(day.missingFields) == {"cyPct", "kcPct", "ceil", "consecTotal", "temp"}


def test_legacy_masks_only_exact_default_combinations_without_rewriting_history(db):
    db.execute("ALTER TABLE market_pulse_daily DROP COLUMN missing_fields_json")
    db.execute(
        """INSERT INTO market_pulse_daily VALUES
        ('2026-11-25','11-25',3350,0.4,0.7,0.8,15000,5,1,25,3,0,0,47,'历史'),
        ('2026-11-26','11-26',3350,0.4,0.7,0.9,15000,5,1,25,3,0,0,47,'历史'),
        ('2026-11-27','11-27',3606.49,3.7278,11.6055,15.0651,15000,80,10,72,4,15,35,58,'历史')"""
    )
    db.execute("""INSERT INTO market_emotion_daily(trade_date,up_cnt,down_cnt)
        VALUES ('2026-11-25',60,40), ('2026-11-26',60,40)""")
    generated, observed, partial = service.get_rolling_market_pulse(db, Settings())
    assert {"shClose", "shPct", "cyPct", "kcPct", "amtYi"} <= set(generated.missingFields)
    assert observed.missingFields == [] and observed.shClose == 3350 and observed.amtYi == 15000
    assert partial.shClose == 3606.49 and partial.amt == "—" and partial.regime == "待补齐"
    assert partial.missingFields == ["amtYi", "zt", "dt", "ceil", "seal", "consecTotal", "promRate", "temp"]
    assert db.fetch_scalar("SELECT MIN(sh_close) FROM market_pulse_daily") == 3350
    db.init_schema()
    assert service.get_rolling_market_pulse(db, Settings()) == [generated, observed, partial]


def test_live_partial_index_never_scaled_to_market_or_filled_with_rate_defaults(db, monkeypatch):
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: True)
    monkeypatch.setattr(service, "get_real_index_history", lambda *args, **kwargs: [
        {"iso": "2026-11-27", "shClose": 3677, "shPct": 0, "amtYi": 123, "cyPct": 0, "missingFields": ["cyPct"]},
        {"iso": "2026-11-30", "shClose": 3680, "shPct": float("nan")},
    ])
    monkeypatch.setattr(service, "get_rolling_market_emotion", lambda *args, **kwargs: {
        "2026-11-30": {"zt_cnt": 0, "dt_cnt": 0, "seal_rate": 0, "promotion_rate": 0, "emotion_score": 0},
    })
    first, second = service.get_rolling_market_pulse(db, Settings())
    assert {"amtYi", "seal", "promRate", "temp", "cyPct", "kcPct"} <= set(first.missingFields)
    assert first.amt == "—" and first.shChg == "+0.00%"
    assert not {"zt", "dt", "promRate", "seal", "temp"}.intersection(second.missingFields)
    assert second.temp == 0 and second.shChg == "—"
    json.dumps(second.model_dump(), allow_nan=False)


def test_refresh_with_partial_snapshot_preserves_measured_same_day_values(db):
    from app.connectors.pulse_snapshot import store_pulse

    assert store_pulse(db, "2026-11-30", {"sh_close": 3350, "sh_pct": 0, "turnover_yi": 15000})
    db.execute(
        """INSERT INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES ('2026-11-30', '600410.SH', '样本', 10, 11, 10, 11, 10, 10, 128, 187)"""
    )
    hydrate_unified_emotion_daily(db, None, ["2026-11-30"], ["2026-11-30"])
    day, = service.get_rolling_market_pulse(db, Settings())
    assert day.shClose == 3350 and day.amtYi == 15000 and day.shChg == "+0.00%"
    assert day.cyChg == day.kcChg == "—"


def test_index_feed_missing_preclose_does_not_claim_flat_move(db, monkeypatch):
    from app.domains.market import radar_service

    class Feed:
        def query(self, *args, **kwargs):
            return [
                {"tradedate": "20261130", "symbol": "000001.SH", "close": 3606.49},
                {"tradedate": "20261130", "symbol": "399006.SZ", "close": 2100, "pre_close": 2100},
            ]

        def close(self):
            pass

    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: True)
    monkeypatch.setattr(radar_service, "get_latest_real_trade_date", lambda cfg: "2026-11-30")
    monkeypatch.setattr(radar_service, "get_meoz_adapter", lambda cfg: Feed())
    day, = service.get_rolling_market_pulse(db, Settings())
    assert day.shClose == 3606.49 and day.shChg == "—" and day.kcChg == "—"
    assert day.cyChg == "+0.00%" and "cyPct" not in day.missingFields
