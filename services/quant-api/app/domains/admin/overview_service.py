"""Admin Operations Overview Service (Feature #20: online, DAU/WAU/MAU, plan mix, AI & health)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.config import Settings
from app.domains.admin.service import get_system_status_summary
from app.domains.audit.presence import get_online_user_ids
from app.domains.membership.entitlement import _parse_dt
from app.domains.membership.schedule import active_term
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

_AI_AUDIT_ACTIONS = ("ai_diagnose", "ai_sentinel", "ai_daily_review", "ai_quota_exceeded")


def _safe_date(val: Any) -> date | None:
    dt = _parse_dt(val)
    return dt.date() if dt is not None else None


def get_admin_overview(
    db: DuckDBClient,
    settings: Settings,
    *,
    days: int = 14,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Compute platform KPIs, multi-day activity series, plan mix, AI stats & system health."""
    window_days = max(1, min(90, int(days)))
    now = datetime.now(UTC).replace(tzinfo=None)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_date = today_start.date()
    cut_7d = now - timedelta(days=7)
    cut_14d = now - timedelta(days=14)
    cut_30d = now - timedelta(days=30)

    runtime = rt or get_redis_runtime(settings)
    raw_online_ids = get_online_user_ids(within_seconds=300, rt=runtime, settings=settings)

    user_rows = db.fetchall_dicts(
        "SELECT user_id, status, last_active_at, last_login_at, created_at FROM users"
    )
    all_user_ids = {str(u["user_id"]) for u in user_rows if u.get("user_id")}
    online_ids = raw_online_ids & all_user_ids

    new_today = 0
    dau_ids: set[str] = set(online_ids)
    wau_ids: set[str] = set(online_ids)
    mau_ids: set[str] = set(online_ids)
    dormant_14d = 0
    dormant_30d = 0
    new_users_by_day: dict[date, int] = {}
    active_by_day: dict[date, set[str]] = {}

    def _mark_active(d: date | None, uid: str) -> None:
        if d is not None:
            active_by_day.setdefault(d, set()).add(uid)

    for u in user_rows:
        uid = str(u["user_id"])
        status_val = str(u.get("status") or "active").strip().lower()
        created_dt = _parse_dt(u.get("created_at"))
        last_active_dt = _parse_dt(u.get("last_active_at"))
        last_login_dt = _parse_dt(u.get("last_login_at"))

        if created_dt is not None:
            c_day = created_dt.date()
            new_users_by_day[c_day] = new_users_by_day.get(c_day, 0) + 1
            if created_dt >= today_start:
                new_today += 1

        _mark_active(_safe_date(last_active_dt), uid)
        _mark_active(_safe_date(last_login_dt), uid)

        eff_active = last_active_dt or last_login_dt
        if eff_active is not None:
            if eff_active >= today_start:
                dau_ids.add(uid)
            if eff_active >= cut_7d:
                wau_ids.add(uid)
            if eff_active >= cut_30d:
                mau_ids.add(uid)

        dormant_ref = last_active_dt or last_login_dt or created_dt
        if status_val == "active" and uid not in online_ids and dormant_ref is not None:
            if dormant_ref < cut_14d:
                dormant_14d += 1
            if dormant_ref < cut_30d:
                dormant_30d += 1

    series_start = today_start - timedelta(days=window_days - 1)
    history_cutoff = series_start - timedelta(days=30)

    login_rows = db.fetchall_dicts(
        "SELECT user_id, created_at FROM login_events WHERE outcome = 'SUCCESS' AND created_at >= ?",
        [history_cutoff],
    )
    for lr in login_rows:
        uid = str(lr.get("user_id") or "")
        if uid:
            _mark_active(_safe_date(lr.get("created_at")), uid)

    audit_act_rows = db.fetchall_dicts(
        "SELECT actor_user_id, created_at FROM audit_logs WHERE actor_user_id IS NOT NULL AND created_at >= ?",
        [history_cutoff],
    )
    for ar in audit_act_rows:
        uid = str(ar.get("actor_user_id") or "")
        if uid:
            _mark_active(_safe_date(ar.get("created_at")), uid)

    for uid in online_ids:
        _mark_active(today_date, uid)

    daily_activity: list[dict[str, Any]] = []
    for offset in range(window_days):
        day_dt = (series_start + timedelta(days=offset)).date()
        dau_set = active_by_day.get(day_dt, set())
        wau_set: set[str] = set()
        for k in range(7):
            wau_set |= active_by_day.get(day_dt - timedelta(days=k), set())
        mau_set: set[str] = set()
        for k in range(30):
            mau_set |= active_by_day.get(day_dt - timedelta(days=k), set())
        daily_activity.append(
            {
                "date": day_dt.isoformat(),
                "dau": len(dau_set),
                "wau": len(wau_set),
                "mau": len(mau_set),
                "new_users": new_users_by_day.get(day_dt, 0),
            }
        )

    plan_rows = db.fetchall_dicts("SELECT plan_code, enabled FROM membership_plans")
    plan_enabled: dict[str, bool] = {"free": True, "pro": True, "vip": True}
    plan_distribution: dict[str, int] = {"free": 0, "pro": 0, "vip": 0}
    for pr in plan_rows:
        code = str(pr.get("plan_code") or "").strip().lower()
        if code:
            plan_enabled[code] = bool(pr.get("enabled", True))
            plan_distribution.setdefault(code, 0)

    mem_rows = db.fetchall_dicts("SELECT user_id, plan_code, status, expires_at, resume_json FROM user_memberships")
    mem_by_uid = {str(m["user_id"]): m for m in mem_rows if m.get("user_id")}

    for uid in all_user_ids:
        m = mem_by_uid.get(uid)
        eff_plan = "free"
        if m:
            m = active_term(m, now)
            raw_plan = str(m.get("plan_code") or "free").strip().lower()
            raw_status = str(m.get("status") or "ACTIVE").strip().upper()
            exp = _parse_dt(m.get("expires_at"))
            if raw_status == "ACTIVE" and (exp is None or exp > now) and plan_enabled.get(raw_plan, False):
                eff_plan = raw_plan
        plan_distribution[eff_plan] = plan_distribution.get(eff_plan, 0) + 1

    ev_rows = db.fetchall_dicts(
        "SELECT status, COUNT(*) AS cnt FROM ai_usage_events WHERE created_at >= ? GROUP BY status",
        [today_start],
    )
    ev_total = sum(int(r.get("cnt") or 0) for r in ev_rows)
    ev_429 = sum(
        int(r.get("cnt") or 0)
        for r in ev_rows
        if str(r.get("status") or "").strip().upper() == "RATE_LIMITED"
    )

    placeholders = ", ".join("?" for _ in _AI_AUDIT_ACTIONS)
    aud_rows = db.fetchall_dicts(
        f"""
        SELECT action, outcome, COUNT(*) AS cnt
        FROM audit_logs
        WHERE created_at >= ? AND action IN ({placeholders})
        GROUP BY action, outcome
        """,
        [today_start, *_AI_AUDIT_ACTIONS],
    )
    aud_total = sum(int(r.get("cnt") or 0) for r in aud_rows)
    aud_429 = sum(
        int(r.get("cnt") or 0)
        for r in aud_rows
        if str(r.get("action") or "") == "ai_quota_exceeded"
        or str(r.get("outcome") or "").strip().upper() == "RATE_LIMITED"
    )

    system_health = get_system_status_summary(db, settings)
    system_health["redis_enabled"] = bool(runtime.is_redis_enabled)
    system_health["oltp_backend"] = "postgresql" if settings.database_url.strip() else "duckdb"
    recent_jobs = system_health.get("recent_jobs") or []
    system_health["latest_sync_job"] = recent_jobs[0] if recent_jobs else None

    return {
        "online_count": len(online_ids),
        "total_users": len(user_rows),
        "new_today": new_today,
        "dau": len(dau_ids),
        "wau": len(wau_ids),
        "mau": len(mau_ids),
        "dormant_14d": dormant_14d,
        "dormant_30d": dormant_30d,
        "daily_activity": daily_activity,
        "plan_distribution": plan_distribution,
        "today_ai_calls": max(ev_total, aud_total),
        "today_ai_429": max(ev_429, aud_429),
        "system_health": system_health,
    }
