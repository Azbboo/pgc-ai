"""Sign legacy-format rows before the first write. Never edit a signed row to simulate a valid one."""

import json
from datetime import timedelta
from unittest.mock import Mock

import pytest
from test_auction_fast_loop import DAY, SYM, SYMS
from test_auction_recovery import score
from test_s69_contract import market as market
from test_s69_freeze import KEY, routes
from test_s69_settlement import DUE, bars
from test_s70_auction_runtime import desk as desk
from test_s70_auction_runtime import read

from app.domains.auction import calibration_service as cal
from app.domains.auction import hot_cache, pipeline_service, stage_runner, v6_pipeline
from app.domains.auction.v6_recovery import restore, valid_hot

R08 = "r08_weak_to_strong"
OLD = "auction_hunter"
NEW = "v6_steady"
CASE = dict(
    outcome_id="a2_2026-12-01_600001.SH",
    trade_date="2026-12-01",
    symbol=SYM,
    entry_strategy=OLD,
    record_type="竞价成交价跟踪",
    is_t0_zt=False,
    is_big_meat=False,
    scorer_version="v6",
    settlement_base_version="auc_v2",
    t1_open_from_auc_pct=1,
    t1_high_from_auc_pct=3,
    t1_close_from_auc_pct=0,
)


def sign(market, monkeypatch, *, old=True, bells_only=False, mixed=False):
    db, cfg, clock, adapter, rt = market
    members = SYMS[:2]
    if mixed or bells_only:
        adapter.fetch_daily_auc.return_value[-1].update(m_price=11, auc_pct_chg=10)
    if bells_only:
        adapter.fetch_daily_auc.return_value = adapter.fetch_daily_auc.return_value[-1:]
    if mixed:
        for name in ("screener_daily_snapshot", "daily_valuation", "stock_fundamental_risk"):
            db.execute(f"UPDATE {name} SET symbol='920001.BJ' WHERE symbol=?", [SYMS[-2]])
        adapter.fetch_daily_auc.return_value[-2]["symbol"] = "920001.BJ"
        db.execute("UPDATE screener_daily_snapshot SET high=10.1 WHERE symbol=?", [SYMS[1]])
        adapter.fetch_daily_auc.return_value[0]["open_bid_pct"] = 0.5
        db.execute(
            """INSERT INTO limit_pool_history(trade_date,symbol,name,limit_type,is_break)
                      VALUES ('2026-12-03',?,'样本股','u',TRUE)""",
            [SYM],
        )
        for symbol in ("600006.SH", "600007.SH", "600008.SH"):
            members.append(symbol)
            db.execute(
                "INSERT INTO screener_daily_snapshot SELECT * REPLACE (? AS symbol) FROM screener_daily_snapshot WHERE symbol=?",
                [symbol, SYM],
            )
            adapter.fetch_daily_auc.return_value.append(
                dict(adapter.fetch_daily_auc.return_value[1], symbol=symbol, auc_vol_ratio=0.1)
            )

    compute = pipeline_service.run_matrix_computation

    def prior_computation(*a, **kw):
        data = compute(*a, **kw)
        for row in data["candidates"] + data["bellwethers"] + data["observation_items"]:
            if "r09_anti_nuke" not in row["strategy_tags"]:
                row.update(
                    strategy_id=OLD, strategy_tags=[OLD] + ([R08] if R08 in row["strategy_tags"] else [])
                )
        return data

    with monkeypatch.context() as patch:
        if old:
            patch.setattr(pipeline_service, "run_matrix_computation", prior_computation)
        patch.setattr(pipeline_service, "retrieve_similar_cases", lambda *a, **kw: [CASE.copy()])
        patch.setattr(
            v6_pipeline,
            "load_theme_members_for_date",
            lambda *a, **kw: [dict(theme_code="A", theme_name="样本板块", symbol=s) for s in members],
        )
        result = stage_runner.run_0925_quant_freeze(db, cfg)
    assert result["is_frozen"]
    hot = hot_cache.load_hot_auction_matrix(cfg, DAY)
    assert hot and valid_hot(db, DAY, clock.at, hot)
    return hot


def assert_main(public):
    assert public["candidates"]
    for row in public["candidates"]:
        assert row.get("strategy_id") == NEW
        resonant = R08 in row["strategy_tags"]
        assert row["strategy_tags"] == [NEW] + ([R08] if resonant else [])
        assert row["strategy_labels"] == ["竞价稳健主池"] + (["弱转强共振"] if resonant else [])
        assert row["v6_score"] == row["hunter_score"]
    counts = public["strategy_counts"]
    assert counts["all"] == counts.get(NEW) == len(public["candidates"])
    assert counts[R08] == sum(R08 in row["strategy_tags"] for row in public["candidates"])
    assert all(counts[k] == 0 for k in (OLD, "r03_leader_relay", "r09_anti_nuke"))


@pytest.mark.parametrize("old", [True, False])
def test_roles_filters_and_supplements(market, monkeypatch, old):
    db, cfg, _, _, rt = market
    raw = sign(market, monkeypatch, mixed=True, old=old)
    original = routes(db)
    assert len(raw["candidates"]) == 3 and len(raw["observation_items"]) == len(raw["bellwethers"]) == 1
    assert all(c["strategy_id"] == (OLD if old else NEW) for c in raw["candidates"])
    assert raw["bellwethers"][0]["strategy_tags"] == ([OLD] if old else ["locked_limit"])
    assert raw["observation_items"][0]["strategy_id"] == (OLD if old else "observation")
    hit = [c["symbol"] for c in raw["candidates"] if R08 in c["strategy_tags"]]
    assert 0 < len(hit) < 3
    for cold in (False, True):
        if cold:
            rt.delete_key(KEY)
        view = read(market)
        assert_main(view)
        (bell,) = view["locked_limit_bellwethers"]
        assert bell["strategy_id"] == "locked_limit" and bell["strategy_labels"] == ["一字风向标"]
        assert not bell.get("main_pool_rank") and "v6_score" not in bell
        (obs,) = view["observation_items"]
        assert obs["strategy_id"] == "observation" and "v6_score" not in obs and obs["is_observation"]
        for key in (OLD, "r03_leader_relay", "r09_anti_nuke", NEW):
            assert read(market, strategy=key)["candidates"] == view["candidates"]
        assert not read(market, strategy="unknown")["candidates"]
        assert [r["symbol"] for r in read(market, strategy=R08)["candidates"]] == hit
        sector = read(market, sector="A")
        assert_main(sector)
        assert not sector["locked_limit_bellwethers"]
        assert len(sector["observation_items"]) == 3
        assert all(
            c["is_sector_supplement"] and c["strategy_labels"] == ["板块领涨补充"]
            for c in sector["observation_items"]
        )
        assert {c["symbol"] for c in sector["candidates"]} == set(SYMS[:2])
        assert read(market, strategy="other", sector="A")["strategy_counts"] == sector["strategy_counts"]
        assert routes(db) == original
        assert hot_cache.load_hot_auction_matrix(cfg, DAY) == (None if cold else raw)


def test_v6_skips_finalizer_and_preserves_order(market, monkeypatch):
    finalizer = Mock(wraps=pipeline_service.finalize_hunter_candidates)
    monkeypatch.setattr(pipeline_service, "finalize_hunter_candidates", finalizer)
    hot = sign(market, monkeypatch, old=False)
    finalizer.assert_not_called()
    assert [c["symbol"] for c in read(market)["candidates"]] == hot["ordered_symbols"]
    assert read(market)["ai_status"] == "pending" and "评分中" in read(market)["ai_status_label"]


@pytest.mark.parametrize("status", ["ready", "degraded"])
def test_prior_format_recovery_enrichment_and_settlement(market, monkeypatch, status):
    db, cfg, clock, _, rt = market
    hot = sign(market, monkeypatch)
    before = routes(db)
    assert all(r["v6_original"]["origin"]["strategy_id"] == OLD for r in before.values())
    rt.delete_key(KEY)
    assert stage_runner.run_0925_quant_freeze(db, cfg)["unchanged"]
    assert rt.get_json(KEY)["batch_id"] == hot["batch_id"]
    clock.at += timedelta(seconds=15)
    if status == "ready":
        monkeypatch.setattr(stage_runner, "score_candidates_dual_async", score)
    result = stage_runner.run_0925_ai_enrichment(db, cfg)
    assert result["ai_status"] == status
    rt.delete_key(KEY)
    assert restore(db, DAY, clock.at)["ai_status"] == status
    for sym, route in routes(db).items():
        for key in ("v6_batch", "v6_original", "batch_id", "case_inputs", "case_inputs_sha256", "quant_rank"):
            assert route.get(key) == before[sym].get(key)
    bars(db, clock, monkeypatch)
    assert cal.settle_auction_outcomes(db)["v6"]["settled"] == 5
    assert_main(read(market))
    assert db.fetch_scalar("SELECT count(*) FROM auction_ai_outcomes WHERE entry_strategy='v6_steady'") == 5


def test_legacy_locked_only(market, monkeypatch):
    db, cfg, clock, _, rt = market
    hot = sign(market, monkeypatch, bells_only=True)
    assert not hot["candidates"] and hot["bellwethers"][0]["strategy_tags"] == [OLD]
    for cold in [False, True]:
        if cold:
            rt.delete_key(KEY)
        result = read(market)
        assert not result["candidates"] and result["strategy_counts"].get(NEW) == 0
        assert result["locked_limit_bellwethers"][0]["strategy_tags"] == ["locked_limit"]
    assert stage_runner.run_0925_quant_freeze(db, cfg)["settleable_candidate_count"] == 0
    bars(db, clock, monkeypatch)
    assert not cal.settle_auction_outcomes(db)["settled"]
    assert not db.fetch_scalar("SELECT count(*) FROM auction_ai_outcomes")


@pytest.mark.parametrize("field", ["origin", "rank", "case"])
def test_resealed_hot_labels_and_corrupt_original(market, monkeypatch, field):
    db, cfg, clock, adapter, rt = market
    hot = sign(market, monkeypatch)
    hot["candidates"][0]["strategy_tags"] = ["r09_anti_nuke"]
    assert hot_cache.save_hot_auction_matrix(cfg, DAY, hot)
    assert not valid_hot(db, DAY, clock.at, hot_cache.load_hot_auction_matrix(cfg, DAY))
    repaired = read(market)
    route = routes(db)[SYM]
    if field == "origin":
        route["v6_original"]["origin"]["strategy_id"] = NEW
    elif field == "rank":
        route["quant_rank"] += 1
    else:
        route["case_inputs"][0]["is_big_meat"] = True
    db.execute(
        "UPDATE auction_ai_score_traces SET model_routing_json=? WHERE symbol=?", [json.dumps(route), SYM]
    )
    assert read(market)["display_state"] == "corrupted_archive"
    assert not stage_runner.run_0925_ai_enrichment(db, cfg)["ok"]
    adapter.fetch_daily_auc.assert_called_once()
    assert_main(repaired)


def test_legacy_pending_source_retained_and_no_audit_churn(market, monkeypatch):
    db, _, clock, *_ = market
    sign(market, monkeypatch)
    bars(db, clock, monkeypatch)
    db.execute("UPDATE screener_daily_snapshot SET high=0 WHERE trade_date=? AND symbol=?", [DUE, SYM])
    summary = cal.settle_auction_outcomes(db)
    assert summary["v6"]["pending"] == 1 and not summary["complete"]
    assert db.fetch_scalar("SELECT count(*) FROM auction_ai_outcomes WHERE entry_strategy='v6_steady'") == 5
    db.execute(
        "UPDATE auction_ai_outcomes SET entry_strategy='auction_hunter' WHERE symbol IN (?,?)", SYMS[:2]
    )
    sql = "SELECT * FROM auction_ai_outcomes ORDER BY symbol"
    existing = db.fetchall_dicts(sql)
    clock.at += timedelta(minutes=1)
    assert cal.settle_auction_outcomes(db)["unchanged"] == 5 and db.fetchall_dicts(sql) == existing
    db.execute("UPDATE screener_daily_snapshot SET high=5.6 WHERE trade_date=? AND symbol=?", [DUE, SYM])
    clock.at += timedelta(minutes=1)
    assert cal.settle_auction_outcomes(db)["complete"]
    final = db.fetchall_dicts(sql)
    assert final[0]["entry_strategy"] == OLD and final[0]["audited_at"] > existing[0]["audited_at"]
    assert final[1:] == existing[1:]
    assert cal.settle_auction_outcomes(db)["unchanged"] == 5 and final == db.fetchall_dicts(sql)
