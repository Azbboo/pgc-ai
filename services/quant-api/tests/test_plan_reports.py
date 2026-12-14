import pytest

from app.domains.research import queue
from app.routes.personal_trades import router
from tests.test_plan_versions import TERMS, change
from tests.test_research_jobs import STOCK, A, authorize, proposal
from tests.test_research_jobs import desk as desk


@pytest.mark.parametrize("provider", ["personal", "rules"])
def test_report_can_only_inform_an_explicit_version_of_same_stock(desk, provider):
    db, _, c, user = desk
    c.app.include_router(router)
    db.execute(
        "INSERT INTO stock_directory(symbol,code,name) VALUES(?,?,'样本'),('600411.SH','600411','乙')",
        [STOCK, STOCK[:6]],
    )
    authorize(c, proposal(provider))
    assert queue.run_once(db)
    base = "/user/plans/reports?symbol=" + STOCK
    snap = {"key": A, "revision": 1}
    reply = c.get(base)
    assert "no-store" in reply.headers["cache-control"]
    source = reply.json()[0]
    assert source["key"] == A and source["day"] == "2025-06-06" and source["revision"] == 1
    assert source["kind"] == ("model" if provider == "personal" else "rules")
    if provider == "personal":
        assert source["conclusion"] == "待核验" and source["caution"] == "动能减弱"
    assert "未形成明确反证" not in source["caution"]
    assert source == c.get(base + "&revision=1&key=" + A).json()[0]
    assert c.get(base + "&key=" + A).status_code == 422
    assert c.get(base.replace(STOCK, "600411.SH")).json() == []
    assert change(c, report=snap, terms={**TERMS, "symbol": "600411.SH"}).status_code == 409
    assert change(c, report={**snap, "conclusion": "替换原文"}).status_code == 422
    assert change(c, report=snap, confirmed=False).status_code == 400
    assert c.get("/user/plans").json() == []
    assert change(c, report=snap).status_code == 200
    assert change(c, "check", 1, scenario=1, results=["no"]).status_code == 200
    checked = c.get("/user/plans").json()[0]["book"]
    assert checked["report"] == source
    assert checked["terms"]["goal"] == TERMS["goal"]
    assert not db.fetch_scalar("SELECT count(*) FROM user_trade_journal")
    assert not db.fetch_scalar("SELECT count(*) FROM monitor_rules")
    user.user_id = "bravo"
    assert c.get(base).json() == []
    assert change(c, report=snap).status_code == 404
    assert not c.get("/user/plans").json()


def test_do_not_attribute_a_group_report_to_an_individual_stock(desk):
    db, _, c, _ = desk
    c.app.include_router(router)
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES('600411.SH','600411','乙')")
    task = proposal()
    task["scope"]["symbols"].append("600411.SH")
    authorize(c, task)
    assert queue.run_once(db)
    url = "/user/plans/reports?symbol=" + STOCK
    assert not c.get(url).json()
    assert c.get(url + "&key=" + A + "&revision=1").status_code == 409


def test_price_warning_and_incomplete_check_are_not_an_all_clear(desk, monkeypatch):
    from app.domains.research import challenge, evidence

    db, *_ = desk
    result = challenge.check(db, "member", TERMS)
    assert "已达到目标价" in result["counter"][0]
    assert all("未形成明确反证" not in line for line in result["counter"])
    db.execute("UPDATE screener_daily_snapshot SET close=8 WHERE trade_date='2025-06-06'")
    stopped = challenge.check(db, "member", TERMS)
    assert "防守价" in stopped["counter"][0] and len(stopped["counter"]) == 1
    db.execute("DELETE FROM screener_daily_snapshot")
    missing = challenge.check(db, "member", TERMS)
    assert "缺少这只股票" in missing["counter"][0]

    def unavailable(*_):
        raise RuntimeError()

    monkeypatch.setattr(evidence, "gather", unavailable)
    refused = challenge.check(db, "member", TERMS)
    assert "无法判断" in refused["counter"][0] and refused["gaps"]
