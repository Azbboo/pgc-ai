"""The US worker may only interrupt on fresh, explicitly authorized observations."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.monitor import history, preferences
from app.domains.us_options import night, rule_evaluation
from app.domains.us_options.rules_service import create_us_monitor_rule, patch_us_monitor_rule
from app.domains.us_options.schemas import UsMonitorRuleCreateRequest, UsMonitorRulePatchRequest
from app.domains.us_options.trading_clock import NY_TZ, get_us_market_session
from app.domains.us_options.universe_service import ensure_us_universe_seeded
from app.infra.redis_client import RedisRuntime
from app.routes.monitor import router
from app.storage.duckdb_client import DuckDBClient, get_db

EAST = datetime(2026, 12, 1, 11, 25, tzinfo=NY_TZ)
DIR = "/monitor"
LIVE = dict(source_mode="advanced_live", is_delayed=False, delay_minutes=0)
DELAYED = dict(source_mode="starter_delayed", is_delayed=True, delay_minutes=15)


@pytest.fixture
def desk(monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    ensure_us_universe_seeded(db)
    app = FastAPI()
    app.include_router(router)
    user = SimpleNamespace(user_id="first", role="user")
    rt = RedisRuntime()
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(night, "get_redis_runtime", lambda: rt)
    monkeypatch.setattr(rule_evaluation, "get_user_entitlement", lambda *_, **kw: {"is_admin_bypass": True})
    with TestClient(app) as c:
        yield c, user, db, rt
    db.close()


def add(desk, kind="STOCK_PRICE_ABOVE", confirmed=True):
    _, u, db, _ = desk
    r = create_us_monitor_rule(
        db,
        u.user_id,
        UsMonitorRuleCreateRequest(
            symbol="NVDA",
            underlying_symbol="NVDA",
            asset_class="EQUITY",
            rule_type=kind,
            threshold=150,
            note="核对高点",
            confirmed_plan=confirmed,
        ),
        role="admin",
    )
    db.execute("UPDATE monitor_rules SET created_at=? WHERE rule_id=?", [datetime(2026, 11, 1), r["rule_id"]])
    return r["rule_id"]


def run(desk, at=EAST, **kw):
    _, _, db, rt = desk
    q = {**LIVE, "symbol": "NVDA", "timestamp_et": at.isoformat(), "price": 155, **kw}
    return rule_evaluation.evaluate_us_monitor_rules(db, at=at, quotes={"NVDA": q}, rt=rt, publish=False)


def config(c, revision=0, **kw):
    body = dict(
        action="configure",
        market="US",
        revision=revision,
        settings={"intensity": "priority", "desktop": True, "sound": True, **kw},
    )
    return c.post(DIR + "/preferences", json=body)


def test_live_authority_and_fact_time(desk):
    c, u, db, _ = desk
    rid = add(desk)
    assert config(c).status_code == 200
    for bad in [
        dict(timestamp_et=""),
        dict(timestamp_et=(EAST - timedelta(minutes=5)).isoformat()),
        dict(timestamp_et=(EAST + timedelta(minutes=1)).isoformat()),
        dict(symbol="SPY"),
        dict(synthetic_ticks=True),
        dict(historical=True),
        dict(source_mode="historical"),
        dict(is_delayed=True),
        dict(delay_minutes=15),
    ]:
        assert not run(desk, **bad)
    event = run(desk)[0]
    assert event["market"] == "US" and event["interrupt"] and event["priority"] == 2 and event["desktop"]
    assert not run(desk, EAST + timedelta(seconds=80), timestamp_et=EAST.isoformat())
    assert c.get(DIR + "/inbox?market=US").json()["items"][0]["hits"] == 1
    assert not c.get(DIR + "/inbox?market=CN_A").json()["items"]
    updated = patch_us_monitor_rule(db, u.user_id, rid, UsMonitorRulePatchRequest(threshold=152))
    assert not updated["confirmed_plan"]
    u.user_id = "second"
    assert not c.get(DIR + "/inbox?market=US").json()["items"]


def test_delayed_observations_require_subscription_and_stay_silent(desk):
    c, *_ = desk
    add(desk)
    args = dict(**DELAYED, timestamp_et=(EAST - timedelta(minutes=15)).isoformat())
    assert not run(desk, **args)
    assert config(c, delayed_watch=True).is_success
    assert not run(desk, **DELAYED)
    alert = run(desk, **args)[0]
    assert alert["priority"] == 4 and not any(alert[k] for k in ("sound", "desktop", "interrupt"))
    assert datetime.fromisoformat(alert["triggered_at"]) - datetime.fromisoformat(
        alert["market_time"]
    ) == timedelta(minutes=15)
    assert "延迟 15 分钟" in alert["message"]


def test_across_midnight_and_no_unsolicited_interrupt(desk):
    c, *_ = desk
    add(desk, confirmed=False)
    assert config(c, quiet_start="23:00").status_code == 422
    assert config(c, quiet_start="23:00", quiet_end="07:00").is_success
    assert not run(desk)[0]["interrupt"]
    for hour, minute, quiet in [
        (14, 59, False),
        (15, 0, True),
        (16, 0, True),
        (22, 59, True),
        (23, 0, False),
    ]:
        assert (
            preferences.nightly_quiet(
                dict(quiet_start="23:00", quiet_end="07:00"), datetime(2026, 12, 1, hour, minute)
            )
            is quiet
        )
    add(desk)
    result = run(desk, EAST + timedelta(minutes=40))
    assert len(result) == 2 and not any(e["interrupt"] for e in result)


def test_away_review_freezes_observation_gaps_and_scope(desk, monkeypatch):
    c, u, db, rt = desk
    rid = add(desk)
    now = [EAST - timedelta(minutes=10)]

    def naive():
        return now[0].astimezone(UTC).replace(tzinfo=None)

    monkeypatch.setattr(preferences, "utcnow", naive)
    monkeypatch.setattr(history, "utcnow", naive)
    action = {"market": "US", "action": "away", "revision": 0}
    assert c.post(DIR + "/preferences", json=action).status_code == 422
    assert c.post(DIR + "/preferences", json={**action, "acknowledge": True}).is_success
    assert not run(desk, price=140)
    assert not run(desk, EAST + timedelta(minutes=16))[0]["interrupt"]
    now[0] = EAST + timedelta(minutes=60)
    summary = night.night(db, u.user_id, now[0], rt)
    assert summary["expected"] == 5 and summary["rules"][0]["seen"] == 2
    assert summary["rules"][0]["checks"] == "11000"
    assert summary["intervals"][0][0] == int(EAST.timestamp()) - 600
    assert summary["intervals"][-1][1] == int(now[0].timestamp())
    assert c.get(DIR + "/inbox?market=US&view=away").json()["away_total"] == 1
    assert c.post(DIR + "/preferences", json={"market": "US", "action": "return", "revision": 1}).is_success
    db.execute("UPDATE monitor_rules SET enabled=false WHERE rule_id=?", [rid])
    rt.delete_key("pgc:us:check:first:" + rid)
    saved = c.get(DIR + "/us-night")
    assert "no-store" in saved.headers["cache-control"]
    assert saved.json()["changed"] and saved.json()["rules"][0]["seen"] == 2
    u.user_id = "other"
    assert c.get(DIR + "/us-night").json()["rules"] == []


def test_zero_gamma_requires_a_valid_prior_on_the_other_side(desk):
    c, u, db, rt = desk
    from app.domains.us_options.watch_health import health

    rid = add(desk, "ZERO_GAMMA_CROSS")
    structure = dict(
        **LIVE,
        underlying="NVDA",
        as_of=EAST.isoformat(),
        expiration="2026-12-18",
        has_gex=True,
        snapshot_id="valid",
        has_walls=True,
        spot_price=150.1,
        zero_gamma_flip=150,
    )

    def evaluate(**changes):
        return rule_evaluation.evaluate_us_monitor_rules(
            db, at=EAST, structures={"NVDA": {**structure, **changes}}, rt=rt, publish=False
        )

    assert not evaluate()
    before = (EAST - timedelta(seconds=30)).isoformat()
    assert not evaluate(prev_spot=None, prev_at=before)
    assert not evaluate(prev_spot=149, prev_at=before, zero_gamma_flip=None)
    assert not evaluate(prev_spot=149, prev_at=(EAST - timedelta(minutes=7)).isoformat())
    assert not evaluate(prev_spot=149, prev_at=before, has_gex=False)
    assert health(rt, u.user_id, rid) == {}
    assert not evaluate(prev_spot=151, prev_at=before)
    assert health(rt, u.user_id, rid)["matched"] is False
    assert "穿越" in evaluate(prev_spot=149, prev_at=before)[0]["message"]


def test_dual_clock_holidays_early_closes_and_dst(desk):
    add(desk)
    for clock in [
        datetime(2026, 11, 27, 13, tzinfo=NY_TZ),
        datetime(2026, 12, 24, 13, 20, tzinfo=NY_TZ),
        datetime(2026, 12, 25, 11, tzinfo=NY_TZ),
        datetime(2026, 12, 5, 11, tzinfo=NY_TZ),
    ]:
        assert get_us_market_session(clock).session != "REGULAR"
        assert run(desk, clock) == []
    for month, hour in [(1, 22), (6, 21)]:
        s = get_us_market_session(datetime(2026, month, 8, 9, 30, tzinfo=NY_TZ))
        assert s.session == "REGULAR" and f"{hour}:30" in s.bjt_time_str
    assert get_us_market_session(datetime(2027, 12, 31, 12, tzinfo=NY_TZ)).is_market_open
    assert get_us_market_session(datetime(2028, 7, 3, 13, tzinfo=NY_TZ)).session == "INDEX_EXTENDED"


def test_reactivation_preserves_earlier_watch_evidence_and_cannot_reuse_it(desk, monkeypatch):
    from app.domains.us_options import rule_options

    c, u, db, rt = desk
    now = [EAST - timedelta(minutes=10)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0].astimezone(tz)

    monkeypatch.setattr(rule_options, "datetime", Clock)
    monkeypatch.setattr(preferences, "utcnow", lambda: now[0].astimezone(UTC).replace(tzinfo=None))

    def scope():
        return c.get(DIR + "/us-night").json()["scope"]

    def action(revision, kind, **extra):
        return c.post(DIR + "/preferences", json={
            "market": "US", "action": kind, "revision": revision, "acknowledge": True, **extra
        })

    before = scope()
    rid = add(desk)
    assert action(0, "away", scope=before).status_code == 409
    assert action(0, "away", scope=scope()).is_success
    assert not run(desk, price=139)
    now[0] = EAST + timedelta(minutes=7)
    for enabled in (False, True):
        patch_us_monitor_rule(db, u.user_id, rid, UsMonitorRulePatchRequest(enabled=enabled))
    assert not run(desk, EAST + timedelta(minutes=22), price=135)
    now[0] = EAST + timedelta(minutes=31)
    later = night.night(db, u.user_id, now[0], rt)
    assert later["changed"] and later["rules"][0]["seen"] == 1
    assert action(1, "return").is_success
    assert action(2, "clear").is_success
    saved = c.get(DIR + "/absences/2?market=US").json()
    assert saved["coverage"]["rules"][0]["seen"] == 1
    assert saved["coverage"]["rules"][0]["latest"] == EAST.astimezone(UTC).isoformat()
    assert action(3, "away", scope=scope()).is_success
    fresh = night.night(db, u.user_id, now[0], rt)["rules"][0]
    assert not fresh["seen"] and not fresh["latest"]
