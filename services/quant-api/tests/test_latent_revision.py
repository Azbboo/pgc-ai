"""Date-bound regressions for Item 61. All databases and provider responses are local fixtures."""

from datetime import timedelta
from unittest.mock import Mock

import pytest

from app.domains.cross_market import kpl_sync, latent_selector, service, subtheme_pulse
from app.domains.cross_market.flow_guard import flow_amounts
from app.domains.cross_market.theme_denylist import allowed_concept
from app.domains.market import sessions
from app.domains.monitor.discovery_feed import ignition_discoveries
from app.domains.screener.dual_engine_hydrator import hydrate_stock_capital_flow
from app.domains.sector.inputs import _load_sector_inputs_from_db
from app.domains.strategy.repository import load_market_history_bundle
from app.domains.trading_agent import candidate_review
from app.domains.trading_agent.market_candidates import build_market_candidates
from app.engines.strategy_arena.observed import main_flow
from tests.test_step2_latent_discovery import AT, CODE, DATES, DAY, GAS, SEC, SYM, D, quotes, seed
from tests.test_step2_latent_discovery import db as db


def test_p01_empty_detail_vs_valid_but_not_yet_shelved(db, monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: AT + timedelta(days=1))
    db.execute("INSERT INTO theme_kpl_members VALUES (?,'KPLLIB:406',?,'原始','kpl_lib')", [DAY, SYM])
    stocks = []
    adapter = Mock()
    adapter.fetch_theme_lib_detail_kp.side_effect = lambda theme_id: (
        [dict(table=[dict(Level1=dict(Stocks=stocks), Level2=[])])] if theme_id == "406" else []
    )
    for bad in ([], [dict(StockID="bad")], [None, {}]):
        stocks[:] = bad
        assert not kpl_sync.sync_subtheme_kpl_members(db, adapter, DAY)
        assert db.fetch_scalar("SELECT symbol FROM theme_kpl_members") == SYM
    stocks[:] = [dict(StockID=SYM, FirstShelveTime=int(AT.timestamp()))]
    assert not kpl_sync.sync_subtheme_kpl_members(db, adapter, DAY)
    assert not db.fetch_scalar("SELECT count(*) FROM theme_kpl_members")


def hydrate(db, symbol, day, row):
    adapter = Mock()
    adapter.fetch_level2_money_flow.return_value = [dict(row, symbol=symbol)]
    adapter.fetch_margin_detail.return_value = adapter.fetch_northbound_holding.return_value = []
    assert hydrate_stock_capital_flow(db, adapter, [day]) == 1
    return load_market_history_bundle(db, use_cache=False, initialize=False, as_of=day).capital_flow_by_date[
        day
    ][symbol]


@pytest.mark.parametrize(
    "row", [dict(buy_lg_amount=5e7), dict(main_net_amount=None), dict(net_elg_amount=1e8, net_lg_amount=-5e7)]
)
def test_p02_only_complete_money_flows(db, row):
    quotes(db, [SYM])
    flow = hydrate(db, SYM, DAY, row)
    assert main_flow(flow, 1) is None
    assert db.fetchall_tuples(
        "SELECT main_net_yi,super_large_net_yi,large_net_yi FROM stock_capital_flow_daily"
    ) == [(None, None, None)]
    complete = dict(buy_lg_amount=5e7, sell_lg_amount=0, buy_elg_amount=0, sell_elg_amount=2e7)
    assert flow_amounts(complete) == (0.3, -0.2, 0.5)
    for key in complete:
        assert flow_amounts(dict(complete, **{key: None}))[0] is None
    assert flow_amounts(dict(complete, buy_lg_amount=-1))[0] is None
    assert flow_amounts(dict(main_net_amount=0)) == (0, None, None)


@pytest.mark.parametrize("source", ["official", "snapshot", "official-default"])
def test_p03_factor_hole_cannot_create_a_discount(db, source):
    seed(db)
    sym = SEC[1]
    db.execute(
        "UPDATE screener_daily_snapshot SET high=10.6,close=10.6 WHERE symbol=? AND trade_date=?",
        [sym, DATES[-2]],
    )
    if source.startswith("official"):
        db.executemany("INSERT INTO stock_adj_factors VALUES (?,?,2)", [(day, sym) for day in DATES])
    else:
        db.execute("UPDATE screener_daily_snapshot SET adj_factor=2 WHERE symbol=?", [sym])

    def pick():
        return latent_selector._pick(latent_selector._bars(db, DAY, [sym])[sym], "WAVE1")

    assert not pick()
    if source == "official":
        db.execute("DELETE FROM stock_adj_factors WHERE symbol=? AND trade_date=?", [sym, DATES[-2]])
    elif source == "official-default":
        db.execute(
            "UPDATE stock_adj_factors SET adj_factor=DEFAULT WHERE symbol=? AND trade_date=?",
            [sym, DATES[-2]],
        )
    else:
        db.execute(
            "UPDATE screener_daily_snapshot SET adj_factor=1 WHERE symbol=? AND trade_date=?",
            [sym, DATES[-2]],
        )
    assert not pick()
    if source == "official-default":
        # A genuine split has a matching price discontinuity and remains eligible.
        db.execute("UPDATE stock_adj_factors SET adj_factor=2 WHERE symbol=?", [sym])
        db.execute("UPDATE stock_adj_factors SET adj_factor=4 WHERE symbol=? AND trade_date=?", [sym, DAY])
        db.execute(
            "UPDATE screener_daily_snapshot SET close=10,high=10.1 WHERE symbol=? AND trade_date=?",
            [sym, DATES[-2]],
        )
        db.execute(
            """UPDATE screener_daily_snapshot SET prev_close=5,open=5,low=4.9,close=5.15,high=5.2
                      WHERE symbol=? AND trade_date=?""",
            [sym, DAY],
        )
        assert pick()


def test_p04_legacy_sector_aggregate_cannot_pass_the_gate(db):
    seed(db)
    db.execute("UPDATE screener_daily_snapshot SET amount_yi=1.3 WHERE symbol LIKE '605%'")
    db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=-.02 WHERE symbol LIKE '605%'")
    db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=.1 WHERE symbol=?", [GAS[0]])
    db.execute("UPDATE sector_universe_daily SET mf_net_yi=1.28 WHERE sector_code='gas'")
    for value in (1.34, None):
        db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=? WHERE symbol=?", [value, GAS[-1]])
        assert not any(d["code"] == "gas" for d in service.cross_market(db, D)["latent_directions"])
        data = _load_sector_inputs_from_db(db, end_trade_date=DAY)
        assert data["capital_flow_by_date"][DAY][GAS[-1]]["main_net_yi"] is None
    db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=.2 WHERE symbol=?", [GAS[-1]])
    gas = next(d for d in service.cross_market(db, D)["latent_directions"] if d["code"] == "gas")
    assert gas["mf_net_yi"] == pytest.approx(0.14) and gas["picks"]


def test_p05_clean_stored_flows_and_evidence_without_writeback(db):
    seed(db)
    db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=99987 WHERE symbol=?", [SYM])
    db.executemany(
        "INSERT INTO stock_capital_flow_daily(trade_date,symbol,main_net_yi) VALUES (?,?,.1)",
        [(day, SYM) for day in DATES[-5:-1]],
    )
    subtheme_pulse.refresh_pulses(db, DAY, cutoff_cn=AT)
    db.execute(
        """UPDATE subtheme_daily_pulse SET mf_net_yi=99987.3,mf_net_5d_yi=99987.7,
        signal_reasons_json='["污染"]',stage='CROWDED' WHERE subtheme_code=?""",
        [CODE],
    )
    response = service.cross_market(db, D)
    p = next(r for r in response["subthemes"] if r["subtheme_code"] == CODE)
    assert p["mf_net_yi"] == response["latent_directions"][0]["mf_net_yi"] == 0.3
    assert p["mf_net_5d_yi"] == 0.7 and p["stage"] != "CROWDED" and "污染" not in p["signal_reasons"]
    db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=-.1 WHERE trade_date=?", [DAY])
    cleaned = next(r for r in service.pulse_rows(db, DAY) if r["subtheme_code"] == CODE)
    assert cleaned["mf_net_yi"] == -0.4 and "主力资金净流入" not in cleaned["signal_reasons_json"]
    assert (
        db.fetch_scalar("SELECT mf_net_yi FROM subtheme_daily_pulse WHERE subtheme_code=?", [CODE]) == 99987.3
    )


@pytest.mark.parametrize("name,status", [("ST样本", "L"), ("退市样本", "D"), ("样本", "D")])
def test_p06_future_directory_cannot_veto_dated_quotes(db, monkeypatch, name, status):
    seed(db)
    subtheme_pulse.refresh_pulses(db, DAY, cutoff_cn=AT)
    db.execute(
        "INSERT INTO stock_directory(symbol,code,name,list_status,updated_at) VALUES (?,?,?,?, '2026-12-18')",
        [SYM, SYM[:6], name, status],
    )
    monkeypatch.setattr(sessions, "now_cn", lambda: AT + timedelta(days=1))
    probe = Mock(side_effect=RuntimeError("stop at dated quote"))
    monkeypatch.setattr(candidate_review, "get_universal_kline", probe)

    def eligible():
        probe.reset_mock()
        candidate_review._evaluate_candidate_quant(
            db, SYM, {}, style_mode="short_mainline", market_gate={}, trade_date=DAY
        )
        rows = build_market_candidates(db, DAY, [], cutoff_cn=AT)
        selected = {r["symbol"] for r in rows if r.get("latent_wave")}
        return probe.called, SYM in selected, len(selected)

    assert eligible() == (True, True, 5)
    db.execute("UPDATE stock_directory SET updated_at='2026-12-17 09:00'")
    assert eligible() == (False, False, 5)  # Filtering before truncation admits the next eligible stock.


def test_p07_publication_cutoff_never_rolls_forward(db, monkeypatch):
    seed(db)
    now = AT
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    subtheme_pulse.refresh_pulses(db, DAY)
    db.execute(
        """UPDATE subtheme_daily_pulse SET updated_at='2026-12-18 05:30',avg_pct=15,
                  red_ratio_pct=99 WHERE subtheme_code=?""",
        [CODE],
    )

    def take():
        return (
            service.cross_market(db, as_of=D, include_members=True),
            service.brief_context(db, DAY, DAY, now)["early_ignition"],
            ignition_discoveries(db, now, [D]),
            build_market_candidates(db, DAY, [], cutoff_cn=now),
        )

    earlier = take()
    now += timedelta(days=1)
    assert earlier == take()
    assert all(p["avg_pct"] != 15 for p in earlier[0]["subthemes"])


@pytest.mark.parametrize("late", [False, True])
def test_p11_all_consumers_share_read_only_fallback(db, late):
    seed(db)
    if late:
        subtheme_pulse.refresh_pulses(db, DAY, cutoff_cn=AT)
        db.execute("UPDATE subtheme_daily_pulse SET updated_at='2026-12-18 05:30',avg_pct=15")
    view = service.cross_market(db, as_of=D)["latent_directions"]
    assert [d["code"] for d in view] == [CODE, "gas"]
    expected = {p["symbol"] for d in view for p in d["picks"]}
    assert len(expected) == 5
    brief = service.brief_context(db, DAY, DAY, AT)["early_ignition"]["latent_directions"]
    feed = ignition_discoveries(db, AT, [D])
    candidates = build_market_candidates(db, DAY, [], cutoff_cn=AT)
    assert expected == {p["symbol"] for d in brief for p in d["picks"]}
    assert expected == {p["symbol"] for d in feed for p in d.get("latent_picks", [])}
    assert expected == {p["symbol"] for p in candidates if p.get("latent_wave")}
    assert db.fetch_scalar("SELECT count(*) FROM subtheme_daily_pulse WHERE avg_pct=15") == 18 * late
    assert db.fetch_scalar("SELECT count(*) FROM subtheme_daily_pulse") == 18 * late


def test_p15_regions_are_exact_not_substring_filters():
    short = "北京 天津 上海 重庆 河北 河南 云南 辽宁 黑龙江 湖南 安徽 山东 新疆 江苏 浙江 江西 湖北 广西 甘肃 山西 内蒙古 陕西 吉林 福建 贵州 广东 青海 西藏 四川 宁夏 海南 台湾 香港 澳门"
    for name in short.split() + [
        "广西壮族自治区",
        "新疆维吾尔自治区",
        "宁夏回族自治区",
        "香港特别行政区",
        "台湾省",
    ]:
        for suffix in ("", "板块", "概念"):
            assert not allowed_concept(name + suffix, 40)
    for name in ("云南锗材料", "北京卫星通信", "光通信概念", "硅光板块"):
        assert allowed_concept(name, 40)


def test_p16_exact_drawdown_and_shadow_edges():
    def dna(high, scale, base=33, pct=0):
        sample = [
            dict(
                age=i + 1,
                pct_chg=0,
                open=base,
                close=base,
                prev_close=base,
                low=base - 0.1,
                high=base,
                sealed=False,
                broken=False,
            )
            for i in range(20)
        ]
        for r in sample[:6]:
            r["high"] = base * 1.11
        sample[6]["high"] = high
        sample[7]["pct_chg"] = sample[8]["pct_chg"] = pct
        return latent_selector._dna(sample, scale)

    # Isolate the retracement from the upper shadow by opening at the high.
    def fade(high):
        sample = [
            dict(
                age=i + 1,
                pct_chg=0,
                open=h,
                close=33,
                prev_close=33,
                low=32,
                high=h,
                sealed=False,
                broken=False,
            )
            for i, h in enumerate([36] * 6 + [high] + [33] * 13)
        ]
        return latent_selector._dna(sample, 2)

    assert fade(35.96) and fade(35.97) is None and fade(35.98) is None
    for scale, cut in ((1, 33.99), (2, 34.98)):
        assert dna(cut - 0.01, scale) and dna(cut, scale) is None and dna(cut + 0.01, scale) is None
        assert dna(33, scale, pct=-6 * scale + 0.01)
        assert dna(33, scale, pct=-6 * scale + 1e-14) is None
        assert dna(33, scale, pct=-6 * scale - 0.01) is None


def test_p17_incomplete_buy_side_cannot_create_an_active_signal(db):
    from tests.test_strategy_dna_v2 import SYM as symbol
    from tests.test_strategy_dna_v2 import TD, market, picks

    sid = "consumer_dividend_rotation"
    bundle = market(sid)
    db.execute(
        """INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,vol,amount_yi,pct_chg)
                  VALUES (?,?,'样本',10,11,9,10.4,10,110,10,4)""",
        [TD, symbol],
    )
    bundle.capital_flow_by_date[TD][symbol] = hydrate(db, symbol, TD, dict(buy_lg_amount=6e7))
    generated = picks(bundle, sid)
    bundle.capital_flow_by_date[TD].clear()
    assert generated == picks(bundle, sid)
    bundle.capital_flow_by_date[TD][symbol] = hydrate(db, symbol, TD, dict(main_net_amount=6e7))
    assert picks(bundle, sid)
