"""Weekly member outcomes from committed facts. Never read titles, symbols, notes or report bodies."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from statistics import median
from typing import Any

from pydantic import BaseModel

from app.domains.account.research_events import boundary, local_day
from app.storage.duckdb_client import DuckDBClient


class CycleWeek(BaseModel):
    monday: date
    through: date
    active: int
    previous_active: int
    returning: int
    retained_pct: float | None
    discovered: int
    planned: int
    checking: int
    completed: int
    completed_plans: int
    checks: int
    without_evidence: int
    unknown_outcome: int
    unlinked: int
    untracked: int
    stale: int
    missing: int
    dated: int
    stale_pct: float | None
    confirmations: int
    timed_plans: int
    median_minutes: float | None
    correct: int
    false_positive: int
    missed: int
    quiet: int
    false_pct: float | None
    missed_pct: float | None
    delivered: int
    merged: int
    useful: int
    noise: int
    rules_reports: int
    platform_reports: int
    personal_reports: int
    priced: int
    cost: float | None
    per_report: float | None


class MemberCycles(BaseModel):
    as_of: str
    test_accounts: int
    weeks: list[CycleWeek]


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def percent(n: int, d: int) -> float | None:
    return round(n * 100 / d, 1) if d else None


@dataclass
class Bucket:
    members: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    counters: Counter = field(default_factory=Counter)
    plans: set[tuple[str, str]] = field(default_factory=set)
    timings: list[float] = field(default_factory=list)
    prices: list[float] = field(default_factory=list)
    assessments: dict[tuple[str, str, int, str], str] = field(default_factory=dict)

    def read(self, item: dict[str, Any]) -> None:
        uid = item["user_id"]
        plan = (uid, item["plan_id"])
        discovered = item["discovered_at"]
        confirmed = item["confirmed_at"]
        instant = item["recorded_at"]
        linked = discovered is not None and discovered < confirmed
        c = self.counters
        if item["scenario"] is None:
            self.members["planned"].add(uid)
            if item["revision"] == 1:
                c["first"] += 1
                if linked:
                    self.timings.append((confirmed - discovered).total_seconds() / 60)
            return
        self.members["checking"].add(uid)
        c["check"] += 1
        c[item["observed"]] += 1
        if item["alert_field"]:
            self.assessments[(*plan, item["generation"], item["alert_field"])] = item["alert_result"]
        # Exclusive reasons within the check sample. Only a positive match on
        # all conditions, or one decisive rejection, resolves a scenario.
        if not item["conclusive"]:
            c["indeterminate"] += 1
        elif not linked:
            c["unlinked"] += 1
        elif not item["tracked_at"] or not confirmed < item["tracked_at"] < instant:
            c["untracked"] += 1
        else:
            self.members["completed"].add(uid)
            self.plans.add(plan)

    def summary(self, start: date, today: date, previous: Bucket) -> CycleWeek:
        current = self.members["active"]
        prior = previous.members["active"]
        returning = len(current & prior)
        c = self.counters
        labels = Counter(self.assessments.values())
        comparable = c["stale"] + c["current"]
        priced = len(self.prices)
        return CycleWeek(
            monday=start,
            through=min(today, start + timedelta(days=6)),
            active=len(current),
            previous_active=len(prior),
            returning=returning,
            retained_pct=percent(returning, len(prior)),
            discovered=len(self.members["discovered"]),
            planned=len(self.members["planned"]),
            checking=len(self.members["checking"]),
            completed=len(self.members["completed"]),
            completed_plans=len(self.plans),
            checks=c["all_checks"],
            without_evidence=max(0, c["all_checks"] - c["check"]),
            unknown_outcome=c["indeterminate"],
            unlinked=c["unlinked"],
            untracked=c["untracked"],
            stale=c["stale"],
            missing=c["missing"] + c["unknown"],
            dated=comparable,
            stale_pct=percent(c["stale"], comparable),
            confirmations=c["first"],
            timed_plans=len(self.timings),
            median_minutes=round(median(self.timings), 1) if self.timings else None,
            correct=labels["hit"],
            false_positive=labels["false"],
            missed=labels["miss"],
            quiet=labels["quiet"],
            false_pct=percent(labels["false"], labels["hit"] + labels["false"]),
            missed_pct=percent(labels["miss"], labels["hit"] + labels["miss"]),
            delivered=c["alerts"],
            merged=c["merged"],
            useful=c["useful"],
            noise=c["noise"],
            rules_reports=c["rules"],
            platform_reports=c["platform"],
            personal_reports=c["personal"],
            priced=priced,
            cost=round(sum(self.prices), 6) if priced else None,
            per_report=round(sum(self.prices) / priced, 6) if priced else None,
        )


_MEMBERS = """WITH members AS (
    SELECT u.user_id FROM users u
    WHERE u.role='trader' AND u.user_id NOT IN ('','user-demo-trader')
    AND NOT EXISTS(SELECT 1 FROM admin_metric_exclusions x WHERE x.user_id=u.user_id)
) """

# Deliberate member actions. Background runs and automatic pickups do not count.
_ACTIVITY = (
    ("user_plan_versions", "recorded_at", "CASE WHEN action='check' THEN 'check' ELSE 'plans' END", "AND action <> 'connect'"),
    ("user_discovery_decisions", "recorded_at", "'discovery'", "AND choice='follow'"),
    ("user_thesis_versions", "recorded_at", "'research'", ""),
    ("user_research_notes", "created_at", "'discovery'", ""),
    # Early installations seeded rows with MANUAL. Count an actual member addition, even if removed later.
    (
        "(SELECT actor_user_id AS user_id,created_at FROM audit_logs WHERE category='user_action'"
        " AND action='watchlist_add' AND resource_type='watchlist' AND outcome='SUCCESS') watched",
        "created_at",
        "'discovery'",
        "",
    ),
    ("user_trade_journal", "recorded_at", "'journal'", ""),
    ("user_us_journal", "recorded_at", "'journal'", ""),
    ("user_market_studies", "recorded_at", "'study'", ""),
    (
        "user_research_actions",
        "recorded_at",
        "'research'",
        "AND action IN ('create','edit','resume','retry')",
    ),
)


def report(db: DuckDBClient, weeks: int, at: datetime | None = None) -> MemberCycles:
    instant = at or datetime.now(UTC)
    now = instant.astimezone(UTC).replace(tzinfo=None) if instant.tzinfo else instant
    today = local_day(now)
    current = monday(today)
    first = boundary(current - timedelta(weeks=weeks - 1), 0)
    buckets = defaultdict(Bucket)
    tests = int(db.fetch_scalar("SELECT COUNT(*) FROM admin_metric_exclusions") or 0)
    activity = " UNION ALL ".join(
        f"SELECT user_id,{ts} AS moment,{kind} AS category FROM {table} WHERE {ts}>=? AND {ts}<=? {where}"
        for table, ts, kind, where in _ACTIVITY
    )
    rows = db.fetchall_dicts(
        _MEMBERS
        + f""", events AS ({activity})
        SELECT user_id, CAST(date_trunc('week',moment+INTERVAL '8 hours') AS DATE) AS w,
               category,COUNT(*) AS n FROM events JOIN members USING(user_id) GROUP BY 1,2,3""",
        [first - timedelta(weeks=1), now] * len(_ACTIVITY),
    )
    for r in rows:
        group = buckets[r["w"]]
        group.members["active"].add(r["user_id"])
        if r["category"] == "discovery":
            group.members["discovered"].add(r["user_id"])
        if r["category"] == "check":
            group.counters["all_checks"] += r["n"]
    for r in db.fetchall_dicts(
        _MEMBERS
        + """
        SELECT p.user_id,p.plan_id,p.generation,p.scenario,p.revision,p.observed,p.recorded_at,
               p.discovered_at,p.confirmed_at,p.tracked_at,p.conclusive,p.alert_field,p.alert_result
        FROM user_plan_measures p JOIN members USING(user_id)
        WHERE p.recorded_at>=? AND p.recorded_at<=?
        ORDER BY p.recorded_at,p.revision""",
        [first, now],
    ):
        buckets[monday(local_day(r["recorded_at"]))].read(r)
    for r in db.fetchall_dicts(
        _MEMBERS
        + """
        SELECT CAST(date_trunc('week',first_at+INTERVAL '8 hours') AS DATE) AS w,
               COUNT(*) AS n,SUM(hits-1) AS merged,
               COUNT(*) FILTER (WHERE feedback='useful') AS useful,
               COUNT(*) FILTER (WHERE feedback='noise') AS noise
        FROM user_alert_history JOIN members USING(user_id)
        WHERE first_at>=? AND first_at<=? GROUP BY 1""",
        [first, now],
    ):
        buckets[r["w"]].counters.update(
            alerts=int(r["n"]), merged=int(r["merged"]), useful=int(r["useful"]), noise=int(r["noise"])
        )
    for r in db.fetchall_dicts(
        _MEMBERS
        + """
        SELECT r.recorded_at, r.provider, u.est_cost_cny
        FROM user_research_reports r JOIN members USING(user_id)
        LEFT JOIN ai_usage_events u ON u.user_id=r.user_id AND u.usage_id=r.attempt_id AND u.status='OK'
        WHERE r.recorded_at>=? AND r.recorded_at<=?""",
        [first, now],
    ):
        b = buckets[monday(local_day(r["recorded_at"]))]
        b.counters[r["provider"]] += 1
        amount = r["est_cost_cny"]
        if r["provider"] == "platform" and amount is not None and isfinite(amount) and amount >= 0:
            b.prices.append(float(amount))
    return MemberCycles(
        as_of=now.replace(tzinfo=UTC).isoformat(),
        test_accounts=tests,
        weeks=[
            buckets[w].summary(w, today, buckets[w - timedelta(weeks=1)])
            for w in (current - timedelta(weeks=i) for i in range(weeks))
        ],
    )
