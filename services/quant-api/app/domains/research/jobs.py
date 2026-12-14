"""Quote before authorizing a bounded queue entry. A quote never starts inference."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import HTTPException

from app.domains.market.sessions import domestic_day
from app.domains.monitor.preferences import Row, stamp, utcnow
from app.domains.research import billing, evidence, workspace
from app.domains.research.spec import Control, Scope, Submit, Task, fingerprint, moment
from app.storage.duckdb_client import DuckDBClient


def priority(spec: Task, now: datetime) -> int:
    if spec.scope.challenge or spec.scope.style == "risk":
        return 0
    if moment(spec.expires) <= now + timedelta(hours=2):
        return 1
    if spec.frequency == "once" and spec.scope.level != "deep":
        return 2
    if spec.frequency != "once":
        return 3
    return 4


def digest(scope: Scope, route: str | None) -> str:
    return fingerprint({"scope": scope.model_dump(), "route": route})


def source_digest(scope: Scope, data: Row, route: str | None) -> str:
    return fingerprint(
        {
            "rules": 5,
            "request": digest(scope, route),
            "data": {k: v for k, v in data.items() if k not in ("until", "from_news")},
        }
    )


def estimate(db: DuckDBClient, owner: str, spec: Task, now: datetime | None = None) -> Row:
    now = now or utcnow()
    start = max(now, moment(spec.starts)) if spec.starts else now
    expires = moment(spec.expires)
    if start >= expires or expires - now > timedelta(days=366):
        raise HTTPException(422, "请核对开始与结束时间，最长一年")
    scope = spec.scope
    if not scope.to_day:
        mask = ",".join("?" for _ in scope.symbols)
        symbols = {
            r[0]
            for r in db.fetchall_tuples(
                f"""SELECT symbol FROM stock_directory WHERE symbol IN ({mask})
                UNION SELECT symbol FROM screener_daily_snapshot WHERE symbol IN ({mask})""",
                scope.symbols * 2,
            )
        }
        if set(scope.symbols) - symbols:
            raise HTTPException(422, "部分证券不在可查范围内，请核对股票代码")
    price = billing.tariff(db, owner, scope)
    data = evidence.gather(db, owner, scope, now)
    cost = price["cost"]
    issue = price["issue"]
    planned = schedule(spec, now)
    if planned is None:
        issue = "calendar"
    elif planned >= expires:
        issue = "window"
    if cost > spec.budget and not issue:
        issue = "budget"
    previous = db.fetchone_dict(
        """SELECT job_id,revision,recorded_at FROM user_research_reports
           WHERE user_id=? AND digest=? AND recorded_at BETWEEN ? AND ? ORDER BY recorded_at DESC LIMIT 1""",
        [owner, source_digest(scope, data, price["route"]), now - timedelta(minutes=30), now],
    )
    tag = digest(scope, price["route"])
    quotes = {r["symbol"]: r for r in data["quotes"]}
    return {
        "ticket": fingerprint([owner, tag, spec.model_dump(), cost]),
        "first_at": stamp(planned) if planned else None,
        "depth": scope.level,
        "roles": scope.roles,
        "provider": scope.provider,
        "priority": priority(spec, now),
        "cost": cost,
        "maximum": spec.limit * cost,
        "remaining": price["remaining"],
        "issue": issue,
        "hour_reset": price["hour_reset"],
        "day_reset": price["day_reset"],
        "from_day": data["start"],
        "day": data["day"],
        "events": data["event_count"],
        "cutoff": data["until"],
        "symbols": [
            {
                "symbol": code,
                "name": (quotes.get(code) or {}).get("name") or code[:6],
                "covered": bool((quotes.get(code) or {}).get("close")),
            }
            for code in scope.symbols
        ],
        "materials": [
            {
                "title": r["title"],
                "revision": r["revision"],
                "truncated": r["truncated"],
                "excerpt": r["excerpt"],
            }
            for r in data["materials"]
        ],
        "memories": [r["content"] for r in data["memories"]],
        "method": data["method"]["title"] if data["method"] else None,
        "issues": data["issues"],
        "covered": sum(bool(r.get("close")) for r in data["quotes"]),
        "reuse": {
            "key": previous["job_id"],
            "revision": previous["revision"],
            "at": stamp(previous["recorded_at"]),
        }
        if previous
        else None,
    }


def schedule(spec: Task, now: datetime) -> datetime | None:
    from app.domains.account.research_events import boundary, local_day

    start = max(now, moment(spec.starts)) if spec.starts else now
    if spec.frequency == "close":
        day = domestic_day(local_day(start) - timedelta(days=1))
        return max(start, boundary(day) + timedelta(minutes=5)) if day else None
    return start


def _allowed(issue: str | None) -> None:
    if issue:
        raise HTTPException(
            409,
            {
                "calendar": "下一交易日待确认，暂不能安排收盘任务",
                "window": "截止前没有可用收盘时段，请延长时间",
                "hour": "小时额度不足，请稍后再试",
                "day": "每日额度不足，请稍后再试",
                "budget": "费用超过任务上限，请缩小范围或重新确认上限",
                "no_service": "所选模型尚不可用，可选择规则核验",
            }.get(issue, "当前研究服务不可用，请重新核对或改用规则核验"),
        )


def _check_personal(tx: DuckDBClient, owner: str, scope: Scope, expected: str) -> None:
    if scope.provider != "personal":
        return
    from app.domains.membership.activation import lock_owner

    lock_owner(tx, owner)
    service = billing.route(tx, owner, scope)
    if not service or digest(scope, service.signature()) != expected:
        raise HTTPException(409, "服务授权已改变，请核对后重新提交")


def submit(db: DuckDBClient, owner: str, change: Submit) -> Row:
    spec = change.proposal
    now = utcnow()
    key = change.key
    existing = db.fetchone_dict("SELECT * FROM user_research_jobs WHERE user_id=? AND job_id=?", [owner, key])
    if existing and not change.revision and existing["spec"] == spec.model_dump_json():
        return workspace.present(existing)
    if existing and (existing["revision"] != change.revision or existing["status"] in workspace.FINAL):
        raise workspace.conflict()
    if not existing and change.revision:
        raise workspace.conflict()
    quote = estimate(db, owner, spec, now)
    _allowed(quote["issue"])
    if quote["ticket"] != change.ticket:
        raise workspace.conflict()
    spent = existing["spent"] if existing else 0
    finished = existing["finished"] if existing else 0
    if spent + quote["cost"] > spec.budget or finished >= spec.limit:
        raise HTTPException(422, "次数与费用上限须覆盖既有用量及下一轮执行")
    planned = schedule(spec, now)
    if planned is None or planned >= moment(spec.expires):
        raise HTTPException(422, "截止前没有可用执行窗口")
    price = billing.tariff(db, owner, spec.scope)
    tag = digest(spec.scope, price["route"])
    if fingerprint([owner, tag, spec.model_dump(), price["cost"]]) != change.ticket:
        raise workspace.conflict()
    row = existing or {
        "revision": 0,
        "user_id": owner,
        "job_id": key,
        "finished": 0,
        "spent": 0,
        "created_at": now,
    }
    with db.oltp_transaction() as tx:
        _check_personal(tx, owner, spec.scope, tag)
        updated = workspace.change(
            tx,
            row,
            "edit" if existing else "create",
            now,
            status="queued",
            priority=quote["priority"],
            spec=spec.model_dump_json(),
            digest=tag,
            authorized_cost=quote["cost"],
            scheduled_at=planned,
            expires_at=moment(spec.expires),
        )
        if existing:
            billing.refund(tx, row, "edit", now)
    if row.get("attempt_id"):
        billing.reconcile(db, row["attempt_id"])
    return workspace.present(updated)


def control(db: DuckDBClient, owner: str, body: Control) -> Row:
    now = utcnow()
    row = workspace.get(db, owner, body.key)
    if row["revision"] != body.revision:
        raise workspace.conflict()
    allowed = {
        "pause": {"queued", "running"},
        "resume": {"paused"},
        "retry": {"failed", "blocked"},
        "cancel": {"queued", "paused", "running", "failed", "blocked"},
    }
    if row["status"] not in allowed[body.action]:
        raise workspace.conflict()
    patch: Row = {"status": {"pause": "paused", "cancel": "cancelled"}.get(body.action, "queued")}
    if patch["status"] == "queued":
        spec = workspace.proposal(row)
        price = billing.tariff(db, owner, spec.scope)
        _allowed(price["issue"])
        if price["cost"] != row["authorized_cost"] or digest(spec.scope, price["route"]) != row["digest"]:
            raise HTTPException(409, "服务或计价已变，请修改并重新确认任务")
        if row["spent"] + price["cost"] > spec.budget:
            _allowed("budget")
        if spec.scope.basis == "frozen":
            evidence.existing(db, owner, spec.scope)
        else:
            evidence.personal(db, owner, spec.scope)
        planned = schedule(spec, now)
        if planned is None:
            _allowed("calendar")
        patch["scheduled_at"] = max(row["scheduled_at"], planned)
        if patch["scheduled_at"] >= row["expires_at"]:
            raise HTTPException(409, "本期已截止，请修改时间或另建任务")
    with db.oltp_transaction() as tx:
        if patch["status"] == "queued":
            _check_personal(tx, owner, spec.scope, row["digest"])
        saved = workspace.change(tx, row, body.action, now, **patch)
        billing.refund(tx, row, body.action, now)
    if row.get("attempt_id"):
        billing.reconcile(db, row["attempt_id"])
    return workspace.present(saved)


def report_source(
    db: DuckDBClient, owner: str, key: str, revision: int | None
) -> tuple[str, str, str | None]:
    if revision is None:
        raise HTTPException(422, "请选择报告版本")
    report = workspace.report(db, owner, key, revision)
    snapshot = report["evidence"]
    rules = report["analysis"]
    lines = [report["scope"]["question"], rules["summary"], *rules["counter"]]
    for section in rules["roles"]:
        lines.extend([section["title"], *section["facts"], *section["checks"], *section["gaps"]])
    if report["model"]:
        model = report["model"]
        lines.extend(
            [
                "模型解读 · 待核对",
                model["conclusion"],
                *model["reasons"],
                *model["counter"],
                *model["missing"],
            ]
        )
    return (
        "\n".join(lines),
        f"研究报告 · 第 {revision} 版 · " + report["recorded_at"],
        (snapshot["symbols"][0] if len(snapshot["symbols"]) == 1 else None),
    )
