from datetime import UTC, datetime, timedelta

import pytest

from app.domains.membership.entitlement import invalidate_user_membership_caches
from app.domains.us_options.rule_evaluation import _active
from app.domains.us_options.rules_service import list_us_monitor_rules
from app.infra.redis_client import get_redis_runtime
from app.services.monitor_service import evaluate_rules_for_ticks
from tests.test_adr003_m3_membership_and_codes import _make_env, _setup_admin_and_trader

URL = "/api/v1/monitor/retention"


@pytest.fixture
def rules(public_workspace, tmp_path):
    c, db = _make_env(tmp_path)
    try:
        with c:
            admin, owner, user = _setup_admin_and_trader(c, db)
            billing = f"/api/v1/admin/users/{owner}/membership"
            assert (
                c.post(billing, json={"plan_code": "pro", "duration_days": 3}, headers=admin).status_code
                == 200
            )
            now = datetime.now(UTC).replace(tzinfo=None)
            for i in range(7):
                for market in ("CN_A", "US"):
                    cn = market == "CN_A"
                    db.execute(
                        """INSERT INTO monitor_rules(rule_id,user_id,market,asset_class,symbol,name,rule_type,threshold,enabled,created_at) VALUES(?,?,?,'EQUITY',?,?,?,11,TRUE,?)""",
                        [
                            f"{market}{i}",
                            owner,
                            market,
                            f"60000{i}.SH" if cn else f"T{i}",
                            "例",
                            "PRICE_BELOW" if cn else "STOCK_PRICE_BELOW",
                            now - timedelta(seconds=10 - i),
                        ],
                    )
            yield c, db, admin, owner, user, billing
    finally:
        db.close()


def test_retention_respects_market_and_active_entitlement_in_read_and_worker(rules):
    c, db, admin, owner, user, billing = rules
    for market in ("CN_A", "US"):
        view = c.get(URL, params={"market": market}, headers=user).json()
        assert [r["cap"] for r in view["timeline"]] == [30, 5]
        ids = [r["rule_id"] for r in view["rules"]]
        assert ids[0] == market + "0"
        body = {"market": market, "order": ids[::-1], "version": view["version"]}
        assert c.put(URL, headers=admin, json=body).status_code == 409
        assert c.put(URL, headers=user, json={**body, "order": ["unknown"] + ids[1:]}).status_code == 422
        assert c.put(URL, headers=user, json={**body, "order": [ids[1]] + ids[1:]}).status_code == 422
        assert c.put(URL, headers=user, json=body).status_code == 200
        assert c.put(URL, headers=user, json=body).status_code == 409

    db.execute(
        "UPDATE user_memberships SET expires_at=? WHERE user_id=?",
        [datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1), owner],
    )
    invalidate_user_membership_caches(owner)

    def visible():
        a = c.get("/api/v1/monitor/rules", headers=user).json()
        us = list_us_monitor_rules(db, owner)
        return {r["rule_id"] for r in [*a, *us] if r["over_limit_paused"]}

    assert visible() == {"CN_A0", "CN_A1", "US0", "US1"}
    ticks = {f"60000{i}.SH": {"price": 10} for i in range(7)}
    assert {r["rule_id"] for r in evaluate_rules_for_ticks(db, owner, ticks)} == {
        "CN_A" + str(n) for n in range(2, 7)
    }
    rt = get_redis_runtime()
    assert [r["rule_id"] for r in _active(db, rt, {"T1", "T6"}, datetime.now(UTC))] == ["US6"]
    assert c.post(billing, json={"plan_code": "pro", "duration_days": 7}, headers=admin).status_code == 200
    assert visible() == set()
    assert db.fetch_scalar("SELECT COUNT(*) FROM monitor_rules WHERE user_id=?", [owner]) == 14


def test_released_slots_and_expiring_overrides(rules):
    c, db, admin, owner, user, billing = rules
    db.execute("UPDATE monitor_rules SET enabled=FALSE WHERE user_id=? AND rule_id='CN_A0'", [owner])
    db.execute(
        "UPDATE monitor_rules SET symbol='O:NVDA200117C00150000',asset_class='OPTION' WHERE user_id=? AND rule_id='US0'",
        [owner],
    )
    exp = (datetime.now(UTC) + timedelta(hours=6)).isoformat()
    assert (
        c.put(
            billing.replace("membership", "quota-overrides"),
            json={"overrides": [{"quota_key": "max_monitor_rules", "value": 6, "expires_at": exp}]},
            headers=admin,
        ).status_code
        == 200
    )
    for market in ("CN_A", "US"):
        d = c.get(URL, headers=user, params={"market": market}).json()
        assert [p["cap"] for p in d["timeline"]] == [6, 30, 5]
        assert sum(bool(row["inactive"]) for row in d["rules"]) == 1
        assert d["rules"][0]["inactive"] == ("已手动暂停" if market == "CN_A" else "合约已到期")
    assert c.get("/api/v1/account/membership", headers=user).json()["usage"]["monitor_rules_used"] == 6
    assert not any(r["over_limit_paused"] for r in list_us_monitor_rules(db, owner))


def test_paired_alerts_commit_together_and_preserve_quota(rules, monkeypatch):
    from app.domains.monitor import price_pair

    c, db, _, owner, user, _ = rules
    path = "/api/v1/monitor/price-pair"
    body = {"source": "pool", "symbol": "600919.SH", "name": "原子保存", "entry": 12.22, "stop": 10.88}

    def total(table):
        return db.fetch_scalar(
            f"SELECT COUNT(*) FROM {table} WHERE user_id=? AND symbol=?", [owner, body["symbol"]]
        )

    c.cookies.clear()
    assert c.post(path, json=body).status_code == 401
    assert c.post(path, headers=user, json={**body, "stop": 13}).status_code == 422
    with monkeypatch.context() as patch:
        patch.setattr(price_pair, "limit", lambda _: 8)
        assert c.post(path, headers=user, json=body).status_code == 403
        assert total("monitor_rules") == total("user_watchlists") == 0
    with monkeypatch.context() as patch:
        create = price_pair.create_monitor_rule

        def no_second(*args, **kw):
            from fastapi import HTTPException

            if args[4] == "STOP_LOSS":
                raise HTTPException(409, "模拟第二条保存失败")
            return create(*args, **kw)

        patch.setattr(price_pair, "create_monitor_rule", no_second)
        assert c.post(path, headers=user, json=body).status_code == 409
        assert total("monitor_rules") == total("user_watchlists") == 0
    for expected in (2, 0):
        res = c.post(path, headers=user, json=body)
        assert res.status_code == 200 and res.json()["created"] == expected
        assert "no-store" in res.headers["cache-control"]
        assert total("monitor_rules") == 2 and total("user_watchlists") == 1
    body = {**body, "symbol": "000001.SZ", "source": "sandbox"}
    assert c.post(path, headers=user, json=body).json()["watchlist"] is None
    assert total("monitor_rules") == 2 and total("user_watchlists") == 0


def test_pair_checks_pool_revision_and_effective_price_before_any_write(rules):
    from app.domains.screener.pool_records import version

    client, db, _, owner, user, _ = rules
    pid = "rules-version"
    sym = "600919.SH"
    db.execute(
        """INSERT INTO user_research_pool(pool_id,user_id,symbol,name,ai_grade,strike_low,strike_high,
           stop_price,trailing_stop,target_price,tp1_price,ai_summary_json) VALUES (?,?,?,'观察','A',11.55,12.22,9,10.88,15,14,'{}')""",
        [pid, owner, sym],
    )
    row = db.fetchone_dict("SELECT * FROM user_research_pool WHERE pool_id=?", [pid])
    body = {
        "source": "pool",
        "symbol": sym,
        "name": "观察",
        "entry": 12.22,
        "stop": 10.88,
        "pool_id": pid,
        "version": version(row),
    }
    path = "/api/v1/monitor/price-pair"
    # Risk levels may move independently. Never copy a defense inside the band or a crossed target.
    for low, first in [(10.88, 14), (9, 14), (13, 14), (11.55, 12.22)]:
        db.execute(
            "UPDATE user_research_pool SET strike_low=?,tp1_price=? WHERE pool_id=?", [low, first, pid]
        )
        conflict = db.fetchone_dict("SELECT * FROM user_research_pool WHERE pool_id=?", [pid])
        assert client.post(path, headers=user, json={**body, "version": version(conflict)}).status_code == 409
    db.execute("UPDATE user_research_pool SET strike_low=11.55,tp1_price=14 WHERE pool_id=?", [pid])
    for patch in [{"stop": 9}, {"entry": 11.55}, {"version": "3" * 24}, {"symbol": "600410.SH"}]:
        assert client.post(path, headers=user, json={**body, **patch}).status_code == 409
    assert not db.fetch_scalar(
        "SELECT COUNT(*) FROM monitor_rules WHERE symbol=? AND user_id=?", [sym, owner]
    )
    assert not db.fetch_scalar(
        "SELECT COUNT(*) FROM user_watchlists WHERE symbol=? AND user_id=?", [sym, owner]
    )
    res = client.post(path, headers=user, json=body)
    assert res.status_code == 200 and res.json()["created"] == 2

    db.execute("UPDATE user_watchlists SET group_name='原有分组' WHERE user_id=? AND symbol=?", [owner, sym])
    assert client.post(path, headers=user, json=body).status_code == 200
    assert (
        db.fetch_scalar("SELECT group_name FROM user_watchlists WHERE user_id=? AND symbol=?", [owner, sym])
        == "原有分组"
    )
    # The chart may use the same reference without adding a second watchlist entry.
    sandbox = {**body, "source": "sandbox"}
    assert client.post(path, headers=user, json={**sandbox, "version": "4" * 24}).status_code == 409
    again = client.post(path, headers=user, json=sandbox)
    assert again.status_code == 200 and again.json()["created"] == 0
    assert again.json()["watchlist"] is None
    slot = {"slot_idx": 0, "symbol": sym, "name": "观察", "trig": 12.22, "stop": 10.88, "target": 14}
    basis = {"pool_id": pid, "version": body["version"], "profile_revision": 0}
    change = {
        "kind": "slot",
        "value": slot,
        "index": 0,
        "expected_symbol": "",
        "expected_locked_at": None,
        "basis": basis,
    }
    book = "/api/v1/user/risk-book"
    for patch in [
        {"value": {**slot, "target": 15}},
        {"basis": {**basis, "version": "4" * 24}},
        {"basis": {**basis, "profile_revision": 4}},
    ]:
        assert client.patch(book, headers=user, json={**change, **patch}).status_code == 409
    saved = client.patch(book, headers=user, json=change)
    assert saved.status_code == 200 and saved.json()["slots"][0]["target"] == 14
    db.execute("DELETE FROM user_research_pool WHERE user_id=? AND pool_id=?", [owner, pid])
    assert client.post(path, headers=user, json=sandbox).status_code == 404
    assert client.patch(book, headers=user, json=change).status_code == 404
