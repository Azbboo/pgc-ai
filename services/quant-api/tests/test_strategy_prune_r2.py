"""Item 57 R2: distinguish the request clock from the date of its evidence."""

import json
from datetime import UTC, timedelta

import pytest

from app.domains.cross_market.service import cross_market
from app.domains.cross_market.subtheme_pulse import refresh_pulses
from app.domains.market import sessions
from app.domains.monitor.discovery_feed import ignition_discoveries
from app.domains.strategy import query_service
from app.domains.strategy.intraday_timeline_query import get_strategy_timeline_payload
from app.domains.strategy.intraday_timeline_store import upsert_timeline_rows_db
from app.domains.strategy.retirement import apply_catalog_retirements
from app.domains.trading_agent.brief_synthesizer import slot_context
from app.domains.trading_agent.funnel_engine import get_current_market_gate, run_hybrid_funnel
from app.domains.trading_agent.market_candidates import build_market_candidates
from tests.test_cross_market_pulse import CYBER, DAY, SYMS, D
from tests.test_strategy_prune_r1 import VOL, at, quote, signals
from tests.test_strategy_prune_r1 import market_db as market_db
from tests.test_strategy_pruning_item57 import BEFORE, END, LIVE, OLD, SID, version
from tests.test_strategy_pruning_item57 import db as db


@pytest.mark.parametrize("clock", ["08:45", "10:01", "16:00"])
def test_undated_arena_does_not_present_yesterdays_retired_hits_as_today(db, monkeypatch, clock):
    monkeypatch.setattr(sessions, "now_cn", lambda: at("2026-12-22", clock))
    quote(db)
    version(db)
    upsert_timeline_rows_db(db, signals(SID))
    apply_catalog_retirements(db, END)
    arena = query_service.get_strategy_arena_payload(db, "opportunities", refresh=True)
    assert arena["trade_date"] == BEFORE and arena["basis"] == "current"
    assert {s["strategy_id"] for s in arena["strategies"]} == LIVE
    assert not get_strategy_timeline_payload(db)["items"]
    assert not arena["intraday_faded_items"]
    assert arena["intraday_timeline_meta"]["total_triggered"] == 0
    replay = query_service.get_strategy_arena_payload(db, "opportunities", BEFORE)
    assert len(replay["intraday_faded_items"]) == 3
    assert len(get_strategy_timeline_payload(db, SID, BEFORE)["items"]) == 3


def quiet_market(db):
    db.execute("DELETE FROM us_sector_etf_daily")
    db.execute("UPDATE screener_daily_snapshot SET vol=100")
    db.execute("UPDATE strategy_daily_picks SET strategy_id=?", [SID])
    version(db)


def pulse(data):
    return next(r for r in data if r["subtheme_code"] == CYBER)


@pytest.mark.parametrize("consumer", ["cross_market", "monitor", "candidates", "brief", "mixed"])
def test_stored_pulse_rechecks_hits_only_for_live_consumers(market_db, monkeypatch, consumer):
    db = market_db
    now = at(DAY, "09:59")
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    quiet_market(db)
    # Produce the pre-cutover snapshot using an eligible ID, then restore its legacy source.
    upsert_timeline_rows_db(db, [
        dict(row, trade_date=DAY, updated_at=DAY + " 09:25") for row in signals("r08_weak_to_strong")
    ])
    original = pulse(refresh_pulses(db, DAY))
    assert (original["stage"], original["early_ignition_score"], original["strategy_cluster_cnt"]) == (
        "EARLY_IGNITION", 55, 3,
    )
    db.execute("UPDATE strategy_intraday_signals SET strategy_id=?", [SID])
    if consumer == "mixed":
        db.execute("UPDATE strategy_intraday_signals SET strategy_id='first_board' WHERE symbol=?", [SYMS[0]])
    apply_catalog_retirements(db, at(DAY, "10:00").isoformat())
    now = at(DAY, "10:01")
    if consumer == "monitor":
        assert not ignition_discoveries(db, now, [D])
    elif consumer == "candidates":
        assert not build_market_candidates(db, DAY, [], cutoff_cn=now)
    elif consumer == "brief":
        assert not slot_context(db, DAY, "INTRADAY_ALERT", {}, {}, {}, True)["early_ignition"]["subthemes"]
    else:
        result = cross_market(db)
        assert not result["strategy_clusters"]
        p = pulse(result["subthemes"])
        expected = [SYMS[0]] if consumer == "mixed" else []
        assert p["strategy_cluster_symbols"] == expected and p["strategy_cluster_cnt"] == len(expected)
        assert (p["stage"], p["early_ignition_score"], p["signal_reasons"]) == ("NEUTRAL", 40, ["等待量价确认"])
    now += timedelta(days=1)
    archived = pulse(cross_market(db, D)["subthemes"])
    assert (archived["stage"], archived["strategy_cluster_cnt"], archived["early_ignition_score"]) == (
        "EARLY_IGNITION", 3, 55,
    )


@pytest.mark.parametrize("snapshot", ["stored", "compute", "independent"])
def test_live_cross_market_rechecks_prior_session_without_rewriting_history(market_db, monkeypatch, snapshot):
    db = market_db
    now = at("2026-12-18", "08:45")
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    quiet_market(db)
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date>?", [D])
    if snapshot == "independent":
        db.executemany("INSERT INTO stock_capital_flow_daily(trade_date,symbol,main_net_yi) VALUES (?,?,1)",
                       [(td, SYMS[0]) for td in ("2026-12-16", DAY)])
    if snapshot != "compute":
        assert pulse(refresh_pulses(db, DAY))["strategy_cluster_cnt"] == 3
    apply_catalog_retirements(db, at("2026-12-18", "08:30").isoformat())
    result = cross_market(db)
    assert result["trade_date"] == D and not result["strategy_clusters"]
    p = pulse(result["subthemes"])
    assert not p["strategy_cluster_symbols"] and not p["strategy_cluster_cnt"]
    if snapshot == "independent":
        assert p["early_ignition_score"] == 50 and p["stage"] == "EARLY_IGNITION"
        assert p["signal_reasons"] == ["盘面明显转强", "主力资金净流入"]
    else:
        assert p["early_ignition_score"] == 40 and p["stage"] == "NEUTRAL"
    assert pulse(cross_market(db, as_of=D)["subthemes"])["strategy_cluster_cnt"] == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["daily", "cluster", "stored"])
async def test_premarket_funnel_uses_run_date_even_with_prior_session_evidence(market_db, monkeypatch, source):
    db = market_db
    now = at(DAY, "17:30")
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    quiet_market(db)
    if source == "daily":
        db.execute("UPDATE screener_daily_snapshot SET amount_yi=1 WHERE trade_date=?", [DAY])
    if source == "stored":
        db.execute("UPDATE strategy_daily_picks SET strategy_id='first_board'")
        assert pulse(refresh_pulses(db, DAY))["stage"] == "EARLY_IGNITION"
        db.execute("UPDATE strategy_daily_picks SET strategy_id=?", [SID])
    task = "2026-12-18"
    now = at(task, "08:45")
    apply_catalog_retirements(db, at(task, "08:30").isoformat())
    gate = get_current_market_gate(db, trade_date=DAY)
    assert gate["trade_date"] == DAY

    async def run(key):
        context = slot_context(db, task, "PREMARKET_0845", gate, {}, {}, True)
        context["cutoff_cn"] = at(task, "08:45").isoformat()
        result = await run_hybrid_funnel(
            db, trade_date=task, run_id=key, raw_items=[], offline_only=True, context=context,
        )
        saved = db.fetchall_tuples("SELECT symbol FROM intel_agent_picks WHERE run_id=?", [key])
        assert {s for s, in saved} == {r["symbol"] for r in result["picks"]}
        return context["early_ignition"], saved

    section, picks = await run("live")
    assert not picks
    assert not section["strategy_clusters"] and not section["subthemes"]
    now += timedelta(days=3)
    section, picks = await run("replay")
    assert {s for s, in picks} == set(SYMS[:3])
    assert section["strategy_clusters"]
    assert bool(section["subthemes"]) == (source == "stored")


@pytest.mark.parametrize("slot,late", [("INTRADAY_ALERT", "15:30"), ("POSTMARKET_1730", "17:45")])
def test_slot_role_replay_never_reads_later_archive(db, monkeypatch, slot, late):
    monkeypatch.setattr(sessions, "now_cn", lambda: at("2026-12-22", "10:01"))
    db.executemany("""INSERT INTO strategy_daily_picks
        (trade_date,version_id,strategy_id,symbol,name,industry,grade,rank_idx,score,pct_chg,factors_json)
        VALUES (?,'v1',?,?,'样本',?,'A',1,90,2,'{}')""",
        [(BEFORE, VOL, f"60000{i}.SH", "银行") for i in range(4)]
        + [("2026-12-18", "first_board", "600010.SH", "医药")])

    def clusters(key):
        return slot_context(db, BEFORE, key, {}, {}, {}, True)["early_ignition"]["strategy_clusters"]

    assert not clusters(slot)
    versions = {sid: {"version_id": "v1"} for sid in LIVE | OLD}
    db.execute("""INSERT INTO strategy_close_archive(trade_date,ruleset,published_at,payload,picks)
        VALUES (?,'forward-1',?,?,'{}')""", [
        BEFORE, at(BEFORE, late).astimezone(UTC).replace(tzinfo=None), json.dumps(dict(versions=versions)),
    ])
    assert not clusters(slot)
    db.execute("UPDATE strategy_close_archive SET published_at='2026-12-21 09:30:00'")
    assert not clusters("INTRADAY_ALERT")
    assert clusters("POSTMARKET_1730") == [{"cluster_name": "银行", "stock_count": 4, "strategy_count": 1}]
