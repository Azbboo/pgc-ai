"""Production parser and original-only paths. The V5 fixture ends before any consumption."""

import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import test_auction_fast_loop as legacy
from test_auction_fast_loop import DAY, SYM
from test_s69_contract import market as market
from test_s69_freeze import KEY

from app.domains.auction import hot_cache, pipeline_service, query_service, stage_runner
from app.domains.auction import scorer_version as version
from app.domains.auction.v6_recovery import valid_hot
from app.domains.market import sessions
from app.domains.trading_agent.opening import evaluate_auction_verdicts
from app.routes import auction

ENV = "AUCTION_SCORER_VERSION"


@pytest.fixture
def desk(monkeypatch):
    # The parent fixture predates the extraction of make_desk, and has no scoped override.
    factory = getattr(legacy, "make_desk", legacy.desk.__wrapped__)
    monkeypatch.delenv(ENV, raising=False)
    yield from factory(monkeypatch)


def old_batch(market, monkeypatch):
    db, cfg, clock, _, rt = market
    with monkeypatch.context() as old:
        old.setenv(ENV, "v5")
        if hasattr(version, "_resolve"):
            resolve = version._resolve
            old.setattr(version, "_resolve", lambda raw: "v5" if raw == "v5" else resolve(raw))
        assert pipeline_service.scorer_version() == stage_runner.scorer_version() == "v5"
        assert stage_runner.run_0925_quant_freeze(db, cfg)["candidate_count"] == 5
        hot = hot_cache.load_hot_auction_matrix(cfg, DAY)
        assert valid_hot(db, DAY, clock.at, hot) and hot["scorer_version"] == "v5"
        assert (
            db.fetch_scalar(
                "SELECT count(*) FROM auction_candidates_daily WHERE LEFT(candidate_id,5)!='auc6_' AND is_frozen"
            )
            == 5
        )
    assert stage_runner.scorer_version() == "v6"
    rt.publish_event.reset_mock()
    return hot


def read(market, **kw):
    return query_service.get_auction_matrix_payload(market[0], settings=market[1], trade_date=DAY, **kw)


def test_exact_config_warning_once_and_no_legacy_write(market, monkeypatch, caplog):
    assert version.RULES == {"v5": "auction-v5", "v6": "auction-v6.0"}
    for raw in ("V6", " v5", "v5 ", "", "unknown"):
        monkeypatch.setenv(ENV, raw)
        with pytest.raises(ValueError):
            version.scorer_version()
    monkeypatch.setenv(ENV, "v6")
    assert version.scorer_version() == "v6"
    monkeypatch.setenv(ENV, "v5")
    # Keep the process-wide once-only state independent of collection order.
    monkeypatch.setattr(version, "_warned", False, raising=False)
    assert [version.scorer_version(), pipeline_service.scorer_version()] == ["v6", "v6"]
    assert caplog.messages.count("AUCTION_SCORER_VERSION=v5 已废弃停用，实时计算强制使用 v6") == 1
    db, cfg, _, _, rt = market
    assert stage_runner.run_0925_quant_freeze(db, cfg)["candidate_count"] == 5
    assert rt.get_json(KEY)["scorer_version"] == "v6"
    assert (
        db.fetch_scalar("SELECT count(*) FROM auction_candidates_daily WHERE LEFT(candidate_id,5)='auc6_'")
        == 5
    )


@pytest.mark.parametrize("cold", [False, True])
@pytest.mark.parametrize("path", ["quant", "ai", "expired", "manual", "history", "locked"])
def test_old_batch_is_never_scored_or_published(market, monkeypatch, path, cold):
    db, cfg, clock, adapter, rt = market
    old_batch(market, monkeypatch)
    if cold:
        rt.delete_key(KEY)
    if path == "history":
        clock.at += timedelta(days=3)
    if path == "expired":
        clock.at = clock.at.replace(minute=29, second=50)
    key = f"pgc:auction:lock:{stage_runner.QUANT_SLOT}:{DAY}"
    token = rt.acquire_lease(key, 120) if path == "locked" else None
    before = rt.get_json(KEY)
    rows = db.fetchall_tuples("SELECT * FROM auction_candidates_daily ORDER BY symbol")
    traces = db.fetchall_tuples("SELECT * FROM auction_ai_score_traces ORDER BY symbol")
    for fn in (
        "write_candidates",
        "write_scores",
        "write_degradation",
        "_publish",
        "score_candidates_dual_async",
    ):
        monkeypatch.setattr(stage_runner, fn, Mock(side_effect=AssertionError(fn)))
    try:
        if path == "quant":
            result = stage_runner.run_0925_quant_freeze(db, cfg)
        elif path == "ai":
            result = stage_runner.run_0925_ai_enrichment(db, cfg)
        elif path == "expired":
            result = stage_runner.expire_pending_auction(cfg, DAY, clock.at, db=db)
        else:
            result = pipeline_service.run_0925_auction_pipeline(db, cfg, trade_date=DAY)
    finally:
        if token:
            assert rt.release_lease(key, token)
    assert result.get("ok") and result.get("preserved_readonly") and result.get("unchanged")
    assert result.get("settleable_candidate_count") == 5 and not result.get("skipped")
    assert rt.get_json(KEY) == before
    rt.publish_event.assert_not_called()
    assert adapter.fetch_daily_auc.call_count == 1
    assert rows == db.fetchall_tuples("SELECT * FROM auction_candidates_daily ORDER BY symbol")
    assert traces == db.fetchall_tuples("SELECT * FROM auction_ai_score_traces ORDER BY symbol")


@pytest.mark.parametrize("fault", ["mixed", "orphan", "future", "decision"])
def test_locked_and_unlocked_cannot_hide_conflicts(market, monkeypatch, fault):
    db, cfg, clock, _, rt = market
    old_batch(market, monkeypatch)
    if fault == "mixed":
        db.execute("UPDATE auction_candidates_daily SET candidate_id='auc6_mixed' WHERE symbol=?", [SYM])
    elif fault == "decision":
        db.execute(
            """UPDATE auction_ai_score_traces SET model_routing_json='{"decision_at_utc":"2026-12-04T01:29:50+00:00"}'
                      WHERE symbol=?""",
            [SYM],
        )
    elif fault == "future":
        db.execute(
            "UPDATE auction_candidates_daily SET updated_at='2026-12-04 01:26:00' WHERE symbol=?", [SYM]
        )
    else:
        db.execute(
            """INSERT INTO auction_ai_score_traces(trace_id,trade_date,symbol,model_routing_json,created_at)
                     VALUES ('orphan',?,'600008.SH','{"v6_batch":{}}','2026-12-04 01:25:01')""",
            [DAY],
        )
    key = f"pgc:auction:lock:{stage_runner.QUANT_SLOT}:{DAY}"
    token = rt.acquire_lease(key, 120)
    try:
        assert not pipeline_service.run_0925_auction_pipeline(db, cfg)["ok"]
    finally:
        rt.release_lease(key, token)
    assert not stage_runner.run_0925_quant_freeze(db, cfg)["ok"]
    assert not stage_runner.run_0925_ai_enrichment(db, cfg)["ok"]
    assert not stage_runner.expire_pending_auction(cfg, DAY, clock.at, db=db)["ok"]
    if fault in ("mixed", "orphan"):
        assert read(market).get("display_state") == "corrupted_archive"
    rt.publish_event.assert_not_called()


def test_existing_legacy_wins_transaction_race(market, monkeypatch):
    db, cfg, _, _, rt = market
    compute = pipeline_service.run_matrix_computation

    def race(*a, **kw):
        data = compute(*a, **kw)
        db.execute(
            """INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,is_frozen,created_at,updated_at)
                     VALUES ('legacy',?,?,TRUE,'2026-12-04 01:25:00','2026-12-04 01:25:00')""",
            [DAY, SYM],
        )
        return data

    monkeypatch.setattr(pipeline_service, "run_matrix_computation", race)
    result = stage_runner.run_0925_quant_freeze(db, cfg)
    assert result.get("preserved_readonly") and result["candidate_count"] == 1
    assert not rt.get_json(KEY)
    rt.publish_event.assert_not_called()


def test_unversioned_and_wrong_new_results_are_rejected(market, monkeypatch):
    db, cfg, *_ = market
    compute = pipeline_service.run_matrix_computation
    for raw in (None, "row", "v5", "unexpected"):

        def changed(*args, version=raw, **kwargs):
            data = compute(*args, **kwargs)
            if version == "row":
                data["candidates"][0].pop("scorer_version")
            elif version is None:
                data.pop("scorer_version")
            else:
                data["scorer_version"] = version
            return data

        monkeypatch.setattr(pipeline_service, "run_matrix_computation", changed)
        assert not stage_runner.run_0925_quant_freeze(db, cfg)["ok"]
        assert not db.fetch_scalar("SELECT count(*) FROM auction_candidates_daily")


def test_admin_direct_and_queued_receipts(market, monkeypatch):
    db, cfg, clock, _, rt = market
    old_batch(market, monkeypatch)
    monkeypatch.setattr(auction, "now_cn", lambda: clock.at)
    monkeypatch.setattr(auction, "extract_client_context", lambda *a, **kw: {"ip_address": "127.0.0.1"})
    audit = Mock()
    dispatch = Mock(return_value={"command_id": "queued"})
    monkeypatch.setattr(auction, "write_audit_log", audit)
    monkeypatch.setattr(auction, "dispatch", dispatch)
    monkeypatch.setattr(rt, "record_command", Mock(return_value=True))
    admin = SimpleNamespace(user_id="admin", username="staff")
    body = auction.AuctionRunRequest(trade_date=DAY)
    direct = auction.admin_run_auction_pipeline(body, Mock(), admin, db, cfg)
    monkeypatch.setattr(db, "read_only", True)
    queued = auction.admin_run_auction_pipeline(body, Mock(), admin, db, cfg)
    assert queued.get("command_id") == "queued" and dispatch.call_args.args[1] == "auction_run"
    assert direct.get("preserved_readonly") and direct.get("outcome") == "skipped"
    assert direct.get("command_id") and audit.call_count == 2
    assert [call.kwargs["actor_user_id"] for call in audit.call_args_list] == ["admin"] * 2
    rt.publish_event.assert_not_called()


def decision(db, at):
    return evaluate_auction_verdicts(
        db, run_id="s70", trade_date=DAY, market_gate={"allow_new_buy": True}, cutoff_cn=at
    )


def test_0926_v5_cannot_trigger_new_ledger_or_substitute(market, monkeypatch):
    db, _, clock, *_ = market
    old_batch(market, monkeypatch)
    db.execute("UPDATE auction_candidates_daily SET verdict_tier='CORE_MEAT',dual_veto=FALSE")
    db.execute(
        """INSERT INTO limit_pool_history(trade_date,symbol,name,limit_type,is_break)
                  VALUES ('2026-12-03',?,'样本股','u',FALSE)""",
        [SYM],
    )
    clock.at = clock.at.replace(minute=26)
    monkeypatch.setattr(sessions, "now_cn", lambda: clock.at)
    assert not decision(db, clock.at)["confirmed"]
    assert not db.fetch_scalar("SELECT count(*) FROM agent_decision_ledger")
    db.execute("DELETE FROM auction_candidates_daily")
    assert decision(db, clock.at)["source"] == "unavailable"


@pytest.mark.asyncio
async def test_0926_daily_replay_of_manual_legacy_matches_is_readonly(market, monkeypatch):
    """Mirror the old daily replay's 09:26:00/01 pair under the real production resolver."""
    from app.domains.trading_agent import daily_orchestrator as daily
    from tests.test_daily_briefs_v2 import LEADER, local_schedule

    db, _, clock, *_ = market
    local_schedule(monkeypatch)
    monkeypatch.setattr(sessions, "now_cn", lambda: clock.at.replace(hour=18, minute=0, second=0))
    assert version.scorer_version() == "v6"
    match = json.dumps({"frozen_match": dict(m_price=10.1, auc_pct_chg=1, auc_vol=200, auc_amt=2000)})
    for i, symbol in enumerate(("600410.SH", LEADER)):
        db.execute(
            """INSERT INTO auction_ai_score_traces(trace_id,trade_date,symbol,created_at,model_routing_json)
               VALUES (?,?,?,?,?)""",
            [symbol, DAY, symbol, DAY + " 01:25:00", match],
        )
        db.execute(
            """INSERT INTO auction_candidates_daily
               (candidate_id,trade_date,symbol,name,is_frozen,created_at,updated_at,verdict_tier)
               VALUES (?,?,?,'测试',TRUE,?,?,'CORE_MEAT')""",
            [str(i), DAY, symbol, DAY + " 01:25:00", DAY + f" 01:26:0{i}"],
        )
        db.execute(
            """INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_vol,auc_amt,auc_pct_chg)
               VALUES (?,?,'测试',10.1,200,2000,1)""",
            [DAY, symbol],
        )
    result = await daily.run_scheduled_slot(
        db, slot_kind="AUCTION_0926", trade_date=DAY, bypass_lock=True, offline_only=True
    )
    assert result["auction"] == dict(source="unavailable", confirmed=[], aborted=[], recorded=False)
    assert not db.fetch_scalar("SELECT count(*) FROM agent_decision_ledger")


def test_0926_complete_v6_before_top24_and_cutoff(market, monkeypatch):
    db, cfg, clock, adapter, _ = market
    for i in range(6, 28):
        sym = f"6000{i:02}.SH"
        for table in ("screener_daily_snapshot", "daily_valuation", "stock_fundamental_risk"):
            db.execute(
                f"INSERT INTO {table} SELECT * REPLACE (? AS symbol) FROM {table} WHERE symbol=?", [sym, SYM]
            )
        adapter.fetch_daily_auc.return_value.append(dict(adapter.fetch_daily_auc.return_value[0], symbol=sym))
    for r in adapter.fetch_daily_auc.return_value:
        r.update(m_price=10.3, auc_pct_chg=3, open_bid_pct=0.5)
    safe = SimpleNamespace(
        layer1=SimpleNamespace(anomaly_risk="SAFE", dev_10d_pct=0, room_to_trigger_pct=20),
        gate_passed=True,
        veto_reasons=[],
    )
    monkeypatch.setattr(
        pipeline_service, "evaluate_unified_batch", lambda _, rows, **kw: {r["symbol"]: safe for r in rows}
    )
    monkeypatch.setattr(pipeline_service, "opening_context", lambda *_: {"emotion_stage": "ferment"})
    assert stage_runner.run_0925_quant_freeze(db, cfg)["candidate_count"] == 27
    cutoff = clock.at.replace(minute=26, second=0)
    clock.at = cutoff
    monkeypatch.setattr(sessions, "now_cn", lambda: clock.at)
    assert not decision(db, cutoff.replace(minute=25))["recorded"]
    assert decision(db, cutoff)["confirmed"]
    count = db.fetch_scalar("SELECT count(*) FROM agent_decision_ledger")
    assert 0 < count <= 5
    db.execute("DELETE FROM auction_ai_score_traces WHERE symbol='600027.SH'")
    assert not decision(db, cutoff)["recorded"]
    assert db.fetch_scalar("SELECT count(*) FROM agent_decision_ledger") == count


def test_old_hot_pending_and_unverifiable_quotes_never_recompute(market, monkeypatch):
    db, _, _, _, rt = market
    old = old_batch(market, monkeypatch)
    before = rt.get_json(KEY)
    response = read(market)
    assert response.get("ai_status") == "historical" and response["ai_status_label"] == "历史旧口径只读归档"
    assert response["is_historical_replay"] and response["scorer_version"] == "v5"
    assert rt.get_json(KEY) == before and old["ai_status"] == "pending"
    assert "猎手" not in json.dumps(response, ensure_ascii=False)
    for key in ("r08_weak_to_strong", "auction_hunter", "r03_leader_relay", "r09_anti_nuke"):
        assert len(read(market, strategy=key)["candidates"]) == sum(
            key in r["strategy_tags"] for r in old["candidates"]
        )
    rt.delete_key(KEY)
    db.execute("UPDATE auction_ai_score_traces SET model_routing_json='{\"frozen_match\":{}}'")
    db.execute(
        """INSERT INTO daily_auction(trade_date,symbol,m_price,auc_vol,auc_amt,auc_pct_chg)
                  VALUES (?, '600099.SH',10,10,100,3)""",
        [DAY],
    )
    monkeypatch.setattr(query_service, "run_matrix_computation", Mock(side_effect=AssertionError))
    response = read(market)
    assert not response["is_frozen"] and response["scorer_version"] == "v5"
    assert not response["candidates"] and "资料不足" in response["phase_label"]
    db.execute("UPDATE auction_candidates_daily SET updated_at='2026-12-04 01:26:00'")
    invisible = read(market)
    assert not invisible["is_frozen"] and not invisible["candidates"]
    assert invisible["display_state"] == "empty" and invisible["scorer_version"] == "v5"
    query_service.run_matrix_computation.assert_not_called()


def _assert_orphan_protected(market, monkeypatch, *, race, stamp, marker, observation=False):
    db, cfg, clock, adapter, rt = market
    assert clock.at.strftime("%F %T %z") == DAY + " 09:25:05 +0800"
    assert not db.fetch_scalar("SELECT count(*) FROM auction_candidates_daily")
    if observation:
        for table in ("screener_daily_snapshot", "daily_valuation", "stock_fundamental_risk"):
            db.execute(f"UPDATE {table} SET symbol='920001.BJ' WHERE symbol=?", [SYM])
        adapter.fetch_daily_auc.return_value = [dict(adapter.fetch_daily_auc.return_value[0], symbol="920001.BJ")]

    def receipts():
        rows = db.fetchall_tuples("SELECT * FROM auction_ai_score_traces ORDER BY trace_id")
        return json.dumps(rows, default=str, ensure_ascii=False).encode()

    def insert_orphan():
        trace_id = f"auc6_{DAY}_{SYM}" if marker == "id" else f"trc_{DAY}_{SYM}"
        if isinstance(marker, dict):
            routing = marker
        else:
            routing = {} if marker == "id" else {marker: {"proof": "原始回执"}}
        created_at = None if stamp is None else DAY + " " + stamp
        db.execute(
            """INSERT INTO auction_ai_score_traces(trace_id,trade_date,symbol,model_routing_json,created_at)
               VALUES (?,?,?,?,?)""",
            [trace_id, DAY, SYM, json.dumps(routing, ensure_ascii=False), created_at],
        )
        if stamp is None:
            sql = "SELECT created_at IS NULL FROM auction_ai_score_traces WHERE trace_id=?"
            assert db.fetch_scalar(sql, [trace_id])
        return receipts()

    original = None if race else insert_orphan()
    compute = pipeline_service.run_matrix_computation

    def before_transaction(*args, **kwargs):
        nonlocal original
        data = compute(*args, **kwargs)
        assert data["matched_auctions"]
        if observation:
            assert data["observation_items"] and not (data["candidates"] or data["bellwethers"])
        if race:
            assert receipts() == b"[]"
            clock.at += timedelta(seconds=1)
            original = insert_orphan()
        return data

    monkeypatch.setattr(pipeline_service, "run_matrix_computation", before_transaction)
    for name in (
        "write_candidates", "write_scores", "write_degradation", "score_candidates_dual_async",
        "save_hot_auction_matrix", "_publish",
    ):
        monkeypatch.setattr(stage_runner, name, Mock(wraps=getattr(stage_runner, name)))
    result = pipeline_service.run_0925_auction_pipeline(db, cfg, trade_date=DAY)
    assert original and receipts() == original
    assert result == {"ok": False, "reason": "version_or_batch_conflict"}
    assert adapter.fetch_daily_auc.call_count == int(race)
    assert not db.fetch_scalar("SELECT count(*) FROM auction_candidates_daily")
    stage_runner.write_candidates.assert_not_called()
    stage_runner.write_scores.assert_not_called()
    stage_runner.write_degradation.assert_not_called()
    stage_runner.score_candidates_dual_async.assert_not_called()
    stage_runner.save_hot_auction_matrix.assert_not_called()
    stage_runner._publish.assert_not_called()
    rt.publish_event.assert_not_called()
    assert not rt.get_json(KEY)


@pytest.mark.parametrize("race", [False, True], ids=["preflight", "transaction"])
@pytest.mark.parametrize("marker,observation", [("v6_batch", False), ("v6_original", True), ("id", False)])
def test_r1_regression_future_orphan(market, monkeypatch, race, marker, observation):
    _assert_orphan_protected(
        market, monkeypatch, race=race, stamp="01:26:00", marker=marker, observation=observation
    )


def test_r1_control_simultaneous_orphan_in_transaction(market, monkeypatch):
    _assert_orphan_protected(market, monkeypatch, race=True, stamp="01:25:06", marker="v6_batch")


@pytest.mark.parametrize("race", [False, True], ids=["preflight", "transaction"])
@pytest.mark.parametrize("marker", ["v6_original", "v6_batch"])
def test_r2_regression_null_timestamp_orphan(market, monkeypatch, race, marker):
    _assert_orphan_protected(market, monkeypatch, race=race, stamp=None, marker=marker, observation=True)


@pytest.mark.parametrize(
    "marker,stamp",
    [
        ("id", None),
        ({"frozen_match": {}, "scorer_version": "v6"}, "01:24:59"),
        ({"frozen_match": {}, "rules_version": "auction-v6.0"}, "01:25:05"),
        ({"frozen_match": {"source": "daily_auc"}}, "01:26:00"),
    ],
)
def test_r2_control_existing_orphan_markers(market, monkeypatch, marker, stamp):
    _assert_orphan_protected(market, monkeypatch, race=False, stamp=stamp, marker=marker)


def test_r1_control_replace_nonfrozen_derivatives(market):
    _assert_replace_nonfrozen_derivatives(market, DAY + " 01:26:00")


def test_r2_control_replace_undated_derivatives(market):
    _assert_replace_nonfrozen_derivatives(market, None)


def _assert_replace_nonfrozen_derivatives(market, stamp):
    db, cfg, _, _, rt = market
    db.execute(
        """INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,is_frozen)
           VALUES (?,?,?,FALSE)""",
        [f"auc6_{DAY}_600099.SH", DAY, "600099.SH"],
    )
    db.execute(
        """INSERT INTO auction_ai_score_traces(trace_id,trade_date,symbol,created_at,model_routing_json)
           VALUES ('trc_derived',?,'600099.SH',?,'{"scorer_version":"v6","quant_rank":0}')""",
        [DAY, stamp],
    )
    if stamp is None:
        assert db.fetch_scalar("SELECT created_at IS NULL FROM auction_ai_score_traces WHERE trace_id='trc_derived'")
    result = stage_runner.run_0925_quant_freeze(db, cfg)
    assert result["ok"] and result["is_frozen"] and result["candidate_count"] == 5
    assert not db.fetch_scalar("SELECT count(*) FROM auction_candidates_daily WHERE NOT is_frozen")
    assert not db.fetch_scalar("SELECT count(*) FROM auction_ai_score_traces WHERE trace_id='trc_derived'")
    assert len(rt.get_json(KEY)["candidates"]) == 5
    rt.publish_event.assert_called_once()
