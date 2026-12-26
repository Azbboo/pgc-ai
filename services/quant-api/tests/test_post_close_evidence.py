"""Post-close evidence must describe the executed batch, versions and actual closing feed."""

import json
from datetime import date
from unittest.mock import Mock

import pytest

from app.domains.cross_market.members import constituents
from app.domains.cross_market.subtheme_catalog import BY_CODE
from app.domains.screener.daily_batch import DailyBatch, save_batch
from app.domains.strategy import lifecycle_service as life
from app.domains.strategy import verification_service as verify
from app.domains.strategy.activation import POST_CLOSE
from app.domains.trading_agent.proposal_service import resolve_proposal
from tests.test_evo_startup_and_members import DAY, ROBOTS, concepts, directory, drive, evolve, local, quotes
from tests.test_evo_startup_and_members import clock as clock
from tests.test_evo_startup_and_members import db as db
from tests.test_evo_startup_and_members import market as market
from tests.test_strategy_impact import proposal

MONDAY = "2026-12-28"


def summaries(db):
    return [
        json.loads(raw)
        for (raw,) in db.fetchall_tuples("SELECT summary_json FROM strategy_versions WHERE status='ACTIVE'")
    ]


@pytest.mark.parametrize(
    "field,value", [("window_days", 10), ("run_evolution", False), ("window_days", None)]
)
def test_reject_consistent_but_insufficient_batch_on_all_versions(market, clock, monkeypatch, field, value):
    evolve(market)
    assert not drive(market, clock, monkeypatch, local("17:00"))
    for vid, raw in market.fetchall_tuples(
        "SELECT version_id,summary_json FROM strategy_versions WHERE status='ACTIVE'"
    ):
        summary = json.loads(raw)
        if value is None:
            summary[POST_CLOSE].pop(field, None)
        else:
            summary[POST_CLOSE][field] = value
        market.execute(
            "UPDATE strategy_versions SET summary_json=? WHERE version_id=?", [json.dumps(summary), vid]
        )
    assert drive(market, clock, monkeypatch, local("17:00")) == [local("17:00")]


def close_feed(db, at, close, session=DAY):
    day = date.fromisoformat(session)
    row = (day, "600001.SH", "样本", 10, 11, 9, close, 10, (close - 10) * 10, 100, 2)
    ts = local(at, session).timestamp()
    return save_batch(db, DailyBatch(day, 1, [row], set(), 0), started=ts - 1, received=ts, is_close=True)


@pytest.mark.parametrize("legacy,revision", [(False, "15:24"), (True, "15:24"), (False, "15:17")])
def test_revised_close_requires_fresh_verification(market, clock, monkeypatch, legacy, revision):
    if not legacy:
        old = close_feed(market, "15:18", 10)
    clock.at = local("15:20")
    evolve(market)
    assert not drive(market, clock, monkeypatch, local("15:21"))
    receipt = close_feed(market, revision, 11)
    assert market.fetch_scalar("SELECT close FROM screener_daily_snapshot") == 11
    assert drive(market, clock, monkeypatch, local("15:25")) == [local("15:25")]
    evolve(market)
    assert not drive(market, clock, monkeypatch, local("17:00"))
    for s in summaries(market):
        assert s[POST_CLOSE]["feed_receipt_id"] == (old if revision < "15:18" else receipt)
        assert s[POST_CLOSE]["feed_received_at"]


def test_receipt_changed_during_verification_cannot_be_certified(market, clock, monkeypatch):
    close_feed(market, "15:18", 10)
    clock.at = local("15:20")
    original = verify._run_track_verification

    def revise(*args, **kwargs):
        out = original(*args, **kwargs)
        if kwargs["audit_battle_plan"]:
            # A delayed transaction can commit a receipt with an earlier received_at.
            close_feed(market, "15:19", 11)
        return out

    monkeypatch.setattr(verify, "_run_track_verification", revise)
    evolve(market)
    assert all(POST_CLOSE not in s for s in summaries(market))


@pytest.mark.parametrize("stale", [False, True])
def test_daily_tick_retries_until_current_session_is_verified(db, clock, monkeypatch, stale):
    settings = Mock()
    settings.has_meoz_api_key.return_value = False
    scheduler = verify.StrategyEvolutionScheduler(db, settings)
    monkeypatch.setattr(verify, "build_attribution_and_proposal", Mock(return_value=None))
    clock.at = local("15:25", MONDAY)
    later = iter([local("15:26", MONDAY), local("15:27", MONDAY)])
    if stale:
        quotes(db, [("600001.SH", 2, 1)], DAY)
    run = verify.sync_and_verify_strategy_arena
    results = []

    def record(*args, **kwargs):
        result = run(*args, **kwargs)
        results.append(
            (kwargs["days"], result["ok"], result.get("latest_trade_date") or result.get("reason"))
        )
        return result

    monkeypatch.setattr(verify, "sync_and_verify_strategy_arena", record)
    observed = []

    def wait(seconds):
        if seconds == 60:
            observed.append((len(results), scheduler._last_run_date == MONDAY))
            if len(observed) == 1:
                close_feed(db, "15:25:30", 10, session=MONDAY)
            if (tick := next(later, None)) is None:
                scheduler._stop_event.set()
            else:
                clock.at = tick

    monkeypatch.setattr(scheduler._stop_event, "wait", wait)
    scheduler._run_loop()
    assert results[0] == (45, False, "no_market_data")
    assert observed == [(1, False), (2, True), (2, True)]
    assert results[1] == (45, True, MONDAY)
    assert len(summaries(db)) == 6 and all(s[POST_CLOSE]["trade_date"] == MONDAY for s in summaries(db))


@pytest.mark.parametrize("time", ["09:20", "10:30", "14:59"])
def test_intraday_manual_cannot_certify_friday(market, clock, time):
    clock.at = local(time, MONDAY)
    evolve(market)
    assert len(summaries(market)) == 6 and all(POST_CLOSE not in s for s in summaries(market))


def test_manual_refresh_started_intraday_cannot_certify_after_crossing_close(market, clock, monkeypatch):
    clock.at = local("15:14:59")

    def hydrate(*args, **kwargs):
        clock.at = local("15:16")
        close_feed(market, "15:15", 10)
        return {"synced": True, "latest_trade_date": DAY}

    monkeypatch.setattr(verify, "ensure_screener_window", hydrate)
    assert verify.sync_and_verify_strategy_arena(market, hydrate_remote=True, settings=Mock())["ok"]
    assert all(POST_CLOSE not in s for s in summaries(market))


def test_agent_fallback_does_not_copy_active_evidence(market, clock):
    evolve(market)
    assert all(POST_CLOSE in s for s in summaries(market))
    market.execute("""INSERT INTO agent_proposals(proposal_id,proposal_type,payload_json,risk_check_json)
        VALUES ('item','STRATEGY_EVOLUTION','{"strategy_id":"r08_weak_to_strong"}','{"passed":true}')""")
    accepted = resolve_proposal(market, proposal_id="item", user_id="admin", role="admin", decision="ACCEPT")
    raw = market.fetch_scalar(
        "SELECT baseline_metrics_json FROM strategy_evolution_proposals WHERE proposal_id=?",
        [accepted["target_ref_id"]],
    )
    assert json.loads(raw)["end_date"] == DAY
    assert POST_CLOSE not in raw
    assert POST_CLOSE not in json.dumps(life.get_strategy_evolution_payload(market))


@pytest.mark.parametrize("action", ["public", "shadow", "adopt"])
def test_legacy_proposal_evidence_never_exported_or_inherited(db, monkeypatch, action):
    verify.ensure_default_strategy_versions(db)
    proposal(db)
    raw = db.fetch_scalar("SELECT proposed_metrics_json FROM strategy_evolution_proposals")
    metrics = json.loads(raw)
    metrics[POST_CLOSE] = {"versions": {"old": ["version"]}}
    metrics["is_metrics"][POST_CLOSE] = metrics[POST_CLOSE]
    db.execute(
        "UPDATE strategy_evolution_proposals SET proposed_metrics_json=?,baseline_metrics_json=?",
        [json.dumps(metrics), json.dumps(metrics)],
    )
    if action == "public":
        payload = life.get_strategy_evolution_payload(db)
        assert payload["proposals"][0]["baseline_metrics"]["win_rate"] == 55
        assert POST_CLOSE not in json.dumps(payload)
    else:
        monkeypatch.setattr(life, "_rescan_or_enqueue_version", lambda *a, **kw: False)
        result = life.act_on_proposal(db, "case", action)
        saved = db.fetch_scalar(
            "SELECT summary_json FROM strategy_versions WHERE version_id=?", [result["version_id"]]
        )
        assert json.loads(saved)["win_rate"] == 55
        assert POST_CLOSE not in saved


def test_directory_refresh_cannot_change_dated_pool(db):
    unknown, valid = "600001.SH", "600002.SH"
    directory(db, [unknown, valid])
    quotes(db, [(unknown, 100, 9), (valid, 5, 2)])
    concepts(db, [(unknown, "减速器"), (valid, "电机电控")])
    db.execute("UPDATE screener_daily_snapshot SET name='600001' WHERE symbol=?", [unknown])
    db.execute("UPDATE stock_directory SET name='ST样本',updated_at=? WHERE symbol=?", [DAY, unknown])
    before = constituents(db, DAY)
    assert before[ROBOTS] == [valid]
    db.execute("UPDATE stock_directory SET updated_at=?", [MONDAY])
    assert json.dumps(constituents(db, DAY)).encode() == json.dumps(before).encode()
    db.execute("DELETE FROM stock_directory")
    assert constituents(db, DAY) == before


@pytest.mark.parametrize(
    "code,narrow,broad",
    [
        (ROBOTS, "减速器 电机电控", "机器人概念 物理AI 传感器"),
        ("SUB:AI_COMPUTE", "光通信", "算力"),
        ("SUB:XINCHUANG", "操作系统", "国产软件 自主可控"),
        ("SUB:CONSUMER_IP", "文创产品", "文化传媒"),
        ("SUB:SOLAR_STORAGE", "储能", "光伏"),
        ("SUB:OIL_SHIPPING", "航运", "石油石化"),
    ],
)
def test_broad_industry_labels_do_not_displace_specialists(db, code, narrow, broad):
    specialists = [(f"6090{i:02}.SH", label) for i, label in enumerate(narrow.split())]
    generic = [(f"6091{i:02}.SH", label) for i, label in enumerate(broad.split() * 8)]
    directory(db, [s for s, _ in specialists + generic])
    quotes(db, [(s, 5, 2) for s, _ in specialists] + [(s, 500, 9) for s, _ in generic])
    concepts(db, specialists + generic)
    assert constituents(db, DAY)[code] == [s for s, _ in specialists]
    assert set(BY_CODE[code].concept_names) == set(BY_CODE[code].concepts) | set(narrow.split())
