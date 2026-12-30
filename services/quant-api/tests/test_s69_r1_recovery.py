"""Exercise the two cache envelopes, real trace writes, and reads straddling a commit."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_auction_fast_loop import DAY, SYM
from test_auction_fast_loop import desk as desk
from test_auction_recovery import score
from test_s69_contract import market as market
from test_s69_freeze import KEY, OLD, freeze

from app.config import Settings
from app.domains.auction import hot_cache, pipeline_service, query_service, stage_runner, v6_recovery
from app.domains.auction.v6_evidence import BatchChanged
from app.engines.call_auction import dual_scorer


def read(m, **kw):
    return query_service.get_auction_matrix_payload(m[0], trade_date=DAY, settings=m[1], **kw)


@pytest.mark.parametrize("version", ["v1", "v2"])
@pytest.mark.parametrize("fault", ["missing", "extra", "reverse", "clock", "stale"])
def test_pg_order_and_revision_beat_internally_valid_cache(desk, version, fault, monkeypatch):
    db, cfg, clock, _, rt = desk
    hot = freeze(desk)
    expected = hot["ordered_symbols"]
    clock.at += timedelta(seconds=25)
    if fault == "stale":
        monkeypatch.setattr(stage_runner, "score_candidates_dual_async", score)
        assert stage_runner.run_0925_ai_enrichment(db, cfg)["ai_status"] == "ready"
    for k in ("revision", "batch_id", "rules_version", "scorer_version", "ordered_symbols"):
        hot.pop(k)
    rows = hot["candidates"]
    if fault == "missing":
        hot["candidates"] = rows[1:]
    if fault == "extra":
        rows.append(dict(rows[0], symbol="600006.SH"))
    if fault == "reverse":
        rows.reverse()
    if fault == "clock":
        hot["recorded_at_utc"] = "2026-12-04T01:25:06+00:00"
    if version == "v1":
        rt.delete_key(KEY)
        rt.set_json(OLD, hot)
    else:
        assert hot_cache.save_hot_auction_matrix(cfg, DAY, dict(hot, scorer_version="v5"))
    cached = hot_cache.load_hot_auction_matrix(cfg, DAY)
    assert cached and v6_recovery.valid_hot(db, DAY, clock.at, cached) is None
    restored = read(desk)
    assert [c["symbol"] for c in restored["candidates"]] == expected
    if fault == "stale":
        assert restored["ai_status"] == "ready" and all(c["pro_score"] == 92 for c in restored["candidates"])
    else:
        monkeypatch.setattr(stage_runner, "score_candidates_dual_async", score)
        assert stage_runner.run_0925_ai_enrichment(db, cfg)["ai_status"] == "ready"
        assert rt.get_json(KEY)["ordered_symbols"] == expected
    if version == "v1":
        assert rt.get_json(OLD) == hot


def test_unbacked_hot_copy_cannot_create_a_freeze(desk, monkeypatch):
    db, cfg, _, _, _ = desk
    freeze(desk)
    db.execute("DELETE FROM auction_candidates_daily")
    db.execute("DELETE FROM auction_ai_score_traces")
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: False)
    assert not read(desk)["is_frozen"]


def test_revision_band_follows_raw_score_through_restart_and_replay(market, monkeypatch):
    db, cfg, clock, _, rt = market
    monkeypatch.setattr(
        pipeline_service, "calibration_snapshot", lambda *_: ({"adjustments": {"70_80": -5, "80_100": 3}}, [])
    )
    monkeypatch.setattr(dual_scorer, "_quant_stat_fallback", lambda *a, **kw: (70, 30, False, "", ""))

    def passed(db, rows, **kwargs):
        risk = SimpleNamespace(anomaly_risk="SAFE", dev_10d_pct=0, room_to_trigger_pct=20)
        return {r["symbol"]: SimpleNamespace(layer1=risk, gate_passed=True, veto_reasons=[]) for r in rows}

    monkeypatch.setattr(pipeline_service, "evaluate_unified_batch", passed)

    def values():
        return [(r["dual_ai_raw"], r["band_adjust"], r["dual_ai_prob"]) for r in read(market)["candidates"]]

    freeze(market)
    assert values() == [(70, -5, 65)] * 5
    clock.at += timedelta(seconds=20)

    async def run(*a, **kw):
        async def model(*args):
            return dict(pro_score=92, k3_risk=20, veto=False)

        return await dual_scorer.score_candidates_dual_async(*a, **kw, llm_caller=model)

    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", run)
    monkeypatch.setattr(pipeline_service, "calibration_snapshot", Mock(side_effect=AssertionError))
    assert stage_runner.run_0925_ai_enrichment(db, cfg)["ai_status"] == "ready"
    assert values() == [(86, 3, 89)] * 5
    rt.delete_key(KEY)
    assert values() == [(86, 3, 89)] * 5
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v5")
    assert values() == [(86, 3, 89)] * 5
    clock.at += timedelta(days=3)
    assert values() == [(86, 3, 89)] * 5
    db.execute("UPDATE auction_ai_score_traces SET band_adjust=-5 WHERE symbol=?", [SYM])
    assert not values()


@pytest.mark.parametrize("edit", ["band", "veto", "score"])
def test_cold_revision_does_not_trust_inconsistent_trace(market, edit):
    db, _, _, _, rt = market
    freeze(market)
    rt.delete_key(KEY)
    if edit == "band":
        db.execute("UPDATE auction_ai_score_traces SET band_adjust=-5")
    elif edit == "veto":
        db.execute("UPDATE auction_candidates_daily SET dual_veto=NOT dual_veto")
    else:
        db.execute("UPDATE auction_candidates_daily SET dual_ai_prob=33")
        db.execute("UPDATE auction_ai_score_traces SET ai_prob=33")
    assert not read(market)["candidates"]


@pytest.mark.parametrize("cold", [False, True])
@pytest.mark.parametrize("degrade", [False, True])
def test_commit_barrier_between_validated_snapshot_and_render(market, monkeypatch, cold, degrade):
    db, cfg, clock, _, rt = market
    hot = freeze(market)
    if cold:
        rt.delete_key(KEY)
    clock.at = clock.at.replace(minute=28, second=0)
    old = clock.at
    original = v6_recovery.original_batch
    fired = []

    def barrier(*args, **kwargs):
        result = original(*args, **kwargs)
        if not fired:
            fired.append(True)
            clock.at = old + timedelta(microseconds=1)
            if not degrade:
                monkeypatch.setattr(stage_runner, "score_candidates_dual_async", score)
            assert stage_runner.run_0925_ai_enrichment(db, cfg)["ai_status"] == (
                "degraded" if degrade else "ready"
            )
            clock.at = old
        return result

    monkeypatch.setattr(v6_recovery, "original_batch", barrier)
    try:
        result = read(market)
    except BatchChanged:
        result = {}
    assert fired and result.get("ai_status") == "pending"
    assert [r["dual_ai_raw"] for r in result["candidates"]] == [r["dual_ai_raw"] for r in hot["candidates"]]
    assert not read(market)["candidates"]
    clock.at += timedelta(microseconds=1)
    assert read(market)["ai_status"] == ("degraded" if degrade else "ready")
