"""PGC-S34 warm reads, historical fences and B09 connected review regressions."""

import threading
from datetime import datetime
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.market import sessions
from app.domains.market.emotion_cycle import reading
from app.domains.overview import service as overview
from app.domains.review.panoramic import service as review
from app.domains.review.panoramic.evidence import connected_day, reconcile_connected_days
from app.domains.sector import radar_service as radar
from app.infra import cache_warmup
from app.infra import snapshot_cache as cache
from app.infra.oltp_store import OLTP_TABLES, PUBLIC_CACHE_OLTP_TABLES, DualLayerStorageClient
from app.infra.redis_client import get_redis_runtime
from app.routes import deduction
from app.routes import overview as overview_routes
from app.storage.duckdb_client import DuckDBClient, get_db

DAY, PRIOR = "2026-12-15", "2026-12-14"


@pytest.fixture
def db(monkeypatch):
    cache.clear_snapshot_caches()
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 12, 15, 17, tzinfo=sessions.CN))
    monkeypatch.setattr(cache, "is_ashare_intraday_session", lambda: False)
    monkeypatch.setattr(overview, "is_ashare_intraday_session", lambda: False)
    data = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield data
    data.close()
    cache.clear_snapshot_caches()


def seed_board(db):
    for day, n in ((PRIOR, 2), (DAY, 3)):
        db.executemany(
            """INSERT INTO screener_daily_snapshot
               (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
               VALUES (?,?,'样本',10,11,9,10,10,?,100,?)""",
            [(day, f"600{i:03d}.SH", i // 5 + 1, i + 1) for i in range(n * 5)],
        )
        db.executemany(
            """INSERT INTO sector_member_map (trade_date,level,sector_code,sector_name,symbol)
               VALUES (?,'CONCEPT',?,?,?)""",
            [(day, f"test{i // 5}", f"方向{i // 5}", f"600{i:03d}.SH") for i in range(n * 5)],
        )


def warm(db, monkeypatch):
    for path in (
        "app.domains.sector.history_service.get_mainlines_compare_payload",
        "app.domains.strategy.performance.get_strategy_performance_payload",
        "app.domains.strategy.query_service.get_strategy_arena_payload",
    ):
        monkeypatch.setattr(path, lambda *a, **kw: None)
    with cache.fresh_reads():
        cache_warmup._warm(db, Settings(), threading.Event())


def test_warm_board_shared_across_pages_but_fenced_by_history(db, monkeypatch):
    seed_board(db)
    load = Mock(wraps=radar._load_sector_inputs_from_db)
    rank = Mock(wraps=radar.rank_history)
    monkeypatch.setattr(radar, "_load_sector_inputs_from_db", load)
    monkeypatch.setattr(radar, "rank_history", rank)

    def failed_pulse(*args, **kwargs):
        raise RuntimeError("upstream unavailable")

    monkeypatch.setattr(overview, "get_rolling_market_pulse", failed_pulse)
    warm(db, monkeypatch)
    assert load.call_count == rank.call_count == 1
    board = radar.get_dual_engine_sector_board
    current = board(db, level="CONCEPT", sort_by="resonance", limit=20, include_members=True, as_of=DAY)
    assert current["trade_date"] == DAY
    assert set(current["membership"]) == {"test0", "test1", "test2"}
    default = board(db, limit=40, include_members=False)
    assert "membership" not in default and default["sectors"] == current["sectors"]
    assert board(db, as_of="2026-12-16") == default
    assert board(db, trade_date=DAY) == default
    assert not board(db, trade_date=DAY, as_of=PRIOR)["sectors"]
    assert not board(db, trade_date="2026-12-16")["sectors"]
    first = next(row for row in current["sectors"] if row["sector_code"] == "test0")
    code = first["sector_code"]
    current["membership"][code].clear()
    first["sparkline"].append(999)
    current["focus_top5"][0]["sector_name"] = "污染"
    assert board(db) == default
    page = board(db, track="all", q="KPL:" + code, stage_filter=first["lifecycle_stage"], include_members=True)
    assert page["discovery_counts"]["all"] == 1 and len(page["membership"][code]) == 5
    assert page["sectors"][0]["history_count"] == 2
    assert board(db, track="all", q="test2")["sectors"][0]["history_count"] == 1
    second = board(db, sort_by="amount", track="all", limit=1, offset=1, include_members=True)
    assert second["has_more"] and list(second["membership"]) == ["test1"]
    assert second["discovery_counts"]["all"] == 3
    assert not board(db, track="short")["sectors"]
    assert not board(db, stage_filter="excluded")["sectors"]
    assert load.call_count == rank.call_count == 1
    past = board(db, as_of=PRIOR, include_members=True)
    assert past["trade_date"] == PRIOR and set(past["membership"]) == {"test0", "test1"}
    assert board(db, trade_date=PRIOR, include_members=True) == past
    assert board(db, as_of=DAY) == default
    assert load.call_count == rank.call_count == 2
    assert load.call_args.kwargs["end_trade_date"] == PRIOR


def test_warm_panoramic_resolves_default_once_and_isolates_mode_and_date(db, monkeypatch):
    seed_board(db)
    build = Mock(side_effect=lambda _, day, cfg, metadata: {"trade_date": day, "nested": []})
    monkeypatch.setattr(review, "_build_panoramic", build)
    local = Mock(side_effect=lambda db, day, metadata: build(db, day, None, metadata))
    monkeypatch.setattr(review, "_build_offline_panoramic", local)
    warm(db, monkeypatch)
    assert build.call_count == 1 and build.call_args.args[1] == DAY
    read = review.get_hotmoney_panoramic_review
    read(db, trade_date=DAY)["nested"].append("changed")
    assert read(db, trade_date=DAY + "T15:00:00") == read(db) == {"trade_date": DAY, "nested": []}
    assert build.call_count == 1
    assert read(db, trade_date=PRIOR)["trade_date"] == PRIOR
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: True)
    assert read(db)["trade_date"] == DAY and build.call_count == 3
    assert local.call_count == 2 and build.call_args.args[2] is not None


def test_rolling_warms_120_days_and_invalidates_redis_on_same_date_revision(db, monkeypatch):
    seed_board(db)
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: True)
    monkeypatch.setattr(review, "_build_panoramic", lambda *args: {})
    runtime = get_redis_runtime()
    redis = Mock(wraps=runtime.single_flight)
    monkeypatch.setattr(runtime, "single_flight", redis)
    history = Mock(return_value=[{"iso": DAY, "shClose": 3600}])
    monkeypatch.setattr(overview, "get_real_index_history", history)
    warm(db, monkeypatch)
    assert history.call_count == 1 and history.call_args.kwargs["days"] == 120
    assert redis.call_args.kwargs["ttl_seconds"] == 3600
    read = overview.get_rolling_market_pulse
    read(db, Settings(), days=120)[0].missingFields.clear()
    assert "amtYi" in read(db, Settings(), days=120)[0].missingFields
    assert redis.call_count == history.call_count == 1
    db.execute("INSERT INTO market_emotion_daily (trade_date, emotion_stage, stage_label, emotion_score) "
               "VALUES (?, 'ice', '冰点', 18)", [DAY])
    assert read(db, Settings(), days=120)[0].temp == 18
    key = redis.call_args.args[0]
    assert f":120:{DAY}:{DAY}:" in key
    db.execute("UPDATE market_emotion_daily SET emotion_score=19 WHERE trade_date=?", [DAY])
    assert read(db, Settings(), days=120)[0].temp == 19
    assert redis.call_args.args[0] != key
    monkeypatch.setattr(overview, "is_ashare_intraday_session", lambda: True)
    monkeypatch.setattr(cache, "is_ashare_intraday_session", lambda: True)
    read(db, Settings(), days=120)
    assert history.call_count == 4 and redis.call_args.kwargs["ttl_seconds"] == 60
    read(db, Settings(), days=20)
    assert history.call_count == 5


RAW = {
    "tradedate": "20261215", "s2": 800, "s6": 4100, "s10": 25, "u5": 40, "d3": 32, "l17": 3,
    "am": 13500e8, "am_diff": None, "mf_main": -23e8, "owfd_0925_count": 2, "owfd_0925": 4e8,
    "l21": 22, "u12": 12, "fp108": 32, "l2up_rate": 30, "deep_retrace_count": 3,
}


class Feed:
    def query(self, name, *, params, **kwargs):
        if name == "emoindic_daily":
            if "recentdays" in params:
                return [{"tradedate": "20261216", "am": 99e8}, RAW, {"tradedate": "20261214", "am": 14991.4e8}]
            return [RAW]
        if name == "limit_pool" and params["type"] != "ub":
            return [
                {"symbol": "600001.SH", "name": "华新精科", "type": "u", "limit_times": 5},
                {"symbol": "600002.SH", "name": "ST样本", "type": "u", "limit_times": 9},
                {"symbol": "600003.SH", "name": "开板", "type": "u", "is_break": True, "limit_times": 8},
                {"symbol": "600004.SH", "name": "跌停", "type": "d", "limit_times": 7},
            ]
        return []

    def close(self):
        pass


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: True)
    monkeypatch.setattr(review, "get_meoz_adapter", lambda cfg: Feed())
    monkeypatch.setattr(review, "_load_hotmoney_seat_dict", lambda cfg: [])
    monkeypatch.setattr(review, "_fetch_theme_window_10d", lambda **kw: {})
    monkeypatch.setattr(overview, "get_real_index_history", lambda *a, **kw: [{"iso": DAY, "shClose": 3600}])
    app = FastAPI()
    app.dependency_overrides[get_db] = lambda: db
    app.include_router(overview_routes.router)
    app.include_router(deduction.router)
    with TestClient(app) as api:
        yield api


def test_archived_header_matches_rolling_while_retaining_connected_evidence(db, client):
    db.execute("""INSERT INTO market_emotion_daily
        (trade_date, zt_cnt, dt_cnt, max_board, emotion_stage, stage_label, emotion_score, market_amount_yi,
         broken_cnt, break_rate, promotion_rate, deep_retrace_cnt)
        VALUES (?, 41, 31, 5, 'ice', '冰点', 18, 13606.4, 10, 19.6, 24, 0)""", [DAY])
    db.execute("""INSERT INTO limit_pool_history (trade_date,symbol,name,limit_times)
        VALUES (?, '600001.SH', '华新精科', 5)""", [DAY])
    runtime = get_redis_runtime()
    runtime.set_json(f"pgc:review:panoramic:v4:{db.snapshot_version}:{DAY}", {"trade_date": DAY})
    review_data = client.get("/review/hotmoney-panoramic", params={"trade_date": DAY}).json()
    pulse, = client.get("/overview/rolling20d?days=120").json()
    fingerprint = review.review_metadata(db, DAY).fingerprint
    from app.domains.review.panoramic.focus_ai_store import RULES

    key = f"pgc:review:panoramic:v6:{DAY}:online:latest:latest:public:{RULES}:{fingerprint}:{db.snapshot_version}:NO_RUN:"
    assert runtime.get_json(key)["trade_date"] == DAY
    assert runtime.get_json(key.replace(":public:", ":internal:")) is None
    assert runtime.get_json(f"pgc:review:panoramic:v5:{db.snapshot_version}:{fingerprint}:{DAY}") is None
    header = review_data["emotion_header"]
    pm = header["pulse_metrics"]
    assert header["temperature"] == pulse["temp"] == 18
    assert header["stage_label"] == pulse["regime"] == "冰点"
    assert pm["zt_count"] == pulse["zt"] == 41
    assert pm["dt_count"] == pulse["dt"] == 31
    assert pm["max_board"] == pulse["ceil"] == 5
    assert pm["turnover_yi"] == pulse["amtYi"] == 13606.4
    assert pm["turnover_diff_yi"] == -1385
    assert (pm["break_count"], pm["break_rate_pct"], pm["l2_up_rate"], pm["big_noodle_count"]) == (10, 19.6, 24, 0)
    assert (pm["up_count"], pm["down_count"], pm["flat_count"]) == (800, 4100, 25)
    assert (pm["one_word_count"], pm["one_word_yi"], pm["main_net_yi"], pm["l1_to_2_rate"]) == (2, 4, -23, 22)
    assert "当日归档" in pm["coverage_note"]
    assert [row["iso"] for row in header["cycle_15d"]] == [PRIOR, DAY]
    assert header["cycle_15d"][-1]["temp"] == 18


@pytest.mark.parametrize("overview_first", [True, False])
def test_intraday_height_precedes_classification_without_archive(client, monkeypatch, overview_first):
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 12, 15, 10, tzinfo=sessions.CN))
    monkeypatch.setattr(cache, "is_ashare_intraday_session", lambda: True)
    monkeypatch.setattr(overview, "is_ashare_intraday_session", lambda: True)
    load = Mock(wraps=review._load_session_evidence)
    monkeypatch.setattr(review, "_load_session_evidence", load)
    if overview_first:
        client.get("/overview/rolling20d?days=120").raise_for_status()
    data = client.get("/review/hotmoney-panoramic", params={"trade_date": DAY}).json()
    header = data["emotion_header"]
    pm = header["pulse_metrics"]
    dragon = data["mainline_and_height"]["height_battle"]["space_dragons"][0]
    assert pm["max_board"] == dragon["boards"] == header["cycle_15d"][-1]["max_board"] == 5
    assert header["temperature"] == reading(connected_day(DAY, {**RAW, "l17": 5}), {})[0]
    assert header["temperature"] != reading(connected_day(DAY, RAW), {})[0]
    assert (pm["zt_count"], pm["dt_count"], pm["turnover_diff_yi"]) == (40, 32, -1491.4)
    assert "按可用样本计算" in pm["coverage_note"]
    pulse, = client.get("/overview/rolling20d?days=120").json()
    assert load.call_count == 1
    assert (pulse["temp"], pulse["regime"]) == (header["temperature"], header["stage_label"])
    assert (pulse["zt"], pulse["dt"], pulse["ceil"], pulse["amtYi"]) == (40, 32, 5, 13500)


def test_reconcile_preserves_observed_zero_rejects_invalid_amount_and_skips_unverified_dates():
    days = [
        {"iso": "2026-12-11", "turnover_yi": 80, "zt_count": 40},
        {"iso": PRIOR, "turnover_yi": 90, "turnover_diff_yi": 0},
        {"iso": DAY, "turnover_yi": 100, "max_board": 6, "zt_count": 40},
    ]
    archive = [
        {"iso": PRIOR, "turnover_yi": 91.2, "published": ("ice", 10), "zt_count": 0},
        {"iso": DAY, "turnover_yi": 200, "zt_count": 12},
    ]
    first, second, third = reconcile_connected_days(days[::-1], archive, target=DAY, sealed_max_board=5)
    assert first == days[0] and second["zt_count"] == second["turnover_diff_yi"] == 0
    assert third["turnover_diff_yi"] == 8.8 and third["max_board"] == 6 and third["zt_count"] == 40
    assert days[1]["turnover_yi"] == 90 and "turnover_diff_yi" not in days[2]
    for invalid in (0, -1, None, float("nan"), float("inf")):
        days[1] = {"iso": PRIOR, "turnover_yi": invalid, "turnover_diff_yi": None}
        checked = reconcile_connected_days(days, [], target=DAY, sealed_max_board=0)
        assert all(d.get("turnover_diff_yi") is None for d in checked)


def test_warmup_targets_screener_default_opportunities_view(db, monkeypatch):
    seen = []
    for path in (
        "app.domains.overview.service.get_rolling_market_pulse",
        "app.domains.sector.radar_service.get_dual_engine_sector_board",
        "app.domains.sector.history_service.get_mainlines_compare_payload",
        "app.services.hotmoney_review_service.get_hotmoney_panoramic_review",
        "app.domains.strategy.performance.get_strategy_performance_payload",
    ):
        monkeypatch.setattr(path, lambda *a, **kw: None)
    monkeypatch.setattr(
        "app.domains.strategy.query_service.get_strategy_arena_payload",
        lambda _db, **kw: seen.append(kw.get("strategy_id")),
    )
    with cache.fresh_reads():
        cache_warmup._warm(db, Settings(), threading.Event())
    assert seen == ["opportunities"]


def test_personal_oltp_writes_preserve_public_snapshot_cache(db):
    assert PUBLIC_CACHE_OLTP_TABLES <= OLTP_TABLES
    olap = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH, read_only=True)
    dual = DualLayerStorageClient(olap, db)
    calls = []

    def load():
        calls.append(dual.snapshot_version)
        return {"ok": len(calls)}

    try:
        assert cache.snapshot_cache(dual, "pub", ("k",), load) == {"ok": 1}
        before = dual.snapshot_version
        dual.execute(
            "INSERT INTO login_events (event_id, username, outcome) VALUES ('e1', 'u1', 'SUCCESS')"
        )
        with dual.oltp_transaction() as tx:
            tx.execute(
                "INSERT INTO user_watchlists (user_id, symbol) VALUES ('u1', '600519.SH')"
            )
            tx.execute(
                "INSERT INTO audit_logs (log_id, category, action, actor_user_id) VALUES ('a1', 'auth', 'login', 'u1')"
            )
        assert dual.snapshot_version == before
        assert cache.snapshot_cache(dual, "pub", ("k",), load) == {"ok": 1}
        assert len(calls) == 1

        dual.execute("UPDATE lhb_seat_aliases SET is_active = FALSE")
        assert dual.snapshot_version != before
        assert cache.snapshot_cache(dual, "pub", ("k",), load) == {"ok": 2}
        assert len(calls) == 2
    finally:
        olap.close()
