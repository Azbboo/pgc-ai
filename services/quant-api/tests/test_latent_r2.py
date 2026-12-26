"""Item 61 R2 point-in-time regressions. All writes are confined to the in-memory fixture."""

from datetime import timedelta

import pytest

from app.domains.cross_market import latent_selector, service, subtheme_pulse
from app.domains.cross_market.theme_denylist import allowed_concept
from app.domains.market import sessions
from app.domains.monitor.discovery_feed import ignition_discoveries
from app.domains.trading_agent import funnel_engine
from app.domains.trading_agent.market_candidates import build_market_candidates
from tests.test_agent_market_resonance import GATE
from tests.test_latent_revision import hydrate
from tests.test_step2_latent_discovery import AT, CODE, DATES, DAY, GAS, SEC, SYM, D, seed
from tests.test_step2_latent_discovery import db as db
from tests.test_strategy_dna_v2 import SYM as BANK
from tests.test_strategy_dna_v2 import TD, market, picks


@pytest.mark.parametrize(
    "amount,buy,sell,extra_buy,extra_sell",
    [
        (10, 11, 0, 0, 10.4),
        (10, 11, 10.4, 0, 0),
        (10, 0, 0, 11, 10.4),
        (10, 7, 6.4, 4, 4),
        (1200, 501, 0, 0, 500.4),
        (10, 10.000001, 9.400001, 0, 0),
    ],
)
def test_p01_over_limit_legs_cannot_cancel_into_a_signal(db, amount, buy, sell, extra_buy, extra_sell):
    db.execute(
        """INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,vol,amount_yi,pct_chg)
            VALUES (?,?,'样本',10,11,9,10.4,10,110,?,4)""",
        [TD, BANK, amount],
    )
    legs = dict(
        buy_lg_amount=buy * 1e8,
        sell_lg_amount=sell * 1e8,
        buy_elg_amount=extra_buy * 1e8,
        sell_elg_amount=extra_sell * 1e8,
        main_net_pct=6,
    )
    flow = hydrate(db, BANK, TD, legs)
    assert flow.get("main_net_yi") is None and flow.get("main_net_pct") is None
    for size, gross in (("large", buy), ("super_large", max(extra_buy, extra_sell))):
        if gross > min(amount, 500):
            assert flow.get(size + "_net_yi") is None
    sid = "consumer_dividend_rotation"
    b = market(sid)
    b.capital_flow_by_date[TD][BANK] = flow
    generated = picks(b, sid)
    b.capital_flow_by_date[TD].clear()
    assert generated == picks(b, sid)
    explicit = hydrate(db, BANK, TD, dict(legs, main_net_amount=6e7))
    assert explicit.get("main_net_yi") == 0.6
    b.capital_flow_by_date[TD][BANK] = explicit
    assert picks(b, sid)
    assert hydrate(db, BANK, TD, dict(legs, main_net_amount=99987e8)).get("main_net_yi") is None
    valid = dict(buy_lg_amount=1e8, sell_lg_amount=0, buy_elg_amount=0, sell_elg_amount=4e7)
    assert hydrate(db, BANK, TD, valid).get("main_net_yi") == 0.6


@pytest.mark.parametrize("factor", [1, 2])
def test_p02_equal_factors_must_bridge_a_split(db, factor):
    seed(db)
    symbol = SEC[1]
    db.execute("UPDATE screener_daily_snapshot SET adj_factor=? WHERE symbol=?", [factor, symbol])
    db.execute(
        """UPDATE screener_daily_snapshot SET prev_close=5, open=5, low=4.98, high=5.3,
                  close=5.3, pct_chg=6 WHERE symbol=? AND trade_date=?""",
        [symbol, DATES[-2]],
    )
    db.execute(
        """UPDATE screener_daily_snapshot SET prev_close=5.3, open=5.3, low=5.28, high=5.49,
                  close=5.46, pct_chg=3.02 WHERE symbol=? AND trade_date=?""",
        [symbol, DAY],
    )

    def pick():
        return latent_selector._pick(latent_selector._bars(db, DAY, [symbol])[symbol], "WAVE1")

    assert not pick()
    db.executemany(
        "INSERT INTO stock_adj_factors VALUES (?,?,?)",
        [(d, symbol, factor * (2 if d >= DATES[-2] else 1)) for d in DATES],
    )
    assert not pick()
    db.execute(
        "UPDATE screener_daily_snapshot SET close=5.1,pct_chg=2 WHERE symbol=? AND trade_date=?",
        [symbol, DATES[-2]],
    )
    db.execute(
        """UPDATE screener_daily_snapshot SET prev_close=5.1, open=5.1, low=5.08, high=5.26,
                  close=5.25, pct_chg=2.94 WHERE symbol=? AND trade_date=?""",
        [symbol, DAY],
    )
    assert pick()
    db.execute(
        "UPDATE screener_daily_snapshot SET prev_close=10.01 WHERE symbol=? AND trade_date=?",
        [symbol, DATES[-9]],
    )
    assert pick()
    db.execute(
        "UPDATE screener_daily_snapshot SET prev_close=10.02 WHERE symbol=? AND trade_date=?",
        [symbol, DATES[-9]],
    )
    assert not pick()


def cyber(rows):
    return next(r for r in rows if r["subtheme_code"] == CODE)


def test_p03_previous_net_reclassifies_even_if_both_aggregates_equal(db):
    seed(db)
    db.execute("UPDATE screener_daily_snapshot SET pct_chg=0 WHERE trade_date=?", [DAY])
    db.executemany(
        """INSERT INTO strategy_daily_picks
        (trade_date,version_id,strategy_id,symbol,name,grade,score,pct_chg,factors_json)
        VALUES (?,'v1','first_board',?,'样本','A',85,0,'{}')""",
        [(DAY, s) for s in SEC[:3]],
    )
    db.execute(
        "INSERT INTO stock_capital_flow_daily(trade_date,symbol,main_net_yi) VALUES (?,?,.2)",
        [DATES[-2], SYM],
    )
    original = cyber(subtheme_pulse.refresh_pulses(db, DAY, cutoff_cn=AT))
    assert (original["stage"], original["early_ignition_score"]) == ("EARLY_IGNITION", 55)
    db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=99987 WHERE trade_date=?", [DATES[-2]])
    clean = cyber(subtheme_pulse.compute_pulses(db, DAY, cutoff_cn=AT))
    assert (clean["stage"], clean["early_ignition_score"]) == ("NEUTRAL", 35)
    assert clean["mf_net_yi"] == original["mf_net_yi"] == 0.4
    assert clean["mf_net_5d_yi"] is original["mf_net_5d_yi"] is None
    read = cyber(service.pulse_rows(db, DAY, AT))
    for field in ("stage", "early_ignition_score", "signal_reasons_json"):
        assert read[field] == clean[field]
    assert "低位蓄势" not in read["signal_reasons_json"]
    assert (
        db.fetch_scalar("SELECT early_ignition_score FROM subtheme_daily_pulse WHERE subtheme_code=?", [CODE])
        == 55
    )


@pytest.mark.parametrize("clock", ["10:00", "14:59"])
def test_p04_intraday_publication_cannot_gain_a_close_flow(db, monkeypatch, clock):
    seed(db)
    hour, minute = map(int, clock.split(":"))
    cutoff = AT.replace(hour=hour, minute=minute)
    now = cutoff
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    db.execute("DELETE FROM stock_capital_flow_daily WHERE trade_date=?", [DAY])
    db.executemany(
        "INSERT INTO stock_capital_flow_daily(trade_date,symbol,main_net_yi) VALUES (?,?,.1)",
        [(d, SYM) for d in DATES[-5:-1]],
    )
    pulse = cyber(subtheme_pulse.refresh_pulses(db, DAY, cutoff_cn=cutoff))
    assert pulse["mf_net_yi"] is None and pulse["early_ignition_score"] == 50

    def read():
        return cyber(service.pulse_rows(db, DAY, cutoff)), service.brief_context(db, DAY, DAY, cutoff)[
            "early_ignition"
        ]

    before = read()
    now = AT + timedelta(days=1)
    db.executemany(
        "INSERT INTO stock_capital_flow_daily(trade_date,symbol,main_net_yi) VALUES (?,?,.1)",
        [(DAY, s) for s in SEC],
    )
    assert read() == before
    closed = cyber(service.pulse_rows(db, DAY, AT.replace(hour=15, minute=0)))
    assert (closed["mf_net_yi"], closed["mf_net_5d_yi"], closed["early_ignition_score"]) == (0.4, 0.8, 60)
    assert "主力资金净流入" in closed["signal_reasons_json"]
    db.execute("UPDATE subtheme_daily_pulse SET mf_net_yi=.2 WHERE subtheme_code=?", [CODE])
    assert read()[0]["mf_net_yi"] == 0.2
    db.execute("UPDATE subtheme_daily_pulse SET mf_net_yi=99987 WHERE subtheme_code=?", [CODE])
    assert read()[0]["mf_net_yi"] is None
    now = cutoff
    assert cyber(subtheme_pulse.compute_pulses(db, DAY, cutoff_cn=cutoff))["mf_net_yi"] is None


async def test_p05_postmarket_funnel_review_freezes_directory_time(db, monkeypatch):
    seed(db)
    now = AT
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    db.execute(
        "INSERT INTO stock_directory(symbol,code,name,updated_at) VALUES (?,?, 'ST样本','2026-12-17 10:00')",
        [SYM, SYM[:6]],
    )
    subtheme_pulse.refresh_pulses(db, DAY, cutoff_cn=AT)

    async def evaluate():
        result = await funnel_engine.run_hybrid_funnel(
            db,
            run_id="fixed",
            trade_date=DAY,
            raw_items=[],
            offline_only=True,
            context=dict(slot_kind="POSTMARKET_1730", cutoff_cn=AT.isoformat(), gate=GATE),
        )
        return [p["symbol"] for p in result["picks"]]

    original = await evaluate()
    assert SYM in original
    now += timedelta(days=1)
    assert await evaluate() == original
    db.execute("UPDATE stock_directory SET updated_at='2026-12-17 09:30'")
    assert SYM not in await evaluate()


@pytest.mark.parametrize(
    "label", ["银行板块", "芯片板块", "证券板块", "食品饮料板块", "云南行业主题", "华为主题", "金融概念板块"]
)
def test_p12_wrapper_cannot_bypass_pseudo_theme_gate(db, label):
    seed(db)
    db.execute("UPDATE sector_universe_daily SET sector_name=? WHERE sector_code='gas'", [label])
    assert not any(d["code"] == "gas" for d in service.cross_market(db, D)["latent_directions"])
    for root in (
        "银行",
        "芯片",
        "证券",
        "食品饮料",
        "云南",
        "宁夏回族自治区",
        "香港特别行政区",
        "华为",
        "金融",
    ):
        for suffix in ("板块", "概念", "指数", "行业", "主题", "概念板块"):
            assert not allowed_concept(root + suffix, 40)
    for name in ("硅光板块", "人形机器人概念", "云南锗材料", "北京卫星通信"):
        assert allowed_concept(name, 40)


@pytest.mark.parametrize(
    "symbol,name,status", [(SYM, "ST样本", "L"), (GAS[0], "样本", "D"), (SEC[2], "退市样本", "L")]
)
def test_p13_all_four_consumers_filter_before_the_pick_cap(db, monkeypatch, symbol, name, status):
    seed(db)
    monkeypatch.setattr(sessions, "now_cn", lambda: AT)
    subtheme_pulse.refresh_pulses(db, DAY, cutoff_cn=AT)
    db.execute(
        """INSERT INTO stock_directory(symbol,code,name,list_status,updated_at)
        VALUES (?,?,?,?,'2026-12-17 09:30:01')""",
        [symbol, symbol[:6], name, status],
    )

    def picks():
        view = service.cross_market(db, as_of=D, include_members=True)
        brief = service.brief_context(db, DAY, DAY, AT)["early_ignition"]["latent_directions"]
        feed = ignition_discoveries(db, AT, [D])
        market_rows = build_market_candidates(db, DAY, [], cutoff_cn=AT)
        expected = {p["symbol"] for d in view["latent_directions"] for p in d["picks"]}
        assert len(expected) == 5
        assert {
            p["symbol"] for p in cyber(view["subthemes"])["top_members"] if p.get("latent_selected")
        } == expected & set(SEC)
        assert expected == {p["symbol"] for d in brief for p in d["picks"]}
        assert expected == {p["symbol"] for d in feed for p in d.get("latent_picks", [])}
        assert expected == {p["symbol"] for p in market_rows if p.get("latent_wave")}
        return expected

    before = picks()
    assert symbol in before
    db.execute("UPDATE stock_directory SET updated_at='2026-12-17 09:30:00'")
    after = picks()
    assert symbol not in after and len(after - before) == 1
