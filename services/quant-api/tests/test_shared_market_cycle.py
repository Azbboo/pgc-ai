"""One dated market reading across review, screening, strategy tracking and research."""

import json
from datetime import date, datetime

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.market.emotion_service import get_latest_market_emotion, strategy_inputs
from app.domains.market.live_cycle import intraday_pulse, live_bar
from app.domains.overview.service import get_rolling_market_pulse
from app.domains.review.panoramic.evidence import classify_days, local_days
from app.domains.strategy import live_intraday_service as live
from app.domains.strategy.tracking import effective_stage
from app.domains.trading_agent import copilot_bridge, funnel_engine
from app.domains.trading_agent.personas_loader import with_stock_limits
from app.engines.strategy_arena import MarketHistoryBundle
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-04"
PRIOR = "2026-12-03"


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: False)
    database = DuckDBClient(tmp_path / "shared.duckdb", DEFAULT_SCHEMA_PATH)
    yield database
    database.close()


def pulse(db, masks, regime="早盘", temp=0):
    db.execute(
        """INSERT INTO market_pulse_daily VALUES
        (?, '12-04', 3660, 0.1, -0.1, 0, 8000, 32, 0, 100, 3, 8, 0, ?, ?, ?)""",
        [DAY, temp, regime, None if masks is None else json.dumps(masks)],
    )


def sample(db):
    db.execute(
        """INSERT INTO screener_daily_snapshot
           (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
           VALUES (?, '600410.SH', '样本甲', 10, 11, 10, 11, 10, 10, 2000, 5),
                  (?, '600411.SH', '样本乙', 10, 10, 9, 9, 10, -10, 1000, 3),
                  (?, '600412.SH', '退市样本', 10, 10, 9, 9, 10, -10, 1000, 3)""",
        [DAY] * 3,
    )


def test_same_day_zeroes_stay_observed_through_every_surface(db):
    sample(db)
    pulse(db, ["temp"])
    reading = get_latest_market_emotion(db, DAY)
    assert reading["emotion_score"] is not None
    assert reading["up_cnt"] == reading["down_cnt"] == 1
    assert reading["break_rate"] == reading["dt_cnt"] == reading["promotion_rate"] == 0
    review = classify_days(local_days(db, DAY), DAY, [], local=True)
    bar, = get_rolling_market_pulse(db, Settings())
    gate = funnel_engine.get_current_market_gate(db, trade_date=DAY)
    assert gate["market_known"]
    assert bar.temp == reading["emotion_score"] == review["temperature"] == gate["market_temp"]
    assert bar.regime == reading["stage_label"] == review["stage_label"] == gate["market_stage"]
    pulses, emotions = strategy_inputs(db, [DAY])
    bundle = MarketHistoryBundle([DAY], {DAY: 0}, {}, {}, {}, {}, pulses, {}, {}, emotions)
    assert effective_stage(bundle, DAY) == (reading["emotion_stage"], bar.temp)
    assert pulses[DAY]["limit_down_cnt"] == 0
    assert pulses[DAY]["seal_rate"] == bar.seal == 100


def test_default_or_previous_date_cannot_open_an_unobserved_gate(db, monkeypatch):
    sample(db)
    pulse(db, ["dt", "temp", "seal", "promRate"])
    db.execute("""INSERT INTO market_emotion_daily(trade_date) VALUES (?)""", [DAY])
    db.execute("""INSERT INTO market_emotion_daily(trade_date,emotion_score,emotion_stage,stage_label)
        VALUES (?, 89, 'climax', '高潮')""", [PRIOR])
    monkeypatch.setattr(funnel_engine, "get_hotmoney_panoramic_review", lambda *a, **kw: {
        "trade_date": PRIOR, "emotion_header": {"stage_key": "climax", "temperature": 89},
    })
    prior = get_latest_market_emotion(db, PRIOR)
    assert prior["emotion_stage"] == "climax" and prior["emotion_score"] == 89
    assert prior["trade_date"] == PRIOR and prior["published"]
    for target in [DAY, "2026-12-07"]:
        reading = get_latest_market_emotion(db, target)
        assert reading["emotion_score"] is None and reading["trade_date"] == target
        assert reading["source_mode"] == "unavailable" and reading["emotion_stage"] == "unknown"
        gate = funnel_engine.get_current_market_gate(db, trade_date=target)
        assert not gate["market_known"] and not gate["allow_new_buy"]
        assert gate["market_cap_pct"] is None
        stock = with_stock_limits(gate, emotion_stage="主升")
        assert stock["single_pos_cap_pct"] == stock["position_cap_pct"] == 0
        assert not stock["allow_new_buy"]
    daily = get_latest_market_emotion(db, DAY)
    assert daily["dt_cnt"] is None and daily["break_rate"] is None and daily["promotion_rate"] is None


def test_legacy_literal_without_default_seal_or_false_promotion(db):
    pulse(db, None, "启动", 60)
    row = get_latest_market_emotion(db, DAY)
    assert row["published"] and row["emotion_score"] == 60 and row["stage_label"] == "启动"
    assert row["break_rate"] is None and row["promotion_rate"] is None
    assert db.fetch_scalar("SELECT seal_rate FROM market_pulse_daily") == 100
    gate = with_stock_limits({
        "market_stage": "启动", "position_cap_pct": 10, "single_pos_cap_pct": 4, "allow_new_buy": True,
        "hard_vetoes": ["个人仓位上限"],
    }, emotion_stage="主升")
    assert gate["position_cap_pct"] <= 10 and gate["single_pos_cap_pct"] <= 4
    assert "个人仓位上限" in gate["hard_vetoes"]


def test_intraday_rejects_prior_candles_and_uses_real_breadth():
    raw = {
        "tradedate": "20261204", "symbol": "600410.SH", "name": "样本", "open": 10, "close": 11,
        "high": 11, "low": 10, "pre_close": 10, "vol": 7000, "amount": 3e8,
    }
    assert not live_bar(raw, PRIOR)
    for change in ({"low": None}, {"tradedate": ""}, {"high": 9}, {"vol": float("nan")}):
        assert live_bar({**raw, **change}, DAY) is None
    bar = live_bar(raw, DAY)
    assert bar["pct_chg"] == 10
    result = intraday_pulse(DAY, {"600410.SH": bar}, {
        "600410.SH": {"limit_type": "u", "name": "样本", "limit_times": 1},
    }, {"emotion_stage": "ebb", "sentiment_temp": 20, "promotion_rate": 78})
    assert result["observation"]["up_count"] == 1 and result["observation"]["down_count"] == 0
    assert result["emotion_stage"] != "ebb" and "promotion_rate" not in result


def test_limits_alone_never_create_candles_or_reuse_previous_cycle(monkeypatch):
    previous = {PRIOR: {"emotion_stage": "climax", "sentiment_temp": 90, "promotion_rate": 86}}
    bundle = MarketHistoryBundle([PRIOR], {PRIOR: 0}, {}, {}, {}, {}, previous, {}, {})
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: True)
    monkeypatch.setattr(live, "_cst_now", lambda: datetime(2026, 12, 4, 10))
    monkeypatch.setattr(live, "_fetch_live_limit_pool_cached", lambda *a, **kw: {
        "trade_date": DAY, "limits": {"600410.SH": {
            "limit_type": "u", "name": "样本", "limit_times": 1, "close": 11, "pct_chg": 10,
        }},
    })
    monkeypatch.setattr(live, "_fetch_live_daily_cached", lambda *a, **kw: {})
    overlaid, status, _ = live.overlay_live_intraday_data(bundle, settings=Settings())
    assert status["is_live"] and status["observation"]["up_count"] is None
    assert not overlaid.bars_by_date[DAY] and not overlaid.bars_by_sym
    assert effective_stage(overlaid, DAY) == ("unknown", None)
    assert "promotion_rate" not in overlaid.pulse_by_date[DAY]
    assert DAY not in bundle.dates and DAY not in previous


def test_archived_prompt_does_not_import_future_results_or_mutable_lessons(db, monkeypatch):
    monkeypatch.setattr(copilot_bridge, "get_hotmoney_panoramic_review", lambda *a, **kw: {
        "trade_date": DAY, "top_themes": [{"name": "未来才知道"}],
    })
    monkeypatch.setattr(copilot_bridge, "_safe_gate_snapshot", lambda _, day: {"market_stage": day})
    monkeypatch.setattr(copilot_bridge, "_load_top_memories", lambda *a: pytest.fail("mutable memory"))
    dates = []
    monkeypatch.setattr(copilot_bridge, "get_auction_outcomes_summary",
                        lambda *a, **kw: dates.append(kw["until"]) or {"items": []})
    _, prompt = copilot_bridge.build_unified_daily_review_prompt(db, "member", PRIOR, base_system_prompt="")
    assert dates == [date.fromisoformat(PRIOR)] and "未来才知道" not in prompt
    facts = json.loads(prompt.splitlines()[-1])
    assert facts["memories"] == [] and facts["emotion"]["stage"] == PRIOR
