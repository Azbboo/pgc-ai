"""AI Usage Telemetry & Admin Analytics Service (Feature #24, pure-OLTP)."""

from __future__ import annotations

import logging
import math
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.domains.audit.redaction import redact_sensitive
from app.domains.membership.entitlement import _parse_dt
from app.storage.duckdb_client import DuckDBClient

logger = logging.getLogger("pgc_ai.ai_usage")

_ROLE_LABELS: dict[str, str] = {
    "analyst": "个股诊股",
    "sentinel": "盯盘哨兵",
    "reviewer": "盘后复盘",
    "us_options_copilot": "美股期权分析",
    "us_options_draft": "期权策略草案",
    "strategy_evolution": "策略进化润色",
    "clip_parser": "复盘剪报拆解",
    "kol_review": "选手点评研判",
    "copilot": "AI副驾驶",
}

_LLM_ENGINE_MARKERS = ("大模型", "LLM", "视觉大模型", "大模型拆解", "大模型+量化双引擎")


def _is_llm_engine(engine_mode: str) -> bool:
    clean = (engine_mode or "").strip()
    if not clean:
        return False
    upper = clean.upper()
    return upper == "LLM" or any(marker in clean for marker in _LLM_ENGINE_MARKERS)


def _canonical_engine_bucket(engine_mode: str, status: str) -> tuple[str, str] | None:
    clean = (engine_mode or "").strip()
    if not clean and status == "RATE_LIMITED":
        return None
    if _is_llm_engine(clean):
        return ("LLM", "外部大模型")
    return ("BUILTIN", "内置规则引擎")


def _safe_round(val: float, digits: int = 2) -> float:
    if not math.isfinite(val):
        return 0.0
    return round(val, digits)


def record_ai_usage_event(
    db: DuckDBClient | None,
    *,
    user_id: str | None,
    agent_role: str,
    symbol: str = "",
    engine_mode: str = "",
    model_name: str = "",
    status: str = "OK",
    latency_ms: int | None = None,
    created_at: datetime | None = None,
) -> str | None:
    """Best-effort pure-OLTP insert into `ai_usage_events`; never crashes caller."""
    if db is None:
        return None
    usage_id = str(uuid.uuid4())
    clean_uid = (user_id or "").strip() or None
    clean_role = (agent_role or "copilot").strip().lower()[:32] or "copilot"
    clean_symbol = (symbol or "").strip().upper()[:32]
    clean_engine = (engine_mode or "").strip()[:32]
    clean_model = (model_name or "").strip()[:80]
    clean_status = (status or "OK").strip().upper()[:24] or "OK"
    clean_latency = max(0, int(latency_ms)) if latency_ms is not None else None
    ts = (created_at or datetime.now(UTC)).replace(tzinfo=None)
    try:
        db.execute(
            """
            INSERT INTO ai_usage_events (
                usage_id, user_id, agent_role, symbol, engine_mode,
                model_name, status, latency_ms, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                usage_id,
                clean_uid,
                clean_role,
                clean_symbol,
                clean_engine,
                clean_model,
                clean_status,
                clean_latency,
                ts,
            ],
        )
        return usage_id
    except Exception as exc:
        logger.warning("Failed to record ai_usage_event (%s/%s): %s", clean_role, clean_status, redact_sensitive(exc))
        return None


def _resolve_user_plans(db: DuckDBClient, user_ids: list[str], now: datetime) -> dict[str, str]:
    if not user_ids:
        return {}
    plan_rows = db.fetchall_dicts("SELECT plan_code, enabled FROM membership_plans")
    plan_enabled: dict[str, bool] = {"free": True, "pro": True, "vip": True}
    for pr in plan_rows:
        code = str(pr.get("plan_code") or "").strip().lower()
        if code:
            plan_enabled[code] = bool(pr.get("enabled", True))

    placeholders = ", ".join("?" for _ in user_ids)
    mem_rows = db.fetchall_dicts(
        f"SELECT user_id, plan_code, status, expires_at FROM user_memberships WHERE user_id IN ({placeholders})",
        user_ids,
    )
    out = {uid: "free" for uid in user_ids}
    for m in mem_rows:
        uid = str(m.get("user_id") or "")
        if not uid:
            continue
        raw_plan = str(m.get("plan_code") or "free").strip().lower()
        raw_status = str(m.get("status") or "ACTIVE").strip().upper()
        exp = _parse_dt(m.get("expires_at"))
        if raw_status == "ACTIVE" and (exp is None or exp > now) and plan_enabled.get(raw_plan, False):
            out[uid] = raw_plan
    return out


def get_ai_usage_dashboard(
    db: DuckDBClient,
    *,
    days: int = 14,
    agent_role: str | None = None,
    top_limit: int = 10,
) -> dict[str, Any]:
    """Aggregate AI usage events (pure-OLTP, pure-Python UTC bucketing, zero NaN/Inf)."""
    window_days = max(1, min(90, int(days)))
    limit_top = max(1, min(50, int(top_limit)))
    now = datetime.now(UTC).replace(tzinfo=None)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    series_start = today_start - timedelta(days=window_days - 1)

    sql = (
        "SELECT usage_id, user_id, agent_role, symbol, engine_mode, model_name, "
        "status, latency_ms, created_at "
        "FROM ai_usage_events WHERE created_at >= ?"
    )
    params: list[Any] = [series_start]
    clean_role_filter = (agent_role or "").strip().lower()
    if clean_role_filter:
        sql += " AND LOWER(agent_role) = ?"
        params.append(clean_role_filter)
    sql += " ORDER BY created_at DESC"

    rows = db.fetchall_dicts(sql, params)

    daily_map: dict[date, dict[str, int]] = {}
    for offset in range(window_days):
        d = (series_start + timedelta(days=offset)).date()
        daily_map[d] = {
            "total": 0,
            "ok": 0,
            "rate_limited": 0,
            "error": 0,
            "llm_calls": 0,
            "fallback_calls": 0,
        }

    total_calls = 0
    ok_calls = 0
    rate_limited_calls = 0
    error_calls = 0
    llm_calls = 0
    fallback_calls = 0
    latency_sum = 0
    latency_cnt = 0

    role_stats: dict[str, dict[str, int]] = {}
    engine_stats: dict[str, dict[str, Any]] = {}
    user_stats: dict[str, dict[str, Any]] = {}

    for r in rows:
        total_calls += 1
        st = str(r.get("status") or "OK").strip().upper()
        role = str(r.get("agent_role") or "copilot").strip().lower() or "copilot"
        eng = str(r.get("engine_mode") or "").strip()
        lat = r.get("latency_ms")
        lat_val: int | None = None
        if lat is not None:
            try:
                cand = int(lat)
                if cand >= 0:
                    lat_val = cand
                    latency_sum += cand
                    latency_cnt += 1
            except (TypeError, ValueError):
                lat_val = None

        if st == "RATE_LIMITED":
            rate_limited_calls += 1
        elif st == "ERROR":
            error_calls += 1
        else:
            ok_calls += 1

        bucket = _canonical_engine_bucket(eng, st)
        if bucket is not None:
            eng_code, eng_label = bucket
            if eng_code == "LLM":
                llm_calls += 1
            else:
                fallback_calls += 1
            es = engine_stats.setdefault(eng_code, {"engine_mode": eng_code, "label": eng_label, "count": 0})
            es["count"] += 1

        rs = role_stats.setdefault(
            role,
            {"count": 0, "ok_count": 0, "rate_limited_count": 0, "error_count": 0},
        )
        rs["count"] += 1
        if st == "RATE_LIMITED":
            rs["rate_limited_count"] += 1
        elif st == "ERROR":
            rs["error_count"] += 1
        else:
            rs["ok_count"] += 1

        dt = _parse_dt(r.get("created_at"))
        if dt is not None:
            day_key = dt.date()
            if day_key in daily_map:
                dm = daily_map[day_key]
                dm["total"] += 1
                if st == "RATE_LIMITED":
                    dm["rate_limited"] += 1
                elif st == "ERROR":
                    dm["error"] += 1
                else:
                    dm["ok"] += 1
                if bucket is not None:
                    if bucket[0] == "LLM":
                        dm["llm_calls"] += 1
                    else:
                        dm["fallback_calls"] += 1

        uid = str(r.get("user_id") or "").strip()
        if uid:
            us = user_stats.setdefault(
                uid,
                {
                    "total_calls": 0,
                    "ok_calls": 0,
                    "rate_limited_calls": 0,
                    "latency_sum": 0,
                    "latency_cnt": 0,
                    "last_call_dt": None,
                },
            )
            us["total_calls"] += 1
            if st == "RATE_LIMITED":
                us["rate_limited_calls"] += 1
            elif st != "ERROR":
                us["ok_calls"] += 1
            if lat_val is not None:
                us["latency_sum"] += lat_val
                us["latency_cnt"] += 1
            if dt is not None and (us["last_call_dt"] is None or dt > us["last_call_dt"]):
                us["last_call_dt"] = dt

    avg_latency_ms = _safe_round(latency_sum / latency_cnt, 1) if latency_cnt > 0 else 0.0

    daily_trend = [
        {"date": d.isoformat(), **daily_map[d]}
        for d in sorted(daily_map.keys())
    ]

    by_role = []
    for role_key, rs in sorted(role_stats.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        share = _safe_round((rs["count"] * 100.0) / total_calls, 1) if total_calls > 0 else 0.0
        by_role.append(
            {
                "agent_role": role_key,
                "label": _ROLE_LABELS.get(role_key, role_key),
                "count": rs["count"],
                "ok_count": rs["ok_count"],
                "rate_limited_count": rs["rate_limited_count"],
                "error_count": rs["error_count"],
                "share_pct": share,
            }
        )

    eng_total = sum(int(v["count"]) for v in engine_stats.values())
    by_engine = []
    for eng_item in sorted(engine_stats.values(), key=lambda x: (-x["count"], x["engine_mode"])):
        cnt = int(eng_item["count"])
        share = _safe_round((cnt * 100.0) / eng_total, 1) if eng_total > 0 else 0.0
        by_engine.append(
            {
                "engine_mode": eng_item["engine_mode"],
                "label": eng_item["label"],
                "count": cnt,
                "share_pct": share,
            }
        )

    ranked_uids = [
        uid
        for uid, _ in sorted(
            user_stats.items(),
            key=lambda kv: (-kv[1]["total_calls"], -kv[1]["ok_calls"], kv[0]),
        )[:limit_top]
    ]
    user_info_map: dict[str, dict[str, str]] = {}
    if ranked_uids:
        placeholders = ", ".join("?" for _ in ranked_uids)
        urows = db.fetchall_dicts(
            f"SELECT user_id, username, display_name FROM users WHERE user_id IN ({placeholders})",
            ranked_uids,
        )
        for ur in urows:
            uid = str(ur.get("user_id") or "")
            if uid:
                user_info_map[uid] = {
                    "username": str(ur.get("username") or uid),
                    "display_name": str(ur.get("display_name") or ur.get("username") or uid),
                }
    user_plan_map = _resolve_user_plans(db, ranked_uids, now)

    top_users = []
    for uid in ranked_uids:
        us = user_stats[uid]
        uinfo = user_info_map.get(uid, {"username": uid, "display_name": uid})
        u_avg_lat = _safe_round(us["latency_sum"] / us["latency_cnt"], 1) if us["latency_cnt"] > 0 else 0.0
        last_dt = us["last_call_dt"]
        top_users.append(
            {
                "user_id": uid,
                "username": uinfo["username"],
                "display_name": uinfo["display_name"],
                "plan_code": user_plan_map.get(uid, "free"),
                "total_calls": us["total_calls"],
                "ok_calls": us["ok_calls"],
                "rate_limited_calls": us["rate_limited_calls"],
                "avg_latency_ms": u_avg_lat,
                "last_call_at": last_dt.isoformat() if isinstance(last_dt, datetime) else None,
            }
        )

    return {
        "days": window_days,
        "total_calls": total_calls,
        "ok_calls": ok_calls,
        "rate_limited_calls": rate_limited_calls,
        "error_calls": error_calls,
        "llm_calls": llm_calls,
        "fallback_calls": fallback_calls,
        "avg_latency_ms": avg_latency_ms,
        "daily_trend": daily_trend,
        "by_role": by_role,
        "by_engine": by_engine,
        "top_users": top_users,
    }
