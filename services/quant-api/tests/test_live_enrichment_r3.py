"""O4 R3: deterministic holder comparisons and positive-only caches, entirely offline."""

import json
from collections import Counter
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.connectors import meoz_live_enrichment as conn
from app.connectors.meoz_adapter import MeoZAdapter
from app.domains.market import live_enrichment_service as svc
from app.domains.market.live_enrichment_validators import CN_TZ
from app.infra.redis_client import RedisRuntime
from app.routes import market

QA, H, EX = "interactive_qa", "finance_top10_float_holder", "stock_ex_rights"
MINUTE, HOT = "emoindic_minute", "theme_hot_kp"
DAY = "2026-11-13"
BASE = "/api/v1/market"
KEYS = {api: f"pgc:meoz:enrich:v4:{kind}:600519.SH:hist:{DAY}" for api, kind in (
    (QA, "qa"), (H, "top10"), (EX, "exr")
)}
HOLDER = dict(report_date="20260930", announce_date="20261010", rank=1, name="甲", quantity=100, ratio=54.5)


@pytest.fixture
def api(monkeypatch):
    rt = RedisRuntime(redis_url="")
    cfg = Settings(meoz_api_key="offline-r3")
    calls = Counter()
    rows = {
        QA: [dict(qa_id="q", question="提问", question_time="2026-10-10 09:30:00", event_date="20261010")],
        H: [HOLDER.copy()],
        EX: [dict(ex_date="20260626", cash_div_tax=28.02423)],
        MINUTE: [dict(tradedate="20261113", time="09:30:00", trademin="0930", s2=1, s6=3)],
        HOT: [dict(date="20261116", theme_name="航天", theme_symbol="801807k", rank=1)],
    }

    def respond(req):
        name = json.loads(req.content)["apiname"]
        calls[name] += 1
        return httpx.Response(200, json={"code": 200, "data": rows[name]})

    app = FastAPI()
    app.include_router(market.router, prefix="/api/v1")
    app.dependency_overrides[market.get_current_user] = lambda: object()
    app.dependency_overrides[market.get_settings] = lambda: cfg
    app.dependency_overrides[market.get_db] = lambda: None
    monkeypatch.setattr(svc.sessions, "now_cn", lambda: datetime(2026, 11, 16, 10, tzinfo=CN_TZ))
    monkeypatch.setattr(conn, "get_redis_runtime", lambda _: rt)
    monkeypatch.setattr(svc, "get_redis_runtime", lambda _: rt)
    with httpx.Client(transport=httpx.MockTransport(respond)) as wire, TestClient(app) as client:
        adapter = MeoZAdapter(settings=cfg, http_client=wire)
        monkeypatch.setattr(conn, "get_meoz_adapter", lambda _: adapter)

        def get(path, **params):
            response = client.get(BASE + path, params=params)
            assert response.status_code == 200
            return response.json()

        def stock():
            return get("/enrichment/600519.SH", as_of=DAY)

        def holders(records):
            rt.delete_key(KEYS[H])
            rows[H] = records
            before = calls[H]
            first = stock()["top10_holders"]
            assert stock()["top10_holders"] == first and calls[H] == before + 1
            return first

        yield SimpleNamespace(rt=rt, rows=rows, calls=calls, get=get, stock=stock, holders=holders)


@pytest.mark.parametrize(("size", "total"), [(2, 59.06), (10, 67.74)])
def test_duplicate_holder_does_not_consume_a_rank(api, size, total):
    # 600519.SH 20260930, original quantity/ratio pairs in rank order, names anonymized.
    values = [
        (681282935, 54.50), (56996777, 4.56), (55263682, 4.42), (27849688, 2.23), (5128691, 0.41),
        (4928377, 0.39), (4073882, 0.33), (4028852, 0.32), (3727997, 0.30), (3487220, 0.28),
    ]
    rows = [dict(HOLDER, rank=i, name=f"机构{i}", quantity=q, ratio=r, announce_date="20261031")
            for i, (q, r) in enumerate(values[:size], 1)]
    result = api.holders([rows[0], *rows])
    assert [r["rank"] for r in result["items"]] == list(range(1, size + 1))
    assert result["total_ratio_pct"] == total


def test_prior_conflict_never_flips_direction_or_proves_new_entry(api):
    prior = [dict(HOLDER, report_date="20260630", quantity=q) for q in (50, 150)]
    rest = [dict(prior[0], name=f"乙{i}", rank=i, ratio=1) for i in range(2, 11)]
    latest = [HOLDER, dict(HOLDER, name="丙", rank=2, ratio=4.56)]
    result = api.holders(latest + prior + rest)
    assert result == api.holders(latest + prior[::-1] + rest)
    assert [(r["change_label"], r["change_shares"]) for r in result["items"]] == [(None, None)] * 2
    complete = api.holders(latest + [prior[0]] * 2 + rest)
    assert [r["change_label"] for r in complete["items"]] == ["增持", "新进"]


@pytest.mark.parametrize("other", [
    {"quantity": 150}, {"ratio": 24}, {"name": "乙"}, {"rank": 2, "quantity": 50}, {"nature": "流通A股"},
])
def test_current_conflicts_have_no_arbitrary_totals_or_changes(api, other):
    first = dict(HOLDER, reason="增持", change_shares=50)
    rows = [first, {**first, **other}, dict(HOLDER, report_date="20260630", quantity=50)]
    result = api.holders(rows)
    assert api.holders(rows[::-1]) == result
    items = result["items"]
    assert result["total_ratio_pct"] is None
    assert items and len({(r["rank"], r["holder_name"]) for r in items}) == len(items)
    assert all(r["change_shares"] is None and r["change_label"] is None for r in items)
    if "quantity" in other:
        assert items[0]["hold_shares"] is None


def test_corrupted_holder_cache_uses_same_comparison_rules(api):
    api.stock()
    cached = api.rt.get_json(KEYS[H])
    row = cached["rows"][0]
    cached["rows"] += [row.copy(), dict(row, hold_shares=150)]
    api.rt.set_json(KEYS[H], cached, ttl_seconds=60)
    result = api.stock()["top10_holders"]
    assert api.calls[H] == 1 and len(result["items"]) == 1
    assert result["total_ratio_pct"] is None and result["items"][0]["hold_shares"] is None


@pytest.mark.parametrize(("up", "down", "score"), [(1, 3, 100), (1, None, 100), (0, 0, 100), (1, 3, None)])
def test_semantically_invalid_minute_refetches_once(api, up, down, score):
    key = "pgc:meoz:emomin:v4:20261113"

    def minutes():
        return api.get("/emotion-minute", trade_date=DAY)["points"]

    healthy = minutes()
    point = api.rt.get_json(key)[0]
    assert healthy[0]["score"] == 25.0
    bad = dict(point, time="09:31:00", trademin="0931", up_count=up, down_count=down, score=score)
    api.rt.set_json(key, [point, bad], ttl_seconds=60)
    api.calls.clear()
    assert minutes() == healthy and api.calls[MINUTE] == 1
    assert minutes() == healthy and api.calls[MINUTE] == 1
    for pair in [(0, 0), (1, None), (2, 1)]:
        api.rt.delete_key(key)
        api.rows[MINUTE][0].update(s2=pair[0], s6=pair[1])
        before = api.calls[MINUTE]
        assert minutes()[0]["score"] == (66.67 if pair == (2, 1) else None)
        minutes()
        assert api.calls[MINUTE] == before + 1


def test_invalid_history_is_not_cached_and_recovers_independently(api):
    api.rows[QA][0]["event_date"] = api.rows[H][0]["announce_date"] = "20261010bad"
    body = api.stock()
    assert not body["interactive_qa"]["items"] and not body["top10_holders"]["items"]
    assert body["ex_rights"]["items"] and api.rt.get_json(KEYS[EX])
    assert api.rt.get_json(KEYS[QA]) is None and api.rt.get_json(KEYS[H]) is None
    api.rows[QA][0]["event_date"] = api.rows[H][0]["announce_date"] = "20261010"
    api.calls.clear()
    recovered = api.stock()
    assert recovered["qa_status"] == recovered["holders_status"] == "ok"
    assert api.calls == {QA: 1, H: 1} and all(api.rt.get_json(k) for k in KEYS.values())
    assert api.stock() == recovered and api.calls == {QA: 1, H: 1}


@pytest.mark.parametrize(("kind", "patch"), [
    (QA, {"event_date_invalid": True}), (QA, {"event_date": "not-a-date"}),
    (QA, {"question_time": "2026-02-30 09:00:00"}), (H, {"disclosure_invalid": True}),
    (H, {"announce_date": "20261010bad"}), (H, {"report_date": "20260931"}),
    (EX, {"ann_date_invalid": True}), (EX, {"ann_date": "20261010bad"}),
    (EX, {"ann_date": "20261010", "notice_date": "20261011"}),
    (QA, {"symbol": "000001.SZ"}), (H, {"ts_code": "000001.SZ"}), (EX, {"code": "000001"}),
])
def test_corrupt_history_hit_reloads_only_damaged_section(api, kind, patch):
    expected = api.stock()
    cached = api.rt.get_json(KEYS[kind])
    cached["rows" if kind == H else "raw_items"][0].update(patch)
    api.rt.set_json(KEYS[kind], cached, ttl_seconds=60)
    api.calls.clear()
    assert api.stock() == expected and api.calls == {kind: 1}
    assert api.stock() == expected and api.calls == {kind: 1}


def test_legal_future_disclosures_are_hidden_on_hit_but_never_seed_empty_cache(api):
    api.stock()
    for kind, field in [(QA, "event_date"), (H, "announce_date"), (EX, "ann_date")]:
        cached = api.rt.get_json(KEYS[kind])
        cached["rows" if kind == H else "raw_items"][0][field] = "2026-11-16"
        api.rt.set_json(KEYS[kind], cached, ttl_seconds=60)
        api.rows[kind][0][field] = "20261116"
    api.calls.clear()
    hidden = api.stock()
    assert not api.calls
    assert [hidden[k] for k in ("qa_status", "holders_status", "ex_rights_status")] == [
        "empty", "historical_unavailable", "empty",
    ]
    for key in KEYS.values():
        api.rt.delete_key(key)
    assert api.stock() == hidden and api.calls == {QA: 1, H: 1, EX: 1}
    assert all(api.rt.get_json(key) is None for key in KEYS.values())


def test_bad_board_date_cannot_lock_out_corrected_board(api):
    key = "pgc:meoz:enrich:v4:theme_hot_kp:live:2026-11-16"
    api.rows[HOT][0]["date"] = "20261116bad"
    api.get("/themes/hot-live")
    assert api.rt.get_json(key) is None
    api.rows[HOT][0]["date"] = "20261116"
    expected = api.get("/themes/hot-live")
    assert expected["data_date"] == "2026-11-16"
    cached = api.rt.get_json(key)
    cached["items"][0]["board_date"] = "20261116bad"
    api.rt.set_json(key, cached, ttl_seconds=60)
    api.calls.clear()
    assert api.get("/themes/hot-live") == expected and api.calls[HOT] == 1
    assert api.get("/themes/hot-live") == expected and api.calls[HOT] == 1
