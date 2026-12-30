"""Business regressions using only public baseline entry points."""

import pytest
from test_auction_fast_loop import DAY, SYM, SYMS
from test_auction_fast_loop import desk as desk

from app.domains.auction import hot_cache, pipeline_service, stage_runner
from app.infra.redis_keys import auction_frozen_matrix_key

PREV = "2026-12-03"


@pytest.fixture
def market(desk, monkeypatch):
    monkeypatch.delenv("AUCTION_SCORER_VERSION", raising=False)
    db, cfg, clock, adapter, rt = desk
    for sym in SYMS:
        db.execute("INSERT INTO stock_fundamental_risk(as_of_date,symbol) VALUES (?,?)", [PREV, sym])
        db.execute("INSERT INTO daily_valuation(trade_date,symbol,circ_mv_yi) VALUES (?,?,50)", [PREV, sym])
    return desk


def compute(market):
    db, cfg, *_ = market
    return pipeline_service.run_matrix_computation(
        db, cfg, DAY, is_frozen=False, run_dual_ai=False, samples=1
    )


@pytest.mark.parametrize(
    "fault",
    [
        "absent",
        "today",
        "stale",
        "is_st_official",
        "is_suspended",
        "major_risk_flag",
        "null_is_st_official",
        "null_is_suspended",
        "null_major_risk_flag",
        "prev_name",
        "missing_mv",
        "zero_mv",
        "null_pv",
        "bool_pv",
        "blank_name",
    ],
)
def test_incomplete_inputs_reject_main_pool(market, fault):
    db, _, _, adapter, _ = market
    if fault == "absent":
        db.execute("DELETE FROM stock_fundamental_risk")
    elif fault in ("today", "stale"):
        db.execute(
            "UPDATE stock_fundamental_risk SET as_of_date=?", [DAY if fault == "today" else "2026-12-02"]
        )
    elif fault == "prev_name":
        db.execute("UPDATE screener_daily_snapshot SET name='*ST昨日'")
    elif fault.endswith("mv"):
        db.execute("UPDATE daily_valuation SET circ_mv_yi=?", [0 if fault == "zero_mv" else None])
    elif fault in ("null_pv", "bool_pv", "blank_name"):
        for row in adapter.fetch_daily_auc.return_value:
            if fault == "blank_name":
                row["name"] = ""
            else:
                row["auc_to_pre_vol_pct"] = None if fault == "null_pv" else False
    else:
        value = "NULL" if fault.startswith("null_") else "TRUE"
        db.execute(f"UPDATE stock_fundamental_risk SET {fault.removeprefix('null_')}={value}")
    assert not compute(market)["candidates"]


def test_new_freeze_keeps_rank_and_origin(market):
    db, cfg, _, _, rt = market
    result = stage_runner.run_0925_quant_freeze(db, cfg)
    assert result["is_frozen"] and result["candidate_count"] == 5
    assert auction_frozen_matrix_key(DAY) == f"pgc:auction:frozen_matrix:v2:{DAY}"
    assert not rt.get_json(f"pgc:auction:frozen_matrix:v1:{DAY}")
    batch = hot_cache.load_hot_auction_matrix(cfg, DAY)
    assert batch["scorer_version"] == "v6"
    assert [r["main_pool_rank"] for r in batch["candidates"]] == list(range(1, 6))


def test_ambush_never_receives_surge_points(market, monkeypatch):
    market[0].execute("UPDATE screener_daily_snapshot SET high=10.1")  # isolate tail from r08
    ticks = [{"time": "09:24:00", "auc_pct_chg": 1}, {"time": "09:25:00", "auc_pct_chg": 3}]
    monkeypatch.setattr(pipeline_service, "fetch_auction_tick_evolution_batch", lambda *a, **kw: {SYM: ticks})
    row = next(c for c in compute(market)["candidates"] if c["symbol"] == SYM)
    assert row["tail_pattern"] == "TAIL_AMBUSH"
    assert row["hunter_score"] == 79
