"""Weekly resolution uses server instants. Labels, drafts, background tasks and hits are distinct."""

from datetime import UTC, datetime, timedelta

import pytest

from app.domains.admin.cycles import report
from app.domains.review.plan_measurements import quote_state
from tests.test_plan_versions import PLAN, SYMBOL, change
from tests.test_plan_versions import desk as desk

# Sunday 16:00 UTC is the start of a new week in Shanghai.
FIRST = datetime(2026, 12, 6, 16)
NOW = FIRST.replace(tzinfo=UTC) + timedelta(days=2)


def member(db, uid, role="trader"):
    db.execute(
        """INSERT INTO users(user_id,username,display_name,password_hash,role)
       VALUES (?,?,'展示名','disabled',?)""",
        [uid, uid, role],
    )


def activity(db, uid, plan, revision, at, kind="check"):
    db.execute(
        """INSERT INTO user_plan_versions VALUES (?,?,?,'600410.SH',?,'{}',?)""",
        [uid, plan, revision, kind, at],
    )


def measured(
    db,
    uid,
    plan=PLAN,
    revision=2,
    minute=10,
    *,
    conclusive=True,
    tracked=True,
    discovery=True,
    outcome="hit",
    sample="current",
    action="check",
):
    at = FIRST + timedelta(minutes=minute)
    confirm = FIRST + timedelta(minutes=1)
    activity(db, uid, plan, revision, at, action)
    db.execute(
        """INSERT INTO user_plan_measures VALUES (?,?,?,1,?,?,?,?,?,?,?,?,?)""",
        [
            uid,
            plan,
            revision,
            0 if action == "check" else None,
            FIRST if discovery else None,
            confirm,
            FIRST + timedelta(minutes=9) if tracked else None,
            at,
            conclusive,
            sample,
            "target" if outcome else None,
            outcome,
        ],
    )


def test_week_boundary_repeated_actions_latest_label_and_missing_coverage(desk):
    _, _, db = desk
    for uid in ("a", "b", "c", "staff", "testing", "user-demo-trader"):
        member(db, uid, "admin" if uid == "staff" else "trader")
    db.execute("INSERT INTO admin_metric_exclusions VALUES ('testing','staff',?)", [FIRST])
    for uid in ("staff", "testing", "user-demo-trader"):
        measured(db, uid)
    for uid in ("a", "b"):
        activity(db, uid, "prior", 1, FIRST - timedelta(seconds=1), "save")
    measured(db, "a", revision=1, action="save", minute=1, outcome=None, tracked=False)
    measured(db, "a", revision=2, outcome="false")
    measured(db, "a", revision=3, minute=11, outcome="hit", sample="stale")
    measured(db, "a", plan="another", outcome="miss", sample="missing")
    measured(db, "b", minute=7, outcome=None)  # future tracking cannot complete this check
    measured(db, "b", plan="unlinked", discovery=False, outcome="false")
    measured(db, "c", conclusive=False, outcome="unknown")
    activity(db, "c", "legacy", 1, FIRST)
    summary = report(db, 2, NOW)
    w, prior = summary.weeks
    assert summary.test_accounts == 1
    assert w.monday.isoformat() == "2026-12-07" and prior.through.isoformat() == "2026-12-06"
    assert w.completed == 1 and w.completed_plans == 2 and w.active == 3 and w.checking == 3
    assert w.checks == 7 and w.untracked == w.unlinked == w.unknown_outcome == w.without_evidence == 1
    assert w.returning == 2 and w.retained_pct == 100 and prior.retained_pct is None
    assert w.stale == 1 and w.dated == 5 and w.stale_pct == 20 and w.missing == 1
    assert w.correct == w.false_positive == w.missed == 1 and w.false_pct == w.missed_pct == 50
    assert w.median_minutes == 1 and w.timed_plans == 1 and w.per_report is None
    assert prior.median_minutes is None and prior.false_pct is None
    assert not any(x in summary.model_dump_json() for x in ["600410.SH", PLAN, "展示名", "staff", "testing"])


def test_check_and_alert_assessment_are_atomic_and_bound_to_one_owner_version(desk):
    client, user, db = desk
    member(db, user.user_id)
    db.execute(
        "INSERT INTO user_watchlists (user_id,symbol,created_at) VALUES (?,?,?)",
        [user.user_id, SYMBOL, datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=10)],
    )
    # Starter rows can be marked MANUAL by earlier releases. Only the affirmative action counts.
    assert report(db, 1).weeks[0].discovered == 0
    db.execute(
        """INSERT INTO audit_logs (log_id,actor_user_id,category,resource_type,resource_id,action,outcome,created_at)
           VALUES ('watch-add',?,'user_action','watchlist',?,'watchlist_add','SUCCESS',?)""",
        [user.user_id, SYMBOL, datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=10)],
    )
    db.execute("DELETE FROM user_watchlists WHERE user_id=?", [user.user_id])
    assert sum(w.discovered for w in report(db, 2).weeks) == 1
    assert change(client).status_code == 200
    version = client.get("/user/plans").json()[0]["version"]
    link = {"plan_id": PLAN, "plan_version": version, "field": "target", "confirmed": True}
    rule = client.post(
        "/monitor/rules",
        json={
            "symbol": SYMBOL,
            "rule_type": "PRICE_ABOVE",
            "name": "样本",
            "threshold": 12,
            "plan_link": link,
        },
    )
    assert rule.status_code == 200
    alert = {"field": "target", "rule_id": rule.json()["rule_id"], "outcome": "miss"}

    def assess(rev, **changes):
        return change(
            client,
            "check",
            rev,
            scenario=0,
            results=["no", "unknown"],
            memo="私密",
            alert={**alert, **changes},
        )

    assert assess(1, field="low").status_code == 409
    assert assess(1, rule_id="another").status_code == 409
    assert assess(1).status_code == 200
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_plan_measures") == 2
    w = report(db, 2).weeks[0]
    assert w.completed == 1 and w.missed == 1 and w.false_pct is None and w.median_minutes >= 10
    assert change(client, revision=2).status_code == 200
    assert assess(3).status_code == 409
    assert report(db, 1).weeks[0].completed == 1
    assert "私密" not in report(db, 1).model_dump_json()


def test_no_report_or_price_is_not_an_observed_zero(desk):
    _, _, db = desk
    member(db, "one")
    for i, provider in enumerate(["personal", "rules", "platform", "platform"]):
        db.execute(
            """INSERT INTO user_research_reports VALUES ('one',?,1,?,'digest',0,?,?,?,'{}')""",
            [str(i), str(i), provider, FIRST, FIRST],
        )
    db.execute(
        """INSERT INTO ai_usage_events(usage_id,user_id,agent_role,engine_mode,status,est_cost_cny,created_at)
        VALUES ('2','one','research_deep','平台研究','OK',0.15,?)""",
        [FIRST],
    )
    w = report(db, 1, NOW).weeks[0]
    assert w.personal_reports == w.rules_reports == w.priced == 1 and w.platform_reports == 2
    assert w.per_report == pytest.approx(0.15)
    assert w.active == 0 and w.missed_pct is None and w.stale_pct is None
    assert quote_state({"day": "2026-12-04"}, FIRST) == "current"
    assert quote_state({"day": "2026-12-03"}, FIRST) == "stale"
    assert quote_state(None, FIRST) == "missing"
