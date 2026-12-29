"""Immutable decision batches. Only the current lease owner can commit results."""

import hashlib
import json
import re
import uuid
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta

from fastapi import HTTPException

from app.domains.market import sessions
from app.infra.oltp_store import PostgresOLTPStore

from .focus_ai_ranker import validate_publication
from .focus_qualification import cutoff

RULES = "focus-v6.4"
PROMPT = "grounded-2"
DONE = ("COMPLETED", "DEGRADED", "BUDGET_CAPPED")
ACTIVE = ("QUEUED", "RUNNING")
CLOCK = "(CLOCK_TIMESTAMP() AT TIME ZONE 'UTC')"


class LostLease(Exception):
    pass


def json_text(data):
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"), default=str
    )


def digest(data):
    return hashlib.sha256(json_text(data).encode()).hexdigest()


def pg(db):
    return isinstance(getattr(db, "oltp", db), PostgresOLTPStore)


def now_utc():
    return sessions.now_cn().astimezone(UTC).replace(tzinfo=None)


@contextmanager
def transaction(db):
    if not pg(db) and db.read_only:
        raise PermissionError("read only")
    with db.oltp_transaction() as tx:
        yield tx


def clock(db):
    return CLOCK if pg(db) else "CAST(current_timestamp AT TIME ZONE 'UTC' AS TIMESTAMP)"


def find(db, run_id, *, lock=False):
    suffix = " FOR UPDATE" if pg(db) and lock else ""
    return db.fetchone_dict("SELECT * FROM daily_focus_ai_runs WHERE run_id=?" + suffix, [run_id])


def published(db, day, as_of=None):
    suffix = " AND published_at<=?" if as_of else ""
    return db.fetchone_dict(
        """SELECT run_id,input_digest,status,published_at,cutoff_at,kind,ruleset_version,
                candidate_count,selected_count,degrade_label
            FROM daily_focus_ai_runs WHERE market='CN_A' AND trade_date=? AND published_at IS NOT NULL"""
        + suffix
        + " ORDER BY published_at DESC,run_id DESC LIMIT 1",
        [day] + ([as_of] if as_of else []),
    )


def auto(db, day):
    return db.fetchone_dict("SELECT * FROM daily_focus_ai_runs WHERE trade_date=? AND kind='AUTO'", [day])


def enqueue(db, day, kind, client_id="", *, offline=False):
    if kind not in ("AUTO", "MANUAL", "REPLAY") or (
        kind != "AUTO" and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", client_id)
    ):
        raise HTTPException(422, "请求编号无效")
    key = kind + ":" + (day if kind == "AUTO" else client_id)
    with transaction(db) as tx:
        if pg(tx):
            # Serialize day-level admission, including the empty-day case.
            getattr(tx, "oltp", tx).execute(
                "SELECT pg_advisory_xact_lock(66093,?)", [date.fromisoformat(day).toordinal()]
            )
        existing = tx.fetchone_dict(
            "SELECT * FROM daily_focus_ai_runs WHERE trade_date=? AND request_key=?", [day, key]
        )
        if existing:
            return dict(existing, reused=True)
        if tx.fetch_scalar(
            "SELECT count(*) FROM daily_focus_ai_runs WHERE trade_date=? AND status IN ('QUEUED','RUNNING')",
            [day],
        ):
            raise HTTPException(409, "该日已有研判任务")
        if kind == "MANUAL" and not (auto(tx, day) or {}).get("published_at"):
            raise HTTPException(409, "收盘首版尚未发布")
        now = now_utc()
        if kind != "AUTO" and tx.fetch_scalar(
            """SELECT count(*) FROM daily_focus_ai_runs
           WHERE trade_date=? AND kind=? AND created_at>?""",
            [day, kind, now - timedelta(minutes=1)],
        ):
            raise HTTPException(429, "请稍后再试")
        rid = str(uuid.uuid4())
        agent = "run_" + uuid.uuid4().hex[:24] if kind == "AUTO" else None
        tx.execute(
            """INSERT INTO daily_focus_ai_runs(run_id,trade_date,kind,request_key,agent_run_id,status,
            created_at,cutoff_at,ruleset_version,prompt_version,policy_json)
            VALUES(?,?,?,?,?,'QUEUED',?,?,?,?,?)""",
            [
                rid,
                day,
                kind,
                key,
                agent,
                now,
                cutoff(day),
                RULES,
                PROMPT,
                json_text({"offline_only": offline or kind == "REPLAY"}),
            ],
        )
        return find(tx, rid)


def request_judge(db, day, client_id, *, whole=False, offline=False):
    now = sessions.now_cn()
    try:
        d = date.fromisoformat(day)
        if str(d) != day or d > now.date() or not sessions.session_day(d):
            raise ValueError
    except (TypeError, ValueError):
        raise HTTPException(422, "请指定已收盘交易日") from None
    if d == now.date() and now_utc() < cutoff(day):
        raise HTTPException(409, "当日研判尚未开始")
    if not db.fetch_scalar("SELECT count(*) FROM screener_daily_snapshot WHERE trade_date=?", [day]):
        raise HTTPException(422, "该日无收盘记录")
    kind = "REPLAY" if d < now.date() else "AUTO" if whole else "MANUAL"
    row = enqueue(db, day, kind, client_id, offline=offline)
    view = status_view(row, db)
    if whole:
        view["asynchronous"] = True
    return view


def iso(value):
    return value.isoformat() + "Z" if value else None


def status_view(row, db=None):
    count = None
    if db is not None and row["kind"] == "AUTO" and row["status"] in DONE and row["published_at"]:
        count = db.fetch_scalar(
            """SELECT count(p.pick_id) FROM agent_runs a LEFT JOIN intel_agent_picks p
               ON p.run_id=a.run_id AND p.trade_date=a.trade_date AND p.market=a.market
               WHERE a.run_id=? AND a.trade_date=? AND a.market='CN_A' AND a.status='COMPLETED'
               AND a.run_kind='SCHEDULED_POSTMARKET' GROUP BY a.run_id""",
            [row["agent_run_id"], row["trade_date"]],
        )
    return dict(
        run_id=row["run_id"],
        trade_date=str(row["trade_date"]),
        kind=row["kind"],
        status=row["status"],
        cutoff_at=iso(row["cutoff_at"]),
        published_at=iso(row["published_at"]),
        offline_only=row["kind"] == "REPLAY" or bool(json.loads(row["policy_json"]).get("offline_only")),
        note=row["degrade_label"] or "",
        reused=bool(row.get("reused")),  # Admission property of this request, not of the stored run.
        picks_count=count,
    )


def sample(db, run_id, manifest):
    def observation(doc):
        stamp = datetime.fromisoformat(doc["observed_at"])
        if stamp.tzinfo is None:
            raise ValueError("Missing time zone")
        return stamp.astimezone(UTC).replace(tzinfo=None)

    serialized = json_text(manifest)
    with transaction(db) as tx:
        row = find(tx, run_id, lock=True)
        if not row or row["kind"] != "AUTO" or row["status"] != "QUEUED":
            return False
        try:
            stamp = observation(manifest)
            if (
                stamp > row["cutoff_at"]
                or manifest["trade_date"] != str(row["trade_date"])
                or stamp.replace(tzinfo=UTC).astimezone(sessions.CN).date() != row["trade_date"]
                or manifest["rules"] != RULES
                or manifest["prompt"] != PROMPT
            ):
                return False
            if row["input_digest"]:
                prior = json.loads(row["input_manifest_json"])
                if digest(prior) != row["input_digest"] or stamp <= observation(prior):
                    return False
        except (KeyError, TypeError, ValueError):
            return False
        return bool(
            tx.execute_returning_one(
                f"""UPDATE daily_focus_ai_runs SET input_manifest_json=?,input_digest=?
          WHERE run_id=? AND status='QUEUED' AND cutoff_at>={clock(tx)} RETURNING run_id""",
                [serialized, digest(manifest), run_id],
            )
        )


def work(db, limit=32):
    at = clock(db)
    return db.fetchall_dicts(f"""SELECT run_id,trade_date,kind,post_commit_effects_status FROM daily_focus_ai_runs
        WHERE (status='QUEUED' AND cutoff_at<={at}) OR (status='RUNNING' AND lease_until<={at})
        OR (published_at IS NOT NULL AND post_commit_effects_status='PENDING')
        ORDER BY created_at,run_id LIMIT {int(limit)}""")


def claim(db, run_id):
    with transaction(db) as tx:
        row = find(tx, run_id, lock=True)
        if not row or row["status"] not in ACTIVE:
            return None
        at = clock(tx)
        return tx.execute_returning_one(
            f"""UPDATE daily_focus_ai_runs SET status='RUNNING',
            claim_no=claim_no+1,started_at=coalesce(started_at,{at}),lease_until={at}+INTERVAL '12 minutes'
            WHERE run_id=? AND cutoff_at<={at} AND (status='QUEUED' OR
            (status='RUNNING' AND lease_until<={at})) RETURNING *""",
            [run_id],
        )


def owned(tx, row, changes, args, condition="", params=()):
    # Lock first. A no-op row lock can delay execution without creating a new tuple.
    find(tx, row["run_id"], lock=True)
    rows = tx.execute_returning_dicts(
        f"""UPDATE daily_focus_ai_runs SET {changes}
       WHERE run_id=? AND claim_no=? AND status='RUNNING'
       AND lease_until>{clock(tx)} {condition} RETURNING run_id""",
        [*args, row["run_id"], row["claim_no"], *params],
    )
    if len(rows) != 1:
        raise LostLease


def mark_call(db, row, role="focus_pool_judge"):
    if (
        row["kind"] == "REPLAY"
        or status_view(row)["offline_only"]
        or role not in ("daily_briefing", "focus_pool_judge")
    ):
        raise LostLease
    with transaction(db) as tx:
        current = find(tx, row["run_id"], lock=True)
        stages = json.loads(current["usage_summary_json"])
        if (
            current["kind"] != row["kind"]
            or current["input_digest"] != row["input_digest"]
            or (
                role == "daily_briefing"
                and (
                    current["kind"] != "AUTO"
                    or (current["call_started_at"] and stages.get("focus_pool_judge", {}).get("started"))
                )
            )
            or status_view(current)["offline_only"]
            or role in stages
            or not current["input_digest"]
            or str(current["trade_date"]) != str(sessions.now_cn().date())
        ):
            raise LostLease
        stages[role] = {"started": True}
        first = role == "focus_pool_judge"
        owned(
            tx,
            row,
            ("call_started_at=" + clock(tx) + "," if first else "") + "usage_summary_json=?",
            [json_text(stages)],
            "AND call_started_at IS NULL" if first else "",
        )
    return True


def receipt(db, row, role, diag):
    with transaction(db) as tx:
        stages = json.loads(find(tx, row["run_id"], lock=True)["usage_summary_json"])
        stages[role] = {
            k: diag.get(k)
            for k in (
                "http_status",
                "provider_usage",
                "content_accepted",
                "reject_reason_codes",
                "status_str",
                "model_name",
                "total_tokens",
                "prompt_tokens",
                "completion_tokens",
                "metering_status",
                "attempts",
                "usage_legs",
            )
        }
        owned(tx, row, "usage_summary_json=?", [json_text(stages)])


def finish_missing(db, row, code, label, *, retry=False):
    with transaction(db) as tx:
        status = "QUEUED" if retry else "FAILED"
        owned(
            tx,
            row,
            "status=?,degrade_code=?,degrade_label=?,lease_until=NULL,finished_at=?",
            [status, code, label, None if retry else now_utc()],
        )


def bind_input(db, row, manifest):
    with transaction(db) as tx:
        owned(
            tx,
            row,
            "input_manifest_json=?,input_digest=?",
            [json_text(manifest), digest(manifest)],
            "AND call_started_at IS NULL AND input_digest IS NULL",
        )
    row.update(input_digest=digest(manifest), input_manifest_json=json_text(manifest))


def publish(db, row, manifest, result, save_agent=None):
    policy = manifest["base"]["quota_policy"]
    rows = result["rows"]
    status = result["status"]
    if digest(manifest) != row["input_digest"] or status not in DONE or row["ruleset_version"] != RULES:
        raise ValueError("INVALID_MANIFEST")
    if set(manifest.get("hard_veto", {})) - set(manifest["base"]["hard_blocked_symbols"]):
        raise ValueError("VETO_MISMATCH")
    validate_publication(
        manifest["pool"],
        policy,
        rows,
        manifest["base"]["hard_blocked_symbols"],
        accepted=status == "COMPLETED" and bool(rows) and row["kind"] != "REPLAY",
    )
    selected = sum(r["final_tier"] in ("A", "B", "C") for r in rows)
    formal = row["kind"] != "REPLAY"
    with transaction(db) as tx:
        current = find(tx, row["run_id"], lock=True)
        if (
            not current
            or current["claim_no"] != row["claim_no"]
            or current["status"] != "RUNNING"
            or current["input_digest"] != row["input_digest"]
            or current["kind"] != row["kind"]
            or current["trade_date"] != row["trade_date"]
            or current["agent_run_id"] != row["agent_run_id"]
        ):
            raise LostLease
        if row["kind"] == "AUTO":
            save_agent(tx)
            if not tx.fetch_scalar(
                """SELECT count(*) FROM agent_runs WHERE run_id=? AND trade_date=?
                AND market='CN_A' AND run_kind='SCHEDULED_POSTMARKET' AND status='COMPLETED'""",
                [row["agent_run_id"], row["trade_date"]],
            ):
                raise ValueError("AGENT_BINDING")
        now = now_utc()
        pending = pg(db) and row["kind"] == "AUTO" and not status_view(row)["offline_only"]
        owned(
            tx,
            row,
            """status=?,finished_at=?,published_at=?,lease_until=NULL,candidate_count=?,selected_count=?,
              policy_json=?,mainlines_json=?,risk_snapshot_json=?,model_used=?,market_mainline_summary=?,
              degrade_code=?,degrade_label=?,post_commit_effects_status=?""",
            [
                status,
                now,
                now if formal else None,
                len(rows),
                selected,
                json_text({**policy, "offline_only": status_view(row)["offline_only"]}),
                json_text(manifest["lines"]),
                json_text(manifest["base"]),
                result.get("model", "")[:80],
                result.get("summary", ""),
                result.get("code", ""),
                result.get("label", ""),
                "PENDING" if pending else "SKIPPED",
            ],
            "AND input_digest=?",
            [row["input_digest"]],
        )
        for item in rows:
            values = [
                item.get(k)
                for k in (
                    "symbol",
                    "name",
                    "quant_tier",
                    "quant_rank",
                    "ai_verdict",
                    "requested_tier",
                    "final_tier",
                    "final_rank",
                    "mainline_role",
                    "catalyst_grade",
                )
            ]
            extra = [
                item.get(k) or "" for k in ("decision_code", "mainline_tag", "verdict_reason", "invalidation")
            ]
            facts = dict(item["quant_facts"], model_decision_code=item.get("model_decision_code"))
            tx.execute(
                """INSERT INTO daily_focus_ai_verdicts(run_id,symbol,name,quant_tier,quant_rank,ai_verdict,
                requested_tier,final_tier,final_rank,mainline_role,catalyst_grade,decision_code,mainline_tag,
                verdict_reason,invalidation,source_codes_json,eligible_tiers_json,evidence_ids_json,quant_facts_json)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [
                    row["run_id"],
                    *values,
                    *extra,
                    json_text(item["source_codes"]),
                    json_text(item["eligible_tiers"]),
                    json_text(item.get("evidence_ids", [])),
                    json_text(facts),
                ],
            )
        if len(rows) != tx.fetch_scalar(
            "SELECT count(*) FROM daily_focus_ai_verdicts WHERE run_id=?", [row["run_id"]]
        ):
            raise ValueError("DETAIL_COUNT")


def details(db, run_id):
    data = db.fetchall_dicts(
        "SELECT * FROM daily_focus_ai_verdicts WHERE run_id=? ORDER BY quant_tier,quant_rank", [run_id]
    )
    for r in data:
        for key in ("quant_facts", "source_codes", "eligible_tiers"):
            r[key] = json.loads(r.pop(key + "_json"))
    return data


def poll(db, run_id):
    row = find(db, run_id)
    if not row:
        raise HTTPException(404, "未找到研判记录")
    view = status_view(row, db)
    if row["kind"] == "REPLAY" and row["status"] in DONE:
        from .focus_projection import project_replay

        view["result"] = project_replay(db, row)
        if view["result"]["risk_status"] == "UNAVAILABLE":
            view["note"] = view["result"]["ai_judge"]["note"]
    return view


def project(db, head, *, public, current=None, archive=None):
    from .focus_projection import project_archive, read_archive

    return project_archive(head, archive or read_archive(db, head), public=public, current=current)
