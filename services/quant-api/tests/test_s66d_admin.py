"""Check the actual router, authentication, read projections and day admission."""

from datetime import datetime

from app.domains.market import sessions
from app.domains.review.panoramic import focus_ai_store as store
from tests.test_unified_trading_intel_agent import _make_user
from tests.test_unified_trading_intel_agent import client as client
from tests.test_unified_trading_intel_agent import isolated_db as isolated_db


def test_admin_queue_and_progress(client, isolated_db, monkeypatch):
    db = isolated_db
    day = "2026-12-14"
    path = "/api/v1/review/focus-watchlist/ai-judge"
    body = dict(trade_date=day, client_request_id="test-id")
    db.execute(
        """INSERT OR IGNORE INTO screener_daily_snapshot
            (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
            VALUES (?, '600001.SH','样本',10,10,10,10,10,0)""",
        [day],
    )

    def headers(role):
        token = _make_user(db, "focus_" + role, role=role)[1]
        return {"Authorization": "Bearer " + token}

    admin, trader = headers("admin"), headers("trader")
    assert client.post(path, json=body, headers=trader).status_code == 403
    assert client.get(path + "/none", headers=trader).status_code == 403
    assert client.get(path + "/none", headers=admin).status_code == 404
    for changes in (
        dict(kind="AUTO"),
        dict(client_request_id="AUTO:x"),
        dict(trade_date="2026-12-13"),
        dict(trade_date="2026-02-30"),
        dict(trade_date="2099-01-01"),
    ):
        assert client.post(path, json=body | changes, headers=admin).status_code == 422
    clock = sessions.now_cn
    for h in (17, 18):
        monkeypatch.setattr(sessions, "now_cn", lambda h=h: datetime(2026, 12, 14, h, 0, tzinfo=sessions.CN))
        assert client.post(path, json=body, headers=admin).status_code == 409
    monkeypatch.setattr(sessions, "now_cn", clock)
    res = client.post(path, json=body, headers=admin)
    assert res.status_code == 202
    rid = res.json()["run_id"]
    assert client.post(path, json=body, headers=admin).json()["run_id"] == rid
    result = client.get(path + "/" + rid, headers=admin).json()
    assert result["kind"] == "REPLAY" and result["offline_only"] and "input_digest" not in result
    assert not store.published(db, day)
    public = "/api/v1/review/hotmoney-panoramic"
    res = client.get(public, params=dict(trade_date=day, view_as_of=day + "T17:30:00+08:00"))
    assert res.status_code == 200 and res.json()["focus_watchlist"]["ai_judge"]["status"] == "UNARCHIVED"
    assert client.get(public, params=dict(trade_date=day, view_as_of=day + "T17:30:00")).status_code == 422
