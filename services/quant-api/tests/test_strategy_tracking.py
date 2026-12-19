"""Only original, settled, continuous signals count toward a strategy's live observation policy."""

from datetime import date, datetime, timedelta

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.strategy import lifecycle_service, tracking
from app.domains.strategy.query_service import get_strategy_arena_payload
from app.domains.strategy.repository import clear_bundle_cache, ensure_default_strategy_versions
from app.engines.strategy_arena import BUILTIN_UPGRADES, STRATEGY_BY_ID
from app.storage.duckdb_client import DuckDBClient

SID = "vol_breakout"
VERSION = f"{SID}@{BUILTIN_UPGRADES[SID]['version_tag']}"
SHADOW = "vol_breakout@shadow-1"


@pytest.fixture
def db(tmp_path):
    store = DuckDBClient(tmp_path / "forward.duckdb", DEFAULT_SCHEMA_PATH)
    ensure_default_strategy_versions(store)
    yield store
    clear_bundle_cache()
    store.close()


def observations(n, change=0.97):
    day = date(2026, 11, 2)
    batch = []
    for _ in range(n):
        batch.append({
            "day": str(day), "stage": "start",
            "versions": {SID: {"version_id": VERSION, "params": STRATEGY_BY_ID[SID]["default_params"], "guard": {"level": "pending"}}},
            "signals": {SID: ["a", "b", "c", "d"], SHADOW: ["e", "f", "g", "h"]},
            "shadows": {SHADOW: SID},
            "changes": {s: change if s in "abcd" else 1.02 for s in "abcdefgh"},
        })
        day += timedelta(days=3 if day.weekday() == 4 else 1)
    return batch


def test_risk_policy_requires_sample_size_distinct_days_and_no_missing_calendars():
    for n, level in [(1, "pending"), (5, "pending"), (6, "reduce"), (11, "pause")]:
        card = tracking.report(observations(n), SID, VERSION)
        assert card["sessions"] == n - 1 and card["samples"] == (n - 1) * 4
        assert card["guard"]["level"] == level and card["waiting"] == 4
    assert tracking.report(observations(12, 1.01), SID, VERSION)["guard"]["level"] == "normal"
    data = observations(6)
    del data[1]
    del data[2]["changes"]["a"]
    data[2]["versions"][SID]["version_id"] = "other"
    card = tracking.report(data, SID, VERSION)
    assert card["samples"] == 7 and card["missing"] == 5
    assert card["stages"][0]["samples"] == 7 and card["mean_pct"] == -3
    assert tracking.report(data, SID, "unseen")["positive_pct"] is None


def test_worker_ignores_partial_input_and_replay_cannot_see_later_data(db, monkeypatch):
    for d in ["2026-11-02", "2026-11-03"]:
        db.execute("INSERT INTO screener_daily_snapshot VALUES (?, '600001.SH','样本',10,10,10,10,10,0,10000,2,1)", [d])
        db.execute("INSERT INTO market_pulse_daily VALUES (?, '1103',3222,1,2,3,10000,76,9,80,4,2,0,55,'启动',null)", [d])
    monkeypatch.setattr(tracking, "evaluate_strategy_on_date", lambda b, sid, *a, **k: [
        {"symbol": "600001.SH", "score": 83, "grade": "S", "signal_tag": "样本",
         "price": 10, "pct_chg": 0, "quadrant": {"size": 9}},
    ] if sid == SID else [])
    at = datetime(2026, 11, 3, 15, 30, tzinfo=tracking.CN)
    symbols = {"600001.SH"}
    assert not tracking.capture_strategies(db, at, {"600002.SH"})
    assert not tracking.capture_strategies(db, at.replace(hour=14), symbols)
    assert tracking.capture_strategies(db, at, symbols)
    assert not tracking.capture_strategies(db, at, symbols)
    db.execute("""UPDATE strategy_versions SET version_tag='new',summary_json='{"verified_picks":80}'""")
    db.execute("""INSERT INTO screener_daily_snapshot VALUES
               ('2026-11-04', '600001.SH','后续',14,14,14,14,10,40,10000,2,1.4)""")
    # Publishing freezes the verdict just as it does the price and strategy parameters.
    before = tracking.observations(db, "2026-11-03")[-1]["picks"][SID][0]
    assert before.get("unified_grade") and not before.get("risk_unverified")
    db.execute("""INSERT INTO stock_capital_flow_daily (trade_date,symbol,main_net_yi)
               VALUES ('2026-11-03','600001.SH',2)""")
    with monkeypatch.context() as guard:
        guard.setattr("app.domains.strategy.opportunities.verdicts_for", lambda *a, **kw: pytest.fail("re-evaluated"))
        archived = get_strategy_arena_payload(db, "opportunities", "2026-11-03")
    assert archived["items"][0]["unified_grade"] == before["unified_grade"]
    assert not archived["items"][0]["factors"].get("main_net_yi")
    assert archived["basis"] == "archived" and archived["items"][0]["price"] == 10
    assert archived["history_days"] == 2 and archived["items"][0]["hit_strategy_count"] == 1
    prior = get_strategy_arena_payload(db, SID, "2026-11-02")
    assert prior["basis"] == "recomputed" and prior["history_days"] == 1
    assert prior["stage_verified"] and not prior["live_status"]["is_live"]
    for result in [archived, prior]:
        assert not any(s["version_tag"] == "new" or s["verified_picks"] for s in result["strategies"])
        assert not result["pending_proposals"]
    assert tracking.observations(db, "2026-11-02") == []


def test_shadow_cannot_graduate_from_hindsight_or_without_comparable_parent(db):
    version = {"strategy_id": SID, "version_id": SHADOW, "parent_version_id": VERSION,
               "params": STRATEGY_BY_ID[SID]["default_params"]}
    data = observations(6)
    assert tracking.shadow_verdict(data, version)["verdict"] == "READY_TO_PROMOTE"
    assert tracking.shadow_verdict(data[:-1], version)["verdict"] == "COLLECTING"
    assert tracking.shadow_verdict(data, {**version, "parent_version_id": "other"})["forward_days"] == 0
    db.execute(
        """INSERT INTO strategy_versions
           (version_id,strategy_id,strategy_name,version_tag,parent_version_id,status,params_json,summary_json)
           VALUES (?,?,'样本','v2',?,'SHADOW','{}','{"shadow_forward":{"verdict":"READY_TO_PROMOTE"}}')""",
        [SHADOW, SID, VERSION],
    )
    with pytest.raises(ValueError, match="跟测"):
        lifecycle_service.rollback_strategy_version(db, SHADOW)
    lifecycle_service.retire_strategy_version(db, SHADOW)
    with pytest.raises(ValueError, match="回滚"):
        lifecycle_service.rollback_strategy_version(db, SHADOW)
    assert db.fetch_scalar("SELECT count(*) FROM strategy_versions WHERE strategy_id=? AND status='ACTIVE'", [SID]) == 1
    with pytest.raises(ValueError):
        with db.oltp_transaction() as tx:
            tx.execute("DELETE FROM strategy_versions WHERE version_id=?", [SHADOW])
            raise ValueError
    assert db.fetch_scalar("SELECT status FROM strategy_versions WHERE version_id=?", [SHADOW]) == "ARCHIVED"


def test_unknown_sessions_and_past_gaps_never_count_as_waiting_or_successful():
    data = observations(3)
    sid = "sector_resonance_trend"
    for row in data:
        row["versions"] = {sid: row["versions"][SID]}
        row["signals"] = {sid: ["a"]}
    complete_prefix = tracking.report(data, sid, VERSION)
    assert complete_prefix["waiting"] == 3 and complete_prefix["missing"] == 0
    del data[1]["changes"]["a"]
    earlier = tracking.report(data, sid, VERSION, as_of=data[0]["day"])
    assert earlier["waiting"] == 1 and not earlier["missing"]
    partial = tracking.report(data, sid, VERSION)
    assert partial["waiting"] == 2 and partial["missing"] == 1
    gap = tracking.report([data[0], data[2]], sid, VERSION)
    assert gap["waiting"] == gap["missing"] == 1
    overdue = tracking.report(data, sid, VERSION, as_of="2026-11-05")
    assert overdue["waiting"] == 0 and overdue["missing"] == 3
    assert tracking._outcome({"day": "2099-04-06"}, [{"day": "2099-04-07", "changes": {"a": 1.2}}], "a") is None
    data[1]["changes"]["a"] = float("inf")
    assert tracking.report(data, sid, VERSION)["missing"] == 1
