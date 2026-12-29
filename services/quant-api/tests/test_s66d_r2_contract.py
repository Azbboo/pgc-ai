"""Admin task identity is independent of billing. Empty causes use original counts."""

from copy import deepcopy
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.domains.review.panoramic.focus_projection import _unavailable, project_archive
from app.domains.review.response_schemas import FocusProgress, FocusWatchlistAiJudge
from app.domains.trading_agent.schemas import AdminAgentTriggerResponse
from app.routes import deduction, trading_agent
from tests.test_s66d_publication import DAY, NOW, SYM, fallback, manifest, seed_agent, sessions, store
from tests.test_s66d_publication import db as db
from tests.test_unified_trading_intel_agent import _make_user

FIELDS = {"kind", "offline_only", "status", "reused", "published_at", "picks_count", "note"}
PATH = "/api/v1/review/focus-watchlist/ai-judge"
TRIGGER = "/api/v1/admin/ops/agent-trigger"


@pytest.mark.parametrize("schema", [AdminAgentTriggerResponse, FocusProgress])
def test_b6_required_fields(schema):
    doc = schema.model_json_schema()
    assert FIELDS <= set(doc["required"])
    assert set(doc["properties"]["kind"].get("enum", [])) == {"AUTO", "MANUAL", "REPLAY"}


@pytest.mark.parametrize("case", ["AUTO", "REPLAY", "MANUAL", "sync"])
def test_b6_offline_is_not_a_kind(db, monkeypatch, case):
    app = FastAPI()
    for module in (deduction, trading_agent):
        app.include_router(module.router, prefix="/api/v1")
        app.dependency_overrides[module.get_db] = lambda: db
    client = TestClient(app)
    monkeypatch.setattr(sessions, "now_cn", lambda: NOW + timedelta(days=1 if case == "REPLAY" else 0))
    headers = {"Authorization": "Bearer " + _make_user(db, "ops_r2", role="admin")[1]}
    db.execute(
        """INSERT OR IGNORE INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        VALUES (?, '600001.SH','样本',10,10,10,10,10,0,100,10)""",
        [DAY],
    )

    def trigger():
        if case == "MANUAL":
            r = client.post(PATH, headers=headers, json=dict(trade_date=DAY, client_request_id="request"))
            assert r.status_code == 202
        else:
            slot = "PREMARKET_0845" if case == "sync" else "POSTMARKET_1730"
            r = client.post(
                TRIGGER, headers=headers, json=dict(trade_date=DAY, slot_kind=slot, offline_only=True)
            )
            assert r.status_code == 200
        return r.json()

    def poll(rid):
        r = client.get(f"{PATH}/{rid}", headers=headers)
        assert r.status_code == 200
        return r.json()

    if case == "sync":
        monkeypatch.setattr(trading_agent, "run_scheduled_slot", AsyncMock(return_value=dict(skipped=True)))
        skipped = trigger()
        assert FIELDS <= skipped.keys() and skipped["status"] == "SKIPPED"
        assert skipped["picks_count"] is None and skipped["published_at"] is None
        return

    def publish(rid):
        row = store.claim(db, rid)
        m = manifest(db, True)
        store.bind_input(db, row, m)

        def save(tx):
            seed_agent(tx, row)
            tx.execute(
                """INSERT INTO intel_agent_picks (pick_id,run_id,trade_date,symbol,name)
                          VALUES('one',?,?,?,'样本')""",
                [row["agent_run_id"], DAY, SYM],
            )

        store.publish(db, row, m, fallback(m), save)

    if case == "MANUAL":
        publish(store.enqueue(db, DAY, "AUTO")["run_id"])
    queued = trigger()
    rid = queued["run_id"]
    before = poll(rid)
    publish(rid)
    after = poll(rid)
    if case != "REPLAY":
        reused = trigger()
        assert reused.get("reused") and reused["run_id"] == rid
        assert all(reused[k] == after.get(k) for k in FIELDS - {"reused"})
    for r in [queued, before, after]:
        assert FIELDS <= r.keys()
        assert r["kind"] == case and r["offline_only"] is (case != "MANUAL")
    assert before["picks_count"] is None and before["status"] == "QUEUED"
    assert after["status"] == "COMPLETED"
    assert after["picks_count"] == (1 if case == "AUTO" else None)
    assert bool(after["published_at"]) is (case != "REPLAY")


@pytest.mark.parametrize("status", ["UNAVAILABLE", "UNARCHIVED", "NOT_PUBLISHED"])
def test_b7_missing_counts_are_unknown(status):
    judge = _unavailable(DAY, True, status)["focus_watchlist"]["ai_judge"]
    assert judge.get("empty_reason") == status
    assert judge["candidate_count"] is None and judge["rejected_count"] is None


@pytest.mark.parametrize(
    "case,expected",
    [
        ("hard", "RISK_TIGHTENED"),
        ("soft", "RISK_TIGHTENED"),
        ("rule", "RULE_EMPTY"),
        ("reject", "MODEL_ALL_REJECTED"),
        ("reject_banned", "MODEL_ALL_REJECTED"),
        ("kept", None),
        ("risk_no_call", "RISK_TIGHTENED"),
    ],
)
def test_b7_project_original_counts(db, case, expected):
    m = manifest(db, case == "rule")
    head = dict(kind="AUTO", run_id="a", status="COMPLETED", published_at=NOW, cutoff_at=NOW)
    invoked = case not in ("risk_no_call", "rule")
    run = dict(call_started_at=NOW if invoked else None, model_used="", market_mainline_summary="")
    head["degrade_label"] = ""
    rows = fallback(m)["rows"]
    if rows:
        rows[0]["quant_facts"].update(ret_5d=3, main_net_yi=1)
        rows[0].update(
            final_tier="B",
            source_codes=["B1"],
            ai_verdict="KEEP" if invoked else None,
            mainline_role="容量中军",
            catalyst_grade="DIFFUSION",
            verdict_reason="观察承接",
            invalidation="分歧",
        )
    if invoked:
        rejected = dict(
            rows[0], symbol="600003.SH", final_tier="REJECTED", final_rank=None, ai_verdict="REJECT"
        )
        if case.startswith("reject"):
            rows = []
        rows.append(rejected)
    head["candidate_count"] = len(rows)
    hard = [SYM] if case in ("hard", "risk_no_call") else ["600003.SH"] if case == "reject_banned" else []
    soft = [SYM] if case == "soft" else []
    current = dict(focus_watchlist=dict(hard_blocked_symbols=hard, soft_warning_symbols=soft))
    original = deepcopy(rows)
    focus = project_archive(head, (run, m, rows), public=True, current=current)["focus_watchlist"]
    judge = focus["ai_judge"]
    assert "empty_reason" in judge and judge["empty_reason"] == expected
    assert judge["candidate_count"] == len(rows) and judge["rejected_count"] == int(invoked)
    assert judge["stale"] is (expected == "RISK_TIGHTENED")
    assert original == rows
    assert bool(focus["tier_b"]) == (case == "kept")
    assert len(focus["rejected_items"]) == int(invoked)
    FocusWatchlistAiJudge.model_validate(judge)


def test_a1_r1_archive_is_incompatible(db):
    from app.domains.review.panoramic.focus_projection import ArchiveError, read_archive
    from tests.test_s66d_r1_publication import publish

    publish(db)
    db.execute("UPDATE daily_focus_ai_runs SET ruleset_version='focus-v6.2'")
    with pytest.raises(ArchiveError, match="ARCHIVE_CHANGED"):
        read_archive(db, store.published(db, DAY))


def test_b6_generated_202_is_pollable():
    from scripts.export_openapi import render_generated_ts

    ref = {"$ref": "#/components/schemas/FocusProgress"}
    operation = {"responses": {"202": {"content": {"application/json": {"schema": ref}}}}}
    output = render_generated_ts({"paths": {PATH: {"post": operation}}})
    assert 'response: components["schemas"]["FocusProgress"];' in output
