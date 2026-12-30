"""Run the resident producer and consumer. Only external feeds and clocks are synthetic."""

import json
from datetime import UTC, timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from app.connectors import intel_sources
from app.domains.intel import sync_service as sync
from app.domains.market.sessions import recent_sessions
from app.domains.review.panoramic import focus_ai_judge as ai
from app.domains.review.panoramic import focus_qualification as q
from app.domains.trading_agent import funnel_synthesis
from test_s66d_focus_runner import AT, DAY, SYM, Settings, agent_scheduler, runner, seed, store
from test_s66d_focus_runner import db as db

from worker.intel_scheduler import build_intel_scheduler


def live_inputs(db):
    seed(db)
    db.execute("DELETE FROM intel_lhb_summary")
    db.execute("DELETE FROM intel_lhb_seats")
    db.execute("UPDATE market_emotion_daily SET zt_cnt=50,up_cnt=3100")
    db.executemany(
        "INSERT INTO index_benchmark_daily(trade_date,symbol,close) VALUES(?,?,?)",
        [(d, s, 2000 + i) for i, d in enumerate(recent_sessions(DAY, 25)) for s in q.INDEXES],
    )
    db.execute(
        """INSERT INTO sector_universe_daily
        (trade_date,level,sector_code,sector_name,parent_sector_id,member_count,avg_pct,red_ratio_pct)
        VALUES (?,'CONCEPT','narrow','燃气轮机','lag1-v1:',10,3,90)""",
        [DAY],
    )
    db.executemany(
        """INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol)
        VALUES (?,'CONCEPT','narrow','燃气轮机',?)""",
        [(DAY, s) for s in [SYM, *(f"60500{i}.SH" for i in range(9))]],
    )
    db.execute("""UPDATE limit_pool_history SET limit_type='u',is_break=false,open_times=1,first_time='10:00',
                limit_times=1,pct_chg=10""")


@pytest.mark.parametrize("late", [False, True])
def test_resident_producer_from_empty_partition_to_close(db, monkeypatch, late):
    live_inputs(db)
    now = AT.replace(hour=16, minute=50) - timedelta(days=3)
    monkeypatch.setattr(runner.sessions, "now_cn", lambda: now)
    monkeypatch.setattr(intel_sources, "now_cn", lambda: now)
    # Inject the historical simulation clock at the DuckDB timestamp expression only.
    monkeypatch.setattr(store, "clock", lambda tx: f"TIMESTAMP '{now.astimezone(UTC).replace(tzinfo=None)}'")
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda *_: True)
    monkeypatch.setattr(sync, "_last_postmarket_date", "")
    monkeypatch.setattr(sync, "sync_intraday_intel", lambda *a, **k: {})
    monkeypatch.setattr(sync.MeoZIntelFetcher, "fetch_anomaly_forecasts", lambda *a: [])
    monkeypatch.setattr("app.domains.review.panoramic.helpers._load_hotmoney_seat_dict", lambda *_: [])
    monkeypatch.setattr(ai, "resolve_llm_route_chain", lambda *a, **k: [])
    monkeypatch.setattr(funnel_synthesis, "resolve_llm_route_chain", lambda *a, **k: [])
    monkeypatch.setattr(runner.slot_effects, "current_close", lambda *_: False)
    batches = []

    def raw(endpoint, params, **kwargs):
        if endpoint == "longhubang_hot_money":
            return []
        assert params["tradedate"] == "20261214"
        if endpoint == "longhubang_stock":
            batches.append(now)
            return [
                dict(
                    symbol="600002.SH",
                    name="榜单样本",
                    lhb_buy=5e7,
                    lhb_sell=5e7,
                    net_amount=0,
                    close=11,
                    pct_chg=10,
                )
            ]
        assert endpoint == "longhubang_seat"
        seats = [
            dict(
                symbol="600002.SH",
                seat_idx=i,
                seat_name=f"营业部{i}",
                side=side,
                buy=1e7,
                sell=1e7,
                net_buy=0,
            )
            for side in (0, 1)
            for i in range(1, 6)
        ]
        return seats[:-1] if len(batches) == 1 else seats

    monkeypatch.setattr(intel_sources, "get_meoz_adapter", lambda *_: Mock(query=raw))
    settings = Settings(_env_file=None)
    producer = build_intel_scheduler(db, settings)
    consumer = agent_scheduler.UnifiedAgentScheduler(db, settings)
    assert hasattr(producer, "tick_once"), "常驻采集必须支持交易日17:05起逐分钟归档"
    producer.tick_once()
    consumer.tick_once(now)
    now = AT.replace(minute=5, second=0)
    first = producer.tick_once()
    assert first["lhb_complete"] is False and not db.fetch_scalar("SELECT count(*) FROM intel_lhb_summary")
    assert sync._last_postmarket_date != DAY
    now = AT.replace(minute=15)
    consumer.tick_once(now)
    assert not store.auto(db, DAY)["input_digest"]
    now = AT + timedelta(seconds=2) if late else AT.replace(minute=16)
    assert producer.tick_once()["lhb_complete"] is True
    producer.tick_once()
    assert len(batches) == 2 and sync._last_postmarket_date == DAY
    consumer.tick_once(now)
    if late:
        assert not store.auto(db, DAY)["input_digest"]
        now = AT.replace(hour=20, minute=0)
        consumer.tick_once(now)
        assert store.auto(db, DAY)["status"] == "FAILED"
        assert not store.published(db, DAY)
        assert not db.fetch_scalar("SELECT count(*) FROM agent_runs")
        return
    sampled = store.auto(db, DAY)
    assert sampled["input_digest"] and sampled["claim_no"] == 0
    m = json.loads(sampled["input_manifest_json"])
    assert m["pool"], (m["base"], m["lines"], m.get("hard_veto"))
    now = AT + timedelta(seconds=1)
    assert runner.SLOT in consumer.tick_once(now)
    closed = store.auto(db, DAY)
    assert closed["claim_no"] == 1 and closed["published_at"] and closed["selected_count"] == 1
    assert (
        store.project(db, store.published(db, DAY), public=True)["focus_watchlist"]["tier_c"][0]["symbol"]
        == SYM
    )


def test_historical_once_does_not_drain_other_days(db, monkeypatch):
    seed(db)
    now = AT + timedelta(days=3)
    monkeypatch.setattr(runner.sessions, "now_cn", lambda: now)

    def auto(day):
        return store.enqueue(db, day, "AUTO")

    pending = auto("2026-12-15")
    db.execute(
        """UPDATE daily_focus_ai_runs SET status='COMPLETED',finished_at=?,published_at=?,
       post_commit_effects_status='PENDING', input_digest=?,input_manifest_json='{"seed":1}',candidate_count=0,selected_count=0
       WHERE run_id=?""",
        [now, now, store.digest({"seed": 1}), pending["run_id"]],
    )
    manual = store.enqueue(db, "2026-12-15", "MANUAL", "test")
    current = auto("2026-12-17")
    forbidden = Mock(side_effect=AssertionError("no unrelated effects"))
    monkeypatch.setattr(runner, "effects", forbidden)
    monkeypatch.setattr(runner, "publish_scheduled", forbidden)
    monkeypatch.setattr(runner, "sync_active_users_after_postmarket", forbidden)
    model = AsyncMock(side_effect=AssertionError("no paid requests"))
    monkeypatch.setattr(ai.llm_gateway, "call_openai_chat_metered", model)
    r = agent_scheduler.run_agent_slot_sync(db, Settings(), trade_date=DAY)
    assert r["kind"] == "REPLAY" and r["offline_only"] and r["status"] == "FAILED"
    assert all(store.find(db, item["run_id"])["claim_no"] == 0 for item in (manual, current))
    assert store.find(db, pending["run_id"])["post_commit_effects_status"] == "PENDING"
    model.assert_not_awaited()
    forbidden.assert_not_called()


@pytest.mark.parametrize("change", ["duplicate", "summary_net", "seat_net", "one_side", "missing"])
def test_pairing_rejects_inflation_and_contradictions(db, change):
    from app.domains.review.panoramic import focus_ai_freeze as freeze

    seed(db)
    assert freeze.coverage(db, DAY, AT)
    db.execute(
        {
            "duplicate": "UPDATE intel_lhb_summary SET buy_yi=1, sell_yi=1",
            "summary_net": "UPDATE intel_lhb_summary SET net_yi=.1",
            "seat_net": "UPDATE intel_lhb_seats SET net_yi=.1 WHERE side='SELL'",
            "one_side": "DELETE FROM intel_lhb_seats WHERE side='BUY'",
            "missing": "UPDATE intel_lhb_seats SET seat_name='' WHERE seat_idx=1",
        }[change]
    )
    with pytest.raises(freeze.MissingInputs, match="LHB_PARTIAL"):
        freeze.coverage(db, DAY, AT)
