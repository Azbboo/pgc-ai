"""O4 R2: exercise the registered HTTP handlers, pooled adapter and actual in-memory cache offline."""

from __future__ import annotations

import inspect
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.connectors import meoz_live_enrichment as conn
from app.connectors.meoz_adapter import MeoZAdapter
from app.domains.market import live_enrichment_cache as cache
from app.domains.market import live_enrichment_service as svc
from app.domains.market.live_enrichment_validators import CN_TZ, DISCLOSURE_DATE_FIELDS
from app.infra.redis_client import RedisRuntime
from app.routes import market

QA, HOLDERS, EX = "interactive_qa", "finance_top10_float_holder", "stock_ex_rights"
HOT, MINUTE = "theme_hot_kp", "emoindic_minute"
DAY, SYM = "2026-11-13", "600519.SH"
POINT = {"tradedate": "20261113", "time": "09:30:00", "trademin": "0930", "s2": 1, "s6": 3}
QUESTION = {"qa_id": "q", "question": "提问", "question_time": "2026-11-12 09:00:00", "revision_no": 2}
HOLDER = {"report_date": "20260930", "announce_date": "20261031", "name": "集团", "rank": 1, "quantity": 681282935, "ratio": 54.5}
DIVIDEND = {"ex_date": "20260626", "cash_div_tax": 28.02423}
BOARD = {"theme_name": "航天", "theme_symbol": "801807k", "date": "20261116", "updated_at": "2026-11-16 09:59:00"}


@pytest.fixture
def api(monkeypatch):
    rt = RedisRuntime(redis_url="")
    cfg = Settings(meoz_api_key="offline-r2")
    calls = Counter()
    rows = {QA: [QUESTION], HOLDERS: [HOLDER], EX: [DIVIDEND], MINUTE: [POINT], HOT: [BOARD]}

    def respond(req):
        name = json.loads(req.content)["apiname"]
        calls[name] += 1
        return httpx.Response(200, json={"code": 200, "data": rows[name]})

    app = FastAPI()
    app.include_router(market.router)
    app.dependency_overrides[market.get_current_user] = lambda: object()
    app.dependency_overrides[market.get_settings] = lambda: cfg
    app.dependency_overrides[market.get_db] = lambda: None
    monkeypatch.setattr(svc.sessions, "now_cn", lambda: datetime(2026, 11, 16, 10, tzinfo=CN_TZ))
    monkeypatch.setattr(conn, "get_redis_runtime", lambda _: rt)
    monkeypatch.setattr(svc, "get_redis_runtime", lambda _: rt)
    with httpx.Client(transport=httpx.MockTransport(respond)) as wire, TestClient(app, raise_server_exceptions=False) as client:
        adapter = MeoZAdapter(settings=cfg, http_client=wire)
        monkeypatch.setattr(conn, "get_meoz_adapter", lambda _: adapter)

        def stock(**params):
            res = client.get("/market/enrichment/" + SYM, params=params)
            assert res.status_code == 200
            return res.json()

        def minutes():
            res = client.get("/market/emotion-minute", params={"trade_date": DAY})
            assert res.status_code == 200
            return res.json()["points"]

        yield SimpleNamespace(rows=rows, rt=rt, cfg=cfg, calls=calls, stock=stock, minutes=minutes)


def test_unproven_reply_cannot_win_limit_or_reappear_from_cache(api):
    api.rows[QA] = [
        dict(QUESTION, answer=" ", answer_time="2026-11-16 09:30:00", event_date="20261112"),
        dict(QUESTION, qa_id="public", answer="已公开", answer_time="2026-11-13 11:00:00"),
        dict(QUESTION, qa_id="alias", answer="不可见", pub_time="2026-11-13 10:00:00"),
        dict(QUESTION, qa_id="ambiguous", answer="", answer_time="2026-11-12 10:00:00", version_ambiguous=True),
    ]
    assert api.stock(as_of=DAY, qa_limit=1)["interactive_qa"]["items"][0]["qa_id"] == "public"
    key = f"pgc:meoz:enrich:{cache.CACHE_VER}:qa:{SYM}:hist:{DAY}"
    hit = api.rt.get_json(key)
    for item in hit["raw_items"]:
        if item["qa_id"] == "q":
            item.update(answer="", answer_time="2026-11-16 09:30:00", published_at="2026-11-16 09:30:00", revision_no=3)
    api.rt.set_json(key, hit, ttl_seconds=60)
    again = api.stock(as_of=DAY)["interactive_qa"]["items"]
    assert api.calls[QA] == 1
    assert {it["qa_id"] for it in again} == {"public", "q", "alias"}
    for it in again[1:]:
        assert it["published_at"] == QUESTION["question_time"]
        assert (it["answer"], it["answer_time"], it["revision_no"]) == ("", None, None)


def test_invalid_realtime_and_last_millisecond(api):
    api.rows[QA] = [
        dict(QUESTION, answer="坏", answer_time="9999-12-31T23:59:59Z"),
        dict(QUESTION, qa_id="good", answer="最后一秒", answer_time="2026-11-13T15:59:59.999Z"),
        dict(QUESTION, qa_id="older", answer="较早", answer_time="2026-11-13T23:59:59.001+08:00"),
    ]
    history = api.stock(as_of=DAY, qa_limit=1)["interactive_qa"]["items"]
    live = api.stock()["interactive_qa"]["items"]
    assert ([r["qa_id"] for r in live], history[0]["answer"]) == (["good", "older"], "最后一秒")


@pytest.mark.parametrize("offset", ["+08:99", "+08:60", "+14:01", "+1500"])
def test_reject_invalid_offsets_in_all_sections(api, offset):
    stamp = "2026-11-14T00:30:00" + offset
    api.rows[QA] = [dict(QUESTION, answer="坏", answer_time=stamp)]
    api.rows[HOLDERS] = [dict(HOLDER, declareDate=stamp)]
    api.rows[EX] = [dict(DIVIDEND, ann_date=stamp)]
    body = api.stock(as_of=DAY)
    assert not any(body[k]["items"] for k in ["interactive_qa", "top10_holders", "ex_rights"])


def test_disclosure_veto_including_mutated_cache(api):
    api.rows[EX] = [
        DIVIDEND, dict(DIVIDEND, ann_date="20261116"),
        dict(DIVIDEND, ann_date="20261110", pub_date="20261111"),
        dict(DIVIDEND, ann_date=""), dict(DIVIDEND, declareDate=None),
    ]
    assert len(api.stock(as_of=DAY)["ex_rights"]["items"]) == 1
    key = f"pgc:meoz:enrich:{cache.CACHE_VER}:exr:{SYM}:hist:{DAY}"
    payload = api.rt.get_json(key)
    original = payload["raw_items"][0]
    payload["raw_items"] = [{**original, field: "20261116"} for field in DISCLOSURE_DATE_FIELDS]
    api.rt.set_json(key, payload, ttl_seconds=60)
    assert api.stock(as_of=DAY)["ex_rights"]["items"] == []
    assert api.calls[EX] == 1


def test_wrong_date_and_clock_never_enter_cache(api):
    api.rows[MINUTE] = [dict(POINT, **bad) for bad in (
        {"time": "2026-11-16T01:30:00Z"}, {"time": "09:30:01"}, {"time": "09:30"},
        {"time": "2026-11-13T01:30:00.0000001Z"}, {"time": "2026-11-13T10:30:00+08:60"},
        {"trademin": "1501"}, {"trademin": None}, {"time": None}, {"time": "15:01:00", "trademin": "1501"},
    )]
    assert api.minutes() == []
    assert api.rt.get_json("pgc:meoz:emomin:v4:20261113") is None
    assert api.minutes() == [] and api.calls[MINUTE] == 2


def test_distinct_lunch_endpoints_and_v4_cache(api):
    api.rt.set_json("pgc:meoz:emomin:v3:20261113", [{"time": "10:00:00", "score": 0}], ttl_seconds=60)
    api.rows[MINUTE] = [
        dict(POINT, time="13:00:00", trademin="1300"),
        dict(POINT, time="2026-11-13T03:30:00Z", trademin="1130"),
    ]
    points = api.minutes()
    assert [p["time"] for p in points] == ["11:30:00", "13:00:00"]
    assert api.minutes() == points and api.calls[MINUTE] == 1
    assert [p["trademin"] for p in api.rt.get_json("pgc:meoz:emomin:v4:20261113")] == ["1130", "1300"]
    assert cache.CACHE_VER == "v4"


@pytest.mark.parametrize("bad", [
    {"time": None}, {"score": 199}, {"score": None}, {"score": 10**400}, {"up_count": 10**400},
    {"trademin": "1501"}, {"time": "2026-11-16T01:30:00Z"}, {"emotion_temp": -1},
])
def test_dirty_cache_refetches_exactly_once(api, bad):
    key = f"pgc:meoz:emomin:{cache.CACHE_VER}:20261113"
    row = {
        "time": "09:30:00", "trademin": "0930", "tradedate": "20261113", "score": 40,
        "up_count": None, "down_count": None, "zt_count": None, "dt_count": None, **bad,
    }
    if row["time"] is None:
        del row["time"]
    other = {**row, "time": "09:31:00", "trademin": "0931", "score": 50, "up_count": 1}
    api.rt.set_json(key, [row, other], ttl_seconds=60)
    points = api.minutes()
    assert api.calls[MINUTE] == 1 and len(points) == 1 and points[0]["score"] == 25
    assert api.minutes() == points and api.calls[MINUTE] == 1


def test_negative_counts_do_not_fabricate_extremes(api):
    api.rows[MINUTE] = [dict(POINT, s6=-1, u5=1.1, d3=-2)]
    pt = api.minutes()[0]
    assert pt["up_count"] == 1 and all(pt[k] is None for k in ("down_count", "zt_count", "dt_count", "score"))


def test_invalid_numeric_values_and_verified_units(api):
    api.rows[HOLDERS] = [HOLDER, dict(HOLDER, name="越界", rank=90), dict(HOLDER, rank=2, name="异常", ratio=-1, quantity=-5)]
    body = api.stock()
    first, *others = body["top10_holders"]["items"]
    assert (first["hold_shares"], first["hold_ratio_pct"]) == (681282935, 54.5)
    assert body["ex_rights"]["items"][0]["cash_div_per_10"] == 280.2423
    assert [(x["rank"], x["hold_ratio_pct"], x["hold_shares"]) for x in others] == [(2, None, None)]


def test_huge_json_integers_do_not_break_aggregate(api):
    api.rows[QA] = [dict(QUESTION, answer="公开", answer_time="2026-11-12 16:00:00", revision_no=10**400)]
    api.rows[HOLDERS] = [dict(HOLDER, quantity=10**400)]
    body = api.stock()
    assert body["interactive_qa"]["items"][0]["revision_no"] is None
    assert body["top10_holders"]["items"][0]["hold_shares"] is None
    assert body["ex_rights"]["items"] and api.calls == {QA: 1, HOLDERS: 1, EX: 1}


@pytest.mark.parametrize(("attr", "status"), [
    ("fetch_interactive_qa", "qa_status"), ("fetch_top10_float_holders", "holders_status"),
    ("fetch_stock_ex_rights", "ex_rights_status"),
])
def test_normalizer_failure_is_isolated(api, monkeypatch, attr, status):
    monkeypatch.setattr(conn, attr, Mock(side_effect=OverflowError))
    result = api.stock()
    assert result[status] == "unavailable"
    assert all(result[s] == "ok" for s in {"qa_status", "holders_status", "ex_rights_status"} - {status})


@pytest.mark.parametrize(("rank", "name"), [(9, "旧9"), (9, "旧10"), (10, "旧9")])
def test_duplicate_previous_holders_are_not_complete(api, rank, name):
    def prev(i, n):
        return dict(HOLDER, report_date="20260630", rank=i, name=n)

    api.rows[HOLDERS] = [HOLDER, *[prev(i, f"旧{i}") for i in range(1, 10)], prev(rank, name)]
    holder = api.stock()["top10_holders"]["items"][0]
    assert holder["change_label"] is None and holder["change_shares"] is None


def test_conflicting_symbol_aliases_rejected(api):
    for name in (QA, HOLDERS, EX):
        api.rows[name] = [dict(api.rows[name][0], symbol=SYM, ts_code="000001.SZ", code="600519")]
    result = api.stock()
    assert all(result[s] == "unavailable" for s in ("qa_status", "holders_status", "ex_rights_status"))


def test_mixed_board_days_and_namespaces(api):
    class Db:
        def __init__(self):
            self.days = []

        def fetchall_dicts(self, sql, params):
            day = params[0]
            self.days.append(tuple(params))
            if "sector_universe_daily" in sql:
                assert "level = 'CONCEPT'" in sql
                return [{"sector_code": "KPL:801807k", "sector_name": "航天", "avg_pct": float(day[-2:])}]
            return [{"theme_code": "801807K", "symbol": "600118.SH", "stock_name": "领涨"}]

    db = Db()
    api.rows[HOT] = [dict(BOARD, date=None)]
    result = svc.get_theme_hot_live(db=db, settings=api.cfg)
    missing = result.data_date, list(db.days), result.items[0].lead_stock_symbol
    db.days.clear()
    api.rows[HOT] = [BOARD, dict(BOARD, date="20261113"), dict(BOARD, theme_symbol="802222k"),
                     dict(BOARD, theme_symbol="OTHER:801807k"), dict(BOARD, date=None)]
    api.rt.delete_key(f"pgc:meoz:enrich:{cache.CACHE_VER}:theme_hot_kp:live:2026-11-16")
    result = svc.get_theme_hot_live(db=db, settings=api.cfg)
    assert (missing, [x.pct_chg for x in result.items]) == ((None, [], None), [16, 13, None, None, None])
    assert all(x.lead_stock_symbol is None for x in result.items[2:]) and result.note
    assert Counter(db.days) == Counter([(day,) * size for day in (DAY, "2026-11-16") for size in (1, 3)])


def test_interleaved_envelope_is_never_shared(monkeypatch):
    cfg = Settings(meoz_api_key="offline-r2")

    def respond(req):
        if json.loads(req.content)["apiname"] == QA:
            first.set()
            assert second.wait(5)
            return httpx.Response(200, json={"code": 200, "data": None})
        second.set()
        assert done.wait(5)
        return httpx.Response(200, json={"code": 200, "data": {"records": [BOARD], "is_stale": True}})

    checks = []
    in_flight = []
    with httpx.Client(transport=httpx.MockTransport(respond)) as client, ThreadPoolExecutor(2) as pool:
        shared = MeoZAdapter(settings=cfg, http_client=client)
        monkeypatch.setattr(conn, "get_meoz_adapter", lambda _: shared)
        original = inspect.getattr_static(shared, "_parse_rows")
        for _ in range(4):
            first, second, done = Event(), Event(), Event()
            a = pool.submit(conn.fetch_interactive_qa, SYM, settings=cfg)
            assert first.wait(5)
            b = pool.submit(conn.fetch_theme_hot_kp, settings=cfg)
            assert second.wait(5)
            in_flight.append(inspect.getattr_static(shared, "_parse_rows") is original)
            assert a.result(timeout=5)["status"] == "unavailable"
            done.set()
            result = b.result(timeout=5)
            parser = inspect.getattr_static(shared, "_parse_rows")
            checks.append((result["is_stale"], parser is original, parser.__closure__ is None))
    assert checks == [(True, True, True)] * 4 and all(in_flight)


def test_http_circuit_breaker_without_mutating_parser(monkeypatch):
    cfg = Settings(meoz_api_key="offline-r2")
    calls = []

    def unauthorized(req):
        calls.append(inspect.getattr_static(adapter, "_parse_rows") is MeoZAdapter._parse_rows)
        return httpx.Response(401)

    with httpx.Client(transport=httpx.MockTransport(unauthorized)) as client:
        adapter = MeoZAdapter(settings=cfg, http_client=client)
        monkeypatch.setattr(conn, "get_meoz_adapter", lambda _: adapter)
        assert conn.fetch_interactive_qa(SYM, settings=cfg)["status"] == "unavailable"
        assert conn.fetch_theme_hot_kp(settings=cfg)["status"] == "unavailable"
        assert adapter._circuit_open_401 and calls == [True]


def test_point_validation_failure_is_local(api, monkeypatch):
    monkeypatch.setattr(market, "fetch_minute_emotion_curve_live", lambda *_a, **_kw: [
        {"trademin": "0930"}, {"time": "09:31:00", "score": 50}
    ])
    points = api.minutes()
    assert len(points) == 1 and points[0]["time"] == "09:31:00"
