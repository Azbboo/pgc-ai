"""Current research queue and execution counts. No prompts, symbols, identities or report bodies."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta

from pydantic import BaseModel

from app.domains.monitor.preferences import stamp, utcnow
from app.storage.duckdb_client import DuckDBClient

CAUSE = {
    "price_changed": "模型或计价变化",
    "lease": "执行超时",
    "inactive": "账号已暂停",
    "inference": "未取得有效回答",
    "unavailable": "研究服务不可用",
    "source_changed": "证据或授权变化",
    "delivery": "保存报告失败",
    "hour": "小时额度不足",
    "day": "当日额度不足",
    "budget": "达到任务上限",
    "deadline": "超过截止时间",
    "platform_limit": "达到平台预算",
    "no_service": "模型服务未配置",
}


class QueueCounts(BaseModel):
    as_of: str
    ready: int
    urgent: int
    delayed: int
    oldest_seconds: int | None
    running: int
    stale: int
    deferred: int
    scheduled: int
    paused: int
    blocked: int
    failed: int
    causes: dict[str, int]
    refunds: int
    platform: int
    personal: int
    rules: int
    failed_24h: int
    blocked_24h: int
    retries_24h: int
    released_24h: int


def current(db: DuckDBClient, now: datetime | None = None) -> QueueCounts:
    now = now or utcnow()
    start = now - timedelta(hours=24)
    c = Counter()
    causes = Counter()
    oldest = None
    rows = db.fetchall_dicts("""SELECT j.status,j.scheduled_at,j.expires_at,j.priority,j.lease_until,j.issue,
                      u.status AS member_state FROM user_research_jobs j LEFT JOIN users u USING(user_id)
                      WHERE j.status IN ('queued','running','paused','blocked','failed')""")
    for row in rows:
        state = row["status"]
        if (
            row["expires_at"] <= now
            or (state == "running" and (not row["lease_until"] or row["lease_until"] <= now))
            or (state in ("queued", "running") and row["member_state"] != "active")
        ):
            c["stale"] += 1
        elif state == "queued":
            if row["scheduled_at"] > now:
                c["deferred" if row["issue"] == "waiting_close" else "scheduled"] += 1
            else:
                wait = int((now - row["scheduled_at"]).total_seconds())
                oldest = max(wait, oldest or 0)
                c["ready"] += 1
                c["urgent"] += int(row["priority"] <= 2)
                c["delayed"] += int(wait >= 300)
        else:
            c[state] += 1
            if state in ("blocked", "failed"):
                causes[CAUSE.get(row["issue"], "其他未完成原因")] += 1
    for row in db.fetchall_dicts(
        """SELECT action,COUNT(*) AS n FROM user_research_actions
            WHERE recorded_at>=? AND recorded_at<=? AND action IN ('failed','blocked','retry')
            GROUP BY action""",
        [start, now],
    ):
        c[row["action"] + "_today"] = row["n"]
    for row in db.fetchall_dicts(
        """SELECT provider,COUNT(*) AS n FROM user_research_reports
            WHERE recorded_at>=? AND recorded_at<=? GROUP BY provider""",
        [start, now],
    ):
        c[row["provider"]] = row["n"]
    counts = db.fetchone_dict(
        """SELECT COUNT(*) FILTER(WHERE status='refund') AS refunds,
                COUNT(*) FILTER(WHERE status='released' AND reserved>0 AND updated_at>=? AND updated_at<=?) AS released
                FROM user_research_billing""",
        [start, now],
    )
    return QueueCounts(
        as_of=stamp(now),
        ready=c["ready"],
        urgent=c["urgent"],
        delayed=c["delayed"],
        oldest_seconds=oldest,
        running=c["running"],
        stale=c["stale"],
        deferred=c["deferred"],
        scheduled=c["scheduled"],
        paused=c["paused"],
        blocked=c["blocked"],
        failed=c["failed"],
        causes=dict(causes.most_common()),
        refunds=counts["refunds"],
        platform=c["platform"],
        personal=c["personal"],
        rules=c["rules"],
        failed_24h=c["failed_today"],
        blocked_24h=c["blocked_today"],
        retries_24h=c["retry_today"],
        released_24h=counts["released"],
    )
