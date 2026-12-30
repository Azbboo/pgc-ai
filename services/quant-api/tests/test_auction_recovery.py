"""Opening batch failures and out-of-order observers, with no live network."""

import json
from datetime import UTC, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from test_auction_fast_loop import DAY, SYM, SYMS
from test_auction_fast_loop import desk as desk

from app.domains.auction import hot_cache, input_rows, pipeline_service, query_service, stage_runner
from app.domains.auction import live_overlay_service as overlay
from app.engines.call_auction import dual_scorer
from app.infra import redis_client
from app.infra.redis_keys import auction_frozen_matrix_key

KEY = auction_frozen_matrix_key(DAY)


async def score(db, rows, **kwargs):
    async def caller(*args):
        return {"pro_score": 92, "k3_risk": 16, "veto": False}

    return await dual_scorer.score_candidates_dual_async(db, rows, **kwargs, llm_caller=caller)


def test_lease_expiry_during_computation_cannot_replace_successor(desk, monkeypatch):
    db, cfg, clock, adapter, rt = desk
    key = f"pgc:auction:lock:{stage_runner.QUANT_SLOT}:{DAY}"
    now = [10000]
    monkeypatch.setattr(redis_client, "time", SimpleNamespace(time=lambda: now[0]))
    original = pipeline_service.run_matrix_computation
    owner = []

    def delayed(*args, **kwargs):
        data = original(*args, **kwargs)
        monkeypatch.setattr(pipeline_service, "run_matrix_computation", original)
        now[0] += 121
        clock.at += timedelta(seconds=15)
        adapter.fetch_daily_auc.return_value = [
            dict(r, m_price=11) for r in adapter.fetch_daily_auc.return_value
        ]
        assert pipeline_service.run_0925_auction_pipeline(db, cfg, run_dual_ai=False)["is_frozen"]
        owner.append(rt.acquire_lease(key, 120))
        return data

    monkeypatch.setattr(pipeline_service, "run_matrix_computation", delayed)
    assert stage_runner.run_0925_quant_freeze(db, cfg)["reason"] == "lease_lost"
    assert rt.holds_lease(key, owner[0]) and not rt.release_lease(key, "wrong")
    assert not rt.renew_lease(key, "wrong", 10) and rt.renew_lease(key, owner[0], 20)
    assert rt.get_json(KEY)["candidates"][0]["m_price"] == 11
    assert db.fetch_scalar("SELECT min(m_price) FROM daily_auction") == 11


def test_transaction_checks_freeze_again(desk, monkeypatch):
    db, cfg, clock, adapter, rt = desk
    original = pipeline_service.run_matrix_computation

    def race(*args, **kwargs):
        data = original(*args, **kwargs)
        db.execute(
            """INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,hunter_score,is_frozen,created_at,updated_at)
                    VALUES ('already',?,?,11,TRUE,?,?)""",
            [DAY, SYM, clock.at.astimezone(UTC).replace(tzinfo=None), clock.at.astimezone(UTC).replace(tzinfo=None)],
        )
        return data

    monkeypatch.setattr(pipeline_service, "run_matrix_computation", race)
    assert stage_runner.run_0925_quant_freeze(db, cfg)["unchanged"]
    assert db.fetch_scalar("SELECT sum(hunter_score) FROM auction_candidates_daily") == 11


@pytest.mark.parametrize("edit", ["hunter_score = 11", "updated_at = '2026-12-04 01:25:06'"])
def test_batch_cas_rolls_back_preceding_rows_and_traces(desk, monkeypatch, edit):
    db, cfg, clock, _, rt = desk
    stage_runner.run_0925_quant_freeze(db, cfg)
    before = db.fetchall_dicts("SELECT * FROM auction_ai_score_traces ORDER BY symbol")
    clock.at += timedelta(seconds=10)

    async def change(db, rows, **kwargs):
        db.execute(f"UPDATE auction_candidates_daily SET {edit} WHERE symbol=?", [rows[-1]["symbol"]])
        return await score(db, rows, **kwargs)

    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", change)
    assert stage_runner.run_0925_ai_enrichment(db, cfg)["reason"] == "batch_changed"
    assert db.fetchall_dicts("SELECT * FROM auction_ai_score_traces ORDER BY symbol") == before
    assert not db.fetch_scalar("SELECT count(*) FROM auction_candidates_daily WHERE pro_score=92")
    assert rt.get_json(KEY)["ai_status"] == "pending"


def test_501st_row_failure_rollback_then_no_remote_then_complete(desk, monkeypatch):
    db, cfg, clock, adapter, rt = desk
    rows = [dict(adapter.fetch_daily_auc.return_value[0], symbol=f"{600001 + i}.SH") for i in range(501)]
    adapter.fetch_daily_auc.side_effect = [rows, [], rows]
    execute = db.execute

    def fail(sql, params=None):
        if "INTO daily_auction\n" in sql and len(params) == 16:
            raise OSError
        return execute(sql, params)

    monkeypatch.setattr(db, "execute", fail)
    with pytest.raises(OSError):
        stage_runner.run_0925_quant_freeze(db, cfg)
    monkeypatch.setattr(db, "execute", execute)
    assert db.fetch_scalar("SELECT count(*) FROM daily_auction") == 0
    db.execute(
        """INSERT INTO daily_auction(trade_date, symbol, name, m_price, auc_vol, auc_amt, auc_pct_chg)
                  VALUES (?, ?, '旧残片',10,10000,150000000,3)""",
        [DAY, SYM],
    )
    clock.at += timedelta(seconds=10)
    assert not stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    assert not rt.get_json(KEY)
    clock.at += timedelta(seconds=10)
    assert stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    assert (
        len(rt.get_json(KEY)["matched_auctions"])
        == db.fetch_scalar("SELECT count(*) FROM daily_auction")
        == 501
    )


@pytest.mark.parametrize("after_close", [True, False])
def test_publish_retry_reprojects_without_second_score(desk, monkeypatch, after_close):
    db, cfg, clock, adapter, rt = desk
    save = hot_cache.save_hot_auction_matrix
    monkeypatch.setattr(stage_runner, "save_hot_auction_matrix", lambda *_: False)
    failure = {"ok": False, "reason": "hot_cache_publish_failed"}
    assert stage_runner.run_0925_quant_freeze(db, cfg) == failure
    assert not rt.publish_event.called
    monkeypatch.setattr(stage_runner, "save_hot_auction_matrix", save)
    assert stage_runner.run_0925_quant_freeze(db, cfg)["unchanged"]
    adapter.fetch_daily_auc.assert_called_once()
    assert rt.publish_event.call_count == 1
    clock.at += timedelta(seconds=60)
    scorer = AsyncMock(side_effect=score)
    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", scorer)
    monkeypatch.setattr(stage_runner, "save_hot_auction_matrix", lambda *_: False)
    assert stage_runner.run_0925_ai_enrichment(db, cfg) == failure
    assert rt.publish_event.call_count == 1 and rt.get_json(KEY)["ai_status"] == "pending"
    assert db.fetch_scalar("SELECT min(pro_score) FROM auction_candidates_daily") == 92
    if after_close:
        clock.at = clock.at.replace(minute=31)
        monkeypatch.setattr(overlay, "_fetch_fresh_intraday_quotes", lambda *_: {})
        assert stage_runner.expire_pending_auction(cfg, DAY, clock.at, db=db) == failure
        data = query_service.get_auction_matrix_payload(db, settings=cfg)
        assert data["ai_status"] == "ready" and data["candidates"][0]["pro_score"] == 92
    monkeypatch.setattr(stage_runner, "save_hot_auction_matrix", save)
    assert stage_runner.run_0925_ai_enrichment(db, cfg)["ai_status"] == "ready"
    assert rt.publish_event.call_count == 2 and scorer.await_count == 1
    assert rt.get_json(KEY)["ai_updated_at_utc"] != rt.get_json(KEY)["recorded_at_utc"]


def test_remote_write_failure_is_not_local_success(desk, monkeypatch):
    db, cfg, _, _, rt = desk
    stage_runner.run_0925_quant_freeze(db, cfg)
    data = rt.get_json(KEY)
    remote = Mock()
    remote.setex.side_effect = ConnectionError()
    monkeypatch.setattr(rt, "_sync_client", remote)
    assert hot_cache.save_hot_auction_matrix(cfg, DAY, data) is False
    remote.setex.assert_called_once()


@pytest.mark.parametrize("cache,minute", [("preview", 22), ("live_fallback", 25), ("localmtx", 26)])
def test_earlier_request_cannot_reuse_or_rewind_short_cache(desk, monkeypatch, cache, minute):
    db, cfg, clock, adapter, rt = desk
    clock.at = clock.at.replace(minute=minute, second=45)
    if minute == 26:
        input_rows._fetch_live_auction_inputs(db, cfg, DAY, persist_olap=True)
    assert query_service.get_auction_matrix_payload(db, settings=cfg)["candidates"]
    key = f"pgc:auction:{cache}:v5:auction-v5:{DAY}"
    saved = rt.get_json(key)
    assert saved["observed_at_utc"] == clock.at.astimezone(UTC).isoformat()
    clock.at -= timedelta(seconds=10)
    original = query_service.run_matrix_computation
    recompute = Mock(side_effect=original)
    monkeypatch.setattr(query_service, "run_matrix_computation", recompute)
    query_service.get_auction_matrix_payload(db, settings=cfg)
    recompute.assert_called_once()
    assert rt.get_json(key) == saved
    adapter.fetch_daily_auc.return_value = []
    recompute.side_effect = lambda *a, **kw: {"candidates": [], "themes": [], "bellwethers": []}
    assert not query_service.get_auction_matrix_payload(db, settings=cfg)["candidates"]
    assert rt.get_json(key) == saved


def test_invalid_revision_and_nonfinite_fields_reject_hot_matrix(desk):
    db, cfg, _, _, rt = desk
    stage_runner.run_0925_quant_freeze(db, cfg)
    saved = rt.get_json(KEY)
    for revision in (None, "", "2026-12-04T01:26:00", "2026-12-04T01:30:00Z"):
        assert not hot_cache.save_hot_auction_matrix(
            cfg, DAY, dict(saved, ai_status="ready", ai_updated_at_utc=revision)
        )
    for key, names in {
        "themes": ("stock_count", "strong_cnt", "avg_chg", "avg_vr", "auc_net", "sector_score"),
        "candidates": ("m_price", "auc_pct_chg", "hunter_score", "dual_ai_prob"),
        "overheat_warnings": ("auc_pct_chg", "auc_amt_yi"),
        "nuclear_warnings": ("auc_pct_chg", "auc_amt_yi"),
    }.items():
        for field in names:
            for value in (None, "1", True, float("inf")):
                item = (
                    dict(saved[key][0]) if saved[key] else {"symbol": SYM, "auc_pct_chg": 1, "auc_amt_yi": 1}
                )
                if value is None:
                    item.pop(field)
                else:
                    item[field] = value
                rt.set_json(KEY, {**saved, key: [item]})
                assert hot_cache.load_hot_auction_matrix(cfg, DAY) is None
    assert not hot_cache.save_hot_auction_matrix(cfg, DAY, dict(saved, theme_members=[{"symbol": SYM}]))
    assert query_service.get_auction_matrix_payload(db, settings=cfg)["sector_board"][0]["avg_vr"] == 3


def test_no_frozen_badge_for_empty_or_recomputed_afternoon(desk, monkeypatch):
    db, cfg, clock, adapter, rt = desk
    clock.at = clock.at.replace(hour=14, minute=35)
    monkeypatch.setattr(overlay, "_fetch_fresh_intraday_quotes", lambda *_: {})
    data = query_service.get_auction_matrix_payload(db, settings=cfg)
    assert data["phase_label"] == "当日实时复算 · 无开盘前定格" and data["ai_status"] == "recomputed"
    rt.delete_key(f"pgc:auction:live_fallback:v5:auction-v5:{DAY}")
    rows = adapter.fetch_daily_auc.return_value
    adapter.fetch_daily_auc.return_value = []
    assert "ai_status" not in query_service.get_auction_matrix_payload(db, settings=cfg)
    adapter.fetch_daily_auc.return_value = rows
    assert not stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    assert query_service.get_auction_matrix_payload(db, settings=cfg)["ai_status"] == "recomputed"


@pytest.mark.parametrize("frozen", [False, True])
def test_real_time_sector_members_are_shared_by_filter_counts_and_premium(desk, monkeypatch, frozen):
    db, cfg, clock, adapter, rt = desk
    for mod in (input_rows, overlay):
        monkeypatch.setattr(mod, "load_theme_members_for_date", lambda *_: [])
    adapter.fetch_theme_auc_kp.return_value = [
        dict(tradedate=DAY, theme_code="T", theme_name="测试板块", symbols=SYMS)
    ]
    if frozen:
        stage_runner.run_0925_quant_freeze(db, cfg)
        assert len(rt.get_json(KEY)["theme_members"]) == 5
    clock.at = clock.at.replace(minute=31)
    monkeypatch.setattr(
        overlay,
        "_fetch_fresh_intraday_quotes",
        lambda *_: {s: {"close": 11.53, "pct_chg": 15.3} if s in SYMS[1:3] else {"close": 11.33, "pct_chg": 13.3} for s in SYMS},
    )
    data = query_service.get_auction_matrix_payload(db, settings=cfg, sector="T")
    sector = data["sector_board"][0]
    assert sector["candidate_cnt"] == sector["paired_count"] == len(data["candidates"]) == 5
    assert sector["after_auc_premium"] == 10.3


@pytest.mark.parametrize("edit", [
    "valid", "legacy", "missing", "partial", "future", "same_day", "altered", "legacy_partial",
    "legacy_future", "invalid_ids", "{", "[]", "legacy_changed", "legacy_missing", "legacy_late",
    "legacy_unsettled", "invalid_digest", "empty_digest", "legacy_symbol", "legacy_type", "legacy_flag",
])
def test_cold_recovery_preserves_exact_cases_or_declines_to_score(desk, monkeypatch, edit):
    db, cfg, clock, _, rt = desk
    db.execute("""INSERT INTO auction_ai_outcomes
        (outcome_id, trade_date, symbol, t0_o2c_pct, t1_open_pct, t1_close_pct, feature_vector_json, audited_at)
        VALUES ('prior', '2026-12-01', ?, 0.5, 1.2, 1.6, ?, '2026-12-02 08:01:00')""", [SYM, '{"auc_pct_chg":3}'])
    assert stage_runner.run_0925_quant_freeze(db, cfg)["ok"]
    rt.delete_key(KEY)
    sql = "SELECT model_routing_json FROM auction_ai_score_traces WHERE symbol=?"
    routing = json.loads(db.fetch_scalar(sql, [SYM]))
    corrupt = edit not in ("valid", "legacy")
    assert len(routing["case_inputs_sha256"]) == 64
    if edit.startswith("legacy"):
        routing.pop("case_inputs_sha256")
    case = routing["case_inputs"][0]
    if edit == "legacy_changed":
        case["t1_close_pct"] = 8.5
    elif edit == "legacy_missing":
        db.execute("DELETE FROM auction_ai_outcomes WHERE outcome_id='prior'")
    elif edit == "legacy_late":
        db.execute("UPDATE auction_ai_outcomes SET audited_at='2026-12-04 01:15:00'")
    elif edit == "legacy_unsettled":
        db.execute("UPDATE auction_ai_outcomes SET t1_close_pct=NULL")
    elif edit == "legacy_symbol":
        case["symbol"] = SYMS[-1]
    elif edit == "legacy_type":
        case["record_type"] = "历史复算"
    elif edit == "legacy_flag":
        case["is_big_meat"] = True
    elif edit in ("invalid_digest", "empty_digest"):
        routing["case_inputs_sha256"] = None if edit == "invalid_digest" else ""
    elif edit == "missing":
        routing = {}
    elif edit.endswith("partial"):
        routing["case_inputs"] = [{"outcome_id": "prior"}]
    elif edit.endswith("future") or edit == "same_day":
        case["trade_date"] = DAY if edit == "same_day" else "2026-12-07"
    elif edit == "altered":
        case["t1_close_pct"] = 78.5
    elif edit == "invalid_ids":
        routing.pop("case_inputs_sha256", None)
        case["outcome_id"] = "other"
    raw = edit if edit in ("{", "[]") else json.dumps(routing)
    db.execute("UPDATE auction_ai_score_traces SET model_routing_json=? WHERE symbol=?", [raw, SYM])
    clock.at += timedelta(seconds=20)

    calls = []

    async def verify(db, rows, **kw):
        async def model(*args):
            calls.append(json.loads(args[4])["similar_cases"][0]["t1_close_pct"])
            return {"pro_score": 92, "k3_risk": 16, "veto": False}

        return await dual_scorer.score_candidates_dual_async(db, rows, **kw, llm_caller=model)

    scorer = AsyncMock(side_effect=verify)
    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", scorer)
    result = stage_runner.run_0925_ai_enrichment(db, cfg)
    assert result["ai_status"] == ("degraded" if corrupt else "ready")
    assert scorer.await_count == int(not corrupt)
    assert calls == ([] if corrupt else [1.6] * (len(SYMS) * 6))
    assert rt.get_json(KEY)["ai_status"] == result["ai_status"]
    assert rt.publish_event.call_args.args[0]["ai_status"] == result["ai_status"]
    decision = json.loads(db.fetch_scalar(sql, [SYM]))
    if edit.startswith("legacy"):
        assert ("case_inputs_sha256" in decision) == (not corrupt)
    if corrupt:
        assert decision["ai_degraded_reason"] == "missing_evidence"
        assert decision["decision_at_utc"] == clock.at.astimezone(UTC).isoformat()
    assert all(
        json.loads(r["fewshot_ids_json"]) == ["prior"]
        for r in db.fetchall_dicts("SELECT fewshot_ids_json FROM auction_ai_score_traces")
    )


def test_remote_atomic_lease_expiry_and_ordered_cache(monkeypatch):
    import fakeredis

    rt = redis_client.RedisRuntime()
    remote = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(rt, "_sync_client", remote)
    old = rt.acquire_lease("lock", 120)
    assert old and not rt.acquire_lease("lock", 120)
    remote.expire("lock", 0)
    new = rt.acquire_lease("lock", 120)
    assert new and old != new and not rt.holds_lease("lock", old)
    assert not rt.renew_lease("lock", old, 300) and not rt.release_lease("lock", old)
    assert rt.renew_lease("lock", new, 310) and remote.ttl("lock") > 300
    assert rt.release_lease("lock", new) and not rt.holds_lease("lock", new)
    assert rt.set_json_if("data", {"version": 2}, 20, lambda previous: previous is None)
    assert not rt.set_json_if("data", {"version": 1}, 20, lambda previous: previous["version"] < 1)
    assert rt.get_json("data") == {"version": 2}
    monkeypatch.setattr(remote, "set", Mock(side_effect=ConnectionError))
    assert rt.acquire_lease("lock", 10) is None


def test_degraded_projection_retry_preserves_trace_without_rescoring(desk, monkeypatch):
    db, cfg, clock, adapter, rt = desk
    stage_runner.run_0925_quant_freeze(db, cfg)
    real = stage_runner.score_candidates_dual_async
    scorer = AsyncMock(side_effect=real)
    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", scorer)
    with monkeypatch.context() as context:
        context.setattr(stage_runner, "save_hot_auction_matrix", lambda *_: False)
        assert stage_runner.run_0925_ai_enrichment(db, cfg)["reason"] == "hot_cache_publish_failed"
    assert rt.get_json(KEY)["ai_status"] == "pending" and rt.publish_event.call_count == 1
    clock.at += timedelta(seconds=15)
    assert stage_runner.run_0925_ai_enrichment(db, cfg)["ai_status"] == "degraded"
    assert scorer.await_count == 1 and rt.publish_event.call_count == 2
    assert rt.get_json(KEY)["ai_degraded_reason"] == "no_route"


def test_late_startup_cannot_create_original_or_launch_models(desk, monkeypatch):
    db, cfg, clock, adapter, rt = desk
    clock.at = clock.at.replace(minute=29, second=51)
    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", Mock(side_effect=AssertionError))
    result = stage_runner.run_0925_quant_freeze(db, cfg, expect_ai=False)
    assert result["candidate_count"] and not result["is_frozen"]
    assert stage_runner.run_0925_ai_enrichment(db, cfg)["skipped"] == "outside_window"
    assert not db.fetch_scalar("SELECT count(*) FROM auction_candidates_daily WHERE is_frozen")
    assert not rt.get_json(KEY)


def test_late_quant_projection_cannot_overwrite_committed_enrichment(desk, monkeypatch):
    db, cfg, clock, _, rt = desk
    original = stage_runner._publish

    def delayed(cfg, td, batch, **event):
        monkeypatch.setattr(stage_runner, "_publish", original)
        clock.at += timedelta(seconds=12)
        assert stage_runner.run_0925_ai_enrichment(db, cfg)["ai_status"] == "ready"
        return original(cfg, td, batch, **event)

    monkeypatch.setattr(stage_runner, "_publish", delayed)
    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", score)
    assert stage_runner.run_0925_quant_freeze(db, cfg)["reason"] == "batch_changed"
    assert stage_runner.run_0925_quant_freeze(db, cfg)["unchanged"]
    assert rt.get_json(KEY)["ai_status"] == "ready" and rt.publish_event.call_count == 1
    assert rt.get_json(KEY)["candidates"][0]["pro_score"] == 92


@pytest.mark.parametrize("day", [4, 7])
@pytest.mark.parametrize("missing", ["amount", "symbol"])
def test_recompute_preserves_prior_matches_and_rebuilds_same_batch(desk, day, missing):
    db, cfg, clock, adapter, _ = desk
    clock.at = clock.at.replace(day=day, hour=16)
    rows = adapter.fetch_daily_auc.return_value

    def run():
        result = pipeline_service.run_0925_auction_pipeline(db, cfg, trade_date=DAY, run_dual_ai=False)
        assert result["ok"] and not result["is_frozen"]
        for table in ("daily_auction", "auction_candidates_daily", "auction_ai_score_traces"):
            symbols = db.fetchall_dicts(f"SELECT symbol FROM {table} WHERE trade_date=? ORDER BY symbol", [DAY])
            assert [r["symbol"] for r in symbols] == SYMS
        assert db.fetch_scalar("SELECT stock_count FROM theme_auction_daily WHERE trade_date=?", [DAY]) == 5
        return db.fetchall_dicts("SELECT * FROM daily_auction WHERE trade_date=? ORDER BY symbol", [DAY])

    before = run()
    partial = [dict(r, auc_amt=1.6e8) for r in rows[:-1]]
    if missing == "amount":
        partial.append(dict(rows[-1], auc_amt=None, m_price=12))
    adapter.fetch_daily_auc.return_value = partial
    middle = run()
    assert middle[-1] == before[-1] and middle[0]["auc_amt"] == 1.6e8
    adapter.fetch_daily_auc.return_value = [dict(r, auc_amt=1.7e8) for r in rows]
    assert all(row["auc_amt"] == 1.7e8 for row in run())


def test_committed_degradation_survives_pending_cold_and_restored_reads(desk, monkeypatch):
    db, cfg, clock, _, rt = desk
    monkeypatch.setattr(overlay, "_fetch_fresh_intraday_quotes", lambda *_: {})
    assert stage_runner.run_0925_quant_freeze(db, cfg)["ok"]
    clock.at += timedelta(seconds=15)
    with monkeypatch.context() as ctx:
        ctx.setattr(stage_runner, "save_hot_auction_matrix", lambda *_: False)
        assert stage_runner.run_0925_ai_enrichment(db, cfg)["reason"] == "hot_cache_publish_failed"

    def read():
        return query_service.get_auction_matrix_payload(db, settings=cfg, trade_date=DAY)

    decision = clock.at
    clock.at = clock.at.replace(minute=31)
    pending = read()
    rt.delete_key(KEY)
    cold = read()
    assert stage_runner.expire_pending_auction(cfg, DAY, clock.at, db=db)["ai_status"] == "degraded"
    restored = read()
    for payload in (pending, cold, restored):
        assert (payload["ai_status"], payload["ai_status_label"]) == ("degraded", "AI 通道受限 · 量化定格")
        assert "ai_degraded_reason" not in payload["candidates"][0]
    rt.delete_key(KEY)
    clock.at = decision - timedelta(seconds=1)
    assert read()["ai_status"] == "quant_only"
    clock.at = decision
    assert read()["ai_status"] == "degraded"
    clock.at = decision.replace(day=7)
    assert read()["ai_status"] == "historical"


def test_response_crossing_freeze_cutoff_preserves_matches_but_cannot_freeze(desk):
    db, cfg, clock, adapter, rt = desk
    clock.at = clock.at.replace(minute=29, second=48)
    db.execute(
        """INSERT INTO daily_auction(trade_date, symbol, name, m_price, auc_amt, auc_vol, auc_pct_chg,
                  auc_vol_ratio, auc_to_pre_vol_pct, auc_turnover_rate)
           VALUES (?, ?, '样本股', 10.3, 150000000, 10000, 3, 3, 5, 0.35)""", [DAY, SYMS[-1]],
    )

    def late(*args, **kwargs):
        clock.at += timedelta(seconds=4)
        return adapter.fetch_daily_auc.return_value[:-1]

    adapter.fetch_daily_auc.side_effect = late
    result = stage_runner.run_0925_quant_freeze(db, cfg)
    assert not result["is_frozen"] and result["candidate_count"] == 5
    assert db.fetch_scalar("SELECT count(*) FROM daily_auction") == 5
    assert not db.fetch_scalar("SELECT count(*) FROM auction_candidates_daily WHERE is_frozen")
    assert not rt.get_json(KEY)


def test_tampered_hot_evidence_is_never_scored(desk, monkeypatch):
    db, cfg, clock, _, rt = desk
    assert stage_runner.run_0925_quant_freeze(db, cfg)["ok"]
    hot = rt.get_json(KEY)
    hot["candidates"][0]["similar_cases"] = [{"outcome_id": "extra", "trade_date": "2026-12-07"}]
    rt.set_json(KEY, hot)
    clock.at += timedelta(seconds=1)
    scorer = AsyncMock(side_effect=AssertionError)
    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", scorer)
    assert stage_runner.run_0925_ai_enrichment(db, cfg)["ai_status"] == "degraded"
    scorer.assert_not_awaited()
    assert rt.get_json(KEY)["ai_degraded_reason"] == "missing_evidence"
