"""Unit tests for `UnifiedAgentScheduler` time-slot routing in `quant-worker`."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from worker.agent_scheduler import UnifiedAgentScheduler
from worker.config import WorkerSettings, ensure_quant_api_importable
from worker.main import _effective_poll_seconds

ensure_quant_api_importable()

from app.config import DEFAULT_SCHEMA_PATH, Settings  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402
from app.storage.seed_loader import seed_database_if_empty  # noqa: E402

CN_TZ = ZoneInfo("Asia/Shanghai")


def test_agent_scheduler_skips_weekend_and_triggers_settlement(monkeypatch) -> None:
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)
    sched = UnifiedAgentScheduler(db, Settings())

    # Saturday -> never triggers
    sat = datetime(2026, 12, 5, 15, 30, tzinfo=CN_TZ)
    assert sched.tick_once(sat) == []

    # Weekday 15:30 -> triggers POSTMARKET_1525 once, idempotent on second tick
    called: list[str] = []

    def _fake_run(
        _db, _settings, *, slot_kind: str = "POSTMARKET_1730", trade_date=None, offline_only: bool = False
    ):
        assert trade_date == "2026-12-02"
        called.append(slot_kind)
        return {"slot_kind": slot_kind, "ok": True}

    monkeypatch.setattr("worker.agent_scheduler.run_agent_slot_sync", _fake_run)
    wed = datetime(2026, 12, 2, 15, 30, tzinfo=CN_TZ)
    first = sched.tick_once(wed)
    second = sched.tick_once(wed)
    assert first == ["POSTMARKET_1525"]
    assert second == []
    assert called == ["POSTMARKET_1525"]


def test_auction_0926_waits_for_0925_freeze_and_intraday_poll_is_60s(monkeypatch) -> None:
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)
    sched = UnifiedAgentScheduler(db, Settings())
    called: list[str] = []
    monkeypatch.setattr(
        "worker.agent_scheduler.run_agent_slot_sync",
        lambda _db, _settings, *, slot_kind="POSTMARKET_1730", trade_date=None, offline_only=False: (
            called.append(slot_kind) or {"ok": True}
        ),
    )

    # 09:25:30 must NOT jump ahead of CallAuctionScheduler (09:25:15 freeze)
    assert sched.tick_once(datetime(2026, 12, 8, 9, 25, 30, tzinfo=CN_TZ)) == []
    # 09:26:05 fires AUCTION_0926 cleanly once
    assert sched.tick_once(datetime(2026, 12, 8, 9, 26, 5, tzinfo=CN_TZ)) == ["AUCTION_0926"]
    assert sched.tick_once(datetime(2026, 12, 8, 9, 27, 0, tzinfo=CN_TZ)) == []
    assert called == ["AUCTION_0926"]

    ws = WorkerSettings(market_poll_seconds=300, intraday_poll_seconds=60)
    assert _effective_poll_seconds(ws, now_cn=datetime(2026, 12, 8, 10, 0, tzinfo=CN_TZ)) == 60
    assert _effective_poll_seconds(ws, now_cn=datetime(2026, 12, 8, 15, 10, tzinfo=CN_TZ)) == 60
    assert _effective_poll_seconds(ws, now_cn=datetime(2026, 12, 8, 20, 0, tzinfo=CN_TZ)) == 300
    assert _effective_poll_seconds(ws, now_cn=datetime(2026, 12, 12, 10, 0, tzinfo=CN_TZ)) == 300


def test_calendar_confirmed_morning_report_uses_previous_close_without_external_quotes(monkeypatch):
    import json

    from app.connectors.research_sources import web_search
    from app.domains.market import sessions
    from app.domains.trading_agent import collector_service, funnel_synthesis

    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        db.execute("""INSERT INTO screener_daily_snapshot
                   (trade_date,symbol,name,open,high,low,close,prev_close,vol,pct_chg)
                   VALUES('2026-12-16','002268.SZ','测试',10,11,9,10,10,100,0)""")
        db.execute("""INSERT INTO us_sector_etf_daily(trade_date,symbol,pct_chg)
                   VALUES ('2026-12-15','CIBR',1),('2026-12-16','CIBR',5)""")
        morning = datetime(2026, 12, 17, 8, 45, tzinfo=CN_TZ)
        monkeypatch.setattr(sessions, "now_cn", lambda: morning)
        monkeypatch.setattr(collector_service, "collect_public_feeds", lambda *_: ([], {}))
        monkeypatch.setattr(web_search, "resolve_search_credentials", lambda *a, **kw: {})
        monkeypatch.setattr(funnel_synthesis, "resolve_llm_route_chain", lambda *a, **kw: [])
        scheduler = UnifiedAgentScheduler(db, Settings(_env_file=None))
        assert not scheduler.tick_once(morning.replace(month=10, day=1))
        assert scheduler.tick_once(morning) == ["PREMARKET_0845"]
        row = db.fetchone_dict("SELECT trade_date,structured_json FROM agent_daily_briefs")
        summary = json.loads(row["structured_json"])
        assert str(row["trade_date"]) == "2026-12-17"
        assert summary["early_ignition"]["trade_date"] == "2026-12-16"
        trend = summary["cross_market_us"]["strong"][0]
        assert (trend["symbol"], trend["us_trade_date"], trend["ret_1d"]) == ("CIBR", "2026-12-16", 5)
    finally:
        db.close()
