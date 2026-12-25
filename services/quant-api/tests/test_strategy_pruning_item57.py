"""Item 57: exercise current operations against both new and not-yet-migrated databases."""

import json
from datetime import datetime
from unittest.mock import MagicMock, Mock

import pytest
from fastapi import HTTPException

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.auction.active_params import load_active_auction_params
from app.domains.barrage.strategy_signals import _eligible_strategy
from app.domains.review.panoramic.metadata import review_metadata
from app.domains.strategy import (
    activation,
    lifecycle_service,
    performance,
    query_service,
    verification_service,
)
from app.domains.strategy.repository import (
    clear_bundle_cache,
    ensure_default_strategy_versions,
    list_strategy_versions,
)
from app.domains.trading_agent.proposal_service import resolve_proposal
from app.domains.trading_agent.tool_registry import create_validated_proposal
from app.engines.call_auction import dual_scorer
from app.engines.strategy_arena import STRATEGY_BY_ID, global_portfolio
from app.infra.oltp_store import PostgresOLTPStore
from app.storage.duckdb_client import DuckDBClient
from tests.test_auction_tail_guard import hunter
from tests.test_global_portfolio import fixture

CORE = {"first_board", "r08_weak_to_strong", "trend_core_dip_v2", "consumer_dividend_rotation"}
OBSERVE = {"vol_breakout", "inst_vcp_breakout"}
LIVE = CORE | OBSERVE
OLD = {
    "auction_hunter", "sector_resonance_trend", "mainline_leader_dip", "breakout_pullback_vcp",
    "first_board_pullback", "weak_to_strong", "hotmoney_resonance", "r09_anti_nuke",
    "r03_leader_relay", "broken_board_rebound", "chan_structure_buy",
}
SID = "auction_hunter"
START = datetime(2026, 1, 1)
END = "2026-12-21T16:00:00Z"  # midnight on the 22nd in Shanghai
BEFORE, DAY, AFTER = "2026-12-21", "2026-12-22", "2026-12-23"


@pytest.fixture()
def db():
    client = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield client
    clear_bundle_cache()
    client.close()


def version(db, sid=SID, status="ACTIVE", tag="v1", summary=None):
    vid = f"{sid}@{tag}"
    db.execute("""INSERT INTO strategy_versions
        (version_id,strategy_id,strategy_name,version_tag,status,params_json,summary_json,created_at,promoted_at)
        VALUES (?,?,?,?,?,'{}',?,?,?)""",
        [vid, sid, sid, tag, status, json.dumps(summary or {}), START, None if status == "SHADOW" else START])
    return vid


def proposal(db, status="PROPOSED", sid=SID):
    pid = f"{sid}-{status}"
    db.execute("""INSERT INTO strategy_evolution_proposals
        (proposal_id,trade_date,strategy_id,strategy_name,base_version_id,proposed_version_tag,title,
         diagnosis_text,diff_items_json,proposed_params_json,baseline_metrics_json,proposed_metrics_json,
         attribution_json,status) VALUES (?, '2026-12-21', ?, '旧策略', ?, 'v2','调整','测试',
         '[]','{}','{}','{}','{}',?)""", [pid, sid, sid + "@v1", status])
    return pid


def test_seed_and_upgrade_never_revive(db):
    rows = ensure_default_strategy_versions(db)
    assert {r["strategy_id"] for r in rows} == LIVE
    assert len([r for r in rows if r["status"] == "ACTIVE"]) == 6
    assert set(STRATEGY_BY_ID) == OLD | LIVE
    for sid, spec in STRATEGY_BY_ID.items():
        assert spec["is_observation_demoted"] is (sid not in CORE)
        assert spec["is_retired"] is (sid in OLD)
    for sid in OLD:
        version(db, sid, "RETIRED", "v1.0")
    snapshot = list_strategy_versions(db)
    assert ensure_default_strategy_versions(db) == snapshot


def test_atomic_retirement_preserves_history_and_is_idempotent(db):
    from app.domains.strategy.retirement import apply_catalog_retirements

    for sid in sorted(LIVE | OLD):
        version(db, sid, summary={"samples": 15})
    windows = [{"from": "2026-02-01", "to": "2026-03-02"}, {"from": "2026-04-01", "to": None}]
    version(db, status="SHADOW", tag="shadow-2", summary={"activation_windows": windows})
    version(db, "first_board", "SHADOW", "shadow-1")
    for status in ("RETIRED", "ARCHIVED"):
        version(db, SID, status, status, {"retired_at": "2025-01-01"})
    for status in ("PROPOSED", "SHADOW", "REJECTED", "DISMISSED", "ADOPTED"):
        proposal(db, status)
    proposal(db, sid="vol_breakout")

    def snapshot():
        return (db.fetchall_tuples("SELECT * FROM strategy_versions ORDER BY version_id"),
                db.fetchall_tuples("SELECT * FROM strategy_evolution_proposals ORDER BY proposal_id"))

    before = snapshot()
    assert apply_catalog_retirements(db, END, dry_run=True) == {"versions": 12, "proposals": 2}
    assert snapshot() == before
    assert apply_catalog_retirements(db, END) == {"versions": 12, "proposals": 2}
    after = snapshot()
    assert sum(a != b for a, b in zip(before[0], after[0], strict=True)) == 12
    assert sum(a != b for a, b in zip(before[1], after[1], strict=True)) == 2
    for v in list_strategy_versions(db):
        if v["strategy_id"] in LIVE:
            assert v["status"] in ("ACTIVE", "SHADOW")
        elif v["version_tag"] in ("RETIRED", "ARCHIVED"):
            assert v["summary"] == {"retired_at": "2025-01-01"}
        else:
            assert v["status"] == "RETIRED" and v["summary"]["retired_at"] == END
            intervals = v["summary"]["activation_windows"]
            if v["version_tag"] == "shadow-2":
                assert intervals == [windows[0], {**windows[1], "to": END}]
            else:
                assert intervals == [{"from": "2026-01-01T00:00:00Z", "to": END}]
                assert v["summary"]["samples"] == 15
    changed = db.fetchall_tuples("SELECT proposal_id,status FROM strategy_evolution_proposals WHERE resolved_at IS NOT NULL")
    assert set(changed) == {(SID + "-" + s, "DISMISSED") for s in ("PROPOSED", "SHADOW")}
    assert apply_catalog_retirements(db, "2026-12-24T00:00:00Z") == {"versions": 0, "proposals": 0}
    assert snapshot() == after


def test_retirement_rolls_back_both_tables_on_failure(db, monkeypatch):
    from app.domains.strategy.retirement import apply_catalog_retirements

    version(db)
    proposal(db)
    execute = db.execute

    def fail(sql, params):
        execute(sql, params)
        if "UPDATE strategy_evolution_proposals" in sql:
            raise RuntimeError("interrupted")

    monkeypatch.setattr(db, "execute", fail)
    with pytest.raises(RuntimeError, match="interrupted"):
        apply_catalog_retirements(db, END)
    assert db.fetch_scalar("SELECT status FROM strategy_versions") == "ACTIVE"
    assert db.fetch_scalar("SELECT status FROM strategy_evolution_proposals") == "PROPOSED"


@pytest.mark.parametrize(("sid", "status"), [(SID, "ARCHIVED"), (SID, "RETIRED"), ("first_board", "RETIRED")])
def test_rollback_and_rescan_blocked(db, sid, status):
    version(db, sid)
    vid = version(db, sid, status, "old")
    with pytest.raises(ValueError, match="退役"):
        lifecycle_service.rollback_strategy_version(db, vid)
    result = verification_service.rescan_single_strategy_version(db, vid)
    assert not result["ok"] and result["reason"] == "strategy_retired"
    assert db.fetch_scalar("SELECT status FROM strategy_versions WHERE version_id=?", [sid + "@v1"]) == "ACTIVE"


@pytest.mark.parametrize("action", ["adopt", "shadow"])
def test_proposals_cannot_activate_before_migration(db, action):
    version(db)
    pid = proposal(db)
    with pytest.raises(ValueError, match="退役"):
        lifecycle_service.act_on_proposal(db, pid, action)
    assert lifecycle_service.act_on_proposal(db, pid, "dismiss")["ok"]


def agent_proposal(db, sid):
    return create_validated_proposal(
        db, run_id="test", user_id="", platform_admin=True, proposal_type="STRATEGY_EVOLUTION",
        symbol="", title="测试", rationale="", market_gate={},
        payload={"strategy_id": sid, "proposed_params": {"max_daily_picks": 2}},
    )


def test_rollback_route_rejects_archived_predecessor_with_400(db):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.routes import strategy

    version(db)
    vid = version(db, status="ARCHIVED", tag="old")
    app = FastAPI()
    app.include_router(strategy.router)
    app.dependency_overrides[strategy.require_admin] = lambda: Mock(user_id="admin", username="test")
    app.dependency_overrides[strategy.get_db] = lambda: db
    with TestClient(app) as client:
        result = client.post(f"/strategy/versions/{vid}/rollback")
    assert result.status_code == 400 and "退役" in result.json()["detail"]


def test_agent_guards_creation_and_approval_and_legacy_default(db):
    assert agent_proposal(db, SID)["blocked"]
    pid = agent_proposal(db, "first_board")["proposal_id"]

    def resolve(payload):
        db.execute("UPDATE agent_proposals SET payload_json=?", [json.dumps(payload)])
        return resolve_proposal(db, proposal_id=pid, user_id="admin", role="admin", decision="ACCEPT")

    for bad in (SID, "fake", " "):
        with pytest.raises(HTTPException) as error:
            resolve({"strategy_id": bad})
        assert error.value.status_code == 422
    resolve({})
    assert db.fetchall_tuples("SELECT strategy_id FROM strategy_evolution_proposals") == [("r08_weak_to_strong",)]


def test_shanghai_retirement_boundary_with_legacy_sibling_and_shadow(db):
    from app.domains.strategy.retirement import apply_catalog_retirements

    active = version(db)
    version(db, status="ARCHIVED", tag="legacy")
    shadow = version(db, status="SHADOW", tag="trial")
    apply_catalog_retirements(db, "2026-12-22T00:00:00+08:00")
    versions = list_strategy_versions(db)
    assert {v["status"]: v["version_id"] for v in activation.at_close(versions, BEFORE, db)} == {
        "ACTIVE": active, "SHADOW": shadow,
    }
    assert review_metadata(db, BEFORE).versions == {SID: active}
    for day in (DAY, AFTER):
        assert not activation.at_close(versions, day, db)
        assert not review_metadata(db, day).versions
    assert not activation.at_close(versions, None, db)


def test_ledger_explicit_access_and_default_isolation(db):
    for day in (BEFORE, DAY, AFTER):
        db.execute("""INSERT INTO screener_daily_snapshot VALUES
            (?, '600001.SH','样本',10,11,9.9,10,10,0,100000,2,1)""", [day])
    version(db, "first_board")
    v1 = version(db, status="RETIRED", summary={
        "retired_at": END, "activation_windows": [{"from": "2026-01-01", "to": END}],
    })
    old = version(db, status="ARCHIVED", tag="old")
    for vid in [v1, old, "first_board@v1"]:
        db.execute("""INSERT INTO strategy_daily_picks
            (trade_date,version_id,strategy_id,symbol,name,entry_close,factors_json)
            VALUES (?,?,?,'600001.SH','样本',10,'{"exit_trade_date":"2026-12-22"}')""", [BEFORE, vid, vid.partition("@")[0]])
        db.execute("""INSERT INTO strategy_pick_outcomes
            (trade_date,version_id,strategy_id,symbol,next_trade_date,next_close_pct,split_trail_ret_pct,outcome_status)
            VALUES (?,?,?,'600001.SH',?,2,1.85,'COMPLETE')""", [BEFORE, vid, vid.partition("@")[0], DAY])
    rows = performance.get_strategy_history_payload(db, strategy_id=SID)["items"]
    assert len(rows) == 2 and all(r["next_close_pct"] == 2 for r in rows)
    assert [r["strategy_id"] for r in performance.get_strategy_history_payload(db, strategy_id="ALL")["items"]] == ["first_board"]
    assert {r["strategy_id"] for r in performance.get_strategy_performance_payload(db)["heatmap"]} == {"first_board"}
    assert SID in {r["strategy_id"] for r in performance.get_strategy_performance_payload(db, as_of=BEFORE)["heatmap"]}
    assert SID not in {r["strategy_id"] for r in performance.get_strategy_performance_payload(db, as_of=DAY)["heatmap"]}


def test_scan_and_daily_evolution_ignore_stale_active_versions(db, monkeypatch):
    ensure_default_strategy_versions(db)
    for sid in OLD:
        version(db, sid)
    for day in (BEFORE, DAY, AFTER):
        db.execute("""INSERT INTO screener_daily_snapshot VALUES
            (?, '600001.SH','样本',10,11,9.9,10,10,0,100000,2,1)""", [day])
    proposal(db, sid=SID)
    proposal(db, sid="first_board")
    lab = lifecycle_service.get_strategy_evolution_payload(db)
    assert lab["pending_count"] == 1
    assert {v["strategy_id"] for v in lab["version_tree"] if v["status"] == "ACTIVE"} == LIVE
    evaluate = Mock(return_value=[])
    monkeypatch.setattr(query_service, "evaluate_strategy_on_date", evaluate)
    body = query_service.get_strategy_arena_payload(db, SID)
    assert body["pending_proposals"] == 1
    assert body["selected_strategy"]["strategy_id"] == "r08_weak_to_strong"
    assert {r["strategy_id"] for r in body["strategies"]} == LIVE
    assert {c.args[1] for c in evaluate.call_args_list} == LIVE
    assert {sid for sid in STRATEGY_BY_ID if _eligible_strategy(sid)} == CORE
    assert not activation.at_close([v for v in list_strategy_versions(db) if v["strategy_id"] in OLD], None)
    builder = Mock(return_value=None)
    monkeypatch.setattr(verification_service, "build_attribution_and_proposal", builder)
    result = verification_service.sync_and_verify_strategy_arena(db, days=3, run_evolution=True)
    assert result["strategies_verified"] == 6
    assert {c.kwargs["strategy_id"] for c in builder.call_args_list} == LIVE


async def test_independent_auction_can_score_but_never_promote_retired_only(db, monkeypatch):
    version(db, status="RETIRED", summary={"retired_at": END})
    assert load_active_auction_params(db)[SID] == STRATEGY_BY_ID[SID]["default_params"]
    candidates = hunter()
    assert candidates
    monkeypatch.setitem(STRATEGY_BY_ID[SID], "is_observation_demoted", False)
    candidate = {**candidates[0], "matched_strategies": [{"strategy_id": SID}]}
    assert dual_scorer.observation_only(candidate)
    assert not _eligible_strategy(SID)
    monkeypatch.setattr(dual_scorer, "_quant_stat_fallback", lambda *a, **kw: (98, 2, False, "", ""))
    result = await dual_scorer.score_candidates_dual_async(
        db, [candidate], trade_date=DAY, market_ctx={"emotion_stage": "start"}, is_live_today=False,
    )
    assert result[0]["dual_ai_prob"] == 98 and result[0]["verdict_tier"] == "WATCH"


def test_postgres_locks_rows_and_binds_decoded_summary_in_one_transaction():
    from app.domains.strategy.retirement import apply_catalog_retirements

    engine = MagicMock()
    conn = engine.begin.return_value.__enter__.return_value
    selected = {"version_id": "old", "status": "ACTIVE", "summary_json": {"metric": 2},
                "promoted_at": START, "created_at": START}
    conn.execute.return_value.fetchall.side_effect = [
        [Mock(_mapping={"proposal_id": "old-proposal"})], [Mock(_mapping=selected)],
    ]
    assert apply_catalog_retirements(PostgresOLTPStore("", engine=engine), END) == {"versions": 1, "proposals": 1}
    engine.begin.assert_called_once()
    reads, writes = conn.execute.call_args_list[:2], conn.execute.call_args_list[2:]
    for call in reads:
        sql, binds = call.args
        assert str(sql).endswith("FOR UPDATE") and "?" not in str(sql)
        assert set(binds.values()) == OLD
    assert len(writes) == 2
    summary = json.loads(writes[0].args[1]["p0"])
    assert summary["retired_at"] == END and summary["metric"] == 2
    assert "DISMISSED" in str(writes[1].args[0])


def test_cli_dry_run_uses_existing_file_without_seeding(tmp_path, monkeypatch, capsys):
    from app.domains.strategy.retirement import main

    path = tmp_path / "cutover.duckdb"
    client = DuckDBClient(path, DEFAULT_SCHEMA_PATH)
    version(client)
    proposal(client)
    client.close()
    # Never depend on cached process settings or an external database URL.
    config = Mock(database_url="")
    config.resolved_duckdb_path.return_value = path
    monkeypatch.setattr("app.domains.strategy.retirement.get_settings", lambda: config)
    for dry, count in [(True, 1), (False, 1), (False, 0)]:
        monkeypatch.setattr("sys.argv", ["retirement", "--dry-run"] if dry else ["retirement"])
        main()
        assert json.loads(capsys.readouterr().out) == {"dry_run": dry, "versions": count, "proposals": count}
    client = DuckDBClient(path, DEFAULT_SCHEMA_PATH, read_only=True)
    assert client.fetchall_tuples("SELECT status FROM strategy_versions") == [("RETIRED",)]
    client.close()


def test_retired_archive_is_read_only_and_cannot_override_into_a_new_scan(db, monkeypatch):
    db.execute("""INSERT INTO screener_daily_snapshot VALUES
        (?, '600001.SH','样本',10,11,9.9,10,10,0,100000,2,1)""", [BEFORE])
    history = {
        "stage": "start", "temp": 55, "signals": {}, "versions": {
            SID: {"version_id": SID + "@v1", "version_tag": "v1", "params": {"max_daily_picks": 2},
                  "guard": {"level": "normal", "weight": 1}},
        },
    }
    frozen = {SID: [{"symbol": "600001.SH", "price": 10, "score": 88, "grade": "S"}]}
    db.execute("""INSERT INTO strategy_close_archive VALUES (?, ?, 'forward-1', ?, '2026-12-21 07:30:00')""",
               [BEFORE, json.dumps(frozen), json.dumps(history)])
    scan = Mock(side_effect=AssertionError("archived hit rescanned"))
    monkeypatch.setattr(query_service, "_scan_strategies", scan)
    body = query_service.get_strategy_arena_payload(db, SID, BEFORE, {"max_daily_picks": 9})
    assert body["basis"] == "archived" and body["selected_strategy"]["strategy_id"] == SID
    assert body["items"][0]["score"] == 88 and body["active_params"]["max_daily_picks"] == 2
    scan.assert_not_called()


def test_score_history_projects_only_requested_versions_or_live_defaults(db, monkeypatch):
    from app.domains.strategy import score_inputs
    from tests.test_strategy_dna_v2 import TD, market

    read = Mock(return_value={})
    monkeypatch.setattr(score_inputs, "score_history", read)
    bundle = market()
    for versions, expected in [({}, LIVE), ({"first_board": {"version_id": "test"}}, {"first_board"})]:
        score_inputs.with_history(db, bundle, TD, versions)
        assert set(read.call_args.args[2]) == expected
        assert len(read.call_args.args[1]) <= 25


def test_core_budget_leaves_empty_small_track_in_cash():
    bundle, picks, states = fixture()
    for state in states.values():
        state["track_weights"] = {"short_term": .2, "trend_small": .8}
    picks[1]["strategy_id"] = "vol_breakout"
    picks[2]["strategy_id"] = SID
    for shadow, expected in [(False, CORE), (True, LIVE)]:
        book = global_portfolio.simulate_global_portfolio(bundle, bundle.dates, picks[:3], states, shadow=shadow)
        assert set(book["strategy_ids"]) == expected
        opening = book["equity_curve"][0]
        assert opening["holdings"] == [p["symbol"] for p in picks[:1 + int(shadow)]]
        assert 0 < opening["exposure"] <= .201
        json.dumps(book, allow_nan=False)
