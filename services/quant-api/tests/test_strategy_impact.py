"""Changes visible to all members must match the administrator's last preview."""

import json

import pytest

from app.domains.strategy import impact
from app.domains.strategy import lifecycle_service as life
from tests.test_adr003_m4_ops_and_contract import _create_user_and_headers
from tests.test_adr003_m4_ops_and_contract import client_and_db as client_and_db
from tests.test_strategy_tracking import SID, VERSION
from tests.test_strategy_tracking import db as db


def proposal(db, pid="case", n=5):
    def measured(rate):
        return {
            "verified_picks": 15,
            "win_rate": rate,
            "avg_close_pct": 0.6,
            "big_noodle_rate": 1.2,
            "portfolio_return_pct": 2.0,
        }

    def evidence(rate):
        return json.dumps(
            {
                **measured(rate),
                "oos_metrics": {**measured(rate), "verified_picks": n},
                "is_metrics": {**measured(rate), "verified_picks": 15 - n},
            }
        )

    db.execute(
        """INSERT INTO strategy_evolution_proposals
          (proposal_id,trade_date,strategy_id,strategy_name,base_version_id,proposed_version_tag,title,
          diagnosis_text,diff_items_json,proposed_params_json,baseline_metrics_json,proposed_metrics_json,attribution_json)
          VALUES (?,'2026-11-27',?,'放量启动',?,'候选二','收紧量比','核对样本','[]',
          ?, ?, ?, ?)""",
        [
            pid,
            SID,
            VERSION,
            json.dumps({"min_vol_mult": 2, "max_vol_mult": 3}),
            evidence(45),
            evidence(55),
            json.dumps({"validation_gate": {"passed": True}}),
        ],
    )


def test_evidence_revision_blocks_approval_even_when_identifier_is_reused(db, monkeypatch):
    proposal(db)
    monkeypatch.setattr(life, "_rescan_or_enqueue_version", lambda *_a, **_kw: False)
    first = impact.preview(db, "case", "adopt")
    assert first.eligible and first.changes
    db.execute(
        """UPDATE strategy_evolution_proposals SET proposed_params_json='{"min_vol_mult":1.8,"max_vol_mult":2.5}'"""
    )
    with pytest.raises(impact.ReviewChanged):
        life.act_on_proposal(db, "case", "adopt", review_key=first.review_key)
    assert db.fetch_scalar("SELECT status FROM strategy_evolution_proposals") == "PROPOSED"
    now = impact.preview(db, "case", "adopt")
    changed = life.act_on_proposal(db, "case", "adopt", review_key=now.review_key)
    assert changed["version_id"] != VERSION
    before = impact.preview(db, VERSION, "rollback")
    assert before.eligible and before.current_version == "候选二"
    db.execute(
        "UPDATE strategy_versions SET promoted_at=CURRENT_TIMESTAMP WHERE version_id=?",
        [changed["version_id"]],
    )
    with pytest.raises(impact.ReviewChanged):
        life.rollback_strategy_version(db, VERSION, review_key=before.review_key)
    actual = impact.preview(db, VERSION, "rollback")
    assert life.rollback_strategy_version(db, VERSION, review_key=actual.review_key)["version_id"] == VERSION
    assert life.rollback_strategy_version(db, VERSION)["unchanged"]
    assert (
        db.fetch_scalar(
            "SELECT count(*) FROM strategy_versions WHERE strategy_id=? AND status='ACTIVE'", [SID]
        )
        == 1
    )


def test_shadow_requires_forward_evidence_and_unverified_proposal_cannot_promote(db, monkeypatch):
    proposal(db, n=2)
    monkeypatch.setattr(life, "_rescan_or_enqueue_version", lambda *_a, **_kw: False)
    preview = impact.preview(db, "case", "adopt")
    assert not preview.eligible
    with pytest.raises(ValueError):
        life.act_on_proposal(db, "case", "adopt")
    preview = impact.preview(db, "case", "shadow")
    assert preview.eligible
    vid = life.act_on_proposal(db, "case", "shadow", review_key=preview.review_key)["version_id"]
    assert not impact.preview(db, vid, "rollback").eligible
    retire = impact.preview(db, vid, "retire")
    life.retire_strategy_version(db, vid, review_key=retire.review_key)
    assert not impact.preview(db, vid, "rollback").eligible


def test_admin_route_revision_and_audit(client_and_db):
    client, db = client_and_db
    proposal(db)
    _, admin = _create_user_and_headers(db, username="reviewer", role="admin")
    _, other = _create_user_and_headers(db, username="viewer", role="trader")
    path = "/api/v1/strategy/impact?ref=case&action=dismiss"
    action = "/api/v1/strategy/evolution/proposals/case/action"
    assert client.get(path, headers=other).status_code == 403
    card = client.get(path, headers=admin)
    assert card.status_code == 200
    assert (
        client.post(action, json={"action": "dismiss", "review_key": "0" * 64}, headers=admin).status_code
        == 409
    )
    assert (
        client.post(
            action, json={"action": "dismiss", "review_key": card.json()["review_key"]}, headers=admin
        ).status_code
        == 200
    )
    assert (
        db.fetch_scalar(
            "SELECT count(*) FROM audit_logs WHERE action='strategy_proposal_action' AND resource_id='case'"
        )
        == 1
    )


def test_empty_benchmark_cannot_be_adopted(db):
    proposal(db)
    db.execute("UPDATE strategy_evolution_proposals SET baseline_metrics_json='{}'")
    assert not impact.preview(db, "case", "adopt").eligible
    assert impact.preview(db, "case", "shadow").eligible


@pytest.mark.parametrize("force", [False, True])
def test_history_before_selected_window_is_never_rewritten(db, monkeypatch, force):
    from datetime import date, timedelta

    from app.domains.strategy import repository
    from app.domains.strategy import verification_service as verify
    from app.engines.strategy_arena import backtest
    from app.engines.strategy_arena.models import MarketHistoryBundle

    dates = [str(date(2026, 9, 1) + timedelta(days=i)) for i in range(41)]
    raw = MarketHistoryBundle(dates, {d: i for i, d in enumerate(dates)}, {}, {}, {}, {}, {}, {}, {})
    for day in [dates[20], dates[-1]]:
        db.execute(
            """INSERT INTO strategy_daily_picks
            (trade_date,version_id,strategy_id,symbol,name,factors_json)
            VALUES (?,?,?,'000001.SZ','示例','{}')""",
            [day, VERSION, SID],
        )
        db.execute(
            """INSERT INTO strategy_pick_outcomes
            (trade_date,version_id,strategy_id,symbol,next_close_pct)
            VALUES (?,?,?,'000001.SZ',2)""",
            [day, VERSION, SID],
        )
    evaluated = []

    def scan(bundle, sid, params, day, **kwargs):
        assert len(bundle.dates) == 41 and len(bundle.evaluation_dates) == 20
        evaluated.append(day)
        return []

    def backtest_candidates(bundle, **kwargs):
        assert len(evaluated) == 20
        backtest.backtest_strategy_params(bundle, SID, {})

    monkeypatch.setattr(verify, "load_market_history_bundle", lambda *a, **k: raw)
    monkeypatch.setattr(
        verify,
        "list_strategy_versions",
        lambda _: [
            {"version_id": VERSION, "strategy_id": SID, "status": "ACTIVE", "version_tag": "v1", "params": {}}
        ],
    )
    monkeypatch.setattr(verify, "build_attribution_and_proposal", backtest_candidates)
    monkeypatch.setattr(backtest, "evaluate_strategy_on_date", scan)
    monkeypatch.setattr(repository, "evaluate_strategy_on_date", scan)
    result = verify.sync_and_verify_strategy_arena(db, days=20, force_rescan=force)
    assert result["history_days"] == 20 and result["start_date"] == dates[21]
    assert evaluated == dates[21:] * 2
    assert db.fetch_scalar("SELECT COUNT(*) FROM strategy_daily_picks") == 1
    assert db.fetchall_dicts(
        "SELECT CAST(trade_date AS VARCHAR) AS day, next_close_pct AS pct FROM strategy_pick_outcomes"
    ) == [{"day": dates[20], "pct": 2}]
    assert raw.evaluation_dates == dates
