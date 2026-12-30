from datetime import timedelta

import pytest
from test_auction_fast_loop import DAY, SYM
from test_auction_fast_loop import desk as desk
from test_s69_contract import market as market
from test_s69_freeze import KEY, freeze

from app.domains.auction import query_service, stage_runner
from app.domains.auction.v6_evidence import BatchChanged
from app.domains.auction.v6_recovery import restore


@pytest.mark.parametrize("fault", ["rank", "revision", "raw", "head", "extra"])
def test_missing_or_corrupt_origin_is_never_recomputed(market, fault):
    db, cfg, clock, adapter, rt = market
    data = freeze(market)
    if fault == "head":
        db.execute("DELETE FROM auction_ai_score_traces WHERE symbol=?", [data["ordered_symbols"][0]])
    elif fault == "raw":
        db.execute("UPDATE auction_candidates_daily SET dual_ai_raw=12.5 WHERE symbol=?", [SYM])
    elif fault == "extra":
        db.execute(
            "INSERT INTO auction_ai_score_traces(trace_id,trade_date,symbol) VALUES ('x',?,'600010.SH')",
            [DAY],
        )
    else:
        import json

        route = json.loads(
            db.fetch_scalar("SELECT model_routing_json FROM auction_ai_score_traces WHERE symbol=?", [SYM])
        )
        route["quant_rank" if fault == "rank" else "revision"] = 45
        db.execute(
            "UPDATE auction_ai_score_traces SET model_routing_json=? WHERE symbol=?", [json.dumps(route), SYM]
        )
    with pytest.raises(BatchChanged):
        restore(db, DAY, clock.at)
    rt.delete_key(KEY)
    assert not stage_runner.run_0925_quant_freeze(db, cfg)["ok"]
    clock.at += timedelta(seconds=5)
    assert not stage_runner.run_0925_ai_enrichment(db, cfg)["ok"]
    assert not query_service.get_auction_matrix_payload(db, settings=cfg)["candidates"]
    adapter.fetch_daily_auc.assert_called_once()


def test_bj_solo_read_only(market):
    db, cfg, _, adapter, rt = market
    sym = "920001.BJ"
    for name in ("screener_daily_snapshot", "daily_valuation", "stock_fundamental_risk"):
        db.execute(f"UPDATE {name} SET symbol=? WHERE symbol=?", [sym, SYM])
    adapter.fetch_daily_auc.return_value = [dict(adapter.fetch_daily_auc.return_value[0], symbol=sym)]
    result = stage_runner.run_0925_quant_freeze(db, cfg)
    assert result["outcome_state"] == "observation_only" and not result["recoverable_original"]
    assert not result.get("preserved_readonly")
    assert not db.fetch_scalar("SELECT count(*) FROM auction_candidates_daily")
    assert not rt.get_json(KEY)
    public = query_service.get_auction_matrix_payload(db, settings=cfg)
    assert not public["candidates"] and not public["recoverable_original"]
    (obs,) = public["observation_items"]
    assert obs["is_observation"] and obs["main_pool_rank"] is None


def test_locked_only_separate_and_recoverable(market):
    db, cfg, _, adapter, rt = market
    adapter.fetch_daily_auc.return_value = [
        dict(adapter.fetch_daily_auc.return_value[0], m_price=11, auc_pct_chg=10)
    ]
    result = stage_runner.run_0925_quant_freeze(db, cfg)
    assert result["is_frozen"] and not result["candidate_count"] and result["bellwether_count"] == 1
    rt.delete_key(KEY)
    assert stage_runner.run_0925_ai_enrichment(db, cfg)["skipped"] == "not_pending"
    public = query_service.get_auction_matrix_payload(db, settings=cfg)
    assert public["locked_limit_bellwethers"][0]["verdict_tier"] == "LOCKED_LIMIT"
    assert not public["candidates"]
