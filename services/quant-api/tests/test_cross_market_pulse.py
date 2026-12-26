"""Causal analytical snapshot and selection invariants, including provider fallback."""

import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.us_market import sector_etf_fetcher as fetcher
from app.domains.cross_market.members import constituents
from app.domains.cross_market.service import cross_market
from app.domains.cross_market.store import ensure_tables
from app.domains.cross_market.strategy_clusters import strategy_clusters
from app.domains.cross_market.subtheme_pulse import classify, refresh_pulses
from app.domains.cross_market.us_trends import us_trends
from app.domains.market import sessions
from app.domains.monitor.overnight import overnight
from app.domains.trading_agent.briefing_reads import _format_pick
from app.domains.trading_agent.catalyst_matching import match_candidates
from app.domains.trading_agent.market_candidates import build_market_candidates
from app.domains.trading_agent.pick_ranking import EARLY_LURK, select_balanced_picks
from app.domains.trading_agent.response_schemas import PickSetup
from app.engines.sector_decision import assess
from app.infra.oltp_store import classify_sql_layer
from app.routes.themes import get_cross_market
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-17"
D = date.fromisoformat(DAY)
CYBER = "SUB:CYBERSEC"
SYMS = ["002268.SZ", "688561.SH", "002439.SZ", "300369.SZ", "688023.SH"]


@pytest.fixture
def db():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    for i, sym in enumerate(SYMS):
        db.execute(
            "INSERT INTO stock_directory(symbol,code,name) VALUES (?,?,?)", [sym, sym[:6], "样本" + str(i)]
        )
    db.executemany(
        """INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,prev_close,close,vol,amount_yi,pct_chg)
        VALUES(?,?,'样本',10,10,10,10,10,?,3,?)""",
        [
            (day, s, 120 if day == DAY else 100, 2.1 if day == DAY else 0)
            for day in sessions.recent_sessions(DAY, 22) + ["2026-12-18"]
            for s in SYMS
        ],
    )
    db.execute("UPDATE screener_daily_snapshot SET name='ST样本' WHERE symbol=?", [SYMS[3]])
    db.execute(
        "INSERT INTO stock_fundamental_risk(as_of_date,symbol,is_suspended) VALUES (?,?,TRUE)", [DAY, SYMS[4]]
    )
    db.executemany(
        """INSERT INTO strategy_daily_picks
      (trade_date,version_id,strategy_id,symbol,name,grade,score,pct_chg,factors_json)
      VALUES (?,?,?,?,'样本',?,85,2,'{}')""",
        [(DAY, str(i), str(i % 2), s, "A") for i, s in enumerate(SYMS[:3])]
        + [(DAY, "second", "s3", SYMS[0], "A"), (DAY, "third", "s4", SYMS[4], "AVOID")],
    )
    db.execute("""INSERT INTO us_sector_etf_daily(trade_date,symbol,pct_chg,ret_5d,source) VALUES
        ('2026-12-16','CIBR',2.4,4.2,'海外财经'),('2026-12-16','CRWD',4,0,'海外财经'),
        ('2026-12-17','CIBR',77,88,'海外财经'),('2026-12-18','CIBR',99,99,'海外财经')""")
    yield db
    db.close()


def test_strict_cutoff_and_legacy_reader(db):
    assert classify_sql_layer("SELECT * FROM us_sector_etf_daily") == "olap"
    assert classify_sql_layer("SELECT * FROM subtheme_daily_pulse") == "olap"
    assert constituents(db, DAY)[CYBER] == SYMS[:3]
    old = datetime(2026, 12, 17, 4, 30, tzinfo=sessions.CN)
    assert us_trends(db, DAY, old)[0]["ret_1d"] is None
    assert not refresh_pulses(db, DAY, cutoff_cn=old)
    trend = us_trends(db, DAY)[0]
    assert trend["ret_1d"] == 2.4 and trend["leaders"][0]["ret_1d"] == 4 and trend["active"]
    group = overnight(db, old.replace(hour=8), [date(2026, 12, 16)])
    assert len(group["us_sector_trends"]) == 1
    assert "CIBR" in group["items"][0]["title"] and "CRWD" in group["items"][0]["basis"]
    db.execute("drop table subtheme_daily_pulse")
    db.execute("drop table us_sector_etf_daily")
    assert us_trends(db, DAY)[0]["ret_1d"] is None
    assert not db.fetch_scalar(
        "select count(*) from information_schema.tables where table_name='us_sector_etf_daily'"
    )
    ensure_tables(db)
    ensure_tables(db)


def test_pulses_clusters_and_dated_read_contract(db):
    refresh_pulses(db, DAY)
    refresh_pulses(db, DAY)
    assert db.fetch_scalar("select count(*) from subtheme_daily_pulse") == 18
    result = get_cross_market(None, D, True, db)
    assert len(result.us_trends) == len(result.subthemes) == 18
    assert result.trade_date == D
    p = next(r for r in result.subthemes if r.subtheme_code == CYBER)
    assert p.stage == "EARLY_IGNITION" and p.strategy_cluster_cnt == 3 and p.us_etf_ret_1d == 2.4
    assert len(p.top_members) == 3 and p.adv_count == 3 and p.vol_ratio_5d == 1.2
    assert p.mf_net_yi is None and p.rs_1d_pct == 0
    cl = result.strategy_clusters[0]
    assert cl.stock_count == 3 and cl.strategy_count == 3 and cl.avg_score == 85
    assert not cross_market(db, D, D - timedelta(days=1))["subthemes"]
    assert not get_cross_market(D, None, False, db).subthemes[0].top_members
    assert "NaN" not in result.model_dump_json()
    cat = dict(
        catalyst_id="test",
        direction="BULL",
        score=70,
        subtheme_codes=[CYBER],
        candidate_symbols=[],
        themes=[],
        atlas_track_key="",
    )
    candidates = build_market_candidates(db, DAY, [cat])
    pairs = match_candidates(candidates, [cat], run_id="id", trade_date=DAY)
    assert len(pairs) == 3
    for ctx, news in pairs:
        assert news is cat and ctx["has_catalyst_resonance"] and ctx["strategy_cluster"]
        assert ctx["early_ignition_subtheme"] == CYBER and "策略雷达" in ctx["market_sources"]


def test_intraday_does_not_read_final_or_later_signals(db, monkeypatch):
    db.executemany(
        """INSERT INTO strategy_intraday_signals
        (trade_date,symbol,name,strategy_id,first_grade,max_score,first_seen_at,last_seen_at,status,latest_pct_chg,first_price,first_pct_chg,last_active_at)
        VALUES (?,?,'样本','s','A',88,'09:35',?,'ACTIVE',3,10,2,'09:35')""",
        [(DAY, s, "09:40" if i == 2 else "09:35") for i, s in enumerate(SYMS[:3])],
    )
    at = datetime(2026, 12, 17, 9, 36, tzinfo=sessions.CN)
    assert not build_market_candidates(db, DAY, [], cutoff_cn=at)
    monkeypatch.setattr(sessions, "now_cn", lambda: at)
    assert not build_market_candidates(db, DAY, [], cutoff_cn=at.replace(hour=8))
    assert {r["symbol"] for r in build_market_candidates(db, DAY, [], cutoff_cn=at)} == set(SYMS[:2])
    assert not strategy_clusters(db, DAY, minute="09:36")
    assert strategy_clusters(db, DAY, minute="09:40")[0]["stock_count"] == 3


def test_ignition_bounds_and_negative_controls():
    inp = dict(
        avg_pct=1.5,
        rs_1d_pct=0,
        rs_5d_pct=0,
        rs_20d_pct=1,
        red_ratio_pct=58,
        zt_cnt=0,
        rank_delta_3d=0,
        vol_ratio_5d=1,
        mf_net_yi=0,
        strategy_cluster_cnt=0,
        catalyst_cnt_72h=0,
        us_etf_ret_1d=None,
        us_etf_ret_5d=None,
    )
    assert classify(inp)[0] == "NEUTRAL"
    for k, v in dict(
        vol_ratio_5d=1.15,
        rank_delta_3d=3,
        mf_net_yi=0.01,
        strategy_cluster_cnt=3,
        catalyst_cnt_72h=1,
        us_etf_ret_1d=2,
        us_etf_ret_5d=4,
    ).items():
        assert classify({**inp, k: v})[0] == "EARLY_IGNITION"
    quiet = dict(inp, avg_pct=-0.5, mf_net_yi=1, strategy_cluster_cnt=3)
    assert classify(quiet, 0)[0] == "NEUTRAL" and classify(quiet, 0.01)[0] == "EARLY_IGNITION"
    assert classify(dict(quiet, rs_20d_pct=16), 1)[0] == "CROWDED"
    assert classify(dict(quiet, rs_20d_pct=None), 1)[0] == "NEUTRAL"
    assert classify(dict(inp, red_ratio_pct=75, rs_5d_pct=8, zt_cnt=2))[0] == "FERMENTING"


def test_emerging_rank_does_not_change_formal_lane():
    c = dict(
        rank_today=25,
        rank_delta_3d=25,
        rs_1d_pct=2,
        rs_20d_pct=1,
        rs_5d_pct=2,
        _s_ret_5d=3,
        above_ma10=True,
        vol_ratio_5d=1,
        consecutive_days=21,
        red_ratio_pct=70,
        zt_sub_industries=0,
        has_mf_5d=False,
        has_etf_5d=False,
        has_limits=True,
        resonance_score=70,
        _had_recent_climax=False,
    )
    assert assess(c)[0] == "EMERGING" and assess(dict(c, rank_today=5))[0] == "FERMENTING"
    for field, value in dict(
        rank_today=26, rank_delta_3d=24, resonance_score=53.9, rs_20d_pct=14, red_ratio_pct=54
    ).items():
        assert assess({**c, field: value})[0] == "NEUTRAL"


def test_no_avoid_and_compatible_wire():
    rows = [dict(symbol=str(i), grade="A", composite_score=94 - i) for i in range(10)]
    early = dict(symbol="688561.SH", grade="A", composite_score=80, setup_type=EARLY_LURK)
    picks = select_balanced_picks([*rows, early, dict(early, symbol="blocked", grade="AVOID")])
    assert len(picks) == 8 and any(p["symbol"] == early["symbol"] for p in picks)
    assert not any(p["symbol"] == "blocked" for p in picks)
    old = _format_pick(
        dict(early, quant_facts_json=json.dumps(early), pick_id="p", run_id="r", trade_date=DAY)
    )
    assert PickSetup.model_validate(old).early_setup_type == EARLY_LURK
    assert old["setup_type"] == "TREND_BREAKOUT" and old["early_setup_label"] == "初动潜伏"


def test_provider_fallback_and_causal_metrics(monkeypatch):
    cfg = SimpleNamespace(
        massive_base_url="https://fixture.invalid", resolve_massive_api_key=lambda: "fixture"
    )
    client = MagicMock()
    get = client.return_value.__enter__.return_value.get
    quote = {"open": [10], "high": [12], "low": [9], "close": [11], "volume": [0]}
    result = {"timestamp": [1797440400], "indicators": {"quote": [quote]}}
    success = MagicMock()
    success.json.return_value = {"chart": {"result": [result]}}
    get.side_effect = [httpx.TimeoutException("timeout")] * 3 + [success]
    monkeypatch.setattr(fetcher.httpx, "Client", client)
    monkeypatch.setattr(fetcher.time, "sleep", lambda _: None)
    records = fetcher.fetch_sector_history(cfg, cn_date=D, symbols=["CIBR"])
    assert get.call_count == 4 and records[0]["source"] == "海外财经" and records[0]["trade_date"] < D
    assert "fixture" not in str(records) and records[0]["pct_chg"] is None
    bars = [(D - timedelta(days=i), 10, 12, 9, 11, 0) for i in range(36)]
    x = fetcher.daily_metrics([*bars, (D, 10, 12, 9, float("nan"), 0)], D - timedelta(days=1))[-1]
    assert x["ret_20d"] == 0 and x["vol_ratio_5d"] is None and x["trade_date"] < D


def test_stagnant_veto_and_early_stop(db, monkeypatch):
    from app.domains.trading_agent import candidate_review as review
    from app.domains.trading_agent.personas_loader import evaluate_hard_risk_gate

    sym = SYMS[0]
    facts = dict(
        as_of=DAY,
        observations=30,
        price=10,
        ma5=9.9,
        ma10=9.8,
        ma20=9.8,
        ma60=None,
        pct_chg=1.6,
        vol_mult=1.16,
        turnover_yi=3,
        ret_5d=2,
        ret_10d=2,
        peak_chip_price=None,
    )
    monkeypatch.setattr(review, "get_universal_kline", lambda *a, **kw: {"symbol": sym})
    monkeypatch.setattr(review, "price_evidence", lambda *_: facts)
    monkeypatch.setattr(review, "get_stock_intel_dossier", lambda *a, **kw: {})
    monkeypatch.setattr(
        review,
        "evaluate_unified_stock",
        lambda *a, **kw: SimpleNamespace(
            allow_new_buy=True, objective_score=80, gate_passed=True, veto_reasons=[]
        ),
    )

    def check(ctx, direction="BULL"):
        return review._evaluate_candidate_quant(
            db,
            sym,
            dict(catalyst_id="c", title="消息", direction=direction, score=88),
            style_mode="short_mainline",
            market_gate=evaluate_hard_risk_gate(emotion_stage="主升", index_regime="双指数多头"),
            trade_date=DAY,
            market_ctx=ctx,
        )

    current = dict(early_ignition_subtheme=CYBER, strategy_cluster=True, has_catalyst_resonance=True)
    valid = check(current)
    assert valid["setup_type"] == EARLY_LURK and valid["grade"] != "AVOID"
    assert 0 < valid["stop_price"] < valid["strike_low"]
    assert check(current, "BEAR")["grade"] == "AVOID"
    facts.update(pct_chg=0.1, vol_mult=0.9)
    assert check({})["grade"] == "AVOID"
    facts.update(pct_chg=1.6, vol_mult=1.16, ret_5d=15.01)
    assert check(current)["setup_type"] != EARLY_LURK
    assert check({**current, "lhb_profile": "拉萨接盘"})["grade"] == "AVOID"


def test_long_weekend_preserves_previous_us_close_and_excludes_stale_rows(db):
    from app.domains.cross_market.us_trends import confirmed_themes

    db.execute("DELETE FROM us_sector_etf_daily")
    db.execute("""INSERT INTO us_sector_etf_daily
        (trade_date,symbol,pct_chg,ret_5d,above_ma10,above_ma20) VALUES
        ('2026-12-10','CIBR',1.1,1,true,true), ('2026-12-11','CIBR',1.2,2,true,true),
        ('2026-12-11','MSFT',3.2,2,true,true),
        ('2026-12-17','CIBR',77,88,true,true)""")
    # Latest close four days before the cutoff, lag one day further back.
    trend = us_trends(db, D - timedelta(days=1))[0]
    assert trend["active"] and trend["ret_1d"] == 1.2 and trend["ret_5d"] == 2
    assert {CYBER, "SUB:XINCHUANG"} <= confirmed_themes(db, D)
    db.execute("DELETE FROM us_sector_etf_daily WHERE trade_date='2026-12-17'")
    assert not confirmed_themes(db, D + timedelta(days=1))
    assert us_trends(db, D + timedelta(days=1))[0]["ret_1d"] is None


def test_second_wave_requires_cooling_and_confirmation():
    p = dict(
        avg_pct=1.5,
        red_ratio_pct=75,
        rs_1d_pct=1.2,
        rs_5d_pct=7.99,
        rs_20d_pct=16,
        rank_delta_3d=0,
        vol_ratio_5d=2.39,
        mf_net_yi=0,
        strategy_cluster_cnt=3,
        zt_cnt=0,
        catalyst_cnt_72h=0,
        us_etf_ret_1d=None,
        us_etf_ret_5d=None,
    )
    stage, _, reasons = classify(p)
    assert stage == "FERMENTING"
    assert reasons[0] == "近二十日累计偏强，短线回调降温后二次放量共振"
    assert classify(dict(p, mf_net_yi=0.01, strategy_cluster_cnt=0))[0] == "FERMENTING"
    assert classify(dict(p, red_ratio_pct=90, mf_net_yi=0, strategy_cluster_cnt=0))[0] == "FERMENTING"
    for change in (
        dict(rs_5d_pct=8),
        dict(vol_ratio_5d=2.4, red_ratio_pct=74),
        dict(vol_ratio_5d=1.5, avg_pct=0.9, red_ratio_pct=80),
        dict(avg_pct=-1, red_ratio_pct=44),
        dict(red_ratio_pct=74.99),
        dict(strategy_cluster_cnt=2),
        dict(avg_pct=0.5, rs_1d_pct=0.4),
    ):
        assert classify({**p, **change})[0] == "CROWDED"
    assert classify(dict(p, rs_20d_pct=15.99))[0] == "EARLY_IGNITION"


def test_fermenting_radar_stock_keeps_resonance_without_early_lane(db):
    from app.domains.cross_market.service import brief_context

    refresh_pulses(db, DAY)
    db.execute("""UPDATE subtheme_daily_pulse SET stage='FERMENTING',rs_20d_pct=22
                 WHERE subtheme_code='SUB:CYBERSEC'""")
    # Only the radar lane can nominate a stock below the leader liquidity threshold.
    db.execute("UPDATE screener_daily_snapshot SET amount_yi=1 WHERE trade_date=?", [DAY])
    radar = build_market_candidates(db, DAY, [])
    assert {r["symbol"] for r in radar} == set(SYMS[:3])
    for r in radar:
        assert "主线发酵·网络安全与AI安全" in r["market_sources"]
        assert r["resonance_sector"] == "网络安全与AI安全" and r["us_confirmation"]
        assert not r.get("early_ignition_subtheme")
    at = datetime(2026, 12, 17, 17, 30, tzinfo=sessions.CN)
    section = brief_context(db, DAY, DAY, at)["early_ignition"]
    assert section["subthemes"][0]["stage"] == "FERMENTING"
    assert section["subthemes"][0]["stage_label"] == "主线发酵"
    db.execute("""UPDATE subtheme_daily_pulse SET stage='EARLY_IGNITION'
                  WHERE subtheme_code IN ('SUB:XINCHUANG','SUB:AI_COMPUTE')""")
    assert [x["stage"] for x in brief_context(db, DAY, DAY, at)["early_ignition"]["subthemes"]] == [
        "EARLY_IGNITION",
        "EARLY_IGNITION",
        "FERMENTING",
    ]
    db.execute("UPDATE subtheme_daily_pulse SET stage='EARLY_IGNITION'")
    assert len(brief_context(db, DAY, DAY, at)["early_ignition"]["subthemes"]) == 6


@pytest.mark.parametrize("choice", ["follow", "wait", "skip"])
def test_subtheme_discovery_review_cycle(db, choice):
    from app.domains.monitor.discovery_feed import DiscoveryChoice, decide, read_feed
    from app.domains.monitor.market_shifts import fingerprint
    from app.domains.monitor.response_schemas import DiscoveryFeed

    at = datetime(2026, 12, 17, 17, 30, tzinfo=sessions.CN)
    refresh_pulses(db, DAY)
    db.execute("INSERT INTO user_watchlists(user_id,symbol) VALUES ('member',?)", [SYMS[2]])

    def fetch(moment):
        result = read_feed(db, "member", now=moment)
        DiscoveryFeed.model_validate(result)
        return result

    def act(item, verb, moment):
        return decide(
            db,
            "member",
            DiscoveryChoice(
                event_id=item["id"],
                receipt=item["receipt"],
                revision=item["revision"],
                choice=verb,
                comment="次日核对" if verb == "follow" else "",
            ),
            now=moment,
        )

    line = next(x for x in fetch(at)["items"] if x["sector"] == CYBER)
    assert line["id"] == fingerprint("subtheme_ignition", DAY, CYBER)
    assert line["kind"] == "sector" and line["direction"] == 1 and line["matched"] == [SYMS[2]]
    assert "初动潜伏" in line["title"] and "3 只" in line["basis"]
    assert act(line, choice, at)["revision"] == 1
    assert all(r["id"] != line["id"] for r in fetch(at)["items"])
    db.execute(
        """UPDATE screener_daily_snapshot SET pct_chg=CASE WHEN symbol=? THEN 3
        WHEN symbol=? THEN -1 ELSE 1 END WHERE trade_date='2026-12-18'""",
        [SYMS[0], SYMS[2]],
    )
    tomorrow = at + timedelta(days=1)
    assert fetch(tomorrow.replace(hour=14))["archive"][0]["observation"] is None
    item = fetch(tomorrow)["archive"][0]
    assert item["basis"] == line["basis"] and item["choice"] == choice
    if choice == "skip":
        assert item["observation"] is None
    else:
        review = item["observation"]
        assert review["day"] == "2026-12-18" and review["confirmed"]
        assert "4/4 只可核对" in review["text"] and "+1.00%" in review["text"] and "75.0%" in review["text"]
    assert act(item, "clear", tomorrow)["revision"] == 2
    assert not fetch(tomorrow)["archive"]


def test_cluster_only_discovery_fallback_and_no_lookahead(db):
    from app.domains.monitor.discovery_feed import ignition_discoveries
    from app.domains.monitor.discovery_review import observe

    at = datetime(2026, 12, 17, 17, 30, tzinfo=sessions.CN)
    refresh_pulses(db, DAY)
    assert not ignition_discoveries(db, at.replace(hour=10), [D])
    db.execute(
        "UPDATE subtheme_daily_pulse SET stage='FERMENTING',rs_20d_pct=35 WHERE subtheme_code=?", [CYBER]
    )
    items = ignition_discoveries(db, at, [D])
    assert len(items) == 1 and "二波共振" in items[0]["title"] and "累计偏强" in items[0]["caution"]
    db.execute("UPDATE subtheme_daily_pulse SET stage='EARLY_IGNITION',avg_pct=1.8")
    assert len(ignition_discoveries(db, at, [D])) == 3
    db.execute("DROP TABLE subtheme_daily_pulse")
    items = ignition_discoveries(db, at, [D])
    assert len(items) == 1 and "策略集群" in items[0]["title"]
    assert set(items[0]["_members"]) == set(SYMS[:3])
    db.execute("DROP TABLE strategy_daily_picks")
    assert not ignition_discoveries(db, at, [D])
    db.execute("DELETE FROM stock_directory")
    assert constituents(db, DAY)[CYBER] == SYMS[:3]
    evidence = {"kind": "overnight", "sector": "SUB:ROBOTICS", "symbols": [SYMS[0], SYMS[1]]}
    assert "2/2 只可核对" in observe(db, evidence, D)["text"]
    db.execute("UPDATE screener_daily_snapshot SET vol=0 WHERE symbol=?", [SYMS[1]])
    assert "样本不足" in observe(db, evidence, D)["text"]


@pytest.mark.parametrize(
    "avg,rs5,rs20,volume,flow,hits,expected",
    [
        pytest.param(10.3035, 3.3401, 3.4786, 1.4196, 1.5786, 0, "EARLY_IGNITION", id="2026-11-27"),
        pytest.param(5.8132, 1.0346, 44.7744, 1.4711, 0.3914, 6, "FERMENTING", id="2026-12-17"),
    ],
)
def test_observed_breadth_before_and_after_cooling(avg, rs5, rs20, volume, flow, hits, expected):
    # Fixed historical observations from the isolated replay, without a sector identifier.
    stage, _, _ = classify(
        dict(
            avg_pct=avg,
            rs_1d_pct=avg,
            rs_5d_pct=rs5,
            rs_20d_pct=rs20,
            vol_ratio_5d=volume,
            mf_net_yi=flow,
            strategy_cluster_cnt=hits,
            red_ratio_pct=100,
            rank_delta_3d=None,
            catalyst_cnt_72h=0,
            us_etf_ret_1d=None,
            us_etf_ret_5d=None,
            zt_cnt=0,
        )
    )
    assert stage == expected
