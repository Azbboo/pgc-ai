from datetime import date, timedelta

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app.domains.market import sessions
from app.engines import cn_schedule
from app.infra import research_quota
from app.infra.redis_client import RedisRuntime
from app.infra.redis_keys import llm_day_quota_key, llm_hour_quota_key
from app.main import create_app
from app.storage.duckdb_client import reset_db_singleton


def test_private_workspace_still_has_public_liveness(monkeypatch):
    monkeypatch.setenv("PGC_ALLOW_GUEST_WORKSPACE", "false")
    warnings = []
    monkeypatch.setattr("app.main.warn_calendar_expiry", lambda: warnings.append(True))
    reset_db_singleton(None)
    try:
        with TestClient(create_app()) as client:
            assert warnings == [True]
            health = client.get("/api/v1/health")
            assert health.status_code == 200
            assert set(health.json()) == {
                "status",
                "window_mode",
                "latest_trade_date",
                "trading_days_count",
                "meoz_configured",
                "data_source",
                "intraday_freshness",
            }
            assert client.get("/api/v1/overview/rolling20d").status_code == 401
    finally:
        reset_db_singleton(None)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("2026-12-31", "2027-01-04"),
        ("2027-02-04", "2027-02-15"),
        ("2027-04-02", "2027-04-06"),
        ("2027-04-30", "2027-05-06"),
        ("2027-06-08", "2027-06-10"),
        ("2027-09-14", "2027-09-16"),
        ("2027-09-30", "2027-10-08"),
    ],
)
def test_2027_sessions(before, after):
    assert sessions.domestic_day(date.fromisoformat(before)) == date.fromisoformat(after)
    assert sessions.prior_session(after) == before


def test_calendar_override_and_expiry(caplog):
    years, closed = cn_schedule._calendar('{"2027":["2027-01-04"], "2028":["2028-01-03"]}')
    assert 2028 in years and "2027-01-04" in closed and "2027-01-01" not in closed
    assert "2026-01-01" in closed
    with pytest.raises(ValueError):
        cn_schedule._calendar('{"2027":["2026-01-01"]}')
    end = date(max(cn_schedule.CONFIRMED), 12, 31)
    cn_schedule.warn_calendar_expiry(end - timedelta(days=46))
    assert not caplog.records
    cn_schedule.warn_calendar_expiry(end - timedelta(days=45))
    assert str(end) in caplog.text


@pytest.mark.parametrize("lua", [False, True])
def test_refund_uses_exact_generation_despite_clock_slew(lua, monkeypatch):
    rt = RedisRuntime()
    if lua:
        rt.redis_url = "isolated"
        rt._sync_client = fakeredis.FakeRedis(decode_responses=True)
        assert "'TIME'" not in research_quota._SCRIPT
        assert "'PTTL'" not in research_quota._SCRIPT
    clock = 1700000000.0
    monkeypatch.setattr(research_quota.time, "time", lambda: clock)
    hour, day = llm_hour_quota_key("u"), llm_day_quota_key("u")

    def change(receipt, op):
        return research_quota.adjust(rt, "u", receipt, op, 2, 20, 20)

    assert change("first", "hold") == "held"
    clock += 0.175
    assert change("first", "release") == "released"
    assert [rt.get_quota_usage(k)[0] for k in (hour, day)] == [0, 0]
    assert change("late", "hold") == "held"
    clock += 3601
    assert change("next", "hold") == "held"
    assert change("late", "release") == "released"
    assert change("late", "release") == "released"
    assert [rt.get_quota_usage(k)[0] for k in (hour, day)] == [2, 2]
