import json
from datetime import timedelta
from unittest.mock import Mock

import pytest
from test_auction_fast_loop import DAY, SYM
from test_auction_fast_loop import desk as desk
from test_s69_contract import market as market

from app.domains.auction import archive, hot_cache, pipeline_service, query_service, stage_runner
from app.domains.auction.v6_evidence import BatchChanged
from app.domains.auction.v6_recovery import restore
from app.engines.call_auction import dual_scorer
from app.infra.redis_keys import auction_frozen_matrix_key

KEY = auction_frozen_matrix_key(DAY)
OLD = f"pgc:auction:frozen_matrix:v1:{DAY}"


def freeze(market):
    db, cfg, _, _, rt = market
    result = stage_runner.run_0925_quant_freeze(db, cfg)
    assert result["is_frozen"] and result["candidate_count"] == 5
    assert not rt.get_json(OLD)
    return rt.get_json(KEY)


def routes(db):
    return {
        s: json.loads(r)
        for s, r in db.fetchall_tuples("SELECT symbol,model_routing_json FROM auction_ai_score_traces")
    }


@pytest.mark.parametrize("cold", [True, False])
@pytest.mark.parametrize("mode", ["ready", "degraded"])
def test_original_survives_revision_and_switch(market, monkeypatch, cold, mode):
    db, cfg, clock, adapter, rt = market
    hot = freeze(market)
    before = routes(db)
    first = before[hot["ordered_symbols"][0]]
    assert first["quant_rank"] == 0 and first["v6_original"]["main_pool_rank"] == 1
    assert first["v6_original"]["proof"] == "prev_td_risk_plus_dual_name_and_live_match"
    assert first["v6_original"]["risk_date"] == "2026-12-03"
    assert first["v6_batch"]["_calibration"]["adjustments"] == {}
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v5")
    clock.at += timedelta(seconds=20)
    if cold:
        rt.delete_key(KEY)
    db.execute("DELETE FROM daily_auction")
    db.execute("DELETE FROM stock_fundamental_risk")
    monkeypatch.setattr(pipeline_service, "opening_context", Mock(side_effect=AssertionError))
    monkeypatch.setattr(archive, "_load_or_fetch_tick_features", Mock(side_effect=AssertionError))
    monkeypatch.setattr(stage_runner, "get_latest_calibration_map", Mock(side_effect=AssertionError))
    if mode == "ready":

        async def run(*a, **kw):
            async def model(*a):
                return dict(pro_score=88, k3_risk=16, veto=False)

            assert kw["calibration_map"] == {}
            return await dual_scorer.score_candidates_dual_async(*a, **kw, llm_caller=model)

        monkeypatch.setattr(stage_runner, "score_candidates_dual_async", run)
    result = stage_runner.run_0925_ai_enrichment(db, cfg)
    assert result["ai_status"] == mode
    after = routes(db)
    for sym, route in after.items():
        assert route["revision"] == 1
        for field in ("v6_batch", "v6_original", "quant_rank", "batch_id", "frozen_match"):
            assert route.get(field) == before[sym].get(field)
    rt.delete_key(KEY)
    restored = restore(db, DAY, clock.at)
    assert restored["ai_status"] == mode
    assert restored["ordered_symbols"] == hot["ordered_symbols"]
    payload = query_service.get_auction_matrix_payload(db, settings=cfg)
    assert payload["scorer_version"] == "v6" and payload["is_frozen"]
    assert [r["main_pool_rank"] for r in payload["candidates"]] == [1, 2, 3, 4, 5]
    assert adapter.fetch_daily_auc.call_count == 1


def test_invalid_cache_and_missing_rows(market):
    db, cfg, clock, _, rt = market
    hot = freeze(market)
    rows = hot["candidates"]
    for change in (
        dict(candidates=rows[::-1]),
        dict(candidates=rows[1:]),
        dict(candidates=rows + rows),
        dict(revision="changed"),
        dict(scorer_version="v5"),
        dict(rules_version="auction-v6.1"),
        dict(batch_id="xx"),
        dict(recorded_at_utc="2026-12-04T01:24:59Z"),
    ):
        rt.set_json(KEY, hot | change)
        assert hot_cache.load_hot_auction_matrix(cfg, DAY) is None
        public = query_service.get_auction_matrix_payload(db, settings=cfg)
        assert [r["symbol"] for r in public["candidates"]] == hot["ordered_symbols"]
    db.execute("DELETE FROM auction_candidates_daily WHERE symbol=?", [SYM])
    with pytest.raises(BatchChanged):
        restore(db, DAY, clock.at)
    assert not query_service.get_auction_matrix_payload(db, settings=cfg)["candidates"]


def test_v1_read_only_and_v2_priority(desk, monkeypatch):
    db, cfg, _, _, rt = desk
    old = freeze(desk)
    for k in ("revision", "batch_id", "rules_version", "scorer_version", "ordered_symbols"):
        old.pop(k)
    rt.delete_key(KEY)
    rt.set_json(OLD, old)
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v6")
    assert hot_cache.load_hot_auction_matrix(cfg, DAY)["scorer_version"] == "v5"
    assert stage_runner.run_0925_quant_freeze(db, cfg)["unchanged"]
    assert hot_cache.save_hot_auction_matrix(cfg, DAY, dict(old, ai_status="quant_only", scorer_version="v5"))
    assert hot_cache.load_hot_auction_matrix(cfg, DAY)["ai_status"] == "quant_only"
    assert rt.get_json(OLD) == old


def test_shadow_private_and_readonly_observation(market, monkeypatch):
    db, cfg, _, adapter, rt = market
    adapter.fetch_daily_auc.return_value[-1].update(m_price=11, auc_pct_chg=10)
    monkeypatch.setattr(
        pipeline_service,
        "fetch_auction_tick_evolution_batch",
        lambda *a, **kw: {SYM: [dict(time="09:24:00", auc_pct_chg=1), dict(time="09:25:00", auc_pct_chg=3)]},
    )
    assert stage_runner.run_0925_quant_freeze(db, cfg)["candidate_count"] == 4
    row = routes(db)[SYM]["v6_original"]["origin"]
    assert row["_micro"]["shadow_ambush_adj"] == -6 and row["_parts"]["tail_v6"] == 0
    assert (
        db.fetch_scalar("SELECT tail_pattern FROM daily_auction_tick_features WHERE symbol=?", [SYM])
        == "TAIL_SURGE"
    )
    result = query_service.get_auction_matrix_payload(db, settings=cfg)
    assert len(result["locked_limit_bellwethers"]) == 1
    assert next(c for c in result["candidates"] if c["symbol"] == SYM)["tail_pattern"] == "TAIL_AMBUSH"
    trace = query_service.get_auction_trace_detail(db, SYM, trade_date=DAY)
    assert trace and "TAIL_AMBUSH" not in json.dumps(trace, default=str)
    public = json.dumps([result, trace, rt.publish_event.call_args.args[0]], default=str)
    for key in (
        "shadow_ambush_adj",
        "v6_original",
        "v6_batch",
        "_raw",
        "_coverage",
        "frozen_match",
        "batch_id",
        "pro_model",
    ):
        assert json.dumps(key) not in public


def test_no_anchor_no_scores_or_notifications(market):
    db, cfg, _, adapter, rt = market
    db.execute("DELETE FROM stock_fundamental_risk")
    result = stage_runner.run_0925_quant_freeze(db, cfg)
    assert not result["is_frozen"] and not result["recoverable_original"] and not result["core_count"]
    rt.publish_event.assert_not_called()
    assert not db.fetch_scalar("SELECT COUNT(*) FROM auction_candidates_daily")
    assert stage_runner.run_0925_ai_enrichment(db, cfg)["skipped"] == "not_frozen"
    assert not rt.get_json(KEY)


@pytest.mark.parametrize("name", ["*ST今日", "S今日", "PT今日", "今日退"])
def test_bad_current_name(market, name):
    db, cfg, _, adapter, _ = market
    adapter.fetch_daily_auc.return_value[0]["name"] = name
    assert stage_runner.run_0925_quant_freeze(db, cfg)["candidate_count"] == 4


def test_v6_never_promotes_unstamped_source_to_frozen(market, monkeypatch):
    db, cfg, _, _, rt = market
    monkeypatch.setattr(stage_runner, "get_last_input_meta", lambda: None)
    result = stage_runner.run_0925_quant_freeze(db, cfg)
    assert not result["is_frozen"] and not rt.get_json(KEY)
    assert not db.fetch_scalar("SELECT count(*) FROM auction_candidates_daily WHERE is_frozen")


def test_conflicting_venue_rejected_before_both_sector_and_rank(market):
    db, cfg, _, adapter, rt = market
    rows = adapter.fetch_daily_auc.return_value
    rows.append(dict(rows[0], symbol="600001.SZ"))
    assert stage_runner.run_0925_quant_freeze(db, cfg)["candidate_count"] == 4
    assert SYM not in rt.get_json(KEY)["ordered_symbols"]


def test_twenty_percent_scale_and_exchange_reference(market):
    db, cfg, _, adapter, rt = market
    sym = "300001.SZ"
    for table in ("stock_fundamental_risk", "screener_daily_snapshot", "daily_valuation"):
        db.execute(f"UPDATE {table} SET symbol=? WHERE symbol=?", [sym, SYM])
    adapter.fetch_daily_auc.return_value[0].update(symbol=sym, m_price=10.5, auc_pct_chg=5)
    freeze(market)
    assert routes(db)[sym]["v6_original"]["origin"]["_parts"]["price_v6"] == 30
