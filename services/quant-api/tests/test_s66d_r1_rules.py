"""R1 hard-veto provenance, uncropped feedback and nullable theme flows."""

from unittest.mock import AsyncMock, Mock

import pytest

from app.domains.review.panoramic import diffusion_map, evidence, focus_watchlist
from app.domains.review.panoramic.ladder_and_noodles import _scan_noodles
from app.domains.trading_agent import daily_orchestrator
from tests.test_agent_market_resonance import (
    DAY,
    LEADER,
    RADAR,
    candidate_review,
    funnel_engine,
    item,
    market,
    prices,
)
from tests.test_agent_market_resonance import db as db
from tests.test_agent_market_resonance import open_gate as open_gate
from tests.test_s66d_grounding import SYM, ai, data, reply
from tests.test_s66d_rules import GOOD, facts, q


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["bear", "crowded", "low", "late", "reserve"])
async def test_exclusion_survives_balancing_and_quota(db, monkeypatch, open_gate, case):
    market(db)
    prices(db, RADAR)
    raw = item(symbols=[LEADER])
    if case == "bear":
        cats = funnel_engine.build_structured_catalysts(db, "x", DAY, [raw])
        cats[0].update(direction="BEAR", catalyst_scope="ENTITY")
        monkeypatch.setattr(funnel_engine, "build_structured_catalysts", lambda *a, **kw: cats)
    if case in {"crowded", "reserve"}:

        def intel(db, sym, **kwargs):
            return dict(quote_day=DAY, crowding=dict(crowd_score=82 if sym == LEADER else 81.9))

        monkeypatch.setattr(candidate_review, "get_stock_intel_dossier", intel)
    if case == "low":
        orig = funnel_engine._evaluate_candidate_quant

        def low(*args, **kwargs):
            row = orig(*args, **kwargs)
            if row and row["symbol"] == LEADER:
                row.update(grade="AVOID", _has_hard_veto=False, composite_score=5)
            return row

        monkeypatch.setattr(funnel_engine, "_evaluate_candidate_quant", low)
    if case == "late":
        db.execute(
            """INSERT INTO daily_auction_tick_features(trade_date,symbol,tail_pattern,tick_count)
           VALUES(?,?,'SEVERE_DUMP',9)""",
            [DAY, LEADER],
        )
    result = await funnel_engine.run_hybrid_funnel(
        db,
        run_id="trial",
        trade_date=DAY,
        raw_items=[raw],
        prepare_only=True,
        max_picks=0 if case == "reserve" else 2,
        camps={},
    )
    assert "hard_veto" in result
    assert bool(result["hard_veto"].get(LEADER)) == (case != "low")
    if case != "late":
        assert LEADER not in {r["symbol"] for r in result["picks"]}
    if case == "crowded":
        assert "拥挤" in str(result["hard_veto"][LEADER])


def test_hard_veto_cannot_promote():
    m = data() | {"hard_veto": {SYM: ["直接负面"]}}
    with pytest.raises(ValueError, match="RISK_CONFLICT"):
        ai.validate(reply(ai_verdict="PROMOTE", decision_code="STRONG_EVIDENCE"), m)


@pytest.mark.parametrize(
    "name,industry",
    [
        ("工商银行", "银行"),
        ("贵州茅台", "白酒"),
        ("中国石化", "石油石化"),
        ("样本", "电力"),
        ("样本", "通信运营商"),
        ("样本", "保险"),
        ("样本", "煤炭"),
    ],
)
def test_no_defensive_slot_even_if_overlapping(name, industry):
    row = facts(name=name, turnover_rate=2.1, industry="机器人", static_industry=industry)
    assert not q.qualifies_b1(row, "start")
    assert not {"B1", "B2", "B3"}.intersection(q.qualify(row, GOOD))
    assert {"B1", "B2", "B3"}.issubset(
        q.qualify(facts(name="样本", industry="机械", turnover_rate=2.1), GOOD)
    )


def test_close_only_feedback_all_leaders_before_display_cap():
    feedback = [
        dict(
            symbol=f"6000{i:02d}.SH",
            pre_limit_times=18 - i,
            auc_pct_chg=None if i == 11 else 1,
            pct_chg_pub=-3.1 if i == 13 else -5.0,
        )
        for i in range(1, 15)
    ]
    rows = evidence.high_feedback(feedback, set())
    assert len(rows) == 14 and rows[10]["auc_pct"] is None
    _, losses, _ = _scan_noodles([dict(symbol="600014.SH", limit_type="d", pct_chg=-10)], [], rows)
    labels = {r["symbol"]: r["risk_tag"] for r in losses}
    assert labels["600011.SH"] == "高标断板核" and labels["600013.SH"] == "断板大阴警示"
    assert labels["600014.SH"] == "跌停核按钮"
    assert all(r["is_limit_down"] == (r["symbol"] == "600014.SH") for r in losses)
    hard, soft = focus_watchlist.risk_lists(
        dict(capital_traps=[]),
        dict(limit_downs_and_nukes=losses, broken_boards=[], deep_retrace_traps=[]),
        [],
    )
    assert set(hard) == {"600014.SH"} and len(soft) == 13


@pytest.mark.parametrize("net", [None, 0, 1e8])
def test_diffusion_net_is_nullable(monkeypatch, net):
    monkeypatch.setattr(diffusion_map, "pick_verified_branch_stocks", Mock(return_value=({}, [{}], [])))
    members = [str(i) for i in range(8)]
    branch = diffusion_map._build_lens_graph_for_parent(
        lens_key="relative_lag",
        pm=dict(theme_symbol="p", theme_name="机器人", trend_evidence={"cum_5d_pct": 10}),
        p_members=set(members),
        parent_ids_all={"p"},
        theme_today_map={"b": dict(theme_name="精密减速器", pct_chg=1.1, main_net_amount=net)},
        theme_10d_stats={"b": {"cum_5d_pct": 3}},
        mem_map={"b": members},
        snap_by_sym={str(i): {} for i in range(50)},
        zt_by_sym={},
        stock_5d_map={},
    )
    assert len(branch) == 1
    assert branch[0]["main_net_yi"] == (net / 1e8 if net is not None else None)


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [True, False])
async def test_single_store_historical_entry(db, monkeypatch, explicit):
    market(db)
    collector = AsyncMock(side_effect=AssertionError("历史重跑触发在线采集"))
    monkeypatch.setattr(daily_orchestrator, "collect_multilayer_intel", collector)
    monkeypatch.setattr(daily_orchestrator, "_latest_db_trade_date", lambda *_: DAY)
    monkeypatch.setattr(daily_orchestrator, "ensure_intel_baseline_if_empty", Mock())
    r = await daily_orchestrator.run_scheduled_slot(
        db,
        trade_date=DAY if explicit else None,
        slot_kind="POSTMARKET_1730",
        bypass_lock=True,
        offline_only=not explicit,
    )
    collector.assert_not_called()
    assert r["kind"] == "REPLAY" and r["offline_only"]
    assert db.fetch_scalar("select count(*) from agent_runs") == 0


def test_source_reports_overlap_and_true_zero_are_supported():
    from app.connectors.lhb_bundle import parse_lhb_bundle
    from app.domains.review.panoramic import lhb_loader

    summary = dict(symbol=LEADER, tradedate=DAY, lhb_buy=4e7, lhb_sell=4e7, net_amount=0)
    reports = [
        dict(
            symbol=LEADER,
            tradedate=DAY,
            side=side,
            seat_idx=i,
            reason=reason,
            seat_name="机构专用",
            buy=1e7 if i < 5 else 0,
            sell=1e7 if i < 5 else 0,
            net_buy=0,
        )
        for side in (0, 1)
        for reason in ("换手", "涨幅")
        for i in range(1, 6)
    ]

    def batch(records):
        return parse_lhb_bundle(DAY, [summary, summary], records, {}, [], [], {})

    stocks, rows = batch(reports)
    assert len(stocks) == 1 and len(rows) == 10
    assert lhb_loader.paired_batch(stocks, rows)
    for key in ("seat_idx", "buy", "sell", "side", "net_buy"):
        raw = [dict(x) for x in reports]
        del raw[0][key]
        assert not lhb_loader.paired_batch(*batch(raw))
    one_rank_missing = [dict(x, seat_idx=6 if x["seat_idx"] == 5 else x["seat_idx"]) for x in reports]
    assert not lhb_loader.paired_batch(*batch(one_rank_missing))


def test_no_mixing_remote_stock_and_local_seats(db):
    from app.domains.review.panoramic import briefing

    db.execute(
        """INSERT INTO intel_lhb_summary(trade_date,symbol,name,buy_yi,sell_yi,net_yi)
                VALUES (?,?,'本地',.2,0,.2)""",
        [DAY, LEADER],
    )
    db.execute(
        """INSERT INTO intel_lhb_seats
        (trade_date,symbol,side,seat_idx,seat_name,buy_yi,sell_yi,net_yi)
        VALUES(?,?,'BUY',1,'机构专用',.2,0,.2)""",
        [DAY, LEADER],
    )
    result = briefing.briefing_sections(
        db,
        DAY,
        mainlines=[],
        mem_map={},
        dir_map={},
        snap_by_sym={},
        sealed={},
        stage_key="start",
        space_dragons=[],
        broken_board_watch=[],
        broken_boards=[],
        limit_downs_and_nukes=[],
        deep_retrace_traps=[],
        lhb_stocks=[dict(symbol=LEADER, tradedate=DAY, name="远程", lhb_buy=9e8)],
        lhb_seats=[],
    )
    row = result["dragon_tiger"]["listed_stocks"][0]
    assert row["name"] == "本地" and row["lhb_buy_yi"] == 0.2
    assert not result["focus_watchlist"]["tier_a"]
