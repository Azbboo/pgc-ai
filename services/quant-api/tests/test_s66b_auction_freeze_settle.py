"""S66B A1/A2/A3 red-to-green tests: strict 09:25 first freeze, revision separation, settlement."""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.auction import (
    archive,
    calibration_service,
    hot_cache,
    input_rows,
    pipeline_service,
    query_service,
    stage_runner,
)
from app.domains.auction import live_overlay_service as overlay
from app.domains.market import sessions
from app.domains.review.auction_plans import opening_book
from app.domains.trading_agent.opening import evaluate_auction_verdicts
from app.engines.call_auction import dual_scorer
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import auction_frozen_matrix_key
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-04"
NEXT_DAY = "2026-12-07"
DAY_AFTER = "2026-12-08"
SYMS = [f"60000{i}.SH" for i in range(1, 6)]
SYM = SYMS[0]
KEY = auction_frozen_matrix_key(DAY)


@pytest.fixture
def auction_desk(monkeypatch, legacy_auction):
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v5")
    cfg = Settings()
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    clock = SimpleNamespace(at=datetime(2026, 12, 4, 9, 25, 5, tzinfo=sessions.CN))
    adapter = Mock()
    adapter.fetch_daily_auc.return_value = [
        {
            "tradedate": DAY,
            "symbol": s,
            "name": "样本股",
            "m_price": 10.5 if s in SYMS[1:3] else 10.3,
            "auc_pct_chg": 5.0 if s in SYMS[1:3] else 3.0,
            "auc_amt": 1.5e8,
            "auc_vol_ratio": 3.0,
            "auc_to_pre_vol_pct": 5.0,
            "auc_vol": 10000,
            "auc_turnover_rate": 0.35,
        }
        for s in SYMS
    ]
    for fn in ("fetch_auc_kp", "fetch_auc_kp_down", "fetch_daily_auc_fd", "fetch_theme_auc_kp"):
        getattr(adapter, fn).return_value = []
    members = [{"theme_code": "T", "theme_name": "测试板块", "symbol": s} for s in SYMS]
    db.executemany(
        """INSERT INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, amount_yi)
        VALUES ('2026-12-03', ?, '样本股', 10, 11, 10, 10, 10, 0, 10)""",
        [(s,) for s in SYMS],
    )
    for mod in (input_rows, pipeline_service, overlay, calibration_service, sessions):
        monkeypatch.setattr(mod, "now_cn", lambda: clock.at)
    for mod in (input_rows, overlay):
        monkeypatch.setattr(mod, "load_theme_members_for_date", lambda *_: members)
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: True)
    monkeypatch.setattr(input_rows, "get_meoz_adapter", lambda _: adapter)
    monkeypatch.setattr(pipeline_service, "fetch_auction_tick_evolution_batch", lambda *_a, **_kw: {})
    monkeypatch.setattr(dual_scorer, "resolve_llm_for_tier", lambda *a, **kw: ("", "", None))
    rt = get_redis_runtime(cfg)
    rt.clear_local_state()
    monkeypatch.setattr(rt, "publish_event", Mock())
    try:
        yield db, cfg, clock, adapter, rt
    finally:
        rt.clear_local_state()
        db.close()


def test_a1_first_freeze_strict_0926_cutoff_and_write_rollback(auction_desk, monkeypatch):
    db, cfg, clock, adapter, rt = auction_desk
    # 09:26:00 first call cannot freeze and query_service must return recomputed, not pending.
    clock.at = datetime(2026, 12, 4, 9, 26, 0, tzinfo=sessions.CN)
    res_0926 = stage_runner.run_0925_quant_freeze(db, cfg)
    assert res_0926["ok"] and res_0926["is_frozen"] is False
    assert db.fetch_scalar("SELECT COUNT(*) FROM auction_candidates_daily WHERE is_frozen=TRUE") == 0
    assert rt.get_json(KEY) is None
    assert stage_runner.run_0925_ai_enrichment(db, cfg).get("skipped") == "not_frozen"

    # Query service at 09:27 without a frozen original must return recomputed (never waiting/pending).
    db.execute("DELETE FROM auction_candidates_daily")
    db.execute("DELETE FROM daily_auction")
    clock.at = datetime(2026, 12, 4, 9, 27, 0, tzinfo=sessions.CN)
    payload = query_service.get_auction_matrix_payload(db, settings=cfg, trade_date=DAY)
    assert payload["is_frozen"] is False
    assert payload["ai_status"] == "recomputed"

    # Crossing 09:27:30 DURING transaction write rolls back the frozen write cleanly.
    db.execute("DELETE FROM auction_candidates_daily")
    db.execute("DELETE FROM auction_ai_score_traces")
    db.execute("DELETE FROM daily_auction")
    rt.clear_local_state()
    clock.at = datetime(2026, 12, 4, 9, 25, 58, tzinfo=sessions.CN)
    orig_write = stage_runner.write_candidates

    def slow_write(tx, td, data, now, recorded):
        orig_write(tx, td, data, now, recorded)
        clock.at = datetime(2026, 12, 4, 9, 27, 30, tzinfo=sessions.CN)

    monkeypatch.setattr(stage_runner, "write_candidates", slow_write)
    res_cross = stage_runner.run_0925_quant_freeze(db, cfg)
    assert res_cross["is_frozen"] is False
    assert db.fetch_scalar("SELECT COUNT(*) FROM auction_candidates_daily WHERE is_frozen=TRUE") == 0
    assert rt.get_json(KEY) is None


def test_a1_092559_crossing_and_stale_local_inputs_cannot_freeze(auction_desk):
    db, cfg, clock, adapter, rt = auction_desk
    # 09:25:59 fetch returns at 09:27:31 -> must not freeze.
    clock.at = datetime(2026, 12, 4, 9, 25, 59, tzinfo=sessions.CN)
    orig_rows = list(adapter.fetch_daily_auc.return_value)

    def cross_fetch(*_a, **_kw):
        clock.at = datetime(2026, 12, 4, 9, 27, 31, tzinfo=sessions.CN)
        return orig_rows

    adapter.fetch_daily_auc.side_effect = cross_fetch
    res = stage_runner.run_0925_quant_freeze(db, cfg)
    assert res["is_frozen"] is False
    assert db.fetch_scalar("SELECT COUNT(*) FROM auction_candidates_daily WHERE is_frozen=TRUE") == 0
    assert rt.get_json(KEY) is None

    # Wrong date / bad match volume / empty remote with pre-existing local rows cannot freeze.
    db.execute("DELETE FROM auction_candidates_daily")
    clock.at = datetime(2026, 12, 4, 9, 25, 10, tzinfo=sessions.CN)
    adapter.fetch_daily_auc.side_effect = None
    adapter.fetch_daily_auc.return_value = [
        dict(orig_rows[0], tradedate="2026-12-03"),
        dict(orig_rows[1], auc_vol=0),
    ]
    res_bad = stage_runner.run_0925_quant_freeze(db, cfg)
    assert res_bad["is_frozen"] is False
    assert db.fetch_scalar("SELECT COUNT(*) FROM auction_candidates_daily WHERE is_frozen=TRUE") == 0

    # Valid fresh remote at 09:25:15 succeeds.
    clock.at = datetime(2026, 12, 4, 9, 25, 15, tzinfo=sessions.CN)
    adapter.fetch_daily_auc.return_value = orig_rows
    res_ok = stage_runner.run_0925_quant_freeze(db, cfg)
    assert res_ok["is_frozen"] is True and res_ok["candidate_count"] == 5
    assert rt.get_json(KEY) is not None

    # Holiday & unknown year rejected; 09:20-09:25 preview writes 0 candidate rows.
    with pytest.raises(HTTPException):
        stage_runner.run_0925_quant_freeze(db, cfg, trade_date="2026-10-01")
    with pytest.raises(HTTPException):
        stage_runner.run_0925_quant_freeze(db, cfg, trade_date="2030-01-02")
    db.execute("DELETE FROM auction_candidates_daily")
    clock.at = datetime(2026, 12, 4, 9, 22, 0, tzinfo=sessions.CN)
    prev_res = stage_runner.run_manual_pipeline(db, cfg, DAY, False, False, 1)
    assert prev_res["ok"] and prev_res["is_frozen"] is False
    assert db.fetch_scalar("SELECT COUNT(*) FROM auction_candidates_daily") == 0


def test_a2_created_vs_updated_separation_and_true_row_protection(auction_desk):
    db, cfg, clock, adapter, rt = auction_desk
    # Insert a valid 09:25 created, 09:28 AI-updated row.
    db.execute(
        """INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_vol,auc_amt,auc_pct_chg)
           VALUES (?,?,'样本股',10.3,10000,150000000,3.0)""",
        [DAY, SYM],
    )
    db.execute(
        """INSERT INTO auction_candidates_daily
           (candidate_id,trade_date,symbol,name,hunter_score,dual_ai_prob,verdict_tier,is_frozen,created_at,updated_at)
           VALUES ('f1',?,?,'样本股',82,78,'CORE_MEAT',TRUE,'2026-12-04 01:25:10','2026-12-04 01:28:00')""",
        [DAY, SYM],
    )
    # At 09:26:00, the 09:28 revision must NOT be visible.
    at_0926 = datetime(2026, 12, 4, 9, 26, 0, tzinfo=sessions.CN)
    assert archive.read_archive(db, cfg, DAY, at_0926, is_live_today=True)["is_frozen"] is False

    # A recomputation at 09:26:00 must NOT delete the protected is_frozen=TRUE row even though it wasn't visible at 09:26.
    clock.at = at_0926
    stage_runner.run_0925_quant_freeze(db, cfg)
    assert db.fetch_scalar("SELECT hunter_score FROM auction_candidates_daily WHERE candidate_id='f1'") == 82

    # At 15:35 close, settlement STILL accepts the 09:25-created, 09:28-updated batch.
    db.execute(
        """INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,amount_yi)
           VALUES (?,?,'样本股',10.3,11.0,10.0,10.8,10.0,8.0,5.0)""",
        [DAY, SYM],
    )
    clock.at = datetime(2026, 12, 4, 15, 40, 0, tzinfo=sessions.CN)
    settled = calibration_service.settle_auction_outcomes(db, trade_date=DAY)
    assert settled["settled"] == 1

    # Late-created (09:30:00) is_frozen=TRUE row is rejected by archive, hot_cache, settlement, and opening_book.
    db.execute("DELETE FROM auction_ai_outcomes")
    db.execute(
        "UPDATE auction_candidates_daily SET created_at='2026-12-04 01:30:00', updated_at='2026-12-04 01:30:00' WHERE candidate_id='f1'"
    )
    assert archive.read_archive(db, cfg, DAY, clock.at, is_live_today=False)["is_frozen"] is False
    assert calibration_service.settle_auction_outcomes(db, trade_date=DAY)["settled"] == 0
    bad_hot = {
        "trade_date": DAY,
        "is_frozen": True,
        "ai_status": "quant_only",
        "engine_mode": hot_cache.QUANT,
        "recorded_at_utc": "2026-12-04T01:30:00+00:00",
        "emotion": {},
        "candidates": [],
        "themes": [{"theme_code": "T", "theme_name": "板块", "stock_count": 1, "strong_cnt": 1, "avg_chg": 2.0, "avg_vr": 2.0, "auc_net": 1.0, "sector_score": 15}],
        "bellwethers": [],
        "nuclear_warnings": [],
        "overheat_warnings": [],
        "matched_auctions": {SYM: 3.0},
        "theme_members": [],
    }
    assert hot_cache.save_hot_auction_matrix(cfg, DAY, bad_hot) is False

    # Post-hoc opening_book rejects late-created frozen row (must be unverified without screener open).
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date=?", [DAY])
    db.execute(
        """INSERT INTO user_plan_versions(plan_id,revision,user_id,symbol,action,recorded_at,payload)
           VALUES ('p1',1,'u1',?,'save','2026-12-03 10:00:00',?)""",
        [
            SYM,
            '{"name":"样本股","terms":{"goal":"看承接","invalidation":"破位","primary":"main","scenarios":{"main":{"label":"主情景","conditions":["竞价温和"],"response":"回踩低吸","low":10,"high":11,"stop":9,"target":12}}}}',
        ],
    )
    book = opening_book(db, "u1", date(2026, 12, 4), datetime(2026, 12, 4, 9, 28, tzinfo=sessions.CN))
    assert book.items[0].source == "unverified"


def test_a2_posthoc_cutoff_replay_never_backflows_unverified_daily_auction(auction_desk):
    db, _, clock, _, _ = auction_desk
    # No frozen 09:25 archive exists; only previous limit pool and post-hoc daily_auction.
    db.execute(
        "INSERT INTO limit_pool_history(trade_date,symbol,name,limit_type,is_break,limit_times) VALUES ('2026-12-03',?,'样本股','u',FALSE,1)",
        [SYM],
    )
    db.execute(
        "INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_vol,auc_amt,auc_pct_chg) VALUES (?,?,'样本股',10.2,1000,10200,2.0)",
        [DAY, SYM],
    )
    clock.at = datetime(2026, 12, 4, 18, 0, tzinfo=sessions.CN)
    cutoff = datetime(2026, 12, 4, 9, 26, tzinfo=sessions.CN)
    res = evaluate_auction_verdicts(
        db, run_id="replay_r1", trade_date=DAY, market_gate={"allow_new_buy": True}, cutoff_cn=cutoff
    )
    assert res["source"] == "unavailable" and res["confirmed"] == [] and res["recorded"] is False
    assert db.fetch_scalar("SELECT COUNT(*) FROM agent_decision_ledger") == 0


def test_a3_settlement_no_600_masking_no_downgrade_and_idempotent_audit(auction_desk):
    db, _, clock, _, _ = auction_desk
    # Insert 605 older already-settled frozen rows on 2026-12-02 (would mask today under old LIMIT 600 if sorted awkwardly or older gaps).
    old_day = date(2026, 12, 2)
    older_day = date(2026, 12, 1)
    # 605 settled rows on 2026-12-03 (newer than 2026-12-01 gap!) so ORDER BY trade_date DESC LIMIT 600 would HIDE 2026-12-01!
    cands_605 = [
        (f"old_{i}", date(2026, 12, 3), f"602{i:03d}.SH", "旧股", True, datetime(2026, 12, 3, 1, 25), datetime(2026, 12, 3, 1, 25))
        for i in range(605)
    ]
    db.executemany(
        "INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,name,is_frozen,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
        cands_605,
    )
    outs_605 = [
        (f"out_2026-12-03_602{i:03d}.SH", date(2026, 12, 3), f"602{i:03d}.SH", "auction_hunter", 70.0, 75.0, 15, 1.0, 0.5, 2.0, 1.5, False, False, "{}", datetime(2026, 12, 4, 7, 35))
        for i in range(605)
    ]
    db.executemany(
        """INSERT INTO auction_ai_outcomes
           (outcome_id,trade_date,symbol,entry_strategy,ai_prob,hunter_score,sector_score,
            t0_o2c_pct,t1_open_pct,t1_high_pct,t1_close_pct,is_t0_zt,is_big_meat,feature_vector_json,audited_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        outs_605,
    )
    # One unsettled historical gap on 2026-12-01 (T+1 = 2026-12-02) + one due T+0 on 2026-12-04 missing bar initially.
    db.execute(
        "INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,name,is_frozen,created_at,updated_at) VALUES ('gap1',?,?,'缺口股',TRUE,'2026-12-01 01:25:05','2026-12-01 01:25:05')",
        [older_day, "600999.SH"],
    )
    db.execute(
        "INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,name,is_frozen,created_at,updated_at) VALUES ('today1',?,?,'今日股',TRUE,'2026-12-04 01:25:05','2026-12-04 01:25:05')",
        [date(2026, 12, 4), SYM],
    )
    db.executemany(
        "INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,amount_yi) VALUES (?,?,?,?,?,?,?,?,?,10)",
        [
            (older_day, "600999.SH", "缺口股", 10.0, 10.8, 9.9, 10.5, 10.0, 5.0),
            (old_day, "600999.SH", "缺口股", 10.6, 11.2, 10.4, 11.0, 10.5, 4.76),
        ],
    )
    clock.at = datetime(2026, 12, 4, 15, 40, tzinfo=sessions.CN)
    r1 = calibration_service.settle_auction_outcomes(db, trade_date=DAY)
    # Found the 2026-12-01 gap past 605 rows AND detected today's missing bar!
    assert r1["settled"] == 1
    assert r1["t0_missing_bars"] == 1 and r1["complete"] is False
    gap_audit_1 = db.fetch_scalar("SELECT audited_at FROM auction_ai_outcomes WHERE symbol='600999.SH'")
    assert db.fetch_scalar("SELECT t1_close_pct FROM auction_ai_outcomes WHERE symbol='600999.SH'") == 4.76

    # Now today's bar arrives; also delete 2026-12-02 bar to simulate shallow/missing bar on late rerun -> MUST NOT downgrade T+1 to NULL!
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date=? AND symbol='600999.SH'", [old_day])
    db.execute(
        "INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,amount_yi) VALUES (?,?,'今日股',10.0,10.5,9.8,10.2,10.0,2.0,10)",
        [date(2026, 12, 4), SYM],
    )
    clock.at = datetime(2026, 12, 4, 15, 50, tzinfo=sessions.CN)
    r2 = calibration_service.settle_auction_outcomes(db, trade_date=DAY)
    assert r2["settled"] == 1 and r2["complete"] is True
    assert db.fetch_scalar("SELECT t1_close_pct FROM auction_ai_outcomes WHERE symbol='600999.SH'") == 4.76

    # Re-run unchanged -> settled == 0, audited_at NOT bumped, and calibration_needed is True (since calibration hasn't run yet).
    today_audit_1 = db.fetch_scalar("SELECT audited_at FROM auction_ai_outcomes WHERE symbol=?", [SYM])
    clock.at = datetime(2026, 12, 4, 16, 0, tzinfo=sessions.CN)
    r3 = calibration_service.settle_auction_outcomes(db, trade_date=DAY)
    assert r3["settled"] == 0 and r3["unchanged"] >= 1
    assert r3["calibration_needed"] is True
    assert db.fetch_scalar("SELECT audited_at FROM auction_ai_outcomes WHERE symbol=?", [SYM]) == today_audit_1
    assert db.fetch_scalar("SELECT audited_at FROM auction_ai_outcomes WHERE symbol='600999.SH'") == gap_audit_1
