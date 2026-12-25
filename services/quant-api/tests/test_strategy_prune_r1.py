"""Item 57 R1: cutover across mutable live data and immutable past releases."""

import json
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.domains.auction.active_params import load_active_auction_params
from app.domains.auction.pipeline_service import finalize_hunter_candidates
from app.domains.cross_market.service import arena_clusters
from app.domains.market import sessions
from app.domains.strategy import activation, lifecycle_service, query_service, tracking
from app.domains.strategy import intraday_timeline_query as timeline
from app.domains.strategy import intraday_timeline_store as store
from app.domains.strategy.intraday_timeline import apply_intraday_timeline_tick
from app.domains.strategy.repository import ensure_default_strategy_versions
from app.domains.strategy.retirement import apply_catalog_retirements
from app.domains.trading_agent.market_candidates import build_market_candidates
from app.engines.strategy_arena import STRATEGY_BY_ID
from app.infra.oltp_store import DualLayerStorageClient, PostgresOLTPStore
from app.routes.strategy import router
from app.storage.duckdb_client import get_db
from tests import test_cross_market_pulse
from tests.test_auction_tail_guard import hunter
from tests.test_cross_market_pulse import DAY, SYMS
from tests.test_strategy_pruning_item57 import BEFORE, CORE, END, LIVE, OLD, SID, version
from tests.test_strategy_pruning_item57 import db as db

market_db = test_cross_market_pulse.db
SYM = "600001.SH"
VOL = "vol_breakout"


def at(day, hhmm):
    return datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=sessions.CN)


def signals(sid, minute="09:25"):
    # Simulate the previous binary without relying on a retired evaluator still being scheduled.
    batch = apply_intraday_timeline_tick(
        [], trade_date=BEFORE, tick_hhmm=minute, min_bars=1,
        bars_map={s: {"close": 10} for s in SYMS[:3]}, limits_map={},
        picks_by_sid={"r08_weak_to_strong": [{"symbol": s} for s in SYMS[:3]]},
    )
    return [dict(row, strategy_id=sid) for row in batch["rows"]]


def test_live_tick_drops_retired_state_and_new_hits():
    batch = apply_intraday_timeline_tick(
        signals(SID), trade_date=BEFORE, tick_hhmm="09:31", min_bars=1,
        bars_map={s: {"close": 11} for s in SYMS[:3]}, limits_map={},
        picks_by_sid={SID: [{"symbol": SYMS[1]}], "first_board": [{"symbol": SYMS[0]}]},
    )
    assert [(r["strategy_id"], r["symbol"]) for r in batch["rows"]] == [("first_board", SYMS[0])]


@pytest.mark.parametrize("sid,cached,minute", [
    (SID, True, "10:01"), (SID, False, "10:01"), (SID, False, "16:00"), (SID, False, "09:15"),
    ("r03_leader_relay", True, "10:01"), ("r09_anti_nuke", True, "10:01"),
])
def test_timeline_reads_exclude_retired_only_on_current_day(db, monkeypatch, sid, cached, minute):
    old = signals(sid)
    current = signals("first_board")[:1]
    store.upsert_timeline_rows_db(db, current + old)
    monkeypatch.setattr(store, "load_timeline_rows_redis", lambda *a: old + current if cached else [])
    monkeypatch.setattr(timeline.live, "_fetch_live_daily_cached", lambda *a, **kw: {})
    monkeypatch.setattr(timeline.live, "_fetch_live_limit_pool_cached", lambda *a, **kw: {})

    def read(scene, day):
        return timeline.get_strategy_timeline_payload(db, scene, BEFORE, cutoff_cn=at(day, minute))["items"]

    assert not read(sid, BEFORE)
    assert not read("resonance", BEFORE)
    item, = read("opportunities", BEFORE)
    assert [s["strategy_id"] for s in item["strategy_trail"]] == ["first_board"]
    assert len(read(sid, "2026-12-22")) == 3
    assert len(read("resonance", "2026-12-22")) == 1


@pytest.mark.parametrize("minute", ["10:01", "16:00"])
@pytest.mark.parametrize("source", ["cluster", "agent"])
def test_live_cluster_and_agent_filter_before_ranking(market_db, monkeypatch, minute, source):
    db = market_db
    now = at(DAY, minute)
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    db.execute("UPDATE strategy_daily_picks SET strategy_id=?", [SID])
    store.upsert_timeline_rows_db(db, [
        dict(row, trade_date=DAY, updated_at=DAY + " 09:25") for row in signals(SID)
    ])

    def picks():
        if source == "cluster":
            return {s for group in arena_clusters(db, DAY, cutoff_cn=now) for s in group["symbols"]}
        return {r["symbol"] for r in build_market_candidates(db, DAY, [], cutoff_cn=now) if r["strategy_hit"]}

    assert not picks()
    now += timedelta(days=1)
    assert picks() == set(SYMS[:3])


def test_daily_agent_keeps_lower_priority_live_pick_after_retirement(market_db, monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: at(DAY, "16:00"))
    market_db.execute("UPDATE strategy_daily_picks SET strategy_id='first_board'")
    market_db.executemany("""INSERT INTO strategy_daily_picks
        (trade_date,version_id,strategy_id,symbol,name,grade,rank_idx,score,pct_chg,factors_json)
        VALUES (?,'stale','mainline_leader_dip',?,'样本','A',1,99,2,'{}')""",
        [(DAY, f"6001{i:02}.SH") for i in range(15)])
    assert {r["symbol"] for r in build_market_candidates(market_db, DAY, []) if "策略雷达" in r["market_sources"]} == set(SYMS[:3])


def quote(db):
    db.execute("""INSERT INTO screener_daily_snapshot VALUES
        (?,?,'样本',10,11,9.9,10,10,0,100000,2,1)""", [BEFORE, SYM])


@pytest.mark.parametrize("frozen", [False, True])
def test_forward_one_preserves_roles_resonance_and_pause(db, frozen):
    quote(db)
    roster = {sid: dict(version_id=sid + "@v1", version_tag="v1", params={"blocked_stages": []},
                        guard=dict(level="normal", weight=1), protection="", stage_blocked=False)
              for sid in LIVE | OLD}
    core = CORE | {VOL}
    if frozen:
        core = {"first_board", VOL}
        for sid, v in roster.items():
            v.update(is_observation_demoted=sid not in core, is_retired=False)
    body = dict(stage="start", temp=51, versions=roster, signals={}, market_break_rate=4)
    pick = dict(symbol=SYM, score=85, grade="A", price=10, pct_chg=0, amount_yi=2, quadrant={}, signal_tag="入选")
    picks = {sid: [pick] for sid in ("first_board", VOL)}
    db.execute("""INSERT INTO strategy_close_archive(trade_date,ruleset,published_at,payload,picks)
        VALUES (?,'forward-1','2026-12-21 07:30:00',?,?)""", [BEFORE, json.dumps(body), json.dumps(picks)])
    response = query_service.get_strategy_arena_payload(db, VOL, BEFORE)
    assert response["basis"] == "archived"
    assert response["resonance_summary"]["count"] == 1
    assert not response["items"][0]["core_paused"]
    assert not response["selected_strategy"]["is_observation_demoted"]
    assert not response["selected_strategy"].get("observation_warning")
    assert {s["strategy_id"] for s in response["strategies"] if not s["is_observation_demoted"]} == core
    assert len(response["strategies"]) == 17
    replay = query_service.get_strategy_arena_payload(db, "resonance", BEFORE)
    assert len(replay["items"]) == 1 and not replay["items"][0]["core_paused"]
    assert STRATEGY_BY_ID[VOL]["is_observation_demoted"]


def test_industry_share_uses_the_archived_role_not_todays_demotion(db):
    db.executemany("""INSERT INTO strategy_daily_picks
        (trade_date,version_id,strategy_id,symbol,name,industry,grade,rank_idx,score,pct_chg,factors_json)
        VALUES (?,'v1',?,?,'样本',?,'A',1,90,2,'{}')""",
        [(BEFORE, VOL, f"60000{i}.SH", "银行") for i in range(4)]
        + [("2026-12-18", "first_board", "600010.SH", "医药")])
    versions = {sid: {"version_id": "v1"} for sid in LIVE | OLD}
    db.execute("""INSERT INTO strategy_close_archive(trade_date,ruleset,published_at,payload,picks)
        VALUES (?,'forward-1','2026-12-21 07:30:00',?,'{}')""", [BEFORE, json.dumps(dict(versions=versions))])
    assert any(c["cluster_code"] == "IND:银行" for c in arena_clusters(db, BEFORE))
    versions[VOL]["is_observation_demoted"] = True
    db.execute("UPDATE strategy_close_archive SET payload=?", [json.dumps(dict(versions=versions))])
    assert not any(c["cluster_code"] == "IND:银行" for c in arena_clusters(db, BEFORE))


def test_new_close_freezes_roles_for_the_six_published_versions(db, monkeypatch):
    quote(db)
    ensure_default_strategy_versions(db)
    monkeypatch.setattr(tracking, "evaluate_strategy_on_date", lambda *a, **kw: [])
    assert tracking.capture_strategies(db, at(BEFORE, "15:30"), {SYM})
    versions = tracking.observations(db, BEFORE)[-1]["versions"]
    assert set(versions) == LIVE
    assert {s for s, v in versions.items() if not v["is_observation_demoted"]} == CORE
    assert not any(v["is_retired"] for v in versions.values())


def test_retired_ledger_excludes_never_promoted_shadows_and_preserves_version_ids(db):
    quote(db)
    primary = version(db)
    trial = version(db, status="SHADOW", tag="trial")
    dismissed = version(db, status="ARCHIVED", tag="shadow-old", summary={"retired_at": END})
    db.execute("UPDATE strategy_versions SET promoted_at=NULL WHERE version_id=?", [dismissed])
    promoted = version(db, status="ARCHIVED", tag="shadow-promoted")
    for vid, net in [(primary, 5), (trial, -5), (dismissed, -8), (promoted, 6)]:
        db.execute("""INSERT INTO strategy_daily_picks
            (trade_date,version_id,strategy_id,symbol,name,entry_close,factors_json)
            VALUES (?,?,?,?,'样本',10,'{"exit_trade_date":"2026-12-22"}')""", [BEFORE, vid, SID, SYM])
        db.execute("""INSERT INTO strategy_pick_outcomes
            (trade_date,version_id,strategy_id,symbol,next_trade_date,next_close_pct,split_trail_ret_pct,outcome_status)
            VALUES (?,?,?,?,'2026-12-22',?,?,'COMPLETE')""", [BEFORE, vid, SID, SYM, net, net])
    apply_catalog_retirements(db, END)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        body = client.get("/strategy/history", params={"strategy_id": SID}).json()
    assert body["summary"]["win_rate"] == 100 and body["total"] == 2
    assert {r["version_id"] for r in body["items"]} == {primary, promoted}
    assert "version_id" in app.openapi()["components"]["schemas"]["StrategyHistoryItem"]["required"]


@pytest.mark.parametrize("manual", [
    pytest.param(lambda db: lifecycle_service.retire_strategy_version(db, "shadow"), id="stop"),
    pytest.param(lambda db: lifecycle_service.rollback_strategy_version(db, "shadow"), id="rollback"),
    pytest.param(lambda db: lifecycle_service.act_on_proposal(db, "proposal", "shadow"), id="proposal"),
])
def test_postgres_locks_proposals_before_versions_in_primary_key_order(manual):
    for operation in (lambda db: apply_catalog_retirements(db, END), manual):
        engine = MagicMock()
        conn = engine.begin.return_value.__enter__.return_value
        conn.execute.return_value.fetchall.return_value = []
        conn.execute.return_value.fetchone.return_value = None
        try:
            operation(DualLayerStorageClient(object(), PostgresOLTPStore("", engine=engine)))
        except ValueError:
            pass  # No target on the empty connection. Both pre-locks must already have run.
        engine.begin.assert_called_once()
        sql = [" ".join(str(call.args[0]).split()) for call in conn.execute.call_args_list]
        assert len(sql) >= 2, sql
        assert "FROM strategy_evolution_proposals " in sql[0] and sql[0].endswith("ORDER BY proposal_id FOR UPDATE")
        assert "FROM strategy_versions " in sql[1] and sql[1].endswith("ORDER BY version_id FOR UPDATE")


def test_independent_auction_ignores_stale_retiring_params_but_honors_live(db):
    active = "r08_weak_to_strong"
    for sid in [SID, "r03_leader_relay", "r09_anti_nuke", active]:
        version(db, sid)
    db.execute("""UPDATE strategy_versions SET params_json='{"blocked_stages":["ferment"]}'""")
    before = load_active_auction_params(db)
    apply_catalog_retirements(db, END)
    after = load_active_auction_params(db)
    assert before == after and len(before) == 4
    assert before[active] == {"blocked_stages": ["ferment"]}
    for sid in set(before) - {active}:
        assert before[sid] == STRATEGY_BY_ID[sid]["default_params"]
    # Mirror the previous-session evidence attached by the matrix before the final filter.
    candidate, = hunter()
    candidate["prev_sector_zt"] = 3
    for params in (before, after):
        assert len(finalize_hunter_candidates([candidate], {}, params[SID],
                                             emotion_stage="ferment", has_theme_map=True)) == 1


def test_empty_legacy_summary_is_an_empty_object():
    assert activation.summary_object("") == {}
