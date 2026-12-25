"""Minute evidence, immutable first hits, real DuckDB outcomes and HTTP projections."""

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH, get_settings
from app.domains.market import sessions
from app.domains.strategy import intraday_timeline_query as query
from app.domains.strategy import query_service
from app.domains.strategy.intraday_timeline import (
    after_pct,
    apply_intraday_timeline_tick,
    settle_intraday_timeline_outcomes,
)
from app.domains.strategy.intraday_timeline_store import (
    load_timeline_rows_db,
    load_timeline_state,
    save_timeline_rows_redis,
    upsert_timeline_rows_db,
)
from app.domains.strategy.repository import clear_bundle_cache
from app.engines.strategy_arena import AUCTION_STRATEGY_IDS, LIVE_STRATEGY_IDS
from app.infra.oltp_store import DualLayerStorageClient, classify_sql_layer
from app.infra.redis_client import get_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, get_db

DAY, SID, OTHER = "2026-12-08", "vol_breakout", "first_board"
A, B, C = "600001.SH", "600002.SH", "600003.SH"
SEALED = {"limit_type": "U", "is_break": False}
KEY = "pgc:strategy:intraday_timeline:v1:" + DAY


def cn(at="16:00", day=DAY):
    return datetime.fromisoformat(f"{day}T{at}").replace(tzinfo=sessions.CN)


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: cn(day="2026-12-11"))
    client = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield client
    clear_bundle_cache()
    client.close()


def hit(sym=A, score=81):
    return {"symbol": sym, "score": score, "name": "样本", "grade": "A", "signal_tag": "放量",
            "price": 1000, "pct_chg": 99, "reason_brief": "信号说明"}


def bar(price=10.3):
    return {"trade_date": DAY, "close": price, "open": 10.1, "high": 10.8, "low": 9.4,
            "pct_chg": round((price - 10) * 10, 2)}


def tick(at, rows=None, price=10.3, *, hits=True, lp=None, score=81):
    return apply_intraday_timeline_tick(
        rows or [], trade_date=DAY, tick_hhmm=at, bars_map={A: bar(price)},
        limits_map={A: lp} if lp else {}, picks_by_sid={SID: [hit(score=score)] if hits else []},
        min_bars=1,
    )["rows"]


def test_observe_immediately_deduplicate_and_ignore_pretrigger_day_extremes():
    assert not tick("09:32", price=10.8, hits=False)
    rows = tick("09:33")
    r = rows[0]
    assert (r["first_seen_at"], r["first_price"], r["first_pct_chg"]) == ("09:33", 10.3, 3)
    assert r["peak_price_after"] == r["trough_price_after"] == 10.3
    assert (r["hit_count"], r["streak_count"], r["status"]) == (1, 1, "ACTIVE")
    assert r["events"] == [{"type": "FIRST_HIT", "at": "09:33", "price": 10.3, "pct_chg": 3}]
    rows = tick("09:33", rows, 10.5, score=87)
    assert rows[0]["hit_count"] == rows[0]["streak_count"] == 1
    assert rows[0]["first_price"] == 10.3 and rows[0]["latest_price"] == 10.5
    rows = tick("09:34", rows, 10.2, score=91)
    r = rows[0]
    assert (r["first_score"], r["max_score"], r["hit_count"], r["streak_count"]) == (81, 91, 2, 2)
    assert (r["peak_price_after"], r["peak_at"]) == (10.5, "09:33")
    assert (r["trough_price_after"], r["trough_at"]) == (10.2, "09:34")
    assert not tick("09:35", price=0)
    assert tick("09:35", rows, float("nan"), hits=False) == rows
    assert after_pct(8, 0) is None and after_pct(float("inf"), 8) is None


@pytest.mark.parametrize(("hits", "status"), [(False, "FADED"), (True, "ACTIVE")])
def test_limit_up_protects_even_when_strategy_no_longer_hits(hits, status):
    rows = tick("09:40", tick("09:39"), 11, hits=False, lp=SEALED)
    assert rows[0]["status"] == "LIMIT_UP" and rows[0]["exited_at"] == ""
    assert [e["type"] for e in rows[0]["events"]] == ["FIRST_HIT", "LIMIT_UP"]
    rows = tick("09:41", rows, 11, lp=SEALED, score=95)
    rows = tick("09:41", rows, 11, lp=SEALED)
    assert len(rows[0]["events"]) == 2
    assert rows[0]["hit_count"] == rows[0]["streak_count"] == 2 and rows[0]["max_score"] == 95
    rows = tick("09:42", rows, 10.9, lp={**SEALED, "is_break": True}, hits=hits)
    assert rows[0]["status"] == status and rows[0]["exited_at"] == ("" if hits else "09:42")
    assert tick("09:40", lp=SEALED)[0]["status"] == "LIMIT_UP"


@pytest.mark.parametrize("sid", sorted(AUCTION_STRATEGY_IDS & LIVE_STRATEGY_IDS))
def test_auction_lock_tracks_price_and_limit_break_without_new_hits(db, monkeypatch, sid):
    def observe(rows, at, price, lp=None):
        return apply_intraday_timeline_tick(
            rows, trade_date=DAY, tick_hhmm=at, bars_map={A: bar(price)},
            limits_map={A: lp} if lp else {}, picks_by_sid={sid: [hit()]} if not rows else {}, min_bars=1,
        )["rows"]

    rows = observe([], "09:26", 10.3)
    rows = observe(rows, "09:40", 10.6)
    row = rows[0]
    assert (row["status"], row["exited_at"], row["last_seen_at"]) == ("ACTIVE", "", "09:40")
    assert (row["latest_price"], row["latest_pct_chg"], row["peak_price_after"]) == (10.6, 6, 10.6)
    assert row["updated_at"] == f"{DAY} 09:40" and row["peak_at"] == "09:40"
    assert row["hit_count"] == row["streak_count"] == 1
    rows = observe(rows, "10:05", 11, SEALED)
    assert rows[0]["status"] == "LIMIT_UP" and rows[0]["exited_at"] == ""
    assert [e["type"] for e in rows[0]["events"]] == ["FIRST_HIT", "LIMIT_UP"]
    broken = {**SEALED, "is_break": True}
    # The API may see a break in the live cache before the next worker observation.
    monkeypatch.setattr(sessions, "now_cn", lambda: cn("10:20"))
    cfg = get_settings()
    save_timeline_rows_redis(cfg, DAY, rows)
    get_redis_runtime(cfg).set_json(f"pgc:strategy:live_limit_pool:v2:{DAY}", {"fetched_at": "10:19:59", "limits": {A: broken}})
    assert query.get_strategy_timeline_payload(db, sid)["items"][0]["status"] == "ACTIVE"
    row = observe(rows, "10:20", 10.1, broken)[0]
    assert (row["status"], row["exited_at"], row["last_active_at"]) == ("ACTIVE", "", "09:26")
    assert (row["hit_count"], row["streak_count"], row["reentry_count"]) == (1, 1, 0)
    assert (row["trough_price_after"], row["trough_at"], row["peak_at"]) == (10.1, "10:20", "10:05")
    assert [e["type"] for e in row["events"]] == ["FIRST_HIT", "LIMIT_UP"]


def test_exit_reentry_and_bounded_event_history():
    rows = tick("09:41", tick("09:40"), hits=False)
    rows = tick("09:42", rows, hits=False)
    assert rows[0]["exited_at"] == "09:41" and rows[0]["streak_count"] == 0
    rows = tick("09:43", rows)
    r = rows[0]
    assert r["status"] == "ACTIVE" and r["exited_at"] == ""
    assert (r["hit_count"], r["streak_count"], r["reentry_count"]) == (2, 1, 1)
    assert [e["type"] for e in r["events"]] == ["FIRST_HIT", "FADED", "REENTRY"]
    for minute in range(44, 56):
        rows = tick(f"09:{minute}", rows, hits=bool(minute % 2))
    assert rows[0]["events"][0] == r["events"][0]
    assert [e["at"] for e in rows[0]["events"][1:]] == [f"09:{m}" for m in range(49, 56)]


@pytest.mark.parametrize(("at", "size"), [("11:32", 100), ("12:59", 100), ("10:20", 0),
                                          ("13:00", 99), ("15:02", 100)])
def test_bad_snapshot_and_lunch_do_not_change_any_observation(at, size):
    original = tick("09:49")
    before = json.dumps(original)
    bars = {A if i == 0 else str(i): bar(11) for i in range(size)}
    result = apply_intraday_timeline_tick(original, trade_date=DAY, tick_hhmm=at,
                                          bars_map=bars, limits_map={}, picks_by_sid={})
    assert result["skipped"] and json.dumps(result["rows"]) == before
    assert json.dumps(original) == before


def quote(db, day, sym, close, pct, previous=0):
    db.execute(
        """INSERT INTO screener_daily_snapshot VALUES (?, ?, '样本', 10, 88, 1, ?, ?, ?, 1, 1, 1)""",
        [day, sym, close, previous, pct],
    )


def test_next_close_adjusted_for_overnight_distribution(db):
    upsert_timeline_rows_db(db, tick("10:11", price=10))
    quote(db, DAY, A, 10.5, 5)
    quote(db, "2026-12-09", A, 5.1, 2, previous=5)
    assert settle_intraday_timeline_outcomes(db, now_cn=cn("15:02", "2026-12-09"))["t1_closed"] == 1
    row, = load_timeline_rows_db(db, DAY)
    assert row["t1_close_price"] == 5.1 and row["t1_after_trigger_pct"] == 7.1


def test_redis_loss_olap_transaction_restart_close_and_next_session(db):
    cfg = get_settings()
    runtime = get_redis_runtime(cfg)
    assert classify_sql_layer("SELECT * FROM strategy_intraday_signals") == "olap"
    dual = DualLayerStorageClient(db, object())
    rows = tick("10:11", price=10)
    upsert_timeline_rows_db(dual, rows)
    save_timeline_rows_redis(cfg, DAY, rows)
    assert load_timeline_state(dual, cfg, DAY) == rows
    runtime.delete_key(KEY)
    restored = load_timeline_state(dual, cfg, DAY)
    assert restored[0]["events"] == rows[0]["events"]
    upsert_timeline_rows_db(dual, tick("13:02", restored, 10.1))
    quote(db, DAY, A, 10.5, 5)
    quote(db, "2026-12-09", A, 9.9, -5.71, previous=10.5)
    quote(db, "2026-12-10", A, 12, 21.21)
    assert settle_intraday_timeline_outcomes(dual, cfg, now_cn=cn("14:59"))["closed"] == 0
    assert settle_intraday_timeline_outcomes(dual, cfg, now_cn=cn("15:01"))["closed"] == 1
    row = runtime.get_json(KEY)[0]
    assert row["hit_count"] == 2 and row["first_seen_at"] == "10:11"
    assert row["close_price"] == row["peak_price_after"] == 10.5 and row["close_pct_chg"] == 5
    assert row["t1_close_price"] is None
    assert settle_intraday_timeline_outcomes(db, now_cn=cn("10:00", "2026-12-09"))["t1_closed"] == 0
    assert settle_intraday_timeline_outcomes(db)["t1_closed"] == 1
    assert settle_intraday_timeline_outcomes(db)["t1_closed"] == 0
    row = query.get_strategy_timeline_payload(db, SID, DAY)["items"][0]
    assert row["close_after_trigger_pct"] == row["after_trigger_pct"] == row["max_gain_after_pct"] == 5
    assert row["t1_close_price"] == 9.9 and row["t1_after_trigger_pct"] == -1
    assert row["latest_price"] == 10.1


def test_no_stale_close_or_t2_substitution_and_read_only_skip(db):
    rows = tick("11:31")
    upsert_timeline_rows_db(db, rows)
    quote(db, "2026-12-09", B, 10, 0)
    quote(db, "2026-12-09", A, float("nan"), 0)
    quote(db, "2026-12-10", A, 10, 0)
    assert settle_intraday_timeline_outcomes(db)["t1_closed"] == 0
    row = load_timeline_rows_db(db, DAY)[0]
    assert row["close_price"] is None and row["t1_close_price"] is None
    ro = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        assert upsert_timeline_rows_db(ro, rows) == 0
        assert settle_intraday_timeline_outcomes(ro)["skipped"]
    finally:
        ro.close()


def sample_rows():
    rows = apply_intraday_timeline_tick(
        [], trade_date=DAY, tick_hhmm="09:30", bars_map={A: bar(10), B: bar(10), C: bar(10)},
        limits_map={}, picks_by_sid={SID: [hit(A), hit(B), hit(C)]}, min_bars=1,
    )["rows"]
    return apply_intraday_timeline_tick(
        rows, trade_date=DAY, tick_hhmm="10:30", bars_map={A: bar(10.5), B: bar(11), C: bar(9.9)},
        limits_map={B: SEALED}, picks_by_sid={SID: [hit(B)], OTHER: [hit(A)]}, min_bars=1,
    )["rows"]


def test_cross_strategy_trail_anchor_and_filter_independent_summary(db):
    rows = sample_rows()
    rows[-1].update(peak_price_after=10.7, peak_at="10:31", reentry_count=1, hit_count=3)
    rows[0].update(trough_price_after=9.8, trough_at="10:22", reentry_count=2)
    upsert_timeline_rows_db(db, rows[::-1])
    data = query.get_strategy_timeline_payload(db, "opportunities", DAY)
    assert [r["symbol"] for r in data["items"]] == [B, A, C]
    assert data["summary"] == {
        "total_count": 3, "active_count": 1, "faded_count": 1, "flash_count": 1, "limit_up_count": 1,
        "positive_after_count": 2, "win_rate_after_pct": 66.67, "limit_up_rate_pct": 33.33,
        "avg_after_pct": 4.67, "avg_peak_pct": 5.67,
    }
    filtered = query.get_strategy_timeline_payload(db, "opportunities", DAY, status="FADED", hide_flash=True)
    assert filtered["summary"] == data["summary"] and not filtered["items"]
    resonance = query.get_strategy_timeline_payload(db, "resonance", DAY)
    assert resonance["items"] == [data["items"][1]]
    row = resonance["items"][0]
    assert row["first_price"] == 10 and row["first_seen_at"] == "09:30" and row["status"] == "ACTIVE"
    assert (row["hit_count"], row["reentry_count"], row["after_trigger_pct"]) == (3, 3, 5)
    assert (row["max_gain_after_pct"], row["max_drawdown_after_pct"]) == (7, -2)
    assert [r["strategy_id"] for r in row["strategy_trail"]] == [SID, OTHER]
    assert [r["first_seen_at"] for r in row["strategy_trail"]] == ["09:30", "10:30"]
    assert query.get_strategy_timeline_payload(db, OTHER, DAY)["items"][0]["first_price"] == 10.5


def test_sector_as_of_filter_sort_and_five_buckets(db):
    rows = []
    for i, at in enumerate(["09:25", "09:30", "10:30", "13:00", "14:30"]):
        sid = SID if i else "r08_weak_to_strong"
        sym = f"60000{i}.SH"
        rows.append(apply_intraday_timeline_tick(
            [], trade_date=DAY, tick_hhmm=at, bars_map={sym: bar(10)},
            limits_map={}, picks_by_sid={sid: [hit(sym)]}, min_bars=1,
        )["rows"][0])
    rows[1].update(peak_price_after=11.5, latest_price=10.3)
    rows[2].update(peak_price_after=11, latest_price=10.9)
    upsert_timeline_rows_db(db, rows)
    db.executemany(
        "INSERT INTO sector_member_map (trade_date, level, sector_code, symbol) VALUES (?, 'CONCEPT', 'abc', ?)",
        [(DAY, A), (DAY, B), (DAY, "600009.SH"), ("2026-12-09", C)],
    )

    def view(**kw):
        return query.get_strategy_timeline_payload(db, "opportunities", DAY, **kw)

    early = view(sort_by="earliest_first")
    assert [r["count"] for r in early["segments"]] == [1] * 5
    assert [r["segment_key"] for r in early["items"]] == [s["key"] for s in early["segments"]]
    assert view()["items"] == early["items"][::-1]
    assert view(sort_by="peak_pct")["items"][0]["symbol"] == A
    assert view(sort_by="after_pct")["items"][0]["symbol"] == B
    scoped = view(sector_code="KPL:abc")
    assert scoped["sector_scope"]["member_count"] == 3
    assert scoped["summary"]["total_count"] == 2 and [r["symbol"] for r in scoped["items"]] == [B, A]


@pytest.mark.parametrize(("day", "at"), [
    ("2026-12-12", "11:00"), ("2026-12-09", "08:40"), ("2026-12-09", "09:19"),
])
def test_default_day_before_open_or_weekend_prefers_latest_quote_then_archive(db, monkeypatch, day, at):
    monkeypatch.setattr(sessions, "now_cn", lambda: cn(at, day))
    quote(db, "2026-12-15", A, 11, 10)
    assert query.get_strategy_timeline_payload(db)["trade_date"] == sessions.closed_through(cn(at, day)).isoformat()
    upsert_timeline_rows_db(db, tick("10:30"))
    result = query.get_strategy_timeline_payload(db)
    assert result["trade_date"] == DAY and result["items"][0]["first_seen_at"] == "10:30"
    quote(db, "2026-12-07", A, 10, 0)
    assert query.get_strategy_timeline_payload(db)["trade_date"] == "2026-12-07"
    assert query.get_strategy_timeline_payload(db, SID, DAY)["trade_date"] == DAY
    quote(db, DAY, A, 10.5, 5)
    assert query.get_strategy_timeline_payload(db)["trade_date"] == DAY


def test_holiday_defaults_to_last_market_day(db, monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: cn("10:30", "2026-10-01"))
    quote(db, "2026-09-30", A, 10, 0)
    assert query.get_strategy_timeline_payload(db)["trade_date"] == "2026-09-30"


def test_today_starts_at_0920_and_postmarket_prefers_settled_redis_over_lagging_db(db, monkeypatch):
    quote(db, "2026-12-07", A, 10, 0)
    monkeypatch.setattr(sessions, "now_cn", lambda: cn("09:20"))
    assert query.get_strategy_timeline_payload(db)["trade_date"] == DAY
    published = tick("14:57", price=10.2)
    upsert_timeline_rows_db(db, published)
    cfg = get_settings()
    # Settle the worker copy while the API's published file still ends at 14:57.
    worker_db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        latest = apply_intraday_timeline_tick(
            published, trade_date=DAY, tick_hhmm="15:01", bars_map={A: bar(10.2), B: bar(10)},
            limits_map={}, picks_by_sid={SID: [hit(A), hit(B)]}, min_bars=1,
        )["rows"]
        upsert_timeline_rows_db(worker_db, latest)
        quote(worker_db, DAY, B, 10.4, 4)
        assert settle_intraday_timeline_outcomes(worker_db, cfg, now_cn=cn("15:02"))["closed"] == 2
    finally:
        worker_db.close()
    monkeypatch.setattr(sessions, "now_cn", lambda: cn("15:15"))
    monkeypatch.setattr(query.live, "_fetch_live_daily_cached", lambda *a, **kw: pytest.fail("after hours"))
    monkeypatch.setattr(query.live, "_fetch_live_limit_pool_cached", lambda *a, **kw: pytest.fail("after hours"))
    for td in (None, DAY):
        result = query.get_strategy_timeline_payload(db, SID, td)
        assert result["trade_date"] == DAY and result["updated_at"] == f"{DAY} 15:02:00"
        assert [r["symbol"] for r in result["items"]] == [B, A]
        row = result["items"][0]
        assert row["first_seen_at"] == "15:01" and row["close_price"] == 10.4
        assert row["after_trigger_pct"] == row["close_after_trigger_pct"] == 4
    get_redis_runtime(cfg).delete_key(KEY)
    assert query.get_strategy_timeline_payload(db)["items"][0]["first_seen_at"] == "14:57"


def test_live_display_reads_only_no_cache_or_archive_writes(db, monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: cn("10:01"))
    cfg = get_settings()
    runtime = get_redis_runtime(cfg)
    upsert_timeline_rows_db(db, tick("09:41", price=10.5))
    save_timeline_rows_redis(cfg, DAY, tick("09:41", price=10))
    runtime.set_json(f"pgc:strategy:live_daily:v2:{DAY}", {"observed_at": f"{DAY}T10:00:59", "bars": {A: bar(11)}})
    runtime.set_json(f"pgc:strategy:live_limit_pool:v2:{DAY}", {"fetched_at": "10:00:59", "limits": {A: SEALED}})
    before = db.snapshot_version
    monkeypatch.setattr(runtime, "set_json", lambda *a, **kw: pytest.fail("wrote cache"))
    monkeypatch.setattr(runtime, "single_flight", lambda *a, **kw: pytest.fail("loaded on cache miss"))
    row = query.get_strategy_timeline_payload(db)["items"][0]
    assert row["status"] == "LIMIT_UP" and row["latest_price"] == 11 and row["latest_pct_chg"] == 10
    assert row["after_trigger_pct"] == row["max_gain_after_pct"] == 10 and row["peak_at"] == "10:01"
    assert runtime.get_json(KEY)[0]["latest_price"] == 10
    for key in [KEY, f"pgc:strategy:live_daily:v2:{DAY}", f"pgc:strategy:live_limit_pool:v2:{DAY}"]:
        runtime.delete_key(key)
    assert query.get_strategy_timeline_payload(db, SID, DAY)["items"][0]["latest_price"] == 10.5
    assert db.snapshot_version == before


def test_http_timeline_arena_integration_and_empty_day(db, public_workspace, monkeypatch):
    db.execute("INSERT INTO screener_daily_snapshot VALUES (?, ?, '样本',10,10,10,10,10,0,10000,2,1)", [DAY, A])
    upsert_timeline_rows_db(db, sample_rows())
    monkeypatch.setattr(query_service, "evaluate_strategy_on_date",
                        lambda b, sid, *a, **kw: [hit()] if sid == SID else [])
    api = create_app()
    api.dependency_overrides[get_db] = lambda: db
    client = TestClient(api)
    url = "/api/v1/strategy/timeline"
    params = {"trade_date": DAY, "strategy_id": SID}
    result = client.get(url, params={"trade_date": "2026-12-07"})
    assert result.status_code == 200
    empty = result.json()
    assert not empty["has_timeline_data"] and not empty["items"]
    assert empty["empty_reason"] == "该交易日早于盘中时间轴启用时间或当日无盘中捕获记录，仅保留收盘选股快照"
    for invalid in [{"trade_date": "2026-02-30"}, {"status": "ANY"}, {"sort_by": "score"}]:
        assert client.get(url, params=invalid).status_code == 422
    data = client.get(url, params={**params, "hide_flash": True}).json()
    assert [r["symbol"] for r in data["items"]] == [B] and data["summary"]["total_count"] == 3
    arena = client.get("/api/v1/strategy/arena", params=params).json()
    assert arena["selected_strategy"]["strategy_id"] == SID
    assert arena["items"][0]["intraday_trace"]["first_seen_at"] == "09:30"
    assert arena["items"][0]["intraday_trace"]["after_trigger_pct"] == 5
    assert [i["symbol"] for i in arena["intraday_faded_items"]] == [B, C]
    assert arena["intraday_timeline_meta"]["total_triggered"] == 3
    def unavailable(*args):
        raise RuntimeError("snapshot unavailable")

    monkeypatch.setattr(query, "load_timeline_rows_db", unavailable)
    fallback = client.get("/api/v1/strategy/arena", params={**params, "refresh": True}).json()
    assert not fallback["intraday_timeline_meta"]["has_data"]
    assert "intraday_trace" not in fallback["items"][0]


def test_arena_reuses_scan_but_reads_fresh_redis_per_request(db, monkeypatch):
    db.execute("INSERT INTO screener_daily_snapshot VALUES (?, ?, '样本',10,10,10,10,10,0,10000,2,1)", [DAY, A])
    monkeypatch.setattr(sessions, "now_cn", lambda: cn("10:01"))
    cfg = get_settings()
    runtime = get_redis_runtime(cfg)
    scanned = []

    def scan(bundle, sid, *args, **kwargs):
        scanned.append(sid)
        return [hit()] if sid == SID else []

    monkeypatch.setattr(query_service, "evaluate_strategy_on_date", scan)

    def read():
        return query_service.get_strategy_arena_payload(db, SID, DAY)["items"][0]

    assert "intraday_trace" not in read()
    save_timeline_rows_redis(cfg, DAY, tick("09:40", price=10))
    assert read()["intraday_trace"]["after_trigger_pct"] == 0
    runtime.set_json(f"pgc:strategy:live_daily:v2:{DAY}", {"observed_at": f"{DAY}T10:00:59", "bars": {A: bar(10.4)}})
    assert read()["intraday_trace"]["after_trigger_pct"] == 4
    assert scanned.count(SID) == 1
    runtime.delete_key(KEY)
    assert "intraday_trace" not in read()


def test_archive_batch_atomicity_and_redis_ttl(db, monkeypatch):
    cfg = get_settings()
    runtime = get_redis_runtime(cfg)
    writes = []
    monkeypatch.setattr(runtime, "set_json", lambda key, rows, ttl_seconds: writes.append((key, ttl_seconds)))
    row = tick("10:11")[0]
    batch = [{**row, "symbol": f"{i:06d}.SZ"} for i in range(2001)]
    save_timeline_rows_redis(cfg, DAY, batch)
    assert writes == [(KEY, 129600)]
    batch[-1]["symbol"] = None
    from duckdb import ConstraintException

    with pytest.raises(ConstraintException):
        upsert_timeline_rows_db(db, batch)
    assert not load_timeline_rows_db(db, DAY)


def test_arena_absent_list_cap_and_priority(db):
    row = tick("10:11", hits=True)[0]
    rows = [{**row, "symbol": f"{i:06d}.SZ", "status": "FADED"} for i in range(65)]
    rows[-1].update(status="LIMIT_UP", first_seen_at="09:51")
    rows[-2].update(first_seen_at="10:12")
    upsert_timeline_rows_db(db, rows)
    arena = query.arena_timeline(db, [], DAY, SID, None, "CONCEPT", None)
    absent = arena["intraday_faded_items"]
    assert len(absent) == 60
    assert absent[0]["status"] == "LIMIT_UP" and absent[1]["first_seen_at"] == "10:12"
    assert arena["intraday_timeline_meta"]["total_triggered"] == 65


@pytest.mark.parametrize("nan_only", [True, False])
def test_whole_market_gap_is_not_a_holiday(db, nan_only):
    upsert_timeline_rows_db(db, tick("10:11", price=10))
    quote(db, DAY, A, 10, 0)
    if nan_only:
        quote(db, "2026-12-09", A, float("nan"), 0, previous=10)
    quote(db, "2026-12-10", A, 11, 10, previous=10)
    assert settle_intraday_timeline_outcomes(db)["t1_closed"] == 0
    assert load_timeline_rows_db(db, DAY)[0]["t1_close_price"] is None


@pytest.mark.parametrize("missing", ["close", "previous"])
def test_missing_and_corrected_distribution_anchors(db, missing):
    upsert_timeline_rows_db(db, tick("15:00", price=10))
    if missing != "close":
        quote(db, DAY, A, 10.5, 5)
    quote(db, "2026-12-09", A, 5.1, 2, previous=0 if missing == "previous" else 5)
    assert settle_intraday_timeline_outcomes(db)["t1_closed"] == 0
    assert load_timeline_rows_db(db, DAY)[0]["t1_after_trigger_pct"] is None
    if missing == "close":
        quote(db, DAY, A, 10.5, 5)
    else:
        db.execute("UPDATE screener_daily_snapshot SET prev_close=5 WHERE trade_date='2026-12-09'")
    for expected, correction in [(7.1, ""), (2, "close=10"), (-49, "prev_close=10")]:
        if correction:
            day = DAY if correction == "close=10" else "2026-12-09"
            db.execute(f"UPDATE screener_daily_snapshot SET {correction} WHERE trade_date=?", [day])
        assert settle_intraday_timeline_outcomes(db)["t1_closed"] == 1
        assert load_timeline_rows_db(db, DAY)[0]["t1_after_trigger_pct"] == expected
        assert settle_intraday_timeline_outcomes(db)["t1_closed"] == 0
