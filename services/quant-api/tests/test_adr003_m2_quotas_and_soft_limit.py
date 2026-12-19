"""M2 Tests (Features #16 & #17): Dual-Window AI Quota, Feature Gates & Downgrade Soft-Limiting."""

from __future__ import annotations

import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.membership.entitlement import invalidate_user_membership_caches
from app.domains.screener.service import reanalyze_research_pool
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.services.monitor_service import evaluate_rules_for_ticks
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty

_SYMBOLS = [
    "600410.SH",
    "300502.SZ",
    "688256.SH",
    "600519.SH",
    "000001.SZ",
    "300750.SZ",
    "601318.SH",
    "002594.SZ",
    "600036.SH",
    "601138.SH",
]


def _make_m2_env(tmp_path) -> tuple[TestClient, DuckDBClient, RedisRuntime]:
    db = DuckDBClient(tmp_path / "m2_quotas.duckdb", DEFAULT_SCHEMA_PATH)
    rt = RedisRuntime("")
    reset_db_singleton(db)
    reset_redis_runtime(rt)
    seed_database_if_empty(db, force=True)
    app = create_app()
    client = TestClient(app)
    return client, db, rt


def _set_override(db: DuckDBClient, rt: RedisRuntime, user_id: str, key: str, value: int) -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT INTO user_quota_overrides (override_id, user_id, quota_key, override_value_json, expires_at, reason, created_at)
        VALUES (?, ?, ?, ?, NULL, 'test override', ?)
        """,
        [f"ov-{uuid.uuid4().hex[:8]}", user_id, key, str(value), now],
    )
    invalidate_user_membership_caches(user_id, rt)


def test_dual_window_ai_quota_atomic_consumption_and_429_audit(public_workspace, tmp_path) -> None:
    rt = RedisRuntime("")
    # Hour limit blocks before touching day bucket; day limit blocks without burning hour bucket
    for _ in range(2):
        ok, rem, _rst, win = rt.consume_dual_quota("h:u1", 2, "d:u1", 5)
        assert ok is True and win == ""
        assert rem >= 0
    ok_h, _rem, _rst, win_h = rt.consume_dual_quota("h:u1", 2, "d:u1", 5)
    assert ok_h is False and win_h == "hour"
    assert rt.get_quota_usage("d:u1")[0] == 2  # day bucket NOT burned on hour rejection!

    ok_d, _rem, _rst, win_d = rt.consume_dual_quota("h:u2", 5, "d:u2", 1)
    assert ok_d is True and win_d == ""
    ok_d2, _rem, _rst, win_d2 = rt.consume_dual_quota("h:u2", 5, "d:u2", 1)
    assert ok_d2 is False and win_d2 == "day"
    assert rt.get_quota_usage("h:u2")[0] == 1  # hour bucket NOT burned on day rejection!

    client, db, rt_app = _make_m2_env(tmp_path)
    try:
        with client:
            reg = client.post("/api/v1/auth/register", json={"username": "ai_q_user", "password": "password123"})
            uid = reg.json()["user"]["user_id"]
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}
            _set_override(db, rt_app, uid, "ai_calls_per_hour", 2)
            _set_override(db, rt_app, uid, "ai_calls_per_day", 3)

            for _ in range(2):
                r = client.post("/api/v1/agents/diagnose", headers=hdr, json={"symbol": "600410.SH"})
                assert r.status_code == 200
            blocked = client.post("/api/v1/agents/diagnose", headers=hdr, json={"symbol": "600410.SH"})
            assert blocked.status_code == 429
            assert blocked.headers.get("retry-after") is not None

            aud = db.fetchone_dict(
                "SELECT outcome FROM audit_logs WHERE actor_user_id = ? AND action = 'ai_quota_exceeded' ORDER BY created_at DESC LIMIT 1",
                [uid],
            )
            assert aud is not None and aud["outcome"] == "RATE_LIMITED"
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)


def test_watchlist_monitor_research_pool_and_clips_gates(public_workspace, tmp_path) -> None:
    client, db, rt = _make_m2_env(tmp_path)
    try:
        with client:
            reg = client.post("/api/v1/auth/register", json={"username": "gate_user", "password": "password123"})
            uid = reg.json()["user"]["user_id"]
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            # 1. Watchlist cap=2: allows 2 new symbols, blocks 3rd, allows updating existing symbol group & delete
            _set_override(db, rt, uid, "max_watchlist", 2)
            assert client.post("/api/v1/watchlist", headers=hdr, json={"symbol": _SYMBOLS[0], "group_name": "A"}).status_code == 200
            assert client.post("/api/v1/watchlist", headers=hdr, json={"symbol": _SYMBOLS[1], "group_name": "A"}).status_code == 200
            assert client.post("/api/v1/watchlist", headers=hdr, json={"symbol": _SYMBOLS[2], "group_name": "A"}).status_code == 403
            # Updating group of existing symbol still succeeds!
            assert client.post("/api/v1/watchlist", headers=hdr, json={"symbol": _SYMBOLS[0], "group_name": "B"}).status_code == 200
            assert client.delete(f"/api/v1/watchlist/{_SYMBOLS[1]}", headers=hdr).status_code == 200
            assert client.post("/api/v1/watchlist", headers=hdr, json={"symbol": _SYMBOLS[2], "group_name": "B"}).status_code == 200

            # 2. Research pool monthly cap=1: blocks 2nd new symbol, reanalyze_research_pool (emit_audit=False) still works
            _set_override(db, rt, uid, "research_pool_monthly", 1)
            assert client.post("/api/v1/research-pool/add", headers=hdr, json={"symbols": [_SYMBOLS[0]]}).status_code == 200
            assert client.post("/api/v1/research-pool/add", headers=hdr, json={"symbols": [_SYMBOLS[1]]}).status_code == 403
            reanalyzed = reanalyze_research_pool(db, uid)
            assert len(reanalyzed) == 1

            # 3. Clips monthly cap=1: blocks 2nd parse
            _set_override(db, rt, uid, "clips_monthly", 1)
            c1 = client.post(
                "/api/v1/intel/clips/parse",
                headers=hdr,
                json={"title": "复盘1", "raw_text": "关注 600410 华胜天成 回踩买点"},
            )
            assert c1.status_code == 200
            c2 = client.post(
                "/api/v1/intel/clips/parse",
                headers=hdr,
                json={"title": "复盘2", "raw_text": "关注 300502 新易盛 买点"},
            )
            assert c2.status_code == 403

            # 4. Monitor rules cap (US rules also respect max_monitor_rules)
            _set_override(db, rt, uid, "max_monitor_rules", 1)
            # Expired contracts do not consume a monitoring slot.
            expiry = (datetime.now(UTC) + timedelta(days=30)).strftime("%y%m%d")
            us1 = client.post(
                "/api/v1/us/monitor/rules",
                headers=hdr,
                json={
                    "symbol": f"O:NVDA{expiry}C00150000",
                    "underlying_symbol": "NVDA",
                    "asset_class": "OPTION",
                    "rule_type": "OPTION_PRICE_ABOVE",
                    "threshold": 5.0,
                },
            )
            assert us1.status_code == 200
            us2 = client.post(
                "/api/v1/us/monitor/rules",
                headers=hdr,
                json={
                    "symbol": f"O:NVDA{expiry}P00140000",
                    "underlying_symbol": "NVDA",
                    "asset_class": "OPTION",
                    "rule_type": "OPTION_PRICE_BELOW",
                    "threshold": 3.0,
                },
            )
            assert us2.status_code == 403
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)


def test_downgrade_soft_limit_zero_deletion_over_limit_paused_and_worker_eval(public_workspace, tmp_path) -> None:
    client, db, rt = _make_m2_env(tmp_path)
    try:
        with client:
            reg = client.post("/api/v1/auth/register", json={"username": "soft_user", "password": "password123"})
            uid = reg.json()["user"]["user_id"]
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            # Grant Pro so user creates 8 monitor rules & 32 watchlist items (> free 30)
            now = datetime.now(UTC).replace(tzinfo=None)
            db.execute(
                """
                INSERT OR REPLACE INTO user_memberships (user_id, plan_code, status, starts_at, expires_at, source, updated_at)
                VALUES (?, 'pro', 'ACTIVE', ?, ?, 'ADMIN_GRANT', ?)
                """,
                [uid, now, now + timedelta(days=30), now],
            )
            invalidate_user_membership_caches(uid, rt)

            created_ids: list[str] = []
            for i in range(8):
                r = client.post(
                    "/api/v1/monitor/rules",
                    headers=hdr,
                    json={"symbol": _SYMBOLS[i], "rule_type": "PRICE_BELOW", "threshold": 1000.0, "note": f"r{i}"},
                )
                assert r.status_code == 200
                created_ids.append(r.json()["rule_id"])

            # Expire Pro -> falls back to Free (max_monitor_rules=5)
            db.execute(
                "UPDATE user_memberships SET expires_at = ? WHERE user_id = ?",
                [now - timedelta(seconds=5), uid],
            )
            invalidate_user_membership_caches(uid, rt)

            rules = client.get("/api/v1/monitor/rules", headers=hdr).json()
            assert len(rules) == 8  # zero deletion!
            by_id = {r["rule_id"]: r for r in rules}
            for rid in created_ids[:5]:
                assert by_id[rid]["over_limit_paused"] is False
            for rid in created_ids[5:]:
                assert by_id[rid]["over_limit_paused"] is True

            # New creation blocked
            blocked = client.post(
                "/api/v1/monitor/rules",
                headers=hdr,
                json={"symbol": _SYMBOLS[8], "rule_type": "PRICE_BELOW", "threshold": 100.0},
            )
            assert blocked.status_code == 403

            # Evaluate ticks while all 8 rules exist -> ONLY earliest 5 trigger!
            tick_map = {sym.upper(): {"symbol": sym.upper(), "price": 10.0, "pct_chg": 1.0} for sym in _SYMBOLS[:8]}
            alerts = evaluate_rules_for_ticks(db, uid, tick_map)
            assert {a["rule_id"] for a in alerts} == set(created_ids[:5])

            # quant-worker evaluator shares evaluate_rules_for_ticks cap
            db.execute("DELETE FROM monitor_rules WHERE user_id != ?", [uid])
            for sym in _SYMBOLS[:8]:
                db.execute(
                    """
                    INSERT OR REPLACE INTO screener_daily_snapshot
                    (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
                    VALUES ('2026-11-27', ?, ?, 10.0, 10.2, 9.8, 10.0, 9.9, 1.0, 100000.0, 5.0)
                    """,
                    [sym, sym],
                )
            worker_root = str(Path(__file__).resolve().parents[2] / "quant-worker")
            if worker_root not in sys.path:
                sys.path.insert(0, worker_root)
            from worker.rule_evaluator import evaluate_all_active_rules_from_latest_snapshot

            sample_time = datetime.fromisoformat("2026-11-27T10:00:00+08:00")
            # The fixture's eight ordered activations must predate its historical observation.
            for i,rid in enumerate(created_ids):
                db.execute("UPDATE monitor_rules SET created_at=? WHERE user_id=? AND rule_id=?",
                    [(sample_time-timedelta(minutes=15-i)).astimezone(UTC).replace(tzinfo=None), uid, rid])
            rt.set_json("pgc:screener:last_sync:2026-11-27", {
                "trade_date": "2026-11-27", "ts": sample_time.timestamp(), "is_closed_final": False,
                "verified_symbols": _SYMBOLS[:8],
            })
            worker_res = evaluate_all_active_rules_from_latest_snapshot(db, now_cn=sample_time)
            assert worker_res["users_checked"] >= 1
            assert worker_res["alerts_triggered"] == 5

            # Disabling rule 0 unpauses rule 5; re-enabling rule 0 is blocked while 5 others are active!
            tg_off = client.patch(f"/api/v1/monitor/rules/{created_ids[0]}", headers=hdr, json={"enabled": False})
            assert tg_off.status_code == 200
            by_id_off = {r["rule_id"]: r for r in tg_off.json()}
            assert by_id_off[created_ids[0]]["over_limit_paused"] is False
            assert by_id_off[created_ids[5]]["over_limit_paused"] is False
            assert by_id_off[created_ids[6]]["over_limit_paused"] is True

            tg_on_blocked = client.patch(f"/api/v1/monitor/rules/{created_ids[0]}", headers=hdr, json={"enabled": True})
            assert tg_on_blocked.status_code == 403

            # Delete r1, r2, r3 so enabled drops to 4, then re-enabling r0 succeeds
            for rid in created_ids[1:4]:
                assert client.delete(f"/api/v1/monitor/rules/{rid}", headers=hdr).status_code == 200
            tg_on_ok = client.patch(f"/api/v1/monitor/rules/{created_ids[0]}", headers=hdr, json={"enabled": True})
            assert tg_on_ok.status_code == 200
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)
