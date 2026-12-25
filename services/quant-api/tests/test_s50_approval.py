"""Version evidence must keep the same entry convention through the locked switch."""
import json
from datetime import date, timedelta

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.strategy import activation, impact, lifecycle_service, repository, tracking
from app.engines.strategy_arena import STRATEGY_BY_ID
from app.engines.strategy_arena.feedback_bridge import build_feedback_driven_mutations
from app.engines.strategy_arena.mutation_space import generate_bounded_mutations
from app.storage.duckdb_client import DuckDBClient

SID = "vol_breakout"
BASE, VID = SID + "@v2.0", SID + "@shadow-test"
PARAMS = STRATEGY_BY_ID[SID]["default_params"] | {"entry_mode": "NEXT_OPEN"}


@pytest.fixture
def db(monkeypatch):
    # Exercise a next-open variant on a live parent now that the seat strategy is retired.
    monkeypatch.setitem(STRATEGY_BY_ID[SID], "default_params", PARAMS)
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    repository.ensure_default_strategy_versions(store)
    store.execute("""INSERT INTO strategy_versions
        (version_id,strategy_id,strategy_name,version_tag,parent_version_id,status,params_json,summary_json,created_at)
        VALUES (?,?,'跟测','v2.1',?,'SHADOW',?,'{}','2026-11-01')""", [VID, SID, BASE, json.dumps(PARAMS)])
    yield store
    store.close()


def archive(db, opening):
    for i in range(10):
        day = date(2026, 11, 2) + timedelta(days=i)
        if day.weekday() >= 5:
            continue
        data = dict(stage="start", versions={SID: dict(version_id=BASE, params=PARAMS, guard=dict(level="pending"))},
                    shadows={VID: SID}, signals={VID: list("abcd"), SID: ["z"]},
                    opening_changes=dict.fromkeys("abcd", opening) | {"z": 1},
                    changes=dict.fromkeys("abcd", 1.02 if opening < 1 else .98) | {"z": 1})
        db.execute("INSERT INTO strategy_close_archive(trade_date,ruleset,published_at,payload,picks) VALUES (?,?,?,?,?)",
                   [day, tracking.RULESET, str(day) + " 07:20:00", json.dumps(data), "{}"])


@pytest.mark.parametrize("opening,eligible", [(.96, False), (1.04, True)])
def test_reverse_overnight_conclusion(db, monkeypatch, opening, eligible):
    archive(db, opening)
    history = tracking.observations(db, "2026-11-11")
    listed = repository.list_strategy_versions(db, "SHADOW")[0]
    locked = activation.locked_version(db, VID)
    verdict = tracking.shadow_verdict(history, listed)
    assert verdict == tracking.shadow_verdict(history, locked)
    assert (verdict["horizon"], verdict["forward_picks"]) == (2, 24)
    preview = impact.preview(db, VID, "rollback")
    assert preview.eligible == eligible
    monkeypatch.setattr(lifecycle_service, "_rescan_or_enqueue_version", lambda *_a, **_k: False)
    if eligible:
        assert lifecycle_service.rollback_strategy_version(db, VID, review_key=preview.review_key)["ok"]
    else:
        for key in (preview.review_key, None):
            with pytest.raises(ValueError, match="跟测"):
                lifecycle_service.rollback_strategy_version(db, VID, review_key=key)
    assert db.fetch_scalar("SELECT version_id FROM strategy_versions WHERE strategy_id=? AND status='ACTIVE'",
                           [SID]) == (VID if eligible else BASE)


@pytest.mark.parametrize("bad", [{}, {"entry_mode": "NEXT_OPEN"}, PARAMS | {"entry_mode": "AUCTION_OPEN"}, []])
def test_incomplete_or_inconsistent_parameters_never_promote(db, bad):
    archive(db, 1.04)
    db.execute("UPDATE strategy_versions SET params_json=? WHERE version_id=?", [json.dumps(bad), VID])
    assert not impact.preview(db, VID, "rollback").eligible
    with pytest.raises(ValueError):
        lifecycle_service.rollback_strategy_version(db, VID)
    assert activation.locked_version(db, BASE)["status"] == "ACTIVE"


def test_no_silent_relaxation_even_when_ledger_hits_existing_veto():
    sid = "r03_leader_relay"
    p = STRATEGY_BY_ID[sid]["default_params"]
    extra = build_feedback_driven_mutations(sid, p, {"mistake_memories_by_stage": {"climax": 2}})
    assert any("错题账本" in title and x["min_pv_pct"] > p["min_pv_pct"] for title, x, _ in extra)
    for title, params, diff in extra + generate_bounded_mutations(sid, p, {}):
        assert params != p
        if "解除" in title:
            assert [row["field"] for row in diff] == ["情绪空仓保护"]
        else:
            assert params["blocked_stages"] == p["blocked_stages"]
