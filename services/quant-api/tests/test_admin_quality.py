"""Verify observation semantics, diagnostic isolation, evidence preservation and access control."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.auth.security import AuthUser
from app.domains.admin.quality import journal
from app.domains.admin.quality.inspection import inspect_market
from app.domains.admin.quality.models import OpenCase
from app.domains.market.freshness import in_session
from app.domains.market.sessions import CN
from app.domains.screener.daily_batch import daily_batch, save_batch
from app.infra.redis_client import RedisRuntime
from app.infra.redis_keys import us_chain_key, us_quote_key
from app.routes import admin_quality
from app.storage.us_duckdb_client import UsDuckDBClient
from tests.test_adr003_m4_ops_and_contract import _create_user_and_headers
from tests.test_adr003_m4_ops_and_contract import client_and_db as client_and_db
from tests.test_market_consistency import add
from tests.test_market_consistency import db as db

ROOT = "/api/v1/admin/quality"
NOW = datetime(2026, 12, 4, 10, 5, tzinfo=CN)
ADMIN = AuthUser(user_id="test-quality", username="quality-admin", display_name="管理员", role="admin")


def watch(db, rt=None, us=None, at=NOW):
    report = inspect_market(db, rt or RedisRuntime(), us or Mock(), at=at)
    return {x.key: x for x in report.checks}


def directory(db):
    db.execute("""INSERT INTO stock_directory(symbol,code,name) VALUES
          ('920020.BJ','920020','甲'),('600000.SH','600000','乙'),('900001.SH','900001','丙')""")


def test_effective_scope_date_eligibility_and_missing_context(db):
    directory(db)
    add(db, "920020.BJ")
    add(db, "600000.SH")
    add(db, "111111.SZ")
    rt = RedisRuntime()
    key = "pgc:screener:last_sync:2026-12-04"
    row = {
        "trade_date": "2026-12-04",
        "verified_symbols": ["920020.BJ", "600000.SH", "111111.SZ"],
        "ts": NOW.timestamp() - 180,
        "is_closed_final": False,
    }
    rt.set_json(key, row, ttl_seconds=90)
    report = watch(db, rt)
    assert len(report) == 12 and all(x.facts.get("读取状态") is None for x in report.values())
    assert report["directory"].total == 2 and report["directory"].matched == 2
    assert report["directory"].state == "attention" and report["directory"].examples[0].symbol == "111111.SZ"
    assert report["timing"].state == "pass" and report["minutes"].state == "unknown"
    rt.set_json(key, {**row, "ts": NOW.timestamp() - 181}, ttl_seconds=90)
    assert watch(db, rt)["timing"].state == "error"
    assert not in_session(NOW.replace(month=10, day=1))
    assert not db.fetch_scalar("select count(*) from admin_quality_runs")
    assert not db.fetch_scalar("select count(*) from us_universe_symbols")


def test_discrepancies_require_matching_session_symbol_and_period(db):
    directory(db)
    add(db, "920020.BJ")
    add(db, "920020.BJ", day="2026-12-03")
    db.execute("""INSERT INTO kline_cache VALUES
      ('920020.BJ','day','2026-12-04',11,11,11,11,11,0,11,11),
      ('920020.BJ','week','2026-12-03',11,11,11,11,11,0,11,11),
      ('920020.BJ','day','2026-12-03',12,12,12,12,12,0,12,12)""")
    rows = [{"symbol": "920020.SH", "tradedate": "20261204", "close": p} for p in (10, 11)]
    save_batch(
        db,
        daily_batch("2026-12-04", rows),
        started=NOW.timestamp() - 8,
        received=NOW.timestamp(),
        is_close=False,
    )
    checks = watch(db)
    assert checks["receipts"].state == "error" and checks["receipts"].examples[0].symbol == "920020.BJ"
    check = checks["consistency"]
    assert check.total == 1 and check.matched == 0 and check.state == "attention"
    assert "2026-12-03" in check.examples[0].note and "12.00" in check.examples[0].note


def test_missing_live_us_fields_and_delayed_new_york_clock(db):
    db.execute("""INSERT INTO us_universe_symbols (symbol,name_cn,sector,asset_class,enabled,sort_order)
        VALUES ('TEST','示例','测试','stock',true,1)""")
    rt = RedisRuntime()
    us = UsDuckDBClient(":memory:")
    try:
        us.execute("""INSERT INTO us_underlying_daily (trade_date,symbol,close)
              VALUES ('2026-12-03','TEST',14),('2026-12-04','TEST',18)""")
        us.execute("""INSERT INTO us_option_chain_eod
           (trade_date,underlying,expiration,occ_symbol,contract_type,strike)
           VALUES ('2026-12-03','TEST','2026-12-04','O:TEST261204C00014000','call',14)""")
        now = datetime(2026, 12, 4, 15, 15, tzinfo=UTC)
        t = "2026-12-04T10:00:00-05:00"
        info = {
            "source_mode": "starter_delayed",
            "delay_minutes": 15,
            "is_delayed": True,
            "trade_date": "2026-12-04",
        }
        rt.set_json(us_quote_key("TEST"), dict(info, price=18, symbol="TEST", timestamp_et=t), ttl_seconds=30)
        exp = "2026-12-04"
        rt.set_json(
            "pgc:us:expirations:TEST", [{"expiration": exp}, {"expiration": "2026-12-03"}], ttl_seconds=30
        )
        rt.set_json(
            us_chain_key("TEST", exp),
            dict(
                info,
                underlying="TEST",
                expiration=exp,
                as_of=t,
                spot_price=18,
                calls=[
                    {
                        "underlying": "TEST",
                        "expiration": exp,
                        "contract_type": "call",
                        "occ_symbol": "O:TEST261204C00014000",
                        "strike": 14,
                    }
                ],
                puts=[],
            ),
            ttl_seconds=30,
        )
        checks = watch(db, rt, us, now)
        assert checks["us_quotes"].state == "pass" and checks["us_quotes"].facts["延迟"] == "1 只"
        assert checks["us_chains"].state == "attention" and checks["us_chains"].facts["已过期日期"] == "1"
        assert checks["us_chains"].matched == 1
        assert checks["us_daily"].day == "2026-12-03" and checks["us_daily"].state == "attention"
        assert watch(db, rt, us, now + timedelta(minutes=4))["us_quotes"].state == "error"
        assert watch(db, rt, us, now + timedelta(days=1))["us_quotes"].state == "idle"
    finally:
        us.close()


def test_a_case_is_not_recovered_by_idle_missing_older_or_stale_inspections(db):
    directory(db)
    add(db, "920020.BJ")
    r = inspect_market(db, RedisRuntime(), Mock(), at=NOW)
    saved = journal.capture(db, ADMIN, "", r)
    body = OpenCase(run_id=saved.run_id, check_key="directory")
    case = journal.track(db, ADMIN, "", body)
    with pytest.raises(HTTPException) as err:
        journal.track(db, ADMIN, "", body)
    assert err.value.status_code == 409
    for state, day in [("idle", None), ("unknown", None), ("pass", "2026-12-03")]:
        changed = r.model_copy(deep=True)
        check = next(c for c in changed.checks if c.key == "directory")
        check.state = state
        check.day = day
        case = journal.recheck(db, ADMIN, "", case.case_id, case.revision, changed)
        assert case.state == "open" and case.initial.matched == 1
    add(db, "600000.SH")
    later = inspect_market(db, RedisRuntime(), Mock(), at=NOW + timedelta(minutes=2))
    with pytest.raises(HTTPException) as err:
        journal.recheck(db, ADMIN, "", case.case_id, 1, later)
    assert err.value.status_code == 409
    case = journal.recheck(db, ADMIN, "", case.case_id, case.revision, later)
    assert case.state == "resolved" and case.last_run != case.first_run
    assert journal.report_by_id(db, saved.run_id) == saved
    assert len(journal.history(db).runs) == 5
    assert db.fetch_scalar("select count(*) from audit_logs where action like 'quality.%'") == 6


def test_read_capture_recheck_audit_and_rbac(client_and_db, monkeypatch):
    client, db = client_and_db
    _, trader = _create_user_and_headers(db, username="quality_reader", role="trader")
    _, admin = _create_user_and_headers(db, username="quality_manager", role="admin")
    monkeypatch.setattr(admin_quality, "get_us_duckdb", lambda: None)
    assert client.get(ROOT).status_code == 401
    assert client.get(ROOT, headers=trader).status_code == 403
    assert client.post(ROOT + "/runs", headers=trader).status_code == 403
    snapshot = client.get(ROOT, headers=admin)
    assert snapshot.status_code == 200 and "no-store" in snapshot.headers["cache-control"]
    saved = client.post(ROOT + "/runs", headers=admin)
    assert saved.status_code == 201
    run = saved.json()
    row = next(c for c in run["checks"] if c["state"] in ("error", "attention", "unknown"))
    created = client.post(
        ROOT + "/cases", headers=admin, json={"run_id": run["run_id"], "check_key": row["key"]}
    )
    assert created.status_code == 201
    path = ROOT + "/cases/" + created.json()["case_id"] + "/recheck"
    assert client.post(path, headers=trader, json={"revision": 1}).status_code == 403
    assert client.post(path, headers=admin, json={"revision": 1}).status_code == 200
    assert client.post(path, headers=admin, json={"revision": 1}).status_code == 409
    assert client.get(ROOT + "/runs/" + run["run_id"], headers=admin).json() == run
    assert len(client.get(ROOT + "/history", headers=admin).json()["runs"]) == 2
    assert client.get(ROOT + "/history", headers=trader).status_code == 403


def test_price_mismatch_rollup_counts_beyond_bounded_sample(db):
    assert watch(db)["consistency"].state == "unknown"
    for n in range(13):
        symbol = f"6000{n:02d}.SH"
        add(db, symbol, price=12 if n == 9 else 14, day="2026-12-03")
        db.execute("INSERT INTO kline_cache VALUES (?,'day','2026-12-03',12,12,12,12,12,0,12,12)", [symbol])
    check = watch(db)["consistency"]
    assert check.total == 13 and check.matched == 1
    assert len(check.examples) == 8
    assert check.facts["覆盖股票"] == "13"
    assert check.summary == "发现 12 组价格差异"
