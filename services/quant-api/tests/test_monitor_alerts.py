"""Discovery receipts are private and use the first verifiable close after the decision."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.market.sessions import CN
from app.domains.monitor import discovery_feed
from app.routes.monitor import router
from app.storage.duckdb_client import DuckDBClient, get_db

URL = "/api/v1/monitor/discoveries"


@pytest.fixture
def desk(monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    user = SimpleNamespace(user_id="first", role="user")
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: db

    class Clock(datetime):
        at = datetime(2026, 12, 17, 8, 45, tzinfo=CN)

        @classmethod
        def now(cls, tz=UTC):
            return cls.at.astimezone(tz)

    monkeypatch.setattr(discovery_feed, "datetime", Clock)
    symbols = ["002268.SZ", "688561.SH", "002439.SZ", "300369.SZ"]
    db.executemany(
        "INSERT INTO stock_directory(symbol,code,name) VALUES(?,?,'样本')", [(s, s[:6]) for s in symbols]
    )
    db.executemany(
        """INSERT INTO screener_daily_snapshot
            (trade_date,symbol,name,open,high,low,close,prev_close,amount_yi,vol,pct_chg)
            VALUES(?,?,'样本',10,11,9,10.2,10,3,100,?)""",
        [
            (day, s, change)
            for day, change in [("2026-12-16", -1), ("2026-12-17", 2), ("2026-12-18", 4)]
            for s in symbols
        ],
    )
    db.execute(
        "INSERT INTO stock_fundamental_risk(as_of_date,symbol,is_suspended) VALUES('2026-12-17',?,true)",
        [symbols[3]],
    )
    db.execute("INSERT INTO us_sector_etf_daily(trade_date,symbol,pct_chg) VALUES('2026-12-16','CIBR',3)")
    with TestClient(app) as client:
        yield client, user, Clock, db
    db.close()


@pytest.mark.parametrize("choice", ["follow", "wait"])
def test_overnight_subtheme_recheck_is_dated_and_private(desk, choice):
    client, user, clock, db = desk
    response = client.get(URL)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    line = response.json()["overnight"]["items"][0]
    assert line["sector"] == "SUB:CYBERSEC" and line["kind"] == "overnight"
    action = dict(
        event_id=line["id"],
        receipt=line["receipt"],
        revision=0,
        choice=choice,
        comment="留意开盘后承接" if choice == "follow" else "",
    )
    assert client.post(URL, json=action).json() == {"revision": 1}
    assert client.post(URL, json=action).status_code == 409
    clock.at = clock.at.replace(hour=14)
    assert client.get(URL).json()["archive"][0]["observation"] is None
    clock.at = clock.at.replace(hour=16)
    saved = client.get(URL).json()["archive"][0]
    assert saved["observation"]["day"] == "2026-12-17"
    assert "3/3 只可核对，平均涨幅 +2.00%，红盘占比 100.0%" in saved["observation"]["text"]
    assert not saved["observation"]["confirmed"]  # No directional prediction on an overnight comparison.
    user.user_id = "second"
    assert not client.get(URL).json()["archive"]
    assert db.fetch_scalar("SELECT count(*) FROM user_discovery_decisions") == 1


def test_ignition_receipt_rejects_changed_snapshot_and_keeps_capped_priority(desk):
    client, user, clock, db = desk
    clock.at = clock.at.replace(hour=17)
    db.execute("""INSERT INTO subtheme_daily_pulse
       (trade_date,subtheme_code,stage,rank_today,avg_pct,red_ratio_pct,strategy_cluster_cnt,updated_at,top_members_json)
       VALUES ('2026-12-17','SUB:CYBERSEC','EARLY_IGNITION',1,2,100,3,'2026-12-17 08:00','[{"symbol":"002268.SZ"}]')""")
    db.execute("INSERT INTO user_watchlists(user_id,symbol) VALUES ('first','002268.SZ')")
    line = client.get(URL).json()["items"][0]
    assert line["kind"] == "sector" and line["matched"] == ["002268.SZ"]
    action = dict(event_id=line["id"], receipt=line["receipt"], revision=0, choice="wait")
    db.execute("UPDATE subtheme_daily_pulse SET avg_pct=3")
    assert client.post(URL, json=action).status_code == 409
    assert not client.get(URL).json()["archive"]
    user.user_id = "user-demo-trader"
    assert client.post(URL, json=action).status_code == 403
