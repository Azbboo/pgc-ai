"""Re-sealed cache payloads are not independent authorities for price or core eligibility."""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from test_auction_fast_loop import DAY, SYM, SYMS
from test_auction_fast_loop import desk as desk
from test_auction_recovery import score
from test_s69_contract import market as market
from test_s69_freeze import KEY, OLD

from app.domains.auction import (
    hot_cache,
    live_overlay_service,
    pipeline_service,
    query_service,
    stage_runner,
    v6_recovery,
)
from app.engines.call_auction import dual_scorer


def read(m, **kw):
    return query_service.get_auction_matrix_payload(m[0], settings=m[1], trade_date=DAY, **kw)


@pytest.mark.parametrize("mode", ["v1", "v5", "v6"])
@pytest.mark.parametrize(
    "locked,field,value",
    [
        (False, "m_price", 9.99),
        (True, "m_price", 9.99),
        (True, "name", "错股"),
        (False, "hunter_grade", "X"),
        (False, "auc_to_pre_vol_pct", 7.8),
        (False, "brief", {"test": 1}),
        (True, "gate_passed", None),
        (True, "auc_pct_chg", 3),
    ],
)
def test_only_original_drives_overlay(market, monkeypatch, mode, locked, field, value):
    db, cfg, clock, adapter, rt = market
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v6" if mode == "v6" else "v5")
    adapter.fetch_daily_auc.return_value[-1].update(m_price=11, auc_pct_chg=10)
    assert stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    hot = rt.get_json(KEY)
    target = SYMS[-1] if locked else SYM
    row = next(c for c in hot["bellwethers" if locked else "candidates"] if c["symbol"] == target)
    price = row["m_price"]
    assert price == (11 if locked else 10.3)
    row[field] = not row[field] if value is None else value
    if mode == "v1":
        for k in ("revision", "batch_id", "ordered_symbols", "scorer_version", "rules_version"):
            hot.pop(k)
        rt.delete_key(KEY)
        rt.set_json(OLD, hot)
    else:
        assert hot_cache.save_hot_auction_matrix(cfg, DAY, hot)
    clock.at = clock.at.replace(minute=31)
    monkeypatch.setattr(
        live_overlay_service,
        "_fetch_fresh_intraday_quotes",
        lambda *_: {target: {"close": price, "pct_chg": 3}},
    )
    bad = hot_cache.load_hot_auction_matrix(cfg, DAY)
    assert bad
    result = read(market)
    restored = next(
        c for c in result["locked_limit_bellwethers" if locked else "candidates"] if c["symbol"] == target
    )
    assert restored["m_price"] == price and restored["after_auc_pct"] == 0
    assert restored.get(field) != row[field]
    assert v6_recovery.valid_hot(db, DAY, clock.at, bad) is None


@pytest.mark.parametrize("case", ["unknown", "six", "dump", "veto"])
@pytest.mark.parametrize("revision", [0, 1])
def test_tier_cannot_contradict_its_eligibility(market, monkeypatch, case, revision):
    db, cfg, clock, adapter, rt = market

    def gate(db, rows, **kwargs):
        risk = SimpleNamespace(anomaly_risk="SAFE", dev_10d_pct=0, room_to_trigger_pct=20)
        return {
            r["symbol"]: SimpleNamespace(layer1=risk, gate_passed=case != "veto", veto_reasons=[])
            for r in rows
        }

    monkeypatch.setattr(pipeline_service, "evaluate_unified_batch", gate)
    monkeypatch.setattr(
        pipeline_service,
        "opening_context",
        lambda *_: {"emotion_stage": "unknown" if case == "unknown" else "ferment"},
    )
    monkeypatch.setattr(
        dual_scorer, "_quant_stat_fallback", lambda *a, **kw: (70, 30, case == "veto", "", "")
    )
    inputs = adapter.fetch_daily_auc.return_value
    if case == "six":
        for table in ("screener_daily_snapshot", "daily_valuation", "stock_fundamental_risk"):
            db.execute(
                f"INSERT INTO {table} SELECT * REPLACE ('600006.SH' AS symbol) FROM {table} WHERE symbol=?",
                [SYM],
            )
        inputs.append(dict(inputs[0], symbol="600006.SH"))
    for row in inputs:
        row.update(m_price=10.3, auc_pct_chg=3, open_bid_pct=0.5, auc_to_pre_vol_pct=3)
    if case == "dump":
        monkeypatch.setattr(
            pipeline_service,
            "fetch_auction_tick_evolution_batch",
            lambda *a, **k: {
                SYM: [dict(time="09:24:00", auc_pct_chg=5.5), dict(time="09:25:00", auc_pct_chg=3)]
            },
        )
    assert stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    if revision:
        clock.at += timedelta(seconds=25)
        monkeypatch.setattr(stage_runner, "score_candidates_dual_async", score)
        assert stage_runner.run_0925_ai_enrichment(db, cfg)["ai_status"] == "ready"
    current = rt.get_json(KEY)["candidates"]
    target = current[5] if case == "six" else next(c for c in current if c["symbol"] == SYM)
    assert target["verdict_tier"] != "CORE_MEAT"
    if case == "veto":
        assert target["dual_veto"]
    if case == "dump":
        assert target["tail_hard_block"]
    if case == "six":
        assert target["main_pool_rank"] == 6
    if case == "unknown":
        assert target["_stage"] == "unknown"
    db.execute(
        "UPDATE auction_candidates_daily SET verdict_tier='CORE_MEAT' WHERE symbol=?", [target["symbol"]]
    )
    rt.publish_event.reset_mock()
    for cold in [False, True]:
        if cold:
            rt.delete_key(KEY)
        result = read(market)
        assert result["display_state"] == "corrupted_archive" and not result["candidates"]
    assert not stage_runner.run_0925_quant_freeze(db, cfg)["ok"]
    rt.publish_event.assert_not_called()


@pytest.mark.parametrize("cache", ["absent", "bad", "present"])
@pytest.mark.parametrize("failure", ["delete", "defrost"])
def test_orphan_original_cannot_fall_through(market, monkeypatch, cache, failure):
    db, cfg, clock, adapter, rt = market
    adapter.fetch_daily_auc.return_value = adapter.fetch_daily_auc.return_value[:1]
    assert stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    if cache == "absent":
        rt.delete_key(KEY)
    if cache == "bad":
        rt.set_json(KEY, {"broken": True})
    db.execute(
        "DELETE FROM auction_candidates_daily"
        if failure == "delete"
        else "UPDATE auction_candidates_daily SET is_frozen=FALSE"
    )
    rt.publish_event.reset_mock()
    for version in ["v6", "v5"]:
        monkeypatch.setenv("AUCTION_SCORER_VERSION", version)
        result = read(market)
        assert result["display_state"] == "corrupted_archive"
        assert (
            not result["candidates"]
            and not result["recoverable_original"]
            and not result["is_observation_only_day"]
        )
        assert not stage_runner.run_0925_quant_freeze(db, cfg)["ok"]
    rt.publish_event.assert_not_called()
    assert adapter.fetch_daily_auc.call_count == 1
    db.execute(
        "UPDATE auction_ai_score_traces SET model_routing_json=?",
        [json.dumps({"scorer_version": "v6", "quant_rank": 0})],
    )
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v6")
    assert read(market)["display_state"] == "recomputed"


@pytest.mark.parametrize("warning", ["overheat_warnings", "nuclear_warnings"])
def test_warnings_survive_publication_and_filters(market, monkeypatch, warning):
    db, cfg, clock, adapter, rt = market
    db.execute("UPDATE screener_daily_snapshot SET high=10.1")
    hot = warning == "overheat_warnings"
    adapter.fetch_daily_auc.return_value = [
        dict(
            adapter.fetch_daily_auc.return_value[0],
            m_price=10.7 if hot else 9.5,
            auc_pct_chg=7 if hot else -5,
        )
    ]
    adapter.fetch_auc_kp_down.return_value = [] if hot else [dict(symbol=SYM, tradedate=DAY)]
    result = stage_runner.run_0925_quant_freeze(db, cfg)
    for when in [DAY, "2026-12-07"]:
        if when != DAY:
            clock.at += timedelta(days=3)
        response = read(market, sector="none", strategy="none")
        assert (
            len(response[warning]) == 1 and not response["candidates"] and not response["observation_items"]
        )
        assert response["display_state"] == "warnings_only"
        assert not response["recoverable_original"] and not response["is_observation_only_day"]
    assert result["outcome_state"] == "warnings_only" and result["core_count"] == 0
    assert not rt.get_json(KEY)
    rt.publish_event.assert_not_called()


def test_unreadable_legacy_digest_needs_ledger_quotes(market, monkeypatch):
    db, cfg, clock, _, rt = market
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v5")
    assert stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    cached = hot_cache.load_hot_auction_matrix(cfg, DAY)
    assert v6_recovery.valid_hot(db, DAY, clock.at, cached)
    route = json.loads(
        db.fetch_scalar("SELECT model_routing_json FROM auction_ai_score_traces WHERE symbol=?", [SYM])
    )
    route.pop("legacy_projection", None)
    db.execute(
        "UPDATE auction_ai_score_traces SET model_routing_json=? WHERE symbol=?", [json.dumps(route), SYM]
    )
    assert not v6_recovery.valid_hot(db, DAY, clock.at, cached)
    assert next(c for c in read(market)["candidates"] if c["symbol"] == SYM)["m_price"] == 10.3
