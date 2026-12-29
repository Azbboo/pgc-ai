"""Offline causal regressions against real DuckDB queries and an isolated provider stub."""

import json
from datetime import date, datetime
from unittest.mock import Mock

import httpx
import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.meoz_adapter import MeoZAdapter
from app.domains.cross_market import candidates, service, subtheme_pulse
from app.domains.cross_market.members import constituents
from app.domains.cross_market.schemas import CrossMarketResponse
from app.domains.cross_market.strategy_clusters import strategy_clusters
from app.domains.cross_market.subtheme_catalog import BY_CODE, CATALOG
from app.domains.market import sessions
from app.domains.monitor.discovery_feed import ignition_discoveries
from app.domains.research.evidence import _flows
from app.domains.review.panoramic.focus_watchlist import build_focus_watchlist
from app.domains.screener import dual_engine_hydrator as dual
from app.domains.trading_agent import pick_ranking
from app.domains.trading_agent.briefing_reads import _format_pick
from app.domains.trading_agent.market_candidates import build_market_candidates
from app.domains.trading_agent.response_schemas import PickSetup
from app.domains.trading_agent.tool_readers_structure import capital_evidence
from app.engines.unified_selection import engine, scorer
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-17"
D = date.fromisoformat(DAY)
AT = datetime(2026, 12, 17, 17, 30, tzinfo=sessions.CN)
DATES = sessions.recent_sessions(DAY, 22)
CODE = "SUB:CYBERSEC"
SEC = ["002268.SZ", "688561.SH", "002439.SZ", "300369.SZ"]
GAS = [f"605{i:03}.SH" for i in range(10)]
SYM = SEC[0]


@pytest.fixture
def db():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield db
    db.close()


def quotes(db, syms):
    db.executemany(
        """INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,prev_close,close,vol,amount_yi,pct_chg)
        VALUES(?,?,'样本',10,?,9.8,10,?,?,1,?)""",
        [
            (
                day,
                sym,
                10.4 if day == DAY else 10.1,
                10.3 if day == DAY else 10,
                130 if day == DAY else 100,
                3 if day == DAY else 0,
            )
            for day in DATES
            for sym in syms
        ],
    )


def test_meoz_detail_payload_and_request():
    adapter = object.__new__(MeoZAdapter)
    detail = {"name": "网安", "table": []}
    assert adapter._parse_rows(httpx.Response(200, json={"data": detail}), "detail", "") == [detail]
    for data in ({}, {"fields": []}, {"records": []}, {"list": []}, {"items": []}):
        assert not adapter._parse_rows(httpx.Response(200, json={"data": data}), "detail", "")
    adapter.query = Mock()
    adapter.fetch_theme_lib_detail_kp(trade_date=DAY, theme_id="406")
    assert adapter.query.call_args.kwargs["params"] == {"theme_id": "406"}


def test_library_causal_and_idempotent(db, monkeypatch):
    from app.domains.cross_market import kpl_sync

    assert len(CATALOG) == 18 and BY_CODE[CODE].kpl_theme_ids == ("406", "397")
    assert BY_CODE["SUB:ROBOTICS"].concept_symbols == ("880675", "880912")
    assert not set(kpl_sync.THEME_IDS) & {"80", "392", "193", "181"}
    cutoff = int(AT.replace(hour=15, minute=0).timestamp())
    table = [
        dict(
            Level1=dict(Stocks=[dict(StockID="002268", FirstShelveTime=str(cutoff))]),
            Level2=[
                dict(
                    Stocks=[
                        dict(StockID=s, FirstShelveTime=t)
                        for s, t in zip(GAS, [cutoff + 1, None, 0, "bad", cutoff * 1000], strict=False)
                    ]
                )
            ],
        )
    ]
    provider = Mock()
    provider.fetch_theme_lib_detail_kp.side_effect = lambda theme_id: (
        [dict(name="网安", table=table)] if theme_id == "406" else []
    )
    db.execute("INSERT INTO theme_kpl_members VALUES (?, 'jx', ?, '旧','jx')", [DAY, SYM])
    monkeypatch.setattr(sessions, "now_cn", lambda: AT.replace(day=18))
    for _ in range(2):
        assert kpl_sync.sync_subtheme_kpl_members(db, provider, DAY) == 1
    assert db.fetchall_tuples("SELECT theme_code,symbol,source FROM theme_kpl_members ORDER BY 1") == [
        ("KPLLIB:406", SYM, "kpl_lib"),
        ("jx", SYM, "jx"),
    ]
    assert provider.fetch_theme_lib_detail_kp.call_count == 2 * len(kpl_sync.THEME_IDS)
    monkeypatch.setattr(sessions, "now_cn", lambda: AT)
    assert kpl_sync.sync_subtheme_kpl_members(db, provider, DAY) == 5
    assert not db.fetch_scalar("SELECT count(*) FROM theme_kpl_members WHERE symbol=?", [GAS[0]])


def test_membership_prioritizes_library_and_average(db):
    quotes(db, SEC[:2] + GAS[:3])
    db.executemany(
        "INSERT INTO theme_kpl_members VALUES (?,'KPLLIB:406',?,'专属','kpl_lib')", [(DAY, s) for s in GAS[:2]]
    )
    db.execute("INSERT INTO theme_kpl_members VALUES (?,'old',?,'网络安全','jx')", [DAY, GAS[2]])
    db.execute("UPDATE screener_daily_snapshot SET amount_yi=5 WHERE symbol=? AND trade_date<?", [GAS[1], DAY])
    db.execute("UPDATE screener_daily_snapshot SET amount_yi=6 WHERE symbol=? AND trade_date=?", [GAS[0], DAY])
    assert constituents(db, DAY)[CODE] == SEC[:2] + [GAS[1], GAS[0]]
    db.execute("DELETE FROM theme_kpl_members WHERE source='kpl_lib'")
    assert constituents(db, DAY)[CODE] == SEC[:2] + [GAS[2]]


@pytest.mark.parametrize("net", [99987, -99987, 1.01])
def test_hydrate_and_retain_guard(db, net):
    quotes(db, [SYM])
    ad = Mock()
    ad.fetch_level2_money_flow.return_value = [dict(symbol=SYM, main_net_amount=net * 1e8)]
    ad.fetch_northbound_holding.return_value = ad.fetch_margin_detail.return_value = []
    assert dual.hydrate_stock_capital_flow(db, ad, [DAY]) == 1
    assert db.fetch_scalar("SELECT main_net_yi FROM stock_capital_flow_daily") is None
    db.execute(
        "INSERT OR REPLACE INTO stock_capital_flow_daily(trade_date,symbol,main_net_yi,source_flags) VALUES (?,?,?,'kp')",
        [DAY, SYM, net],
    )
    merged = {SYM: {"flags": {"margin"}}}
    dual.flow_repair.retain_failed_flows(db, DAY, merged, {"kp": False})
    assert merged[SYM]["main_net_yi"] is None
    assert db.fetch_scalar("SELECT main_net_yi FROM stock_capital_flow_daily") == net


@pytest.mark.parametrize("reader", ["pulse", "research", "tool", "focus", "candidates", "scorer", "engine"])
def test_seven_flow_readers(db, monkeypatch, reader):
    quotes(db, [SYM])
    db.execute("UPDATE screener_daily_snapshot SET pct_chg=.5 WHERE trade_date=?", [DAY])

    if reader == "focus":
        # The focus reader now requires 25 continuous sessions and a traded turnover rate.
        db.executemany(
            """INSERT INTO screener_daily_snapshot
            (trade_date,symbol,name,open,high,low,prev_close,close,vol,amount_yi,pct_chg)
            VALUES(?,?,'样本',10,10.1,9.8,10,10,100,1,0)""",
            [(day, SYM) for day in sessions.recent_sessions(DAY, 25)[:-len(DATES)]],
        )
        db.execute("INSERT INTO daily_valuation(trade_date,symbol,turnover_rate) VALUES (?,?,3)", [DAY, SYM])

    def read():
        if reader == "pulse":
            return subtheme_pulse._history(db, DAY, [SYM])[1][DAY][SYM]["flow"]
        if reader == "research":
            return _flows(db, [SYM], DAY)[SYM]
        if reader == "tool":
            return capital_evidence(db, SYM, DAY, {})["main_flow_5d"][0]["main_net_yi"]
        if reader == "focus":
            from app.domains.review.panoramic.focus_qualification import observed_market

            db.execute("UPDATE stock_capital_flow_daily SET source_flags='kp' WHERE trade_date=?", [DAY])
            market = observed_market(db, DAY)
            market[SYM].update(mainline_tag="网络安全", theme_code=CODE)
            lines = [dict(theme_symbol=CODE, theme_name="网络安全", pct_chg=2, tier_tag="主线", trend_pos="上升通道")]
            state = dict(market=market, lines=lines, members={CODE: [SYM]}, broken={}, index="NEUTRAL", limit_complete=False)
            return build_focus_watchlist(
                db,
                DAY,
                capital_camps=dict(capital_traps=[], resonance_locks=[], multi_day_accumulations=[]),
                flows={},
                stage_key="start",
                mainlines=lines,
                state=state,
                space_dragons=[],
                snap_by_sym={SYM: dict(name="样本")},
                dir_map={},
                versions={},
                broken_board_watch=[],
                noodle_warnings=dict(limit_downs_and_nukes=[], broken_boards=[], deep_retrace_traps=[]),
                sealed={},
            )["tier_b"]
        if reader == "candidates":
            add = Mock()
            candidates.add_subtheme_candidates(
                db,
                DAY,
                [],
                {},
                add,
                [dict(sym=SYM, pct_chg=0.5, amount_yi=2)],
                pools={CODE: [SYM]},
                pulses=[dict(subtheme_code=CODE, stage="EARLY_IGNITION")],
            )
            return add.called
        if reader == "scorer":
            return scorer.compute_layer2_objective(db, SYM, trade_date=DAY).capital_etf_bonus
        monkeypatch.setattr(
            engine,
            "evaluate_unified_stock",
            lambda *a, **kw: kw["preloaded_ctx"]["capital_flow_map"][SYM]["main_net_yi"],
        )
        return engine.evaluate_unified_batch(db, [{"symbol": SYM}], trade_date=DAY, point_in_time=True)[SYM]

    for net in (0.6, 99987):
        db.execute(
            "INSERT OR REPLACE INTO stock_capital_flow_daily(trade_date,symbol,main_net_yi) VALUES (?,?,?)",
            [DAY, SYM, net],
        )
        assert bool(read()) == (net == 0.6)


def test_noise_and_duplicate():
    from app.domains.cross_market.theme_denylist import allowed_concept, mapped_subtheme

    for name in ("地方国企", "高股息精选", "中特估", "融资融券", "央企", "江苏", "三季报增长", "指数", "中船系"):
        assert not allowed_concept(name, 100)
    assert [allowed_concept("燃气轮机", n) for n in (9, 10, 350, 351)] == [False, True, True, False]
    assert mapped_subtheme("KPL:880901", "待补录") == mapped_subtheme("x", "VPN") == CODE


def test_r4_requires_non_defensive_and_breadth(db):
    hits = {
        s: dict(symbol=s, name="样本", score=80, pct_chg=1, strategies=["consumer_dividend_rotation"])
        for s in SEC[:2]
    }
    p = dict(subtheme_code=CODE, red_ratio_pct=58, rs_1d_pct=0.5)

    def clusters():
        return strategy_clusters(db, DAY, members={CODE: SEC}, pulses=[p], hits=hits)

    assert not clusters()
    hits[SYM]["strategies"] = ["inst_vcp_breakout"]
    assert clusters()[0]["stock_count"] == 2
    p.update(red_ratio_pct=57.99)
    assert not clusters()
    p.update(red_ratio_pct=58, rs_1d_pct=0.49)
    assert not clusters()


def test_compatible_wire_and_shared_quota():
    rows = [
        dict(symbol=str(i), grade="A", composite_score=90 - i, latent_wave=wave, turnover_yi=1)
        for i, wave in enumerate(["WAVE2", "WAVE1", "WAVE2", "WAVE1"])
    ]
    assert pick_ranking.select_balanced_picks(rows) == rows[:2]
    assert pick_ranking.infer_setup_type(dict(rows[0], turnover_yi=0.99)) != "WAVE2_REIGNITE"
    wire = _format_pick(
        dict(symbol=SYM, pick_id="p", run_id="r", trade_date=DAY, quant_facts_json=json.dumps(rows[0]))
    )
    assert PickSetup.model_validate(wire).early_setup_label == "二波重启"
    assert wire["setup_type"] == "TREND_BREAKOUT" and wire["early_setup_type"] == "WAVE2_REIGNITE"


def seed(db):
    quotes(db, SEC + GAS + [f"606{i:03}.SH" for i in range(18)])
    db.execute("UPDATE screener_daily_snapshot SET pct_chg=0,vol=100 WHERE symbol LIKE '606%'")
    for s in SEC + GAS:
        db.execute("INSERT INTO daily_valuation(trade_date,symbol,circ_mv_yi) VALUES (?,?,20)", [DAY, s])
        db.execute("INSERT INTO stock_capital_flow_daily(trade_date,symbol,main_net_yi) VALUES (?,?,.1)", [DAY, s])
    db.executemany(
        """INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol)
                   VALUES (?,'CONCEPT','gas','燃气轮机',?)""",
        [(DAY, s) for s in GAS],
    )
    for code, name, rs, parent in (
        ("gas", "燃气轮机", 3, "lag1-v1:"),
        ("vpn", "VPN", 5, "lag1-v1:"),
        ("style", "高股息", 6, "lag1-v1:"),
        ("old", "旧概念", 7, ""),
    ):
        db.executemany(
            """INSERT INTO sector_universe_daily(trade_date,level,sector_code,sector_name,parent_sector_id,
            member_count,avg_pct,rs_1d_pct,rs_20d_pct,red_ratio_pct,mf_net_yi,vol_ratio_5d)
            VALUES (?,'CONCEPT',?,?,?,10,3,?,18,80,1,1.3)""",
            [(day, code, name, parent, rs) for day in DATES[-2:]],
        )


def test_closed_directions_picks_and_no_future(db):
    seed(db)
    subtheme_pulse.refresh_pulses(db, DAY)

    def response():
        return CrossMarketResponse.model_validate(service.cross_market(db, D, include_members=True))

    result = response()
    dirs = result.latent_directions
    assert [(d.code, d.wave) for d in dirs] == [(CODE, "WAVE1"), ("gas", "WAVE2")]
    assert [len(d.picks) for d in dirs] == [3, 2]
    assert len({p.symbol for d in dirs for p in d.picks}) == 5
    assert all(p.latent_selected and "主力" in p.latent_reason and p.amount_yi == 1 for d in dirs for p in d.picks)
    assert sum(p.latent_selected for r in result.subthemes for p in r.top_members) == 3
    raw = db.fetch_scalar("SELECT top_members_json FROM subtheme_daily_pulse WHERE subtheme_code=?", [CODE])
    assert len([m for m in json.loads(raw) if m.get("latent_selected")]) == 3
    feed = ignition_discoveries(db, AT, [D])
    assert feed[1]["wave"] == "WAVE2" and feed[1]["latent_picks"][0]["reason"]
    assert not subtheme_pulse.latent_directions(db, DAY, [], AT.replace(hour=10))
    assert {r.get("latent_wave") for r in build_market_candidates(db, DAY, [])} >= {"WAVE1", "WAVE2"}
    db.execute(
        """INSERT INTO screener_daily_snapshot SELECT * REPLACE (DATE '2026-12-18' AS trade_date,
        999 AS pct_chg,1e8 AS vol) FROM screener_daily_snapshot WHERE trade_date=?""",
        [DAY],
    )
    db.execute("""INSERT INTO stock_fundamental_risk(as_of_date,symbol,major_risk_flag)
        SELECT '2026-12-18',symbol,true FROM daily_valuation""")
    assert response() == result
    db.execute("UPDATE screener_daily_snapshot SET vol=90 WHERE trade_date=?", [DAY])
    db.execute("UPDATE sector_universe_daily SET red_ratio_pct=0")
    subtheme_pulse.refresh_pulses(db, DAY)
    assert not response().latent_directions


def test_dna_scaling_risk_limit_and_minimum(db):
    from app.domains.cross_market.latent_selector import _bars, _pick

    seed(db)
    db.execute("UPDATE screener_daily_snapshot SET high=10.5 WHERE trade_date<?", [DAY])
    db.execute("UPDATE screener_daily_snapshot SET amount_yi=.99 WHERE symbol=?", [SEC[3]])
    db.execute(
        "INSERT INTO stock_fundamental_risk(as_of_date,symbol,major_risk_flag) VALUES (?,?,true)",
        [DATES[-2], GAS[0]],
    )
    db.execute("INSERT INTO limit_pool_history(trade_date,symbol,name) VALUES (?,?,'封板')", [DAY, GAS[1]])
    bars = _bars(db, DAY, SEC + GAS)
    assert _pick(bars[SEC[1]], "WAVE1")
    assert not _pick(bars[SYM], "WAVE1")
    assert not bars[SEC[3]] and not bars[GAS[0]] and not _pick(bars[GAS[1]], "WAVE1")


def test_direction_edges():
    from app.domains.cross_market.latent_selector import direction_gate

    p = dict(
        avg_pct=1.5,
        rs_1d_pct=0.8,
        rs_20d_pct=0,
        rs_5d_pct=0,
        rs_5d_pre=0,
        red_ratio_pct=60,
        vol_ratio_5d=0.95,
        mf_net_yi=0.1,
    )
    assert direction_gate(p, 0.8)[0] == "WAVE1" and not direction_gate(p, 1)
    p.update(rs_20d_pct=16, red_ratio_pct=70, vol_ratio_5d=1.1)
    assert direction_gate(p, 1)[0] == "WAVE2"
    for patch in (dict(rs_5d_pre=8), dict(vol_ratio_5d=2.4), dict(red_ratio_pct=69), dict(mf_net_yi=0)):
        assert not direction_gate(dict(p, **patch), 1)


def test_library_does_not_change_legacy_history_inputs(db):
    from app.domains.screener.fundamental_sector_hydrator import hydrate_sector_member_map
    from app.domains.strategy.repository import load_market_history_bundle

    def inputs():
        bundle = load_market_history_bundle(db, use_cache=False, initialize=False, as_of=DAY)
        return bundle.symbol_themes_by_date, bundle.auction_themes_by_date

    quotes(db, [SYM])
    db.execute("INSERT INTO theme_kpl_members VALUES (?,'legacy',?,'已发布','jx')", [DAY, SYM])
    before = inputs()
    assert "legacy" in str(before)
    db.execute("INSERT INTO theme_kpl_members VALUES (?,'KPLLIB:406',?,'专属','kpl_lib')", [DAY, SYM])
    assert inputs() == before
    hydrate_sector_member_map(db, DAY)
    assert {
        c for (c,) in db.fetchall_tuples("SELECT sector_code FROM sector_member_map WHERE level='CONCEPT'")
    } == {"KPL:legacy"}


def test_main_flow_python_sql_parity_and_missing_data(db):
    from app.domains.cross_market.flow_guard import CLEAN_MAIN_NET_SQL, flow_amounts, sanitize_main_net_yi

    for raw, amount, expected in [
        (0, 1, 0),
        (-500, 500, -500),
        (500.01, 600, None),
        (float("nan"), 100, None),
        (1, float("inf"), None),
        (0.1, None, None),
    ]:
        assert sanitize_main_net_yi(raw, amount) == expected
        assert (
            db.fetch_scalar(
                f"SELECT {CLEAN_MAIN_NET_SQL} FROM (SELECT ?::DOUBLE main_net_yi, ?::DOUBLE amount_yi)",
                [raw, amount],
            )
            == expected
        )
    assert flow_amounts(dict(main_net_amount=float("inf")))[0] is None
    assert flow_amounts(dict(main_net_amount=0, net_elg_amount=1e8))[0] == 0
    assert flow_amounts(dict(net_elg_amount=1e8, net_lg_amount=-5e7)) == (None, None, None)


def test_prior_adjustment_and_broken_boards(db):
    from app.domains.cross_market.latent_selector import _bars, _pick

    seed(db)
    db.execute("INSERT INTO limit_pool_history(trade_date,symbol,name,is_break) VALUES (?,?,'开板',true)", [DAY, SYM])
    subtheme_pulse.refresh_pulses(db, DAY, cutoff_cn=AT)
    assert any(r["symbol"] == SYM and r.get("latent_wave") for r in build_market_candidates(db, DAY, [], cutoff_cn=AT))
    db.execute("INSERT INTO stock_adj_factors VALUES (?,?,.8)", [DATES[-7], SYM])
    assert not _pick(_bars(db, DAY, [SYM])[SYM], "WAVE1")
