"""Exercise both routes with the registered workspace policy and isolated observations."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_optional_user
from app.domains import registry
from app.domains.market import kline_service
from app.domains.market.chan_schemas import ChanOverlayResponse
from app.storage.duckdb_client import get_db
from tests.test_chan_overlay_causal import waves
from tests.test_market_consistency import db as db

ROOT = "/api/v1/market/kline/"


@pytest.fixture
def client(db, monkeypatch):
    app = FastAPI()
    registry.register_domain_routers(app)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_optional_user] = lambda: None
    monkeypatch.setattr(registry, "guest_workspace_enabled", lambda _: True)
    monkeypatch.setattr(
        kline_service, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: False)
    )
    return TestClient(app)


@pytest.mark.parametrize("period", ["day", "week", "month"])
@pytest.mark.parametrize("adjust", ["qfq", "none"])
def test_identical_prices(client, db, monkeypatch, period, adjust):
    rows = [dict(b, vol=100, amount_yi=10, prev_close=b["close"], pct_chg=0) for b in waves()]
    monkeypatch.setattr(kline_service, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: True))
    monkeypatch.setattr(
        kline_service, "_fetch_real_meoz_kline", lambda *a, **kw: {"bars": rows, "is_current": True}
    )
    monkeypatch.setattr(
        kline_service, "fetch_adj_factors", lambda *a, **kw: {rows[0]["iso"]: 1.032, rows[-1]["iso"]: 1.77}
    )
    params = dict(period=period, adjust=adjust, range="all")
    path = ROOT + "600519.SH"
    response = client.get(path + "/chan", params=params)
    assert response.status_code == 200
    assert db.fetch_scalar("SELECT COUNT(*) FROM kline_cache") == 0
    d = ChanOverlayResponse.model_validate(response.json())
    chart = client.get(path, params=params).json()
    assert d.adj_applied == chart["adj_applied"] == (adjust == "qfq")
    assert d.period == chart["period"] == period and d.adjust_mode == chart["adjust_mode"] == adjust
    assert d.strokes and d.pivots and d.bar_count == len(chart["bars"])
    prices = {bar["iso"]: (bar["l"], bar["h"]) for bar in chart["bars"]}
    for s in d.strokes:
        assert s.start_price in prices[s.start_date] and s.end_price in prices[s.end_date]
    for sig in d.signals:
        assert sig.price in prices[sig.anchor_date]
    for p in d.pivots:
        assert {p.zd, p.zg}.issubset({x for pair in prices.values() for x in pair})


def test_auth_validation_no_data(client, monkeypatch):
    path = ROOT + "600519.SH/chan"
    for params in ({"period": "intraday"}, {"adjust": "hfq"}, {"range": "2y"}, {"as_of": "2025-02-30"}):
        assert client.get(path, params=params).status_code == 422
    empty = client.get(path).json()
    assert empty["bar_count"] == 0 and not empty["anchors"] and empty["summary_cn"]
    monkeypatch.setattr(registry, "guest_workspace_enabled", lambda _: False)
    for route in (path, ROOT + "600519.SH"):
        assert client.get(route).status_code == 401
    client.app.dependency_overrides[get_optional_user] = lambda: SimpleNamespace(
        user_id="a", must_change_password=True
    )
    assert client.get(path).status_code == 403
    client.app.dependency_overrides[get_optional_user] = lambda: SimpleNamespace(
        user_id="a", must_change_password=False
    )
    assert client.get(path).status_code == 200


def test_index_and_cutoff(client, db):
    from app.domains.trading_agent.tool_readers_structure import stock_structure

    db.executemany(
        "INSERT INTO kline_cache VALUES ('000001.SH','day',?,?,?,?,?,10,1,NULL,1)",
        [(b["iso"], b["open"], b["high"], b["low"], b["close"]) for b in waves()],
    )
    day = "2025-02-24"
    d = client.get(ROOT + "000001.SH/chan", params={"as_of": day}).json()
    assert d["name"] == "上证指数" and d["latest_trade_date"] == day and not d["adj_applied"]
    assert d["strokes"] and all(s["end_date"] <= day for s in d["strokes"])
    fallback = stock_structure(db, "000001.SH", day)
    assert fallback["trade_date"] == day and fallback["chan"]["anchors"] == d["anchors"]
