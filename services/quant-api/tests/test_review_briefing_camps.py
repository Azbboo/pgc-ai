"""S49: exact dates, original seat multiplicity, risk vetoes and prompt plumbing."""
import json
from unittest.mock import AsyncMock, Mock

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.market.sessions import recent_sessions
from app.domains.review.panoramic import service
from app.domains.review.panoramic.capital_camps import stock_flows
from app.domains.review.panoramic.dragon_tiger import _build_dragon_tiger_section
from app.domains.review.panoramic.lhb_loader import local_lhb
from app.domains.review.panoramic.offline_fallback import _build_offline_panoramic
from app.domains.trading_agent import copilot_bridge as bridge
from app.domains.trading_agent import daily_orchestrator as daily
from app.storage.duckdb_client import DuckDBClient

DAY, AFTER = "2026-12-14", "2026-12-15"
SYM = "600001.SH"


@pytest.fixture
def db():
    client = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield client
    client.close()


def seat(db, name="机构专用", buy=0.3, sell=0, *, symbol=SYM, day=DAY, side="BUY", idx=1):
    db.execute(
        """INSERT INTO intel_lhb_seats
           (trade_date, symbol, side, seat_idx, seat_name, buy_yi, sell_yi, net_yi) VALUES (?,?,?,?,?,?,?,?)""",
        [day, symbol, side, idx, name, buy, sell, buy - sell],
    )


def summary(db, symbol=SYM, name="样本甲"):
    db.execute(
        """INSERT INTO intel_lhb_summary (trade_date,symbol,name,buy_yi,sell_yi,net_yi,close,pct_chg)
           VALUES (?,?,?,1.7,0.3,1.4,19.5,3.2)""", [DAY, symbol, name],
    )


def strategy(db, sym, score, day=DAY):
    db.execute("""INSERT OR IGNORE INTO strategy_versions
        (version_id,strategy_id,strategy_name,version_tag,params_json,summary_json,created_at)
        VALUES ('day','mainline_leader_dip','主线回踩','v1','{}','{}','2026-12-01')""")
    db.execute(
        """INSERT INTO strategy_pick_outcomes (trade_date,version_id,strategy_id,symbol,next_close_pct)
           VALUES (?, 'day', 'mainline_leader_dip', ?, 99.99)""", [day, sym],
    )
    db.execute(
        """INSERT INTO strategy_daily_picks (trade_date,version_id,strategy_id,symbol,name,score,factors_json)
           VALUES (?, 'day', 'mainline_leader_dip', ?, '趋势股', ?, '{}')""", [day, sym, score],
    )


def test_cross_side_multiset_generic_seats_fake_and_small(db):
    summary(db)
    for i, (buy, sell) in enumerate([(0.4, 0.02), (0.4, 0.02), (0.3, 0), (0.5, 0.4), (0.07, 0)]):
        seat(db, buy=buy, sell=sell, idx=i)
    seat(db, buy=.4, sell=.02, side="SELL", idx=3)
    seat(db, buy=.5, sell=.4, side="SELL")
    seat(db, buy=0, sell=.1, side="SELL", idx=2)
    seat(db, "沪股通专用", .1, .02, side="SELL", idx=4)
    data = _build_offline_panoramic(db, DAY)
    row = data["dragon_tiger"]["listed_stocks"][0]
    assert len(row["buy_seats"]) == 5
    assert row["inst_net_wan"] == 11300
    camps = data["capital_camps"]
    assert [c["camp_key"] for c in camps["camps"]] == ["INST", "NORTH", "HOT_HIGH", "QUANT", "LASA"]
    inst, north, _, quant, _ = camps["camps"]
    assert (inst["buy_yi"], inst["sell_yi"], inst["net_yi"]) == (1.1, .14, .96)
    assert (quant["buy_yi"], quant["sell_yi"], quant["net_yi"]) == (.5, .4, .1)
    assert north["net_yi"] == .08
    assert camps["capital_traps"][0]["trap_type"] == "FAKE_INST"


def test_camp_totals_are_independent_of_stock_and_seat_display_caps(db):
    for i in range(30):
        symbol = f"6000{i:02}.SH"
        summary(db, symbol)
        for rank in range(1, 7):
            seat(db, symbol=symbol, idx=rank, buy=.1)
    data = _build_offline_panoramic(db, DAY)
    listed = data["dragon_tiger"]["listed_stocks"]
    assert len(listed) == data["dragon_tiger"]["summary_stats"]["total_stocks"] == 30
    assert all(len(row["buy_seats"]) == 5 for row in listed)
    inst = data["capital_camps"]["camps"][0]
    assert inst["stock_count"] == 30 and inst["net_yi"] == 18


def test_large_quant_buys_cannot_hide_other_risks_or_override_their_veto(db):
    for i in range(10):
        sym = f"6000{i:02}.SH"
        summary(db, sym)
        seat(db, "量化专用", 1, symbol=sym)
    for i in range(10, 18):
        sym = f"6000{i:02}.SH"
        summary(db, sym)
        strategy(db, sym, i)
        if i == 10:
            seat(db, "东方财富拉萨东环路", .15, symbol=sym)
            seat(db, "东方财富拉萨团结路", .1, symbol=sym, idx=2)
        else:
            seat(db, buy=.35, sell=.3, symbol=sym)
    data = _build_offline_panoramic(db, DAY)
    traps = data["capital_camps"]["capital_traps"]
    assert len(traps) == 8
    assert {r["trap_type"] for r in traps} == {"LASA_CROWD", "FAKE_INST", "SOLO_BUY1", "QUANT_DOM"}
    assert len(data["focus_watchlist"]["avoid_zone"]) == 6
    assert not data["focus_watchlist"]["tier_b"]


def test_legacy_partial_yuan_corruption_is_reconciled_only_on_read(db):
    summary(db)
    seat(db, buy=.4, sell=50000)
    db.execute("UPDATE intel_lhb_summary SET net_yi=51514.88")
    stocks, seats = local_lhb(db, DAY)
    assert stocks[0]["net_amount"] == 1.4e8
    assert seats[0]["sell"] == 50000 and seats[0]["net_buy"] == 39950000
    assert db.fetch_scalar("SELECT sell_yi FROM intel_lhb_seats") == 50000
    assert db.fetch_scalar("SELECT net_yi FROM intel_lhb_summary") == 51514.88


def test_duplicate_reports_and_future_remote_rows():
    row = dict(symbol=SYM, name="样本甲", seat_name="机构专用", buy=2e7, sell=0, side=0)
    rows = [dict(row, reason=reason, seat_idx=idx) for reason in ("偏离", "换手") for idx in (1, 2)]
    rows += [dict(row, seat_idx=4, buy=9e9, tradedate="20261215"), dict(row, side=1)]
    detail = _build_dragon_tiger_section(DAY, [], rows, [], {})
    assert len(detail["listed_stocks"][0]["buy_seats"]) == 2
    assert stock_flows(detail["listed_stocks"])[SYM]["net"]["INST"] == 4000


def dated_hot_seat(db, symbol=SYM):
    # A historical attribution needs a dated identity, even for a well-known branch.
    db.execute("""INSERT INTO lhb_seat_aliases
        (alias_id,seat_pattern,normalized_pattern,trader_name,created_at,updated_at)
        VALUES ('caitian','深圳彩田路','深圳彩田路','彩田路','2026-12-01','2026-12-01')""")
    seat(db, "华泰证券深圳彩田路证券营业部", .45, symbol=symbol, idx=2)


def test_offline_and_empty_connected_fallback_use_same_units_and_auth(db, monkeypatch):
    summary(db)
    seat(db)
    dated_hot_seat(db)
    for symbol, name in (("110001.SH", "转债"), ("600002.SH", "*ST甲"), ("600003.SH", "乙退")):
        seat(db, symbol=symbol)
        summary(db, symbol, name)
    stocks, rows = local_lhb(db, DAY)
    assert len(stocks) == 1 and len(rows) == 2
    assert stocks[0]["lhb_buy"] == 1.7e8 and rows[0]["buy"] == 3e7 and rows[0]["side"] == 0
    offline = _build_offline_panoramic(db, DAY)
    assert offline["dragon_tiger"]["listed_stocks"][0]["lhb_net_yi"] == 1.4
    assert offline["capital_camps"]["resonance_locks"][0]["hot_traders"] == ["彩田路"]
    assert not offline["focus_watchlist"]["tier_a"]  # No tradeable quote window.
    text = offline["play_script"]["full_review_text"]
    assert all(x in text for x in ("五大资金阵营", "3 日连买", "机构游资共振", "次日 3+1", "避雷区"))
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: True)
    monkeypatch.setattr(service, "_query", lambda *a: [{"tradedate": DAY}] if a[2] == "emoindic_daily" else [])
    monkeypatch.setattr(service, "_load_hotmoney_seat_dict", lambda _: [])
    monkeypatch.setattr(service, "_fetch_theme_window_10d", lambda **_: {})
    connected = service._build_panoramic(db, DAY, Settings())
    assert connected["dragon_tiger"] == offline["dragon_tiger"]
    assert connected["capital_camps"] == offline["capital_camps"]


def test_accumulation_uses_two_prior_lhb_days_and_no_future(db):
    summary(db)
    seat(db, buy=.15)
    seat(db, buy=.15, side="SELL")
    from tests.test_s66d_r2_lhb import complete_archive
    seat(db, "深股通专用", .2, day="2026-12-11")
    seat(db, buy=.4, sell=.38, day="2026-12-10")
    complete_archive(db, SYM, recent_sessions(DAY, 3))
    seat(db, buy=3, day="2026-12-04")
    seat(db, buy=9, day=AFTER)
    seat(db, buy=9, day=AFTER, symbol="600002.SH")
    data = _build_offline_panoramic(db, DAY)
    rows = data["capital_camps"]["multi_day_accumulations"]
    assert len(rows) == 1 and rows[0]["days_count"] == 2
    assert rows[0]["cum_net_yi"] == .35 and rows[0]["today_net_yi"] == .15
    assert rows[0]["camp_tags"] == ["真机构", "北向通道"]


def test_sector_data_and_etf_missing_stay_dated(db):
    for day in (DAY, AFTER):
        db.execute("""INSERT INTO sector_universe_daily
            (trade_date,parent_sector_id,level,sector_name,sector_code,mf_net_yi,mf_net_5d_yi)
            VALUES (?,'lag1-v1:','CONCEPT','算力','A',1,2), (?,'lag1-v1:','INDUSTRY','调整','B',8,-1)""", [day, day])
    db.execute("INSERT INTO etf_daily_flow (trade_date,etf_symbol,sub_sector_name,est_net_inflow_yi) VALUES (?,'a','算力',99)", [AFTER])
    camps = _build_offline_panoramic(db, DAY)["capital_camps"]
    assert not camps["has_etf_flow"] and not camps["has_lhb_data"]
    assert len(camps["sector_money_resonance"]) == 1 and camps["sector_money_resonance"][0]["etf_net_yi"] is None
    db.execute("INSERT INTO etf_daily_flow (trade_date,etf_symbol,sub_sector_name,est_net_inflow_yi) VALUES (?,'a','算力',2)", [DAY])
    camps = _build_offline_panoramic(db, DAY)["capital_camps"]
    assert camps["has_etf_flow"] and camps["sector_money_resonance"][0]["etf_net_yi"] == 2


def test_avoid_veto_precedes_all_tiers_and_strategy_score_is_dated(db):
    summary(db)
    seat(db)
    dated_hot_seat(db)
    for i in range(1, 7):
        symbol = f"60000{i}.SH"
        if i != 5:
            strategy(db, symbol, i * 5, AFTER if i == 6 else DAY)
        if i in (2, 3, 5):
            db.execute("""INSERT INTO limit_pool_history
                (trade_date,symbol,name,limit_type,is_break,pct_chg)
                VALUES (?, ?, '样本股', ?, ?, ?)""", [DAY, symbol, "d" if i == 2 else "u", i != 2, -10 if i == 2 else 8])
    focus = _build_offline_panoramic(db, DAY)["focus_watchlist"]
    assert [[r["symbol"] for r in focus[k]] for k in ("tier_a", "tier_b", "tier_c", "avoid_zone")] == [
        [], [], [], ["600002.SH"],
    ]
    assert "99.99" not in json.dumps(focus)
    assert "600006.SH" not in json.dumps(focus)  # Future pick
    assert "600002.SH" in focus["hard_blocked_symbols"]
    from tests.test_s66d_rules import seed_resealed_leader

    seed_resealed_leader(db, DAY)
    focus = _build_offline_panoramic(db, DAY)["focus_watchlist"]
    assert [r["symbol"] for r in focus["tier_c"]] == ["600005.SH"]
    assert "09:25" in focus["tier_c"][0]["watch_anchor"]
    assert "99.99" not in json.dumps(focus) and "600006.SH" not in json.dumps(focus)


def test_anomaly_scan_uses_ten_session_window_and_blocks_even_beyond_display_cap(db):
    for i in range(1, 9):
        sym = f"60000{i}.SH"
        strategy(db, sym, i)
        for j, day in enumerate([*recent_sessions(DAY, 10), AFTER]):
            close = 10 * (1.08 ** (j + 1)) if i < 8 or day == AFTER else 10
            db.execute("""INSERT INTO screener_daily_snapshot
                (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
                VALUES (?,?,'异动样本',10,11,10,?,?,?)""",
                [day, sym, close, close / 1.08 if i < 8 else 10, 8 if i < 8 else 0])
    focus = _build_offline_panoramic(db, DAY)["focus_watchlist"]
    assert len(focus["avoid_zone"]) == 6
    assert all("异动" in r["tags"][0] for r in focus["avoid_zone"])
    assert not focus["tier_b"] and "600007.SH" in focus["hard_blocked_symbols"]


def test_prompt_includes_real_mainlines_height_and_money(db, monkeypatch):
    summary(db)
    seat(db)
    data = _build_offline_panoramic(db, DAY)
    theme = dict(theme_name="算力", tier_tag="持续主线", pct_chg=1.5, main_net_yi=3, zt_count=5)
    data["mainline_and_height"]["mainlines"] = [dict(**theme, roles=[dict(name="龙头甲")])]
    data["mainline_and_height"]["height_battle"]["space_dragons"] = [dict(boards=3)]
    data["top_themes"] = [dict(name="旧字段")]
    monkeypatch.setattr(bridge, "get_hotmoney_panoramic_review", lambda *a, **kw: data)
    monkeypatch.setattr(bridge, "_safe_gate_snapshot", lambda *a: {})
    _, user = bridge.build_unified_daily_review_prompt(db, "member", DAY, base_system_prompt="")
    facts = json.loads(user.splitlines()[-1])
    assert facts["top_themes"] == [dict(**theme, leader="龙头甲")]
    assert facts["space_dragons"] == [{"boards": 3}]
    assert facts["capital_camps"]["camps"][0]["net_yi"] == .3
    for key in ("focus_watchlist", "noodle_warnings"):
        assert facts[key] == data[key]


@pytest.mark.parametrize("mode", ["ok", "no_seats", "failed"])
async def test_postmarket_1730_enrichment_and_safe_degradation(db, monkeypatch, mode):
    from datetime import datetime

    monkeypatch.setattr(daily.sessions, "now_cn", lambda: datetime.fromisoformat(DAY + "T17:30:00+08:00"))
    if mode == "ok":
        summary(db)
        seat(db)
    gate = dict(emotion_stage="分歧", index_regime="震荡", position_cap_pct=40, arbitration_decision="观察")
    funnel = dict(market_gate=gate, picks=[], catalysts=[], model_tier="ENGINE_B", engine_mode="本地",
                  brief_title="复盘", brief_summary="观察")
    for key in ("ensure_intel_baseline_if_empty", "_persist_scheduled_run", "extract_episodic_memories_from_settled"):
        monkeypatch.setattr(daily, key, Mock(return_value={}))
    monkeypatch.setattr(daily.slot_effects, "current_close", lambda *a: False)
    monkeypatch.setattr(daily, "get_current_market_gate", Mock(return_value=gate))
    monkeypatch.setattr(daily, "collect_multilayer_intel", AsyncMock(return_value=([], {})))
    monkeypatch.setattr(daily, "run_hybrid_funnel", AsyncMock(return_value=funnel))
    monkeypatch.setattr(daily, "_build_dual_engine_sector_spotlight", Mock(return_value={"focus_top5": []}))
    read = Mock(side_effect=RuntimeError() if mode == "failed" else None, return_value=_build_offline_panoramic(db, DAY))
    save = Mock(return_value="brief")
    monkeypatch.setattr(daily, "get_hotmoney_panoramic_review", read)
    monkeypatch.setattr(daily, "_persist_daily_brief", save)
    await daily.run_scheduled_slot(db, trade_date=DAY, slot_kind="POSTMARKET_1730", offline_only=True, bypass_lock=True)
    read.assert_called_once_with(db, trade_date=DAY)
    result = save.call_args.kwargs
    assert ("### 【五大资金阵营与机构游资动向】" in result["summary_md"]) == (mode == "ok")
    assert ("capital_camps_summary" in result["structured"]) == (mode == "ok")
    if mode == "ok":
        assert "真机构 +0.30 亿" in result["summary_md"]


def test_archive_reasons_round_trip_before_renumbering(db, monkeypatch):
    from app.connectors import intel_sources
    from app.domains.review import seat_history_sync as sync
    from app.domains.review.panoramic.briefing import briefing_sections

    stocks = [dict(symbol=SYM, tradedate=DAY, name="样本甲", lhb_buy=37000000, net_amount=37000000)]
    seats = [dict(symbol=SYM, tradedate=DAY, reason=reason, side=0, seat_idx=rank, seat_name=name, buy=buy, sell=0)
             for reason in ("换手", "涨幅")
             for rank, name, buy in [(1, "机构专用", 31000000), (2, "示例营业部", 6000000)]]
    adapter = Mock()
    adapter.query.side_effect = lambda name, **kw: {"longhubang_stock": stocks, "longhubang_seat": seats}.get(name, [])
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: True)
    monkeypatch.setattr(intel_sources, "get_meoz_adapter", lambda _: adapter)
    monkeypatch.setattr(sync, "_load_hotmoney_seat_dict", lambda _: [])
    monkeypatch.setattr(sync, "get_recent_real_trade_dates", lambda **_: [DAY])
    assert sync.backfill_lhb_seat_history(db, Settings())["saved_seats"] == 2
    assert _build_offline_panoramic(db, DAY)["capital_camps"]["camps"][0]["net_yi"] == .31
    for summaries, rows in ((stocks, seats), ([], []), (stocks, []), ([], seats)):
        sections = briefing_sections(
            db, DAY, mainlines=[], mem_map={}, dir_map={}, snap_by_sym={}, sealed={}, stage_key="ice",
            space_dragons=[], broken_board_watch=[], broken_boards=[], limit_downs_and_nukes=[],
            deep_retrace_traps=[], lhb_stocks=summaries, lhb_seats=rows,
        )
        assert sections["capital_camps"]["camps"][0]["net_yi"] == .31
    seats.extend([dict(seats[0], reason=reason, seat_idx=3) for reason in ("换手", "涨幅")])
    _, parsed = intel_sources.MeoZIntelFetcher(Settings()).fetch_lhb_bundle(DAY)
    assert [r["seat_idx"] for r in parsed if r["seat_name"] == "机构专用"] == [1, 3]


@pytest.mark.parametrize(("side", "buy", "sell"), [("BUY", .31, 0), ("SELL", 0, .31)])
def test_legacy_blocks_and_summary_ceiling_preserve_independent_ranks(db, side, buy, sell):
    summary(db)
    for i in (1, 3):
        seat(db, buy=buy, sell=sell, side=side, idx=i)
        seat(db, "普通营业部", buy=.06, sell=.06, side=side, idx=i + 1)
    assert len(local_lhb(db, DAY)[1]) == 2
    db.execute("DELETE FROM intel_lhb_seats WHERE seat_name='普通营业部'")
    db.execute("UPDATE intel_lhb_summary SET buy_yi=.31, sell_yi=.31")
    assert len(local_lhb(db, DAY)[1]) == 1
    db.execute("UPDATE intel_lhb_summary SET buy_yi=.88, sell_yi=.88")
    seat(db, buy=.26 if buy else 0, sell=.26 if sell else 0, side=side, idx=4)
    assert len(local_lhb(db, DAY)[1]) == 3
    assert db.fetch_scalar("SELECT count(*) FROM intel_lhb_seats") == 3


def active_rows(db):
    # Test activation independently. Retired strategies no longer supply B.
    version = service.review_metadata(db, DAY).versions.get("mainline_leader_dip")
    return db.fetchall_dicts("SELECT symbol FROM strategy_daily_picks WHERE trade_date=? AND version_id=?", [DAY,version])


def test_version_activation_cutoff_and_unavailable_metadata(db, monkeypatch):
    strategy(db, SYM, 10)
    strategy(db, "600002.SH", 99)
    for table in ("strategy_daily_picks", "strategy_pick_outcomes"):
        db.execute(f"UPDATE {table} SET version_id='v2' WHERE symbol='600002.SH'")
    db.execute("""INSERT INTO strategy_versions
        (version_id,strategy_id,strategy_name,version_tag,parent_version_id,status,params_json,summary_json,created_at)
        VALUES ('v2','mainline_leader_dip','样本','shadow-test','day','SHADOW','{}','{}','2026-12-02')""")

    def picks():
        assert not _build_offline_panoramic(db, DAY)["focus_watchlist"]["tier_b"]
        return [r["symbol"] for r in active_rows(db)]

    assert picks() == [SYM]
    db.execute("UPDATE strategy_versions SET status='ARCHIVED'")
    assert picks() == [SYM]
    db.execute("UPDATE strategy_versions SET status='ACTIVE', promoted_at='2026-12-15' WHERE version_id='v2'")
    assert picks() == [SYM]
    db.execute("UPDATE strategy_versions SET promoted_at='2026-12-14 16:00:00' WHERE version_id='v2'")
    assert picks() == [SYM]  # UTC midnight boundary in Shanghai
    db.execute("UPDATE strategy_versions SET promoted_at='2026-12-14 15:59:59' WHERE version_id='v2'")
    assert picks() == ["600002.SH"]
    read = db.fetchall_dicts

    def fail(sql, params=None):
        if "strategy_versions" in sql:
            raise RuntimeError("unavailable")
        return read(sql, params)

    monkeypatch.setattr(db, "fetchall_dicts", fail)
    assert picks() == []


def test_remote_dictionary_cannot_override_archive_or_resurrect_disabled_alias(db, monkeypatch):
    from app.domains.review.seat_registry import normalize_seat_pattern
    from app.infra.snapshot_cache import clear_snapshot_caches

    branch = "星辰测试路营业部"
    summary(db)
    seat(db, "机构专用", .39)
    seat(db, branch, .41, idx=2)
    key = normalize_seat_pattern(branch)
    db.execute("""INSERT INTO lhb_seat_aliases
        (alias_id,seat_pattern,normalized_pattern,trader_name,created_at,updated_at)
        VALUES ('x',?,?,'新认定','2026-12-15','2026-12-15')""", [branch, key])
    runtime = Mock()
    cached = {}
    runtime.get_json.side_effect = cached.get
    runtime.set_json.side_effect = lambda k, v, **kw: cached.update({k: v})
    monkeypatch.setattr(service, "get_redis_runtime", lambda _: runtime)
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: True)
    monkeypatch.setattr(service, "_query", lambda *a: [{"tradedate": DAY}] if a[2] == "emoindic_daily" else [])
    monkeypatch.setattr(service, "_load_hotmoney_seat_dict", lambda _: [(key, "未标日期", "")])
    monkeypatch.setattr(service, "_fetch_theme_window_10d", lambda **_: {})
    # Simulate independent OLTP writers without changing the OLAP generation.
    monkeypatch.setattr(type(db), "snapshot_version", property(lambda self: "ro:fixed"))

    def read():
        online = service.get_hotmoney_panoramic_review(db, DAY, Settings())
        camps = online["capital_camps"]
        assert camps == _build_offline_panoramic(db, DAY)["capital_camps"]
        return [r["hot_traders"] for r in camps["resonance_locks"]]

    assert read() == []
    db.execute("UPDATE lhb_seat_aliases SET created_at='2026-12-14'")
    assert read() == []  # A mapping edited on the following day cannot explain this trade.
    db.execute("UPDATE lhb_seat_aliases SET updated_at='2026-12-14'")
    assert read() == [["新认定"]]
    db.execute("UPDATE lhb_seat_aliases SET trader_name='更名席位'")
    assert read() == [["更名席位"]]
    db.execute("UPDATE lhb_seat_aliases SET is_active=FALSE")
    assert read() == []
    assert len(cached) == 4
    strategy(db, "600009.SH", 1)
    db.execute("""INSERT INTO strategy_versions
        (version_id,strategy_id,strategy_name,version_tag,status,params_json,summary_json,created_at,promoted_at)
        VALUES ('alt','mainline_leader_dip','样本','v2','SHADOW','{}','{}','2026-12-02',NULL)""")

    def fetch():
        assert not service.get_hotmoney_panoramic_review(db, DAY, Settings())["focus_watchlist"]["tier_b"]
        return active_rows(db)

    assert [r["symbol"] for r in fetch()] == ["600009.SH"]
    db.execute("UPDATE strategy_versions SET status='ARCHIVED' WHERE version_id='day'")
    db.execute("UPDATE strategy_versions SET status='ACTIVE', promoted_at='2026-12-15' WHERE version_id='alt'")
    assert [r["symbol"] for r in fetch()] == ["600009.SH"]
    db.execute("UPDATE strategy_versions SET promoted_at='2026-12-14' WHERE version_id='alt'")
    assert not fetch()
    assert len(cached) == 7
    cached.clear()
    assert read() == []
    clear_snapshot_caches()
    assert read() == []


@pytest.mark.parametrize("group", ["limit_downs_and_nukes", "broken_boards", "deep_retrace_traps"])
def test_risk_thirteen_never_reenters_candidates_or_anchors(db, group):
    for i in range(1, 14):
        symbol = f"6000{i:02}.SH"
        strategy(db, symbol, i)
        if group == "deep_retrace_traps":
            db.execute("""INSERT INTO screener_daily_snapshot
                (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,amount_yi)
                VALUES (?,?,'回落样本',10,11,9,?,10,3,5)""", [DAY, symbol, 9.8 + i * .03])
        else:
            broken = group == "broken_boards"
            db.execute("""INSERT INTO limit_pool_history
                (trade_date,symbol,name,limit_type,is_break,pct_chg,amount_yi)
                VALUES (?,?,'风险样本',?,?,?,10)""",
                [DAY, symbol, "u" if broken else "d", broken, (2 if broken else -10.1) + i * .01])
    tail = "600013.SH"
    summary(db, tail)
    seat(db, symbol=tail, buy=.33)
    seat(db, symbol=tail, buy=.33, day="2026-12-11")
    dated_hot_seat(db, tail)
    data = _build_offline_panoramic(db, DAY)
    focus = data["focus_watchlist"]
    shown = data["noodle_warnings"][group]
    assert len(shown) == 12 and tail not in {r["symbol"] for r in shown}
    assert focus["blocked_symbols"] == [f"6000{i:02}.SH" for i in range(1, 14)]
    assert all(not focus[k] for k in ("tier_a", "tier_b", "tier_c"))
    assert not data["play_script"]["anchors"]


def test_quant_and_solo_warnings_beyond_eight_are_also_blocked(db):
    for i in range(1, 13):
        symbol = f"6000{i:02}.SH"
        summary(db, symbol)
        strategy(db, symbol, i)
        seat(db, "量化专用" if i < 12 else "普通席位", .6 - .03*i, symbol=symbol)
    data = _build_offline_panoramic(db, DAY)
    assert len(data["capital_camps"]["capital_traps"]) == 8
    assert len(data["focus_watchlist"]["blocked_symbols"]) == 12
    assert not data["focus_watchlist"]["tier_b"]


def test_seventh_fake_is_still_blocked_in_highlights_and_script(db):
    for i in range(1, 8):
        sym = f"60000{i}.SH"
        summary(db, sym)
        seat(db, buy=1 - .08*i, sell=.82 - .08*i, symbol=sym)
    tail = "600007.SH"
    seat(db, buy=.33, idx=2, symbol=tail)
    from tests.test_s66d_r2_lhb import complete_archive
    seat(db, buy=.33, day="2026-12-11", symbol=tail)
    complete_archive(db, tail, recent_sessions(DAY, 3))
    data = _build_offline_panoramic(db, DAY)
    pool = data["focus_watchlist"]
    assert tail not in {r["symbol"] for r in pool["avoid_zone"]}
    assert pool["blocked_symbols"] == [f"60000{i}.SH" for i in range(1, 8)]
    assert data["capital_camps"]["multi_day_accumulations"][0]["symbol"] == tail
    assert not data["play_script"]["anchors"]
