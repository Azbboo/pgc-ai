"""Inspect final messages, not intermediate summaries or the raw signed evidence."""

import asyncio
import json
from copy import deepcopy
from datetime import date, timedelta
from hashlib import sha256
from unittest.mock import AsyncMock, Mock

import pytest
from duckdb import CatalogException, IOException
from test_auction_fast_loop import DAY, SYM, SYMS
from test_s69_contract import market as market
from test_s69_freeze import KEY, routes
from test_s69_settlement import DUE, bars
from test_s70_auction_archive import CASE, R08, sign
from test_s70_auction_runtime import desk as desk
from test_s70_auction_runtime import old_batch

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.auction import calibration_service as cal
from app.domains.auction import pipeline_service, stage_runner
from app.domains.market import sessions
from app.domains.trading_agent import brief_synthesizer, copilot_bridge, tool_readers
from app.engines.call_auction import dual_scorer
from app.services import agent_service
from app.storage.duckdb_client import DuckDBClient

BASIS = "以竞价成交价为基准的除权口径次日收盘表现"
FORBIDDEN = (
    "auction_hunter",
    "竞价猎手",
    "r08_weak_to_strong",
    "v6_steady",
    "hunter_score",
    "strategy_tags_json",
    "shadow_ambush_adj",
    "model_routing_json",
    "case_inputs",
    "auc6_",
    "a2_",
    "_micro",
    "_raw",
    "v6_original",
    "batch_id",
)


def assert_clean(value):
    body = json.dumps(value, ensure_ascii=False)
    assert not [token for token in FORBIDDEN if token in body]


def review_setup(monkeypatch, day):
    monkeypatch.setattr(copilot_bridge, "get_hotmoney_panoramic_review", lambda *a, **kw: {"trade_date": day})
    monkeypatch.setattr(copilot_bridge, "_safe_gate_snapshot", lambda *a: {})
    monkeypatch.setattr(copilot_bridge, "_load_top_memories", lambda *a: [])
    monkeypatch.setattr(
        copilot_bridge,
        "_load_sector_resonance_summary",
        lambda *a, **kw: dict(focus_top5=[], crowded_warnings=[]),
    )
    monkeypatch.setattr(brief_synthesizer, "market_signals", lambda *a: {})
    monkeypatch.setattr(agent_service, "is_current_request_llm_allowed", lambda: True)
    monkeypatch.setattr(agent_service, "resolve_llm_route_chain", lambda *a, **kw: [("", "offline", None)])
    model = AsyncMock(return_value=("已核对", 10, 2))
    monkeypatch.setattr(agent_service, "call_openai_chat_metered", model)
    monkeypatch.setattr(agent_service, "_record_agent_usage", Mock())
    return model


@pytest.mark.parametrize("specified", [False, True])
@pytest.mark.parametrize("valid", [False, True])
def test_review_final_messages(market, monkeypatch, specified, valid):
    db = market[0]
    model = review_setup(monkeypatch, DUE)
    for who, role in [("u1", "reviewer"), ("u1", "analyst"), ("u2", "reviewer")]:
        agent_service._save_agent_pair(db, who, role, "", "旧问题", "旧记录 auction_hunter")
    old = dict(
        trade_date=DAY,
        symbol=SYM,
        entry_strategy="auction_hunter",
        t0_o2c_pct=9,
        t1_close_pct=8,
        is_big_meat=True,
    )
    summary = {"items": [old], "bands": [{"note": "旧校准表"}]}
    row = dict(trade_date=DAY, symbol=SYM, t1_close_from_auc_pct=0, is_big_meat=False)
    if valid:
        invalid = [
            {},
            dict(row, trade_date="bad"),
            dict(row, symbol=""),
            dict(row, is_big_meat=1),
            dict(row, t1_close_from_auc_pct=True),
            dict(row, t1_close_from_auc_pct=float("inf")),
            dict(row, t1_close_from_auc_pct=float("nan")),
        ]
        summary["v6"] = {
            "items": invalid
            + [dict(row, symbol=f"60000{i}.SH", ai_prob=88, outcome_id="a2_sample") for i in range(1, 9)]
        }
    reader = Mock(return_value=summary)
    monkeypatch.setattr(copilot_bridge, "get_auction_outcomes_summary", reader)
    asyncio.run(agent_service.run_daily_reviewer(db, "u1", DUE if specified else None))
    reader.assert_called_once_with(db, days=10, until=date.fromisoformat(DUE))
    messages = model.await_args.kwargs["messages"]
    assert [m["role"] for m in messages] == ["system", "user"]
    assert messages[0]["content"].startswith(agent_service.BASE)
    assert_clean(messages)
    facts = json.loads(messages[-1]["content"].splitlines()[-1])
    items = facts["recent_auction_outcomes"]
    assert BASIS in facts.get("auction_basis", "") and "旧校准表" not in str(messages)
    assert len(items) == (6 if valid else 0)
    if valid:
        assert items[0] == row and items[0]["is_big_meat"] is False
        assert all(set(item) == set(row) for item in items)
    else:
        assert "待沉淀" in facts["auction_basis"]
    assert db.fetch_scalar("SELECT count(*) FROM agent_messages WHERE content LIKE '旧记录%'") == 3


def test_missing_day_does_not_query_or_synthesize_samples(market, monkeypatch):
    review_setup(monkeypatch, None)
    reader = Mock(side_effect=AssertionError("no reliable review day"))
    monkeypatch.setattr(copilot_bridge, "get_auction_outcomes_summary", reader)
    _, request = copilot_bridge.build_unified_daily_review_prompt(market[0], "u", None, base_system_prompt="")
    assert not json.loads(request.splitlines()[-1])["recent_auction_outcomes"]
    assert "待沉淀" in request
    reader.assert_not_called()


def test_review_actual_ex_rights_cutoff_inclusive_no_future(market, monkeypatch):
    db, _, clock, *_ = market
    sign(market, monkeypatch)
    bars(db, clock, monkeypatch)
    assert cal.settle_auction_outcomes(db)["settled"] == 5
    review_setup(monkeypatch, DUE)
    db.execute(
        "UPDATE auction_ai_outcomes SET audited_at='2026-12-07 08:00:00.000001' WHERE symbol<>?", [SYM]
    )

    def records():
        _, prompt = copilot_bridge.build_unified_daily_review_prompt(db, "u", DUE, base_system_prompt="")
        return json.loads(prompt.splitlines()[-1])["recent_auction_outcomes"]

    visible = records()
    assert [r["symbol"] for r in visible] == [SYM]
    assert visible[0]["t1_close_from_auc_pct"] == pytest.approx((5.4 / 5.15 - 1) * 100)
    clock.at += timedelta(microseconds=1)
    assert len(records()) == 5
    clock.at += timedelta(days=1)
    db.execute("UPDATE auction_ai_outcomes SET audited_at='2026-12-07 16:00:00' WHERE symbol<>?", [SYM])
    assert records() == visible


def test_dual_requests_and_outputs_keep_signed_references_private(market, monkeypatch):
    db, _, clock, *_ = market
    hot = sign(market, monkeypatch)
    before = routes(db)
    candidate = deepcopy(hot["candidates"][0])
    candidate["strategy_tags"] = [R08, "auction_hunter"]
    candidate["brief"]["auction_metrics"]["shadow_ambush_adj"] = -6
    candidate["brief"]["model_routing_json"] = {"id": "auc6_hidden"}
    preserved = deepcopy(candidate)
    requests = []

    async def model(url, key, name, system, user, temp):
        requests.append((system, json.loads(user)))
        return dict(
            pro_score=91, k3_risk=12, veto=False, thesis="a2_2026-12-01_600001.SH", risk_reason="auc6_hidden"
        )

    (scored,) = asyncio.run(
        dual_scorer.score_candidates_dual_async(
            db,
            [candidate],
            trade_date=DAY,
            market_ctx={"emotion_stage": "start", "batch_id": "auc6_hidden"},
            samples=1,
            llm_caller=model,
        )
    )
    assert candidate == preserved and len(requests) == 2
    assert {s for s, _ in requests} == {dual_scorer._PRO_SYSTEM_PROMPT, dual_scorer._RISK_SYSTEM_PROMPT}
    for _, payload in requests:
        assert_clean(payload)
        assert payload["strategy_tags"] == ["竞价稳健主池", "弱转强共振"]
        assert payload["stock_brief"]["auction_metrics"]["auction_score"] == candidate["hunter_score"]
        assert payload["similar_cases"][0]["t1_close_from_auc_pct"] == 0
        assert payload["similar_cases"][0]["entry_strategy"] == "竞价稳健主池"
    assert_clean([scored["pro_thesis"], scored["risk_reason"]])
    assert scored["trace_payload"]["fewshot_ids_json"] == [CASE["outcome_id"]]
    assert scored["trace_payload"]["briefs_json"] == preserved["brief"]
    assert scored["similar_cases"] == preserved["similar_cases"]

    async def enrich(*a, **kw):
        return await dual_scorer.score_candidates_dual_async(*a, **kw, llm_caller=model)

    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", enrich)
    clock.at += timedelta(seconds=10)
    assert stage_runner.run_0925_ai_enrichment(db, market[1])["ai_status"] == "ready"
    for sym, route in routes(db).items():
        for name in ("case_inputs", "case_inputs_sha256", "v6_original", "batch_id"):
            assert route[name] == before[sym][name]
        assert_clean(route["display"])


def test_snapshot_single_day_no_cross_day_or_tail_overwrite(market, monkeypatch):
    db, _, clock, adapter, rt = market
    hot = sign(market, monkeypatch, mixed=True)
    monkeypatch.setattr(sessions, "now_cn", lambda: clock.at)
    monkeypatch.setattr(pipeline_service, "run_matrix_computation", Mock(side_effect=AssertionError))
    monkeypatch.setattr(stage_runner, "score_candidates_dual_async", Mock(side_effect=AssertionError))
    rt.delete_key(KEY)
    adapter.reset_mock()
    db.execute(
        """INSERT OR REPLACE INTO daily_auction_tick_features(trade_date,symbol,tick_count,tail_pattern)
                  VALUES (?, ?, 5, 'SEVERE_DUMP')""",
        [DAY, SYM],
    )
    db.execute(
        """INSERT INTO daily_auction(trade_date,symbol,m_price,auc_vol,auc_amt,auc_pct_chg)
                  VALUES (?, ?,13,10,100,1)""",
        [DUE, SYM],
    )
    snapshot = tool_readers.exec_auction_snapshot
    one = snapshot(db, {"symbol": SYM})
    all_rows = snapshot(db, {})
    assert one.get("trade_date") == all_rows.get("trade_date") == DAY
    assert one["auction"]["m_price"] == 10.3
    assert all(c["trade_date"] == DAY for c in all_rows["top_themes"] + all_rows["top_candidates"])
    assert len(all_rows["top_candidates"]) == 3 and len(all_rows["top_themes"]) <= 6
    expected = next(r for r in hot["candidates"] if r["symbol"] == SYM)
    candidate = one["matrix_candidate"]
    assert candidate in all_rows["top_candidates"]
    assert candidate["auction_score"] == expected["hunter_score"]
    assert candidate["strategy_labels"] == ["竞价稳健主池", "弱转强共振"]
    assert candidate["tail_label"] == expected["tail_label"] and not candidate["tail_hard_block"]
    assert "SEVERE_DUMP" not in str(one)
    assert_clean([one, all_rows])
    for symbol in (SYMS[-1], "920001.BJ"):
        assert not snapshot(db, {"symbol": symbol})["matrix_candidate"]
    clock.at += timedelta(days=3)
    clock.at = clock.at.replace(minute=24)
    assert snapshot(db, {})["trade_date"] == DAY
    clock.at += timedelta(minutes=1)
    assert snapshot(db, {}) == {"trade_date": DUE, "top_candidates": [], "top_themes": []}
    assert snapshot(db, {"symbol": SYMS[1]}) == dict(
        trade_date=DUE, symbol=SYMS[1], auction={}, matrix_candidate={}
    )
    assert not snapshot(db, {"symbol": SYM})["matrix_candidate"]
    assert not rt.get_json(KEY)
    adapter.fetch_daily_auc.assert_not_called()


@pytest.mark.parametrize("fault", ["legacy", "nonfrozen", "trace", "future"])
def test_whole_group_checked_before_selecting_one_or_eight(market, monkeypatch, fault):
    db, _, clock, adapter, _ = market
    monkeypatch.setattr(sessions, "now_cn", lambda: clock.at)
    if fault == "legacy":
        old_batch(market, monkeypatch)
    else:
        for i in range(6, 12):
            symbol = f"6000{i:02}.SH"
            for table in ("screener_daily_snapshot", "daily_valuation", "stock_fundamental_risk"):
                db.execute(
                    f"INSERT INTO {table} SELECT * REPLACE (? AS symbol) FROM {table} WHERE symbol=?",
                    [symbol, SYM],
                )
            adapter.fetch_daily_auc.return_value.append(
                dict(adapter.fetch_daily_auc.return_value[0], symbol=symbol)
            )
        hot = sign(market, monkeypatch)
        assert len(tool_readers.exec_auction_snapshot(db, {})["top_candidates"]) == 8
        last = hot["ordered_symbols"][-1]
        if fault == "trace":
            db.execute("DELETE FROM auction_ai_score_traces WHERE symbol=?", [last])
        elif fault == "nonfrozen":
            db.execute("UPDATE auction_candidates_daily SET is_frozen=FALSE WHERE symbol=?", [last])
        else:
            db.execute(
                "UPDATE auction_candidates_daily SET updated_at='2026-12-04 01:28:00' WHERE symbol=?", [last]
            )
    assert not tool_readers.exec_auction_snapshot(db, {})["top_candidates"]
    assert not tool_readers.exec_auction_snapshot(db, {"symbol": SYM})["matrix_candidate"]


@pytest.mark.parametrize("symbol", [None, SYM, "920001.BJ"], ids=["market", "main", "observation"])
def test_r1_regression_readonly_snapshot_without_tick_table(market, monkeypatch, tmp_path, symbol):
    db, _, clock, adapter, rt = market
    hot = sign(market, monkeypatch, old=False, mixed=True)
    monkeypatch.setattr(sessions, "now_cn", lambda: clock.at)
    db.execute(
        """INSERT INTO theme_auction_daily(trade_date,theme_code,theme_name,sector_score)
           VALUES (?, 'R1', '当日主题', 99), (?, 'NEXT', '次日主题', 100)""",
        [DAY, DUE],
    )
    # Copy real signed rows into an older file layout without ever opening it for schema initialization.
    path = tmp_path / "previous.duckdb"
    db.execute("ATTACH '" + str(path).replace("'", "''") + "' AS previous")
    try:
        for table in (
            "daily_auction",
            "daily_auction_fd_frames",
            "theme_auction_daily",
            "auction_candidates_daily",
            "auction_ai_score_traces",
        ):
            db.execute(f"CREATE TABLE previous.{table} AS SELECT * FROM {table}")
    finally:
        db.execute("DETACH previous")
    before = sha256(path.read_bytes()).digest()
    rt.delete_key(KEY)
    adapter.reset_mock()
    reader = DuckDBClient(path, DEFAULT_SCHEMA_PATH, read_only=True)
    absent = "SELECT count(*) FROM information_schema.tables WHERE table_name='daily_auction_tick_features'"
    try:
        assert reader.read_only and not reader.fetch_scalar(absent)
        assert reader.fetch_scalar("SELECT count(*) FROM auction_candidates_daily WHERE is_frozen") == 4
        try:
            result = tool_readers.exec_auction_snapshot(reader, {"symbol": symbol} if symbol else {})
        except CatalogException as exc:
            if "daily_auction_tick_features" not in str(exc):
                raise
            result = None
        assert result is not None, "The optional tick table must not block the dated snapshot"
        assert result["trade_date"] == DAY
        assert_clean(result)
        if symbol:
            assert result["symbol"] == result["auction"]["symbol"] == symbol
            assert result["auction"]["trade_date"] == DAY and result["auction"]["m_price"] > 0
            assert "tail_label" not in result["auction"]
        else:
            assert {t["trade_date"] for t in result["top_themes"]} == {DAY}
            assert "当日主题" in {t["theme_name"] for t in result["top_themes"]}
            assert len(result["top_candidates"]) == 3
            assert {r["trade_date"] for r in result["top_candidates"]} == {DAY}
        if symbol in (None, SYM):
            original = next(c for c in hot["candidates"] if c["symbol"] == SYM)
            row = result["matrix_candidate"] if symbol else next(
                c for c in result["top_candidates"] if c["symbol"] == SYM
            )
            assert row["trade_date"] == DAY and row["symbol"] == SYM
            assert row["auction_score"] == original["hunter_score"]
            assert row["strategy_labels"] == ["竞价稳健主池", "弱转强共振"]
            assert row["tail_label"] == original["tail_label"]
        else:
            assert result["matrix_candidate"] == {}
        assert not reader.fetch_scalar(absent)
    finally:
        reader.close()
    assert sha256(path.read_bytes()).digest() == before
    assert not rt.get_json(KEY)
    adapter.fetch_daily_auc.assert_not_called()


@pytest.mark.parametrize(
    "table,error", [("theme_auction_daily", CatalogException), ("daily_auction_tick_features", IOException)]
)
def test_r1_control_snapshot_propagates_unrelated_errors(market, monkeypatch, table, error):
    db, _, clock, *_ = market
    monkeypatch.setattr(sessions, "now_cn", lambda: clock.at)
    fetch = db.fetch_scalar

    def fail(sql, *args):
        if table in sql:
            raise error(table)
        return fetch(sql, *args)

    monkeypatch.setattr(db, "fetch_scalar", fail)
    with pytest.raises(error, match=table):
        tool_readers.exec_auction_snapshot(db, {})
