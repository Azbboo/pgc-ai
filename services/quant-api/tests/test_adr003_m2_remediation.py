"""M2 Remediation Regression Tests: Pool `added_at`, Redis Lua Quota, US Rules Soft-Limit & TOCTOU Locks."""

from __future__ import annotations

import asyncio
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.auth.security import AuthUser
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.intel import clip_service
from app.domains.membership.entitlement import (
    get_monthly_research_pool_count,
    invalidate_user_membership_caches,
)
from app.domains.screener.service import reanalyze_research_pool
from app.domains.us_options.rules_service import evaluate_us_monitor_rules
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.infra.redis_ops import _DUAL_QUOTA_CONSUME_LUA
from app.main import create_app
from app.routes.intel import ClipParseRequest, intel_parse_clip
from app.services.research_pool_service import add_and_analyze_pool
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty

_SYMBOLS = [
    "600410.SH",
    "300502.SZ",
    "688256.SH",
    "600519.SH",
    "000001.SZ",
]


def _make_env(tmp_path) -> tuple[TestClient, DuckDBClient, RedisRuntime]:
    db = DuckDBClient(tmp_path / "m2_remed.duckdb", DEFAULT_SCHEMA_PATH)
    rt = RedisRuntime("")
    reset_db_singleton(db)
    reset_redis_runtime(rt)
    seed_database_if_empty(db, force=True)
    return TestClient(create_app()), db, rt


def _set_override(db: DuckDBClient, rt: RedisRuntime, user_id: str, key: str, value: int) -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT INTO user_quota_overrides (override_id, user_id, quota_key, override_value_json, expires_at, reason, created_at)
        VALUES (?, ?, ?, ?, NULL, 'remediation test', ?)
        """,
        [f"ov-{uuid.uuid4().hex[:8]}", user_id, key, str(value), now],
    )
    invalidate_user_membership_caches(user_id, rt)


def test_reanalyze_research_pool_preserves_added_at_and_monthly_quota(public_workspace, tmp_path) -> None:
    client, db, rt = _make_env(tmp_path)
    try:
        with client:
            reg = client.post("/api/v1/auth/register", json={"username": "pool_preserve", "password": "password123"})
            uid = reg.json()["user"]["user_id"]
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}
            _set_override(db, rt, uid, "research_pool_monthly", 2)

            prior_ts = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=35)
            for idx, sym in enumerate(_SYMBOLS[:3]):
                db.execute(
                    """
                    INSERT INTO user_research_pool
                    (pool_id, user_id, symbol, name, source_tag, ai_grade, pattern_label,
                     ai_summary_json, strike_low, strike_high, stop_price, target_price,
                     rr_ratio, added_at, analyzed_at)
                    VALUES (?, ?, ?, ?, '上月入池', 'A', '蓄势', '{}', 10.0, 11.0, 9.5, 13.0, 2.0, ?, ?)
                    """,
                    [f"pool-old-{idx}", uid, sym, sym, prior_ts, prior_ts],
                )
            assert get_monthly_research_pool_count(db, uid) == 0

            reanalyze_research_pool(db, uid)
            assert get_monthly_research_pool_count(db, uid) == 0
            add_and_analyze_pool(db, uid, [_SYMBOLS[0]], emit_audit=True)
            assert get_monthly_research_pool_count(db, uid) == 0

            stored_ts = db.fetch_scalar(
                "SELECT added_at FROM user_research_pool WHERE user_id = ? AND symbol = ?",
                [uid, _SYMBOLS[0]],
            )
            assert stored_ts is not None and stored_ts < datetime.now(UTC).replace(tzinfo=None) - timedelta(days=20)
            assert client.post("/api/v1/research-pool/add", headers=hdr, json={"symbols": [_SYMBOLS[3]]}).status_code == 200
            assert get_monthly_research_pool_count(db, uid) == 1
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)


def test_consume_dual_quota_redis_lua_no_decr_or_negative_poison() -> None:
    assert "INCR" in _DUAL_QUOTA_CONSUME_LUA and "DECR" not in _DUAL_QUOTA_CONSUME_LUA

    class _FakeLuaRedis:
        def __init__(self) -> None:
            self.kv: dict[str, int] = {}
            self.ttls: dict[str, int] = {}

        def decr(self, _key: str) -> int:
            raise AssertionError("DECR must never be called by consume_dual_quota")

        def eval(self, script: str, numkeys: int, *args: str) -> list[int | str]:
            assert script is _DUAL_QUOTA_CONSUME_LUA and numkeys == 2
            hk, dk = args[0], args[1]
            h_lim, d_lim, h_win, d_win = int(args[2]), int(args[3]), int(args[4]), int(args[5])
            h_cur = self.kv.get(hk, 0)
            h_ttl = self.ttls.get(hk, -2)
            if h_ttl == -1:
                self.ttls[hk] = h_win
                h_ttl = h_win
            elif h_ttl < 0:
                h_ttl = h_win
            if h_cur >= h_lim:
                return [0, "hour", h_cur, h_ttl, 0, d_win]
            d_cur = self.kv.get(dk, 0)
            d_ttl = self.ttls.get(dk, -2)
            if d_ttl == -1:
                self.ttls[dk] = d_win
                d_ttl = d_win
            elif d_ttl < 0:
                d_ttl = d_win
            if d_cur >= d_lim:
                return [0, "day", h_cur, h_ttl, d_cur, d_ttl]
            self.kv[hk] = h_cur + 1
            if self.kv[hk] == 1 or self.ttls.get(hk, -2) < 0:
                self.ttls[hk] = h_win
                h_ttl = h_win
            self.kv[dk] = d_cur + 1
            if self.kv[dk] == 1 or self.ttls.get(dk, -2) < 0:
                self.ttls[dk] = d_win
                d_ttl = d_win
            return [1, "", self.kv[hk], h_ttl, self.kv[dk], d_ttl]

        def pipeline(self):
            client = self

            class _Pipe:
                def __init__(self) -> None:
                    self.ops: list[tuple[str, str]] = []

                def get(self, k: str):
                    self.ops.append(("get", k))
                    return self

                def ttl(self, k: str):
                    self.ops.append(("ttl", k))
                    return self

                def execute(self):
                    return [client.kv.get(k) if op == "get" else client.ttls.get(k, -2) for op, k in self.ops]

            return _Pipe()

    rt = RedisRuntime("")
    fake = _FakeLuaRedis()
    rt._sync_client = fake  # type: ignore[assignment]
    ok1, rem1, _, w1 = rt.consume_dual_quota("h:u", 5, "d:u", 1)
    assert ok1 is True and rem1 == 0 and w1 == ""
    fake.kv.pop("h:u", None)
    fake.ttls.pop("h:u", None)  # Simulate hour key expiring before next call hits day limit
    ok2, _, _, w2 = rt.consume_dual_quota("h:u", 5, "d:u", 1)
    assert ok2 is False and w2 == "day"
    assert "h:u" not in fake.kv and rt.get_quota_usage("h:u") == (0, 0)


def test_us_options_downgrade_soft_limit_and_evaluator_cap(public_workspace, tmp_path) -> None:
    client, db, rt = _make_env(tmp_path)
    try:
        with client:
            reg = client.post("/api/v1/auth/register", json={"username": "us_soft", "password": "password123"})
            uid = reg.json()["user"]["user_id"]
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}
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
                    "/api/v1/us/monitor/rules",
                    headers=hdr,
                    json={
                        "symbol": "NVDA",
                        "underlying_symbol": "NVDA",
                        "asset_class": "EQUITY",
                        "rule_type": "GEX_WALL_TOUCH",
                        "threshold": 150.0 + i,
                    },
                )
                assert r.status_code == 200
                created_ids.append(r.json()["rule_id"])
            assert client.patch(f"/api/v1/us/monitor/rules/{created_ids[0]}", headers=hdr, json={"enabled": False}).status_code == 200

            db.execute("UPDATE user_memberships SET expires_at = ? WHERE user_id = ?", [now - timedelta(seconds=5), uid])
            invalidate_user_membership_caches(uid, rt)

            rules = client.get("/api/v1/us/monitor/rules", headers=hdr).json()
            assert len(rules) == 8
            by_id = {r["rule_id"]: r for r in rules}
            assert by_id[created_ids[0]]["over_limit_paused"] is False
            for rid in created_ids[1:6]:
                assert by_id[rid]["over_limit_paused"] is False
            for rid in created_ids[6:]:
                assert by_id[rid]["over_limit_paused"] is True

            base=datetime(2026,12,1,15,0,tzinfo=UTC)
            for minute,rid in enumerate(created_ids):
                db.execute("UPDATE monitor_rules SET created_at=? WHERE user_id=? AND rule_id=?",[datetime(2026,12,1,14,minute),uid,rid])
            def snapshot(instant):
                return {"NVDA":{"spot_price":160.0,"call_wall":155.0,"put_wall":130.0,"underlying":"NVDA",
                    "snapshot_id":"verified","as_of":instant.isoformat(),"expiration":"2026-12-18","has_walls":True,
                    "source_mode":"advanced_live","is_delayed":False,"delay_minutes":0}}
            alerts = evaluate_us_monitor_rules(
                db,
                structures=snapshot(base),at=base,
                rt=rt,
                publish=False,
            )
            assert {a["rule_id"] for a in alerts} == set(created_ids[1:6])

            db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [uid])
            db.execute("UPDATE monitor_rules SET last_triggered_at = NULL WHERE user_id = ?", [uid])
            invalidate_user_membership_caches(uid, rt)
            admin_alerts = evaluate_us_monitor_rules(
                db,
                structures=snapshot(base+timedelta(minutes=61)),at=base+timedelta(minutes=61),
                rt=rt,
                publish=False,
            )
            assert {a["rule_id"] for a in admin_alerts} == set(created_ids[1:])
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)


def test_concurrent_toctou_gates_enforce_exact_caps(public_workspace, tmp_path) -> None:
    client, db, rt = _make_env(tmp_path)
    try:
        with client:
            reg = client.post("/api/v1/auth/register", json={"username": "race_gate", "password": "password123"})
            uid = reg.json()["user"]["user_id"]
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}
            for k in ("max_monitor_rules", "max_watchlist", "research_pool_monthly", "clips_monthly"):
                _set_override(db, rt, uid, k, 1)

            def _barrier_post(url: str, payloads: list[dict]) -> list[int]:
                barrier = threading.Barrier(len(payloads))
                with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
                    return list(
                        pool.map(
                            lambda p: (barrier.wait(timeout=5.0), client.post(url, headers=hdr, json=p).status_code)[1],
                            payloads,
                        )
                    )

            st_mon = _barrier_post(
                "/api/v1/monitor/rules",
                [{"symbol": s, "rule_type": "PRICE_BELOW", "threshold": 100.0} for s in _SYMBOLS],
            )
            assert st_mon.count(200) == 1 and st_mon.count(403) == 4

            st_wl = _barrier_post("/api/v1/watchlist", [{"symbol": s, "group_name": "并发"} for s in _SYMBOLS])
            assert st_wl.count(200) == 1 and st_wl.count(403) == 4

            st_us = _barrier_post(
                "/api/v1/us/monitor/rules",
                [
                    {
                        "symbol": "NVDA",
                        "underlying_symbol": "NVDA",
                        "asset_class": "EQUITY",
                        "rule_type": "GEX_WALL_TOUCH",
                        "threshold": 150.0 + i,
                    }
                    for i in range(5)
                ],
            )
            assert st_us.count(200) == 1 and st_us.count(403) == 4

            st_pool = _barrier_post("/api/v1/research-pool/add", [{"symbols": [s]} for s in _SYMBOLS[:4]])
            assert st_pool.count(200) == 1 and st_pool.count(403) == 3

            orig_llm = clip_service._call_multimodal_llm

            async def _slow_llm(_txt, _img, _cfg):
                await asyncio.sleep(0.03)
                return None, ""

            clip_service._call_multimodal_llm = _slow_llm  # type: ignore[assignment]
            try:
                auth_u = AuthUser(user_id=uid, username="race_gate", display_name="race_gate", role="trader")

                async def _run_clips() -> list[int]:
                    async def _one(i: int) -> int:
                        try:
                            await intel_parse_clip(
                                ClipParseRequest(title=f"c{i}", raw_text=f"关注 600410 华胜天成 {i}"),
                                user=auth_u,
                                db=db,
                                settings=Settings(),
                            )
                            return 200
                        except HTTPException as exc:
                            return exc.status_code

                    return list(await asyncio.gather(*(_one(i) for i in range(4))))

                st_clips = asyncio.run(_run_clips())
                assert st_clips.count(200) == 1 and st_clips.count(403) == 3
            finally:
                clip_service._call_multimodal_llm = orig_llm  # type: ignore[assignment]
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)
