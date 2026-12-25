"""准涨停候选只观察主线强攻，沿用接力配额和风控。"""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.market.sessions import CN
from app.domains.trading_agent import candidate_review as review
from app.domains.trading_agent.market_candidates import _close_pos, _quasi_zt, build_market_candidates
from app.domains.trading_agent.personas_loader import evaluate_hard_risk_gate
from app.domains.trading_agent.pick_ranking import (
    RELAY,
    infer_setup_type,
    select_balanced_picks,
    setup_fields,
)
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-17"
AT = datetime(2026, 12, 17, 18, tzinfo=CN)
SYM = "300674.SZ"


@pytest.fixture
def db():
    client = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield client
    client.close()


def quote(db, sym, *, pct=15.52, amount=31.01, pos=.84, theme="", name="样本股份"):
    close = round(10 * (1 + pct / 100), 3)
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES (?,?,?)", [sym, sym[:6], name])
    db.execute(
        """INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        VALUES(?,?,?,?,?,?,?,10,?,1000,?)""",
        [DAY, sym, name, close-.1, close+1-pos, close-pos, close, pct, amount],
    )
    if theme:
        db.execute("INSERT INTO sector_member_map VALUES (?, 'CONCEPT', ?, ?, '', ?, 'jx')",
                   [DAY, theme, theme, sym])


def candidates(db):
    return {r["symbol"]: r for r in build_market_candidates(db, DAY, [], cutoff_cn=AT)}


def theme_rows(db):
    db.executemany(
        """INSERT INTO sector_universe_daily
           (trade_date,parent_sector_id,level,sector_code,sector_name,lifecycle_stage,resonance_score)
           VALUES (?,'lag1-v1:','CONCEPT',?,?,'FERMENTING',?)""",
        [(DAY, "主线", "主线", 90), (DAY, "次强", "次强", 70)],
    )


def test_four_independent_slots_and_no_main_board_or_invalid_candidates(db):
    theme_rows(db)
    breakouts = [f"600{i:03}.SH" for i in range(15)]
    for i, sym in enumerate(breakouts):
        quote(db, sym, pct=5, theme="主线", amount=20-i)
    before = candidates(db)
    quote(db, SYM, theme="主线")
    quote(db, "301101.SZ", theme="主线", amount=5, pos=.65)
    quote(db, "688101.SH", theme="主线", amount=6)
    quote(db, "689101.SH", theme="次强", amount=100)
    quote(db, "300002.SZ", theme="次强", amount=99)
    quote(db, "600674.SH", pct=8.5, pos=.94, amount=150, theme="主线")
    quote(db, "920001.BJ", theme="主线", amount=150)
    quote(db, "300003.SZ", theme="主线", amount=150, name="*ST样本")
    quote(db, "300004.SZ", theme="主线", pct=19.5, amount=150)
    quote(db, "300005.SZ", theme="主线", pct=14.5, amount=4)
    quote(db, "300006.SZ", theme="主线", pos=.649, amount=150)
    quote(db, "300007.SZ", theme="主线", amount=4.99)
    quote(db, "300008.SZ", amount=150)
    after = candidates(db)
    assert [sym for sym, r in after.items() if r.get("quasi_zt_watch")] == [
        SYM, "688101.SH", "301101.SZ", "689101.SH",
    ]
    assert after[SYM]["market_sources"] == ["强攻未封观察·主线"]
    assert list(before) == breakouts[:14] and {sym: after[sym] for sym in before} == before
    assert "600674.SH" not in after
    assert _close_pos(dict(high=10, low=10, close=10, pct_chg=1)) == 1
    assert _close_pos(dict(high=10, low=10, close=10, pct_chg=-1)) == 0
    assert _close_pos(dict(high=9, low=10, close=10, pct_chg=1)) == 0


@pytest.mark.parametrize(("stage", "day", "updated", "expected"), [
    ("FERMENTING", DAY, "2026-12-17 08:00", True),
    ("EARLY_IGNITION", DAY, "2026-12-17 08:00", True),
    ("CROWDED", DAY, "2026-12-17 08:00", False),
    ("FADING", DAY, "2026-12-17 08:00", False),
    ("FERMENTING", "2026-12-18", "2026-12-17 08:00", False),
    ("FERMENTING", DAY, "2026-12-17 12:00", False),
    ("FERMENTING", DAY, "2026-12-18 01:00", False),
])
def test_subtheme_alone_needs_active_same_day_evidence(db, stage, day, updated, expected):
    quote(db, SYM)
    db.execute(
        """INSERT INTO subtheme_daily_pulse
        (trade_date,subtheme_code,subtheme_name,early_ignition_score,stage,updated_at)
        VALUES(?,'SUB:FINTECH_PAY','金融科技与跨境支付',95,?,?)""", [day, stage, updated],
    )
    cutoff = datetime(2026, 12, 18, 18, tzinfo=CN) if updated.startswith("2026-12-18") else AT
    result = next((r for r in build_market_candidates(db, DAY, [], cutoff_cn=cutoff) if r["symbol"] == SYM), {})
    assert bool(result.get("quasi_zt_watch")) == expected
    if expected:
        assert result["resonance_sector"] == "金融科技与跨境支付"
        assert infer_setup_type(result) == RELAY


def test_subtheme_aware_timestamp_keeps_its_original_offset():
    row = dict(sym=SYM, pct_chg=15.52, amount_yi=31.01, high=12, low=10, close=11.6)
    pulse = dict(stage="FERMENTING", subtheme_name="金融科技", subtheme_code="pay", updated_at=AT)
    assert _quasi_zt([row], {}, {"pay": [SYM]}, [pulse], DAY)
    pulse["updated_at"] = AT.replace(tzinfo=None)  # Naive timestamps are UTC, already tomorrow in China.
    assert not _quasi_zt([row], {}, {"pay": [SYM]}, [pulse], DAY)


@pytest.mark.parametrize(("stage", "cap"), [("冰点", 0), ("退潮", 0), ("分歧", 1), ("发酵", 2)])
def test_relay_quota_survives_archiving_and_overlapping_signals(stage, cap):
    facts = dict(quasi_zt_watch=True, pct_chg=15.52, had_recent_zt_5d=True,
                 early_ignition_subtheme="细分", strategy_cluster=True)
    ranked = [dict(symbol=s, grade="A", composite_score=88, quant_facts_json=json.dumps(facts))
              for s in (SYM, "301111.SZ", "688001.SH")]
    assert setup_fields(ranked[0])["setup_type"] == RELAY
    assert "禁止追高" in setup_fields(ranked[0])["setup_reason"]
    assert len(select_balanced_picks(ranked, emotion_stage=stage)) == cap


def test_review_rewards_confirmed_watch_but_keeps_veto_and_warning(db, monkeypatch):
    theme_rows(db)
    quote(db, SYM, theme="主线")
    ctx = candidates(db)[SYM]
    facts = dict(
        as_of=DAY, observations=30, price=11.55, ma5=11, ma10=11, ma20=10, ma60=None,
        pct_chg=15.52, vol_mult=1.5, turnover_yi=31.01, ret_5d=16, ret_10d=18, peak_chip_price=None,
    )
    monkeypatch.setattr(review, "get_universal_kline", lambda *a, **kw: {"symbol": SYM})
    monkeypatch.setattr(review, "price_evidence", lambda *_: facts)
    monkeypatch.setattr(review, "get_stock_intel_dossier", lambda *a, **kw: {})
    monkeypatch.setattr(review, "evaluate_unified_stock", lambda *a, **kw: SimpleNamespace(
        allow_new_buy=True, objective_score=80, gate_passed=True, veto_reasons=[],
    ))

    def check(context, direction="BULL"):
        return review._evaluate_candidate_quant(
            db, SYM, dict(catalyst_id="c", title="消息", direction=direction, score=88),
            style_mode="short_mainline", trade_date=DAY, market_ctx=context,
            market_gate=evaluate_hard_risk_gate(emotion_stage="主升", index_regime="双指数多头"),
        )

    pick = check(ctx)
    assert pick["setup_type"] == RELAY and pick["quant_facts"]["quasi_zt_watch"]
    assert pick["quant_score"] > check({**ctx, "quasi_zt_watch": False})["quant_score"]
    assert pick["grade"] != "AVOID" and not pick["auto_sync_eligible"]
    assert "单日涨幅已大，严禁追高，仅候次日分歧承接" in pick["risk_counterpoints"]
    assert check(ctx, "BEAR")["grade"] == "AVOID"
