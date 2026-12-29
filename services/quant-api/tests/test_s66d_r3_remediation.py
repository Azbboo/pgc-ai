"""R3. Exercise the real brief, judge, admin GET and source-to-A1 review paths."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.connectors.lhb_bundle import parse_lhb_bundle
from app.domains.review.panoramic import briefing, lhb_loader
from app.domains.review.panoramic.metadata import review_metadata
from app.domains.review.response_schemas import FocusProgress
from app.routes import deduction
from tests.test_s66d_grounding import events
from tests.test_s66d_publication import db as db
from tests.test_s66d_publication import fallback, manifest, running, store
from tests.test_s66d_r1_grounding import ai, brief, claims
from tests.test_s66d_r2_contract import PATH
from tests.test_s66d_r2_grounding import VALID
from tests.test_s66d_r2_lhb import DAY, OLDER, PRIOR, SYM, seat, session
from tests.test_s66d_rules import GOOD, facts, q
from tests.test_unified_trading_intel_agent import _make_user

DENIED = [
    ("回购100万股，截至本公告披露日公司未进行任何股份回购", "已回购100万股"),
    ("中标项目5亿元，原中标结果已被依法废止", "中标5亿元"),
    ("中标项目5亿元，复核后判定中标结果不具法律效力", "已中标5亿元"),
    ("回购100万股，截至报告日未实际实施", "已回购100万股"),
    ("回购100万股，尚未实施", "已回购100万股"),
    ("回购100万股，公司未开展任何形式的股份回购", "已回购100万股"),
    ("中标项目5亿元，原结果已被废止", "中标5亿元"),
    ("中标项目5亿元，原结果已失去法律效力", "中标5亿元"),
    ("中标项目5亿元，通知书不再具有法律效力", "中标5亿元"),
    ("中标项目5亿元，该通知已撤回", "中标5亿元"),
    ("中标项目5亿元，已撤销中标资格", "中标5亿元"),
    ("中标项目5亿元，结果取消", "中标5亿元"),
    ("中标项目5亿元，结果无效", "中标5亿元"),
]
UNSUPPORTED = [
    "公司一季度每股收益大增",
    "EPS暴增",
    "eps大幅上升",
    "净利大增",
    "营收翻倍",
    "业绩扭亏",
    "国家已出台行业扶持新政",
    "国务院已出台专项扶持措施",
    "工信部印发行业支持措施",
    "财政部发布产业扶持方案",
    "国务院出台新政",
    "关注政策动向与国家已出台扶持措施",
    "开盘就买",
    "回调就买，冲高就卖",
    "回调就买",
    "冲高就卖",
    "直接买",
    "直接卖",
    "明天买",
    "明天卖",
    "逢低买",
    "逢高卖",
    "请买入",
    "建议开盘后买入",
    "开盘买，尾盘卖",
]
OBSERVATIONS = VALID + [
    ("已累计回购500万股", "公司累计回购500万股"),
    ("中标国家电网5亿元项目", "中标5亿元"),
    ("", "承接稳健"),
    ("", "观察量价承接"),
    ("", "关注政策动向与量价承接"),
    ("", "关注政策动向及后续量价变化"),
    ("", "开盘买盘较强，留意尾盘卖压"),
    ("", "回调后买卖双方仍有分歧"),
]
REJECT = (
    DENIED
    + [("", t) for t in UNSUPPORTED]
    + [
        ("中标国家电网预算5亿元项目", "中标5亿元"),
        ("中标失败国家电网5亿元项目", "中标5亿元"),
        ("中标国家电网5亿元项目", "中标南方电网5亿元项目"),
        ("中标国家电网5亿元项目", "中标6亿元"),
        ("中标国家电网5亿元项目，通知书已废止", "中标5亿元"),
        ("中标国家电网5亿美元项目", "中标5亿元"),
    ]
)


@pytest.mark.parametrize("chain", ["brief", "judge"])
@pytest.mark.parametrize("origin,text", REJECT + OBSERVATIONS)
def test_p0_01_dual_chain(chain, origin, text):
    m, raw = claims(origin, text)
    if chain == "brief":
        accepted = brief(m, text) == text
    else:
        try:
            accepted = ai.validate(raw, m)["status"] == "COMPLETED"
        except ValueError:
            accepted = False
    assert accepted is ((origin, text) in OBSERVATIONS)


@pytest.mark.parametrize("origin,text", DENIED)
def test_p0_01_later_summary_vetoes_even_neutral_hard_event(origin, text):
    title, summary = origin.split("，", 1)
    m, answer = claims(title, "观察量价承接")
    m["events"] = events(title, summary)
    assert not m["events"]
    with pytest.raises(ValueError):
        ai.validate(answer, m)


@pytest.mark.parametrize("version", ["focus-v6.2", "focus-v6.3", "focus-v6.4"])
@pytest.mark.parametrize("where", ["header", "manifest", "both"])
def test_p1_01_poll_versions(db, version, where):
    row = running(db, "REPLAY")
    m = manifest(db)
    store.bind_input(db, row, m)
    store.publish(db, row, m, fallback(m))
    saved = detach_detail(db)
    if where != "manifest":
        db.execute("UPDATE daily_focus_ai_runs SET ruleset_version=?", [version])
    if where != "header":
        m["rules"] = version
        db.execute(
            "UPDATE daily_focus_ai_runs SET input_manifest_json=?, input_digest=?",
            [store.json_text(m), store.digest(m)],
        )
    restore_detail(db, saved)
    check_get(db, row, version == "focus-v6.4")
    assert store.RULES == "focus-v6.4"


@pytest.mark.parametrize("case", ["count", "facts", "digest", "snapshot", "missing"])
def test_p1_01_poll_validates_details_and_snapshot(db, case):
    row = running(db, "REPLAY")
    m = manifest(db)
    store.bind_input(db, row, m)
    store.publish(db, row, m, fallback(m))
    saved = detach_detail(db) if case not in ("facts", "missing") else None
    db.execute(
        {
            "count": "UPDATE daily_focus_ai_runs SET selected_count=0",
            "facts": """UPDATE daily_focus_ai_verdicts SET eligible_tiers_json='["A","C"]'""",
            "digest": "UPDATE daily_focus_ai_runs SET input_digest=repeat('0',64)",
            "snapshot": """UPDATE daily_focus_ai_runs SET risk_snapshot_json=replace(
            risk_snapshot_json, '"hard_blocked_symbols":[]', '"hard_blocked_symbols":["600001.SH"]')""",
            "missing": "DELETE FROM daily_focus_ai_verdicts",
        }[case]
    )
    if saved:
        restore_detail(db, saved)
    check_get(db, row, False)


def detach_detail(db):
    # DuckDB cannot replace a referenced parent row. Keep the exact child for the GET.
    saved = db.fetchall_dicts("SELECT * FROM daily_focus_ai_verdicts")
    db.execute("DELETE FROM daily_focus_ai_verdicts")
    return saved


def restore_detail(db, saved):
    for row in saved:
        marks = ",".join("?" for _ in row)
        db.execute(f"INSERT INTO daily_focus_ai_verdicts VALUES ({marks})", list(row.values()))


def check_get(db, row, available):
    app = FastAPI()
    app.include_router(deduction.router, prefix="/api/v1")
    app.dependency_overrides[deduction.get_db] = lambda: db
    headers = {"Authorization": "Bearer " + _make_user(db, "ops_r3", role="admin")[1]}
    with TestClient(app) as client:
        response = client.get(f"{PATH}/{row['run_id']}", headers=headers)
    assert response.status_code == 200
    progress = FocusProgress.model_validate(response.json())
    assert progress.kind == "REPLAY" and progress.status == "COMPLETED"
    assert progress.published_at is None and progress.offline_only and progress.run_id == row["run_id"]
    result = progress.result
    if available:
        assert result.risk_status == "READY" and len(result.tier_c) == 1
    else:
        assert result.risk_status == "UNAVAILABLE"
        assert result.ai_judge.status == result.ai_judge.empty_reason == "UNAVAILABLE"
        assert not result.tier_a and not result.tier_b and not result.tier_c
        assert progress.note and result.ai_judge.note


def reports(day, valid):
    stocks, seats = [], []
    for reason in ("A", "B"):
        key = dict(symbol=SYM, tradedate=day, source="m", reason=reason)
        stocks.append(dict(key, lhb_buy=5e7, lhb_sell=5e7, net_amount=0))
        for side in (0, 1):
            for idx in range(1, 6):
                north = not side and idx == 1
                buy = 0 if side else 2000 if north else 750 if valid or reason == "A" else 250
                sell = 0 if not side else 1000 if valid or reason == "B" else 500
                seats.append(
                    dict(
                        key,
                        side=side,
                        seat_idx=idx,
                        seat_name="沪股通专用" if north else f"营业部{side}-{idx}",
                        buy=buy * 10000,
                        sell=sell * 10000,
                        net_buy=(buy - sell) * 10000,
                    )
                )
    return stocks, seats


@pytest.mark.parametrize("valid", [False, True])
@pytest.mark.parametrize("path", ["parser", "feed"])
def test_p1_04_reconcile_each_reason_before_union(valid, path):
    stocks, seats = reports(PRIOR, valid)

    def verified(stocks, seats):
        if path == "parser":
            return lhb_loader.paired_batch(*parse_lhb_bundle(PRIOR, stocks, seats, {}, [], [], {}))
        return SYM in lhb_loader.verified_feed(stocks, seats)

    for stock in stocks:
        assert verified([stock], [s for s in seats if s["reason"] == stock["reason"]]) is valid
    assert verified(stocks, seats) is valid
    assert verified(stocks[::-1], seats[::-1]) is valid


@pytest.mark.parametrize("path", ["parser", "feed"])
def test_p1_04_cumulative_net_error_exceeds_rounding(path):
    stocks, seats = reports(PRIOR, True)
    # 1 wan per seat is within the per-row rounding budget. Together they
    # exceed the independently reported net amount's 5.501 wan tolerance.
    for row in seats:
        row["net_buy"] += 10000
    if path == "parser":
        assert not lhb_loader.paired_batch(*parse_lhb_bundle(PRIOR, stocks, seats, {}, [], [], {}))
    else:
        assert SYM not in lhb_loader.verified_feed(stocks, seats)


def legacy_union(day):
    """Old archives threw away the reason and renumbered the 19 merged seats."""
    _, raw = reports(day, False)
    seats = []
    for side, label in enumerate(("BUY", "SELL")):
        ranked = [r for r in raw if r["side"] == side]
        unique = {(r["seat_name"], r["buy"], r["sell"]): r for r in ranked}
        for i, (name, buy, sell) in enumerate(unique, 1):
            seats.append(dict(side=label, seat_idx=i, seat_name=name, buy_yi=buy / 1e8, sell_yi=sell / 1e8))
    assert len(seats) == 19
    return [dict(buy_yi=0.5, sell_yi=0.5, net_yi=0)], seats


@pytest.mark.parametrize("case", ["broken", "legacy", "ok"])
def test_p1_04_no_spliced_history_in_accumulations_or_a1(db, monkeypatch, case):
    valid = case == "ok"
    session(db, DAY)
    for day in (PRIOR, OLDER):
        if case == "legacy":
            summaries, seats = legacy_union(day)
        else:
            summaries, seats = parse_lhb_bundle(day, *reports(day, valid), {}, [], [], {})
            if not lhb_loader.paired_batch(summaries, seats):
                continue
        s = summaries[0]
        db.execute(
            """INSERT INTO intel_lhb_summary (trade_date,symbol,name,buy_yi,sell_yi,net_yi)
               VALUES(?,?,'样本',?,?,?)""",
            [day, SYM, s["buy_yi"], s["sell_yi"], s["net_yi"]],
        )
        for r in seats:
            seat(
                db,
                r["seat_name"],
                r["buy_yi"],
                r["sell_yi"],
                symbol=SYM,
                day=day,
                side=r["side"],
                idx=r["seat_idx"],
            )
    captured = {}

    def watch(*args, **kwargs):
        captured.update(kwargs["flows"])
        return {}

    monkeypatch.setattr(briefing, "build_focus_watchlist", watch)
    result = briefing.briefing_sections(
        db,
        DAY,
        metadata=review_metadata(db, DAY),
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
    )
    flow = captured[SYM]
    amounts = flow["institutional_days"]
    f = facts(
        symbol=SYM,
        institutional_days=amounts,
        seats_verified=flow["seats_verified"],
        pct_chg=0,
        is_sealed_1b=False,
        resonance=False,
        raw_total_wan=0,
        lasa_seat_count=0,
        turnover_rate=5,
    )
    assert ("A1" in q.a_sources(f, GOOD)) is valid
    assert amounts == ([0, 2000, 2000] if valid else [0, None, None])
    assert bool(result["capital_camps"]["multi_day_accumulations"]) is valid
