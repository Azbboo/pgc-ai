"""O4 R1 0-ImportError regression suite covering Codex R0 findings P0-01..P0-04 and P1-01..P1-10, P1-13."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, create_access_token, hash_password, issue_refresh_token
from app.config import DEFAULT_SCHEMA_PATH, Settings, get_settings
from app.connectors import meoz_live_enrichment as conn_mod
from app.connectors.meoz_adapter import MeoZAdapter
from app.domains.admin.settings_store import KEY_ALLOW_GUEST_WORKSPACE, set_setting
from app.domains.market import live_enrichment_service as svc_mod
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty

_CN = ZoneInfo("Asia/Shanghai")


@pytest.fixture(scope="module")
def _mod_env(tmp_path_factory: pytest.TempPathFactory):
    reset_redis_runtime(None)
    db = DuckDBClient(tmp_path_factory.mktemp("o4_r1") / "o4_r1.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_redis_runtime(None)
    reset_db_singleton(None)
    db.close()


@pytest.fixture()
def env(_mod_env):
    reset_redis_runtime(None)
    return _mod_env


def _headers(db: DuckDBClient, username: str = "o4_r1_user") -> dict[str, str]:
    uid = f"u-{username}"
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute("DELETE FROM users WHERE user_id = ? OR username = ?", [uid, username])
    db.execute(
        "INSERT INTO users (user_id, username, display_name, password_hash, role, status, token_version, must_change_password, created_at) "
        "VALUES (?, ?, ?, ?, 'trader', 'active', 1, FALSE, ?)",
        [uid, username, "R1Trader", hash_password("O4R1Pass123!"), now],
    )
    sid = str(uuid.uuid4())
    cfg = get_settings()
    issue_refresh_token(db, uid, cfg, session_id=sid, token_version=1, device_label="R1Test")
    tok = create_access_token(
        AuthUser(user_id=uid, username=username, display_name="R1Trader", role="trader"),
        cfg,
        token_version=1,
        session_id=sid,
    )
    return {"Authorization": f"Bearer {tok}"}


@pytest.mark.parametrize("public_on", [False, True])
def test_p0_01_all_three_routes_require_auth_both_workspace_modes(
    monkeypatch: pytest.MonkeyPatch, env, public_on: bool
) -> None:
    client, db = env
    set_setting(db, KEY_ALLOW_GUEST_WORKSPACE, public_on)
    called = {"n": 0}
    monkeypatch.setattr(conn_mod, "fetch_minute_emotion_curve_live", lambda *_a, **_k: (called.__setitem__("n", called["n"] + 1) or []))
    try:
        assert client.get("/api/v1/market/enrichment/600519.SH").status_code == 401
        assert client.get("/api/v1/market/themes/hot-live").status_code == 401
        assert client.get("/api/v1/market/emotion-minute").status_code == 401
        assert client.get("/api/v1/market/emotion-minute", params={"trade_date": "2026-11-13"}).status_code == 401
        assert called["n"] == 0
    finally:
        set_setting(db, KEY_ALLOW_GUEST_WORKSPACE, False)


def test_p0_02_historical_qa_never_backfills_answer_and_drops_ambiguous_revision(
    monkeypatch: pytest.MonkeyPatch, env
) -> None:
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(svc_mod, "get_redis_runtime", lambda _cfg=None: rt)
    monkeypatch.setattr(svc_mod.sessions, "now_cn", lambda: datetime(2026, 12, 28, 10, 0, tzinfo=_CN))

    class _FakeAdapter:
        def query(self, apiname: str, **_kw: Any) -> list[dict[str, Any]]:
            if apiname != "interactive_qa":
                return []
            return [
                {
                    "symbol": "600519.SH", "qa_id": "qa-unproven-ans",
                    "question": "11月12日提问", "question_time": "2026-11-12 10:00:00",
                    "answer": "11月16日才公开的答案", "answer_time": None, "event_date": None,
                    "revision_no": 1, "version_ambiguous": False,
                },
                {
                    "symbol": "600519.SH", "qa_id": "qa-ambiguous",
                    "question": "歧义版本提问", "question_time": "2026-11-12 09:30:00",
                    "answer": "歧义答案", "answer_time": "2026-11-12 16:00:00", "event_date": "20261112",
                    "revision_no": 2, "version_ambiguous": True,
                },
            ]

        def close(self) -> None:
            return None

    cfg = Settings(meoz_api_key="test-r1-key")  # type: ignore[arg-type]
    monkeypatch.setattr(conn_mod, "get_meoz_adapter", lambda _cfg=None: _FakeAdapter())
    res = svc_mod.get_stock_live_enrichment("600519.SH", as_of="2026-11-13", settings=cfg)
    assert all(it.qa_id != "qa-ambiguous" for it in res.interactive_qa.items)
    for it in res.interactive_qa.items:
        assert "11月16日才公开的答案" not in it.answer
        if it.qa_id == "qa-unproven-ans":
            assert it.answer == "" and it.answer_time is None


def test_p0_03_shanghai_day_boundary_and_multi_field_disclosure(
    monkeypatch: pytest.MonkeyPatch, env
) -> None:
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(svc_mod, "get_redis_runtime", lambda _cfg=None: rt)
    monkeypatch.setattr(svc_mod.sessions, "now_cn", lambda: datetime(2026, 12, 28, 10, 0, tzinfo=_CN))

    class _FakeAdapter:
        def query(self, apiname: str, **_kw: Any) -> list[dict[str, Any]]:
            if apiname == "interactive_qa":
                return [{
                    "symbol": "600519.SH", "qa_id": "utc-cross-day", "question": "跨境时间测试",
                    "question_time": "2026-10-10T10:00:00+08:00", "answer": "次日上海答案",
                    "answer_time": "2026-10-10T16:00:01Z", "event_date": "2026-10-10T16:00:01Z",
                }]
            if apiname == "finance_top10_float_holder":
                return [
                    {"symbol": "600519", "report_date": "20260930", "announce_date": "20261110", "declareDate": "20261116", "rank": 1, "name": "冲突披露机构", "ratio": 5.5},
                    {"symbol": "600519", "report_date": "20260930", "announce_date": "20261010bad", "rank": 2, "name": "脏日期机构", "ratio": 3.2},
                ]
            if apiname == "stock_ex_rights":
                return [{"symbol": "600519", "market": "SH", "ex_date": "2026-10-10T16:00:01Z", "cash_div_tax": 1.0}]
            return []

        def close(self) -> None:
            return None

    cfg = Settings(meoz_api_key="test-r1-key")  # type: ignore[arg-type]
    monkeypatch.setattr(conn_mod, "get_meoz_adapter", lambda _cfg=None: _FakeAdapter())

    res_10 = svc_mod.get_stock_live_enrichment("600519.SH", as_of="2026-10-10", settings=cfg)
    assert res_10.ex_rights.items == []
    assert all("次日上海答案" not in it.answer for it in res_10.interactive_qa.items)

    res_1113 = svc_mod.get_stock_live_enrichment("600519.SH", as_of="2026-11-13", settings=cfg)
    assert res_1113.holders_status == "historical_unavailable"
    assert res_1113.top10_holders.items == []


def test_p0_04_emotion_minute_rejects_mismatched_tradedate_and_skips_cache(
    monkeypatch: pytest.MonkeyPatch, env
) -> None:
    client, db = env
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(conn_mod, "get_redis_runtime", lambda _cfg=None: rt)

    class _WrongDayAdapter:
        def query(self, *_a: Any, **_kw: Any) -> list[dict[str, Any]]:
            return [{"tradedate": "20261116", "trademin": "0930", "time": "09:30:00", "s2": 2000, "s6": 1000, "u5": 30, "d3": 2}]

        def close(self) -> None:
            return None

    cfg = Settings(meoz_api_key="test-r1-key")  # type: ignore[arg-type]
    monkeypatch.setattr(conn_mod, "get_meoz_adapter", lambda _cfg=None: _WrongDayAdapter())
    assert conn_mod.fetch_minute_emotion_curve_live("2026-11-13", settings=cfg) == []
    assert rt.get_json("pgc:meoz:emomin:v4:20261113") is None
    assert rt.get_json("pgc:meoz:emomin:v2:20261113") is None

    r = client.get("/api/v1/market/emotion-minute", params={"trade_date": "2026-11-13"}, headers=_headers(db))
    assert r.status_code == 200 and r.json()["count"] == 0


def test_p1_01_strict_symbol_and_blank_date_validation(monkeypatch: pytest.MonkeyPatch, env) -> None:
    client, db = env
    hdrs = _headers(db)
    monkeypatch.setattr(conn_mod, "fetch_interactive_qa", lambda *_a, **_k: {"status": "ok", "items": [], "raw_items": []})
    monkeypatch.setattr(conn_mod, "fetch_top10_float_holders", lambda *_a, **_k: {"status": "ok", "rows": []})
    monkeypatch.setattr(conn_mod, "fetch_stock_ex_rights", lambda *_a, **_k: {"status": "ok", "items": [], "raw_items": []})

    assert client.get("/api/v1/market/enrichment/880001.BJ", headers=hdrs).status_code == 200
    for bad in ("900901.SH", "600519.sh", "Sh600519", "600519", "NVDA"):
        assert client.get(f"/api/v1/market/enrichment/{bad}", headers=hdrs).status_code == 422, bad
    for blank_or_bad in ("", "   ", "0001-01-01", "10000-01-01", "9999-12-31"):
        assert client.get("/api/v1/market/enrichment/600519.SH", params={"as_of": blank_or_bad}, headers=hdrs).status_code == 422
        assert client.get("/api/v1/market/themes/hot-live", params={"as_of": blank_or_bad}, headers=hdrs).status_code == 422
        assert client.get("/api/v1/market/emotion-minute", params={"trade_date": blank_or_bad}, headers=hdrs).status_code == 422


def test_p1_02_qa_tz_sorting_and_overflow_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(svc_mod, "get_redis_runtime", lambda _cfg=None: rt)
    monkeypatch.setattr(svc_mod.sessions, "now_cn", lambda: datetime(2026, 12, 28, 10, 0, tzinfo=_CN))
    monkeypatch.setattr(conn_mod, "fetch_top10_float_holders", lambda *_a, **_k: {"status": "ok", "rows": []})
    monkeypatch.setattr(conn_mod, "fetch_stock_ex_rights", lambda *_a, **_k: {"status": "ok", "items": [], "raw_items": []})
    monkeypatch.setattr(
        conn_mod,
        "fetch_interactive_qa",
        lambda *_a, **_k: {
            "status": "ok",
            "items": [],
            "raw_items": [
                {"qa_id": "earlier-cn", "question": "早", "answer": "早答", "answer_time": "2026-11-10T23:30:00+08:00"},
                {"qa_id": "later-utc", "question": "晚", "answer": "晚答", "answer_time": "2026-11-10T15:59:59Z"},
                {"qa_id": "overflow", "question": "溢", "answer": "溢答", "answer_time": "9999-12-31T23:59:59Z"},
            ],
        },
    )
    live = svc_mod.get_stock_live_enrichment("600519.SH", qa_limit=1)
    assert [it.qa_id for it in live.interactive_qa.items] == ["later-utc"]
    hist = svc_mod.get_stock_live_enrichment("600519.SH", as_of="2026-11-11", qa_limit=5)
    assert all(it.qa_id != "overflow" for it in hist.interactive_qa.items)


def test_p1_03_holder_null_prev_qty_not_labeled_new_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(svc_mod, "get_redis_runtime", lambda _cfg=None: rt)
    monkeypatch.setattr(conn_mod, "fetch_interactive_qa", lambda *_a, **_k: {"status": "ok", "items": [], "raw_items": []})
    monkeypatch.setattr(conn_mod, "fetch_stock_ex_rights", lambda *_a, **_k: {"status": "ok", "items": [], "raw_items": []})
    monkeypatch.setattr(
        conn_mod,
        "fetch_top10_float_holders",
        lambda *_a, **_k: {
            "status": "ok",
            "rows": [
                {"report_date": "2026-06-30", "announce_date": "2026-08-20", "rank": 1, "holder_name": "老牌社保组合", "hold_shares": None, "hold_ratio_pct": 2.0},
                {"report_date": "2026-09-30", "announce_date": "2026-10-25", "rank": 1, "holder_name": "老牌社保组合", "hold_shares": 100000.0, "hold_ratio_pct": 2.5},
            ],
        },
    )
    h = svc_mod.get_stock_live_enrichment("600519.SH").top10_holders.items[0]
    assert h.change_label is None and h.change_shares is None


def test_p1_04_symbol_mismatch_rejected_and_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(svc_mod, "get_redis_runtime", lambda _cfg=None: rt)

    class _WrongSymAdapter:
        def query(self, apiname: str, **_kw: Any) -> list[dict[str, Any]]:
            if apiname == "interactive_qa":
                return [{"symbol": "000001.SZ", "qa_id": "1", "question": "q", "answer": "a", "answer_time": "2026-12-20 10:00:00"}]
            if apiname == "finance_top10_float_holder":
                return [{"symbol": "000001.SZ", "report_date": "20260930", "announce_date": "20261025", "rank": 1, "name": "错股股东"}]
            if apiname == "stock_ex_rights":
                return [{"symbol": "000001", "market": "SZ", "ex_date": "20260620", "cash_div_tax": 1.0}]
            return []

        def close(self) -> None:
            return None

    cfg = Settings(meoz_api_key="test-r1-key")  # type: ignore[arg-type]
    monkeypatch.setattr(conn_mod, "get_meoz_adapter", lambda _cfg=None: _WrongSymAdapter())
    res = svc_mod.get_stock_live_enrichment("600519.SH", settings=cfg)
    assert res.qa_status == "unavailable" and res.holders_status == "unavailable" and res.ex_rights_status == "unavailable"


def test_p1_05_cache_capacity_and_shanghai_midnight_rollover(monkeypatch: pytest.MonkeyPatch) -> None:
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(svc_mod, "get_redis_runtime", lambda _cfg=None: rt)
    clock = {"now": datetime(2026, 12, 27, 23, 59, 45, tzinfo=_CN)}
    monkeypatch.setattr(svc_mod.sessions, "now_cn", lambda: clock["now"])
    calls = {"hot": 0}

    def _hot(limit: int = 20, **_kw: Any) -> dict[str, Any]:
        calls["hot"] += 1
        day = clock["now"].date().isoformat()
        items = [{"rank": i, "theme_symbol": f"80{i}k", "theme_name": f"题材{i}", "board_date": day, "updated_at": f"{day} 10:00:00"} for i in range(1, 51)]
        return {"status": "ok", "items": items[: max(limit, 50)], "updated_at": f"{day} 10:00:00", "is_stale": False}

    monkeypatch.setattr(conn_mod, "fetch_theme_hot_kp", _hot)
    assert len(svc_mod.get_theme_hot_live(limit=16).items) == 16
    assert len(svc_mod.get_theme_hot_live(limit=50).items) == 50
    assert calls["hot"] == 1

    clock["now"] = datetime(2026, 12, 28, 0, 0, 15, tzinfo=_CN)
    r_next = svc_mod.get_theme_hot_live(limit=10)
    assert calls["hot"] == 2 and r_next.data_date == "2026-12-28"


def test_p1_06_data_null_not_cached_and_recovers(monkeypatch: pytest.MonkeyPatch) -> None:
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(svc_mod, "get_redis_runtime", lambda _cfg=None: rt)
    phase = {"n": 0}

    def _handler(_req: httpx.Request) -> httpx.Response:
        phase["n"] += 1
        if phase["n"] == 1:
            return httpx.Response(200, json={"code": 200, "message": "ok", "data": None})
        return httpx.Response(
            200,
            json={
                "code": 200,
                "message": "success",
                "data": {"fields": ["symbol", "report_date", "announce_date", "rank", "name", "ratio"], "items": [["600519", "20260930", "20261025", 1, "恢复机构", 8.8]]},
            },
        )

    cfg = Settings(meoz_api_key="test-r1-key")  # type: ignore[arg-type]
    monkeypatch.setattr(conn_mod, "get_meoz_adapter", lambda c=None: MeoZAdapter(settings=c or cfg, http_client=httpx.Client(transport=httpx.MockTransport(_handler))))
    monkeypatch.setattr(conn_mod, "fetch_interactive_qa", lambda *_a, **_k: {"status": "ok", "items": [], "raw_items": []})
    monkeypatch.setattr(conn_mod, "fetch_stock_ex_rights", lambda *_a, **_k: {"status": "ok", "items": [], "raw_items": []})

    assert svc_mod.get_stock_live_enrichment("600519.SH", settings=cfg).holders_status == "unavailable"
    second = svc_mod.get_stock_live_enrichment("600519.SH", settings=cfg)
    assert second.holders_status == "ok" and second.top10_holders.items[0].holder_name == "恢复机构"


def test_p1_07_corrupt_redis_cache_does_not_500(monkeypatch: pytest.MonkeyPatch) -> None:
    rt = RedisRuntime(redis_url="")
    now_cn = datetime(2026, 12, 28, 10, 30, tzinfo=_CN)
    monkeypatch.setattr(svc_mod, "get_redis_runtime", lambda _cfg=None: rt)
    monkeypatch.setattr(conn_mod, "get_redis_runtime", lambda _cfg=None: rt)
    monkeypatch.setattr(svc_mod.sessions, "now_cn", lambda: now_cn)

    rt.set_json("pgc:meoz:enrich:v4:top10:600519.SH:live:2026-12-28", {"status": "ok", "rows": [{"rank": "N/A", "holder_name": "坏"}]}, ttl_seconds=60)
    rt.set_json("pgc:meoz:enrich:v4:theme_hot_kp:live:2026-12-28", {"status": "ok", "items": [{}]}, ttl_seconds=60)
    rt.set_json("pgc:meoz:emomin:v4:20261228", ["bad"], ttl_seconds=60)

    monkeypatch.setattr(conn_mod, "fetch_interactive_qa", lambda *_a, **_k: {"status": "ok", "items": [], "raw_items": []})
    monkeypatch.setattr(conn_mod, "fetch_top10_float_holders", lambda *_a, **_k: {"status": "ok", "rows": [{"rank": 1, "holder_name": "正常股东", "report_date": "2026-09-30", "announce_date": "2026-10-25"}]})
    monkeypatch.setattr(conn_mod, "fetch_stock_ex_rights", lambda *_a, **_k: {"status": "ok", "items": [], "raw_items": []})
    monkeypatch.setattr(conn_mod, "fetch_theme_hot_kp", lambda **_k: {"status": "ok", "items": [{"rank": 1, "theme_symbol": "801k", "theme_name": "正常题材", "board_date": "2026-12-28"}], "updated_at": "2026-12-28 10:25:00", "is_stale": False})

    assert svc_mod.get_stock_live_enrichment("600519.SH").top10_holders.items[0].holder_name == "正常股东"
    assert svc_mod.get_theme_hot_live().items[0].theme_name == "正常题材"

    adapter = Mock()
    adapter.query.return_value = [{"tradedate": "20261228", "trademin": "0930", "time": "09:30:00", "s2": 1, "s6": 1}]
    monkeypatch.setattr(conn_mod, "get_meoz_adapter", lambda _: adapter)
    points = conn_mod.fetch_minute_emotion_curve_live("2026-12-28", settings=Settings(meoz_api_key="offline-r1"))
    assert len(points) == 1 and points[0]["score"] == 50
    adapter.query.assert_called_once()


def test_p1_08_and_p1_09_strict_fetchall_dicts_enrichment_and_staleness(monkeypatch: pytest.MonkeyPatch) -> None:
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(svc_mod, "get_redis_runtime", lambda _cfg=None: rt)
    monkeypatch.setattr(svc_mod.sessions, "now_cn", lambda: datetime(2026, 12, 28, 10, 30, 1, tzinfo=_CN))

    def _handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "code": 200, "message": "success",
                "data": {
                    "fields": ["date", "rank", "theme_symbol", "theme_name", "updated_at"],
                    "items": [["20261228", 1, "801807k", "商业航天", "2026-12-28 10:00:00"]],
                    "updated_at": "2026-12-28 10:00:00", "is_stale": True,
                },
            },
        )

    cfg = Settings(meoz_api_key="test-r1-key")  # type: ignore[arg-type]
    monkeypatch.setattr(conn_mod, "get_meoz_adapter", lambda c=None: MeoZAdapter(settings=c or cfg, http_client=httpx.Client(transport=httpx.MockTransport(_handler))))

    class _StrictDb:
        def __init__(self) -> None:
            self.calls = 0

        def fetchall_dicts(self, sql: str, params: Any = None) -> list[dict[str, Any]]:
            self.calls += 1
            if "sector_universe_daily" in sql:
                assert params == ["2026-12-28"]
                return [{"sector_code": "801807k", "sector_name": "商业航天", "avg_pct": 4.35, "resonance_score": 88.6}]
            if "theme_kpl_members" in sql:
                return [{"theme_code": "801807k", "symbol": "600118.SH", "stock_name": "中国卫星", "pct_chg": 9.98, "amount_yi": 28.5}]
            return []

    strict_db = _StrictDb()
    res = svc_mod.get_theme_hot_live(db=strict_db, settings=cfg)  # type: ignore[arg-type]
    assert strict_db.calls == 2 and res.is_stale is True and res.data_date == "2026-12-28" and res.age_seconds == 1801
    it = res.items[0]
    assert it.pct_chg == 4.35 and it.heat_score == 88.6 and it.lead_stock_symbol == "600118.SH" and it.lead_stock_name == "中国卫星" and it.lead_stock_pct == 9.98


def test_p1_10_and_p1_13_null_preservation_and_ex_rights_precision(monkeypatch: pytest.MonkeyPatch) -> None:
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(conn_mod, "get_redis_runtime", lambda _cfg=None: rt)

    class _NullEmotionAndExAdapter:
        def query(self, apiname: str, **_kw: Any) -> list[dict[str, Any]]:
            if apiname == "emoindic_minute":
                return [
                    {"tradedate": "20261113", "trademin": "0930", "time": "09:30:00", "s2": None, "s6": None, "u5": None, "d3": None},
                    {"tradedate": "20261113", "trademin": "0931", "time": "09:31:00", "s2": 2000, "s6": None, "u5": 10, "d3": 0},
                    {"tradedate": "20261113", "trademin": "0932", "time": "09:32:00", "s2": 0, "s6": 0, "u5": 0, "d3": 0},
                ]
            if apiname == "stock_ex_rights":
                return [{"symbol": "600519", "market": "SH", "ex_date": "20260620", "cash_div_tax": 0.12345}]
            return []

        def close(self) -> None:
            return None

    cfg = Settings(meoz_api_key="test-r1-key")  # type: ignore[arg-type]
    monkeypatch.setattr(conn_mod, "get_meoz_adapter", lambda _cfg=None: _NullEmotionAndExAdapter())

    pts = conn_mod.fetch_minute_emotion_curve_live("2026-11-13", settings=cfg)
    assert len(pts) == 2
    assert pts[0]["time"] == "09:31:00" and pts[0]["score"] is None and pts[0]["down_count"] is None
    assert pts[1]["up_count"] == 0 and pts[1]["down_count"] == 0 and pts[1]["score"] is None

    ex = conn_mod.fetch_stock_ex_rights("600519.SH", settings=cfg)
    assert ex["items"][0]["cash_div_per_10"] == 1.2345 and ex["items"][0]["plan_summary"] == "每10股派1.2345元"
