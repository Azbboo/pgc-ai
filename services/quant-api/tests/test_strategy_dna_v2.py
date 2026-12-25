"""Causal selection, configuration, intraday isolation and built-in version upgrades."""

import hashlib
import json
import math
import re
from copy import deepcopy
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.strategy import live_intraday_service as live
from app.domains.strategy.intraday_projection import ashare_volume_pace_fraction, project_intraday_bars
from app.domains.strategy.repository import ensure_default_strategy_versions
from app.engines.call_auction import (
    eval_r03_leader_relay_auction,
    eval_r08_weak_to_strong_auction,
    eval_r09_anti_nuke_auction,
)
from app.engines.strategy_arena import (
    BUILTIN_UPGRADES,
    LEGACY_V1_PARAMS,
    STRATEGY_BY_ID,
    MarketHistoryBundle,
    evaluate_strategy_on_date,
    get_exit_profile,
    get_strategy_guide,
)
from app.engines.strategy_arena.auction_context import benchmark_regime
from app.engines.strategy_arena.mutation_space import PARAM_KNOBS_BY_STRATEGY
from app.engines.strategy_arena.stock_dna import (
    compute_stock_dna,
    is_bar_broken_board,
    is_bar_sealed_limit_up,
    is_bar_touched_limit_up,
    limit_up_threshold,
)
from app.engines.strategy_arena.upgrades import LEGACY_V2_PARAMS
from app.storage.duckdb_client import DuckDBClient

SYM = "600001.SH"
DAYS = [(date(2026, 10, 1) + timedelta(days=i)).isoformat() for i in range(50)]
TD, PREV, BEFORE = DAYS[-1], DAYS[-2], DAYS[-3]
AUCTIONS = ("r08_weak_to_strong", "r03_leader_relay", "r09_anti_nuke")
DAILY = (
    "vol_breakout", "mainline_leader_dip", "weak_to_strong", "first_board_pullback",
    "sector_resonance_trend", "inst_vcp_breakout", "trend_core_dip_v2", "consumer_dividend_rotation",
)
SEALED = {"limit_type": "u", "limit_times": 1, "is_break": False}
DUMP = {"tick_count": 3, "tail_pattern": "SEVERE_DUMP", "tail_60s_chg": -2}
BANNED = re.compile(r"DNA|scumbag|DuckDB|Redis|API|JSON|MeoZ|VBP|VWAP|SOP|EMA|ATR|OOS|\bIS\b|VCP", re.I)


def market(sid="", *, members=None):
    bars = {
        day: dict(symbol=SYM, name="测试股份", close=10., open=10., prev_close=10., trade_date=day,
                  high=10.14, low=9.86, vol=100, amount_yi=10., pct_chg=0.)
        for day in DAYS
    }
    b = MarketHistoryBundle(
        DAYS[:], {d: i for i, d in enumerate(DAYS)}, {d: [bar] for d, bar in bars.items()},
        {SYM: bars}, {}, {SYM: "银行"}, {}, {}, {}, emotion_by_date={d: {"emotion_stage": "start"} for d in (PREV, TD)},
        valuation_by_date={TD: {SYM: {"circ_mv_yi": 200}}}, symbol_themes_by_date={PREV: members or {}},
        capital_flow_by_date={TD: {SYM: {"main_net_yi": 0.6}}},
    )
    bars[TD].update(open=10.02, high=10.42, low=9.99, close=10.4, vol=160, pct_chg=4.)
    b.symbol_sectors_by_date[TD] = {SYM: [{"level": "SUPER", "sector_code": "SUPER_FIN_PROP"}]}
    b.sector_universe_by_date[TD] = {"SUPER:SUPER_FIN_PROP": {"lifecycle_stage": "EMERGING"}}
    if sid == "inst_vcp_breakout":
        for day in DAYS[-6:-1]:
            bars[day].update(high=10.05, low=9.95)
    if sid == "mainline_leader_dip":
        bars[TD].update(vol=90, high=10.24, close=10.2, pct_chg=2.)
    if sid == "trend_core_dip_v2":
        bars[TD].update(vol=90, high=10.26, close=10.24, pct_chg=2.4)
    if sid == "weak_to_strong":
        bars[PREV].update(high=11.)
        for day in DAYS[-10:-8]:
            b.limits_by_date[day] = {SYM: SEALED}
    if sid == "first_board_pullback":
        bars[BEFORE].update(high=10.5, close=10.5, vol=320)
        b.limits_by_date[BEFORE] = {SYM: SEALED}
        bars[TD].update(pct_chg=-1., prev_close=10.5)
    if sid == "consumer_dividend_rotation":
        bars[TD].update(vol=110)
        b.bars_by_date[TD].extend([dict(symbol=s, close=10., pct_chg=-1.) for s in ("甲", "乙")])
    if sid in AUCTIONS or sid == "auction_hunter":
        chg = -3 if sid == "r09_anti_nuke" else 3
        b.auction_by_date[TD] = {SYM: dict(
            symbol=SYM, name="测试股份", auc_pct_chg=chg, auc_amt=1.5e8, auc_vol=14563100, auc_vol_ratio=3,
            auc_to_pre_vol_pct=5., open_bid_pct=0.5, m_price=10 + chg / 10,
        )}
        if sid == "r03_leader_relay":
            for bar in bars.values():
                bar.update(high=10.23, low=9.8)
            b.limits_by_date[PREV] = {SYM: {**SEALED, "limit_times": 3}}
        elif sid == "r08_weak_to_strong":
            bars[PREV].update(high=11.)
        elif sid == "r09_anti_nuke":
            b.limits_by_date[BEFORE] = {SYM: SEALED}
    return b


def picks(b, sid, **params):
    return evaluate_strategy_on_date(b, sid, {**STRATEGY_BY_ID[sid]["default_params"], **params}, TD)


@pytest.mark.parametrize("symbol,threshold", [
    ("600001.SH", 9.5), ("300001.SZ", 19.5), ("301001.SZ", 19.5), ("688001.SH", 19.5),
    ("689001.SH", 19.5), ("830001.BJ", 29.5), ("430001.BJ", 29.5), ("920001.BJ", 29.5),
])
def test_limit_boundaries(symbol, threshold):
    assert limit_up_threshold(symbol) == threshold
    bar = dict(prev_close=100., high=100 + threshold - .2, close=100.)
    assert is_bar_touched_limit_up(symbol, bar) and is_bar_broken_board(symbol, bar)
    assert is_bar_sealed_limit_up(symbol, bar, SEALED)
    assert is_bar_broken_board(symbol, {}, {**SEALED, "is_break": True})
    bar.update(high=100 + threshold, close=100 + threshold)
    assert is_bar_sealed_limit_up(symbol, bar) and not is_bar_broken_board(symbol, bar)
    assert not is_bar_touched_limit_up(symbol, dict(prev_close=0, high=100))


def test_exact_metrics_strict_window_and_follow_pair_censoring():
    b = market()
    history = b.bars_by_sym[SYM]
    history[DAYS[-7]].update(close=11, high=11, pct_chg=10)
    history[DAYS[-6]].update(high=11, close=10, pct_chg=0)
    history[DAYS[-5]].update(open=9.7, high=9.7, low=9.3, close=9.4, pct_chg=-6)
    history[DAYS[-4]].update(high=10.55, close=10.5, pct_chg=5)
    history[DAYS[-3]].update(close=10.1, pct_chg=1)
    history[PREV].update(high=10.4, close=10.4, pct_chg=4)
    b.limits_by_date[DAYS[-35]] = {SYM: SEALED}
    expected_amp = (14 * 2.84 + 2 * 11.56 + 4.30 + 7.00 + 2.84 + 5.48) / 20

    class OnlyPrior(dict):
        def get(self, key, *args):
            assert DAYS[-41] <= key < TD
            return super().get(key, *args)

    b.bars_by_sym[SYM] = OnlyPrior(history)
    b.limits_by_date = OnlyPrior(b.limits_by_date)
    dna = compute_stock_dna(b, SYM, len(DAYS) - 1)
    assert dna["depth"] == 40 and dna["zt_cnt_20d"] == 1 and dna["zt_cnt_40d"] == 2
    assert dna["broken_cnt_40d"] == 1 and dna["seal_rate_40d"] == pytest.approx(2 / 3)
    assert dna["scumbag_rate_20d"] == .05 and dna["big_yang_20d"] == 2
    assert dna["noodle_cnt_20d"] == 1 and dna["up_follow_cnt"] == 2
    assert dna["up_follow_wr"] == .5 and dna["up_follow_avg"] == .5
    assert dna["avg_amp_20d"] == pytest.approx(expected_amp)
    assert dna["avg_up_cpos_20d"] == pytest.approx((2 + .64 / .69) / 3)
    history[TD].update(pct_chg=-99)
    assert compute_stock_dna(b, SYM, len(DAYS) - 1) == dna


def test_neutral_short_and_invalid_history():
    b = market()
    for day in DAYS[:-5]:
        b.bars_by_sym[SYM][day].update(prev_close=0., close=float("nan"))
    for idx in (0, 1, 49):
        dna = compute_stock_dna(b, SYM, idx)
        assert dna["depth"] < 5 and dna["dna_score"] == 50 and dna["dna_tag"] == "样本观察中"
        json.dumps(dna, allow_nan=False)
    assert compute_stock_dna(b, "缺失", 49)["depth"] == 0


@pytest.mark.parametrize("sid", DAILY + AUCTIONS)
def test_positive_and_stock_history_traps(sid):
    b = market(sid)
    pick, = picks(b, sid)
    facts = pick["factors"]
    assert 5 <= facts["dna_score"] <= 98 and facts["dna_tag"] in pick["reason_brief"]
    assert facts["scumbag_rate_20d"] <= .2 and not BANNED.search(pick["reason_brief"] + pick["signal_tag"])
    json.dumps(pick, allow_nan=False)
    if sid in DAILY:
        assert facts["mf_ratio"] == pytest.approx(.06) and facts["close_pos"] > .8
        assert not picks(b, sid, min_close_pos=.999)
        if "min_mf_ratio" in STRATEGY_BY_ID[sid]["default_params"]:
            assert not picks(b, sid, min_mf_ratio=.07)
            b.capital_flow_by_date[TD] = {"其他": {"main_net_yi": .5}}
            assert bool(picks(b, sid)) == (STRATEGY_BY_ID[sid]["default_params"]["min_mf_ratio"] <= 0)
            b.capital_flow_by_date.clear()
            assert picks(b, sid)
    else:
        assert not picks(b, sid, min_pv_pct=5.1)
        b.auction_by_date[TD][SYM]["open_bid_pct"] = -.5
        assert not picks(b, sid)
        b.auction_by_date[TD][SYM]["open_bid_pct"] = .5
    if sid == "r03_leader_relay":
        for bar in b.bars_by_sym[SYM].values():
            bar.update(high=10.05, low=9.95)
    else:
        for day in DAYS[-20:-14]:
            b.bars_by_sym[SYM][day].update(high=10.42)
    assert not picks(b, sid)


@pytest.mark.parametrize("sid", ("mainline_leader_dip", "vol_breakout", "inst_vcp_breakout"))
def test_two_failed_rallies_block_institutional_entries(sid):
    b = market(sid)
    for day in DAYS[-19:-15:2]:
        b.bars_by_sym[SYM][day].update(high=10.3, close=10.3, pct_chg=3)
        b.bars_by_sym[SYM][DAYS[DAYS.index(day) + 1]].update(pct_chg=-.5)
    assert not picks(b, sid)
    assert picks(b, sid, min_follow_cnt=3)


@pytest.mark.parametrize("sid", AUCTIONS)
def test_auction_hard_block_and_causal_ranking(sid):
    b = market(sid)
    clean, = picks(b, sid)
    auc = b.auction_by_date[TD][SYM]
    assert clean["factors"]["close_price"] == b.bars_by_sym[SYM][TD]["close"] != clean["price"]
    assert (clean["price"], clean["amount_yi"], clean["pct_chg"]) == (auc["m_price"], auc["auc_amt"] / 1e8, auc["auc_pct_chg"])
    b.bars_by_sym[SYM][TD].update(close=999, high=999, amount_yi=0, pct_chg=999, vol=0)
    b.capital_flow_by_date.clear()
    assert picks(b, sid) == [{**clean, "factors": {**clean["factors"], "close_price": 999.}}]
    b.auction_tick_features_by_date[TD] = {SYM: DUMP}
    hit, = picks(b, sid)
    assert hit["factors"]["tail_hard_block"] == (sid != "r09_anti_nuke")
    assert hit["score"] == pytest.approx(clean["score"] - (0 if sid == "r09_anti_nuke" else 18))
    if sid == "r09_anti_nuke":
        assert hit["factors"]["prev_was_duanban"] and not hit["factors"]["prev_is_broken"]
        b.emotion_by_date[PREV]["index_regime"] = "BEAR"
        assert not picks(b, sid)


def test_sector_alternatives_and_regime_cutoff():
    sid = "r08_weak_to_strong"
    b = market(sid)
    assert picks(b, sid)[0]["factors"]["prev_is_broken"]
    b.symbol_themes_by_date[PREV] = {"同行": [("银行", "银行")]}
    assert not picks(b, sid)
    b.industry_map.update({"同行": "银行", "同业": "银行"})
    b.limits_by_date[PREV] = {"同行": SEALED, "同业": SEALED}
    assert picks(b, sid)
    assert not picks(b, sid, min_prev_sector_zt=3)
    b = market("r09_anti_nuke")
    b.emotion_by_date[PREV].update(index_regime="UNKNOWN", emotion_stage="ice")
    for i, day in enumerate(DAYS):
        b.benchmark_by_date[day] = {"000300.SH": {"close": 100 - i if day != TD else 1000}}
    assert benchmark_regime(b, 49) == ("BEAR", False)
    assert not picks(b, "r09_anti_nuke")
    b.benchmark_by_date[PREV]["000300.SH"]["close"] = 120
    assert picks(b, "r09_anti_nuke")

    sid, b = "sector_resonance_trend", market()
    b.sector_universe_by_date[TD].clear()
    b.bars_by_date[TD].extend(dict(symbol=s, close=10., pct_chg=1.8) for s in ("甲", "乙"))
    hit, = picks(b, sid)
    assert hit["signal_tag"] == "量价走强 · 板块待核" and "板块待核，当日跑赢市场中位数" in hit["reason_brief"]
    assert not picks(b, sid, min_market_excess_pct=2.21)
    b.sector_universe_by_date[TD]["SUPER:SUPER_FIN_PROP"] = {"lifecycle_stage": "CROWDED", "resonance_score": 90}
    assert not picks(b, sid)


@pytest.mark.parametrize("sector", ["SUPER_DIVIDEND_UTIL", "SUPER_FIN_PROP", "SUPER_CONSUMER"])
def test_defensive_rotation_weak_market_only(sector):
    sid = "consumer_dividend_rotation"
    b = market(sid)
    b.symbol_sectors_by_date[TD][SYM][0].update(sector_code=sector)
    row = b.sector_universe_by_date[TD][f"SUPER:{sector}"] = {"lifecycle_stage": "NEUTRAL"}
    assert picks(b, sid)
    row.update(lifecycle_stage="CROWDED")
    assert not picks(b, sid)
    row.update(lifecycle_stage="NEUTRAL")
    for bar in b.bars_by_date[TD][1:]:
        bar["pct_chg"] = .31
    assert not picks(b, sid)
    assert picks(b, sid, max_market_med_pct=.31)
    b.bars_by_date[TD] = b.bars_by_date[TD][:1]
    assert not picks(b, sid)
    assert not picks(b, sid, max_market_med_pct=5)  # no excess return


def test_original_rules_and_scores_are_unchanged():
    # Golden defaults and scores from dcdf46d.
    original = {
        "first_board": ("e89bba2bd4d36fdc", 98.), "auction_hunter": ("319b793a6eb20b06", 94.),
        "broken_board_rebound": ("8ebcfd97d088f027", 97.), "hotmoney_resonance": ("fec6dfb3da80a78e", 90.),
    }
    for sid, (digest, score) in original.items():
        b = market(sid)
        b.capital_flow_by_date.clear()
        b.symbol_sectors_by_date.clear()
        if sid == "first_board":
            b.industry_map["同行"] = "银行"
            b.limits_by_date[TD] = {SYM: {**SEALED, "name": "测试股份", "amount_yi": 10., "fd_amount_yi": 2.,
                                         "first_time": "09:45", "open_times": 0}, "同行": {**SEALED, "limit_times": 2}}
        elif sid == "hotmoney_resonance":
            b.lhb_by_date[PREV] = {SYM: {"seat_profile": "机构", "net_yi": 1}}
        elif sid == "broken_board_rebound":
            b.limits_by_date[BEFORE] = {SYM: {**SEALED, "limit_times": 2}}
            b.bars_by_sym[SYM][TD].update(open=10.2)
        params = LEGACY_V2_PARAMS.get(sid, LEGACY_V1_PARAMS[sid])
        raw = json.dumps(params, sort_keys=True).encode()
        assert hashlib.sha256(raw).hexdigest()[:16] == digest
        pick, = evaluate_strategy_on_date(b, sid, params, TD)
        assert pick["score"] == score and "dna_tag" not in pick["factors"]
        assert not BANNED.search(pick["reason_brief"] + pick["signal_tag"])
        observed = b.bars_by_sym[SYM][TD]
        projected, _ = project_intraday_bars({SYM: observed}, datetime(2026, 12, 4, 10))
        b.bars_by_sym[SYM][TD] = projected[SYM]
        b.bars_by_date[TD] = [projected[SYM]]
        assert evaluate_strategy_on_date(b, sid, params, TD) == [pick]


@pytest.mark.parametrize("time,pace", [
    ("09:29", 1.), ("09:30", .25), ("09:45", .25), ("10:00", .28), ("10:30", .42),
    ("11:00", .52), ("11:30", .60), ("12:23", .60), ("13:00", .60), ("13:30", .69),
    ("14:00", .78), ("14:30", .88), ("14:59", .996), ("15:00", 1.), ("15:15", 1.),
])
def test_volume_curve_and_raw_fields(time, pace):
    now = datetime.fromisoformat(f"2026-12-04T{time}")
    assert ashare_volume_pace_fraction(now) == pytest.approx(pace)
    raw = {SYM: {"vol": 100, "amount_yi": 5}}
    adjusted, fraction = project_intraday_bars(raw, now)
    assert raw == {SYM: {"vol": 100, "amount_yi": 5}}
    if pace >= .995:
        assert adjusted == raw
    else:
        assert adjusted is not raw and adjusted[SYM] is not raw[SYM]
        assert adjusted[SYM]["vol"] == pytest.approx(100 / pace)
        assert adjusted[SYM]["amount_yi"] == round(5 / fraction, 2)
        assert adjusted[SYM]["raw_vol"] == 100 and adjusted[SYM]["raw_amount_yi"] == 5
        assert adjusted[SYM]["pace_fraction"] == round(pace, 3)
        assert project_intraday_bars(adjusted, now)[0] == adjusted


def test_overlay_copies_on_write_and_keeps_limit_pool_raw(monkeypatch):
    b = market()
    today = "2026-12-04"
    names = ("valuation_by_date", "sector_universe_by_date", "symbol_sectors_by_date")
    for key in names:
        getattr(b, key).update({"2026-12-03": {}, "2026-12-05": {"未来": {}}})
    snapshot = deepcopy(b)
    raw = {SYM: {**b.bars_by_sym[SYM][TD], "trade_date": today}}
    limits = {SYM: {**SEALED, "amount_yi": 2, "fd_amount_yi": .1}}
    monkeypatch.setattr(live, "_fetch_live_limit_pool_cached", lambda *a, **k: {"limits": limits})
    monkeypatch.setattr(live, "_fetch_live_daily_cached", lambda *a, **k: raw)
    eff, status, _ = live.overlay_live_intraday_data(
        b, settings=SimpleNamespace(has_meoz_api_key=lambda: True), now_cn=datetime(2026, 12, 4, 10),
    )
    assert b == snapshot and raw[SYM]["vol"] == 160
    assert status["volume_projected"] and status["volume_pace_fraction"] == .28
    assert eff.bars_by_sym[SYM][today]["vol"] == pytest.approx(160 / .28)
    assert eff.limits_by_date[today] == limits and limits[SYM]["amount_yi"] == 2 and limits[SYM]["fd_amount_yi"] == .1
    for key in names:
        assert getattr(eff, key) is not getattr(b, key)
        assert getattr(eff, key)[today] is getattr(b, key)[TD]


@pytest.mark.parametrize("old", ["v1.1-a1db", "v2.0"])
@pytest.mark.parametrize("sid", ["trend_core_dip_v2", "first_board", "consumer_dividend_rotation"])
def test_promote_baseline_once_then_respect_manual_rollback(old, sid):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        assert set(BUILTIN_UPGRADES) == set(LEGACY_V1_PARAMS) == set(DAILY + AUCTIONS) | {"first_board", "broken_board_rebound", "auction_hunter", "hotmoney_resonance"}
        for key, tag in ((sid, old), ("vol_breakout", "v1.0")):
            db.execute(
                """INSERT INTO strategy_versions
                (version_id,strategy_id,strategy_name,version_tag,status,params_json,summary_json,created_at)
                VALUES (?,?,?,?,'ACTIVE','{}','{}',CURRENT_TIMESTAMP)""", [f"{key}@{tag}", key, "测试", tag],
            )
        initial = ensure_default_strategy_versions(db)
        active = {v["strategy_id"]: v["version_id"] for v in initial if v["status"] == "ACTIVE"}
        assert active[sid] == f"{sid}@" + BUILTIN_UPGRADES[sid]["version_tag"]
        for key in DAILY + AUCTIONS:
            if STRATEGY_BY_ID[key]["is_retired"]:
                assert key not in active
                continue
            assert active[key] == f"{key}@" + BUILTIN_UPGRADES[key]["version_tag"]
        db.execute("UPDATE strategy_versions SET status='ARCHIVED' WHERE strategy_id=?", [sid])
        db.execute("UPDATE strategy_versions SET status='ACTIVE' WHERE version_id=?", [f"{sid}@{old}"])
        again = ensure_default_strategy_versions(db)
        assert len(again) == len(initial)
        assert [v["version_id"] for v in again if v["strategy_id"] == sid and v["status"] == "ACTIVE"] == [f"{sid}@{old}"]
    finally:
        db.close()


def test_metadata_guides_knobs_and_exit_levels():
    demoted = {sid for sid, spec in STRATEGY_BY_ID.items() if spec.get("is_observation_demoted")}
    assert demoted == {
        "weak_to_strong", "first_board_pullback", "r09_anti_nuke", "chan_structure_buy", "breakout_pullback_vcp",
        "mainline_leader_dip", "hotmoney_resonance", "broken_board_rebound",
        "auction_hunter", "r03_leader_relay", "sector_resonance_trend", "inst_vcp_breakout", "vol_breakout",
    }
    for sid, spec in STRATEGY_BY_ID.items():
        p = spec["default_params"]
        for knob in PARAM_KNOBS_BY_STRATEGY[sid]:
            assert knob.default == p[knob.key]
        profile = get_exit_profile(sid)
        guide = get_strategy_guide(sid, p)
        assert (guide["category"] == "observation") == (sid in demoted)
        for text in (spec["tagline"], spec.get("observation_warning", ""), profile.label,
                     BUILTIN_UPGRADES.get(sid, {}).get("change_note", ""), json.dumps(guide, ensure_ascii=False)):
            assert not BANNED.search(text)
        if profile.mode == "split_trail" and sid not in {"chan_structure_buy", "breakout_pullback_vcp"}:
            hit, = picks(market(sid), sid)
            levels = hit["levels"]
            assert levels["stop_price"] == round(hit["price"] * (1 - profile.hard_stop_pct), 2)
            bounds = (.08, .10) if sid == "consumer_dividend_rotation" else (.10, .14)
            assert bounds[0] <= levels["target_price"] / hit["price"] - 1 <= bounds[1]
            assert math.isfinite(levels["rr_ratio"])


@pytest.mark.parametrize("symbol,scale", [(SYM, 1), ("301001.SZ", 2), ("920001.BJ", 3)])
@pytest.mark.parametrize("sid,scorer", list(zip(AUCTIONS, (
    eval_r08_weak_to_strong_auction, eval_r03_leader_relay_auction, eval_r09_anti_nuke_auction,
), strict=True)))
def test_normalized_auction_boundaries_and_bid_gate(symbol, scale, sid, scorer):
    p = LEGACY_V2_PARAMS.get(sid, STRATEGY_BY_ID[sid]["default_params"])
    rebound = sid == "r09_anti_nuke"
    row = dict(symbol=symbol, auc_pct_chg=p["max_norm_auc"] * scale, auc_amt=1.5e7,
               auc_to_pre_vol_pct=p["min_pv_pct"], open_bid_pct=0.)
    prev = dict(prev_boards=3, prev_amount_yi=p["min_prev_amount_yi"], prev_is_broken=sid != "r03_leader_relay",
                prev_pct_chg=-4., ret_10d=0.)
    args = dict(sector_result={}, fd_map={}, prev_ctx={symbol: prev}, valuation_map={},
                emotion_stage="start", params=p)
    if rebound:
        args["index_regime"] = "NEUTRAL"
    assert scorer([row], **args)[0]["norm_auc"] == p["max_norm_auc"]
    assert not scorer([{**row, "auc_pct_chg": row["auc_pct_chg"] + .01}], **args)
    assert not scorer([{**row, "open_bid_pct": -.01 if rebound else -.5}], **args)
    assert not scorer([{**row, "auc_amt": 1.5e7 - 1}], **args)
    assert not scorer([row], **{**args, "emotion_stage": "ebb"})
    assert not scorer([row], **{**args, "valuation_map": {symbol: {"circ_mv_yi": p["min_circ_mv_yi"] - .1}}})
    if not rebound:
        assert not scorer([{**row, "auc_to_pre_vol_pct": p["max_pv_pct"] + .01}], **args)
    else:
        prev["prev_pct_chg"] = -4.01
        assert not scorer([row], **args)
    prev.update(prev_pct_chg=0, ret_10d=p["max_ret_10d"])
    assert not scorer([row], **args)


def test_four_swing_profiles_and_next_close_mapping():
    for strategies, stop, structure, take, trail, drawdown, days in (
        (("first_board_pullback",), .07, False, .065, "ma5", .05, 8),
        (("vol_breakout",), .07, True, .065, "ma5", .05, 8),
        (("mainline_leader_dip", "trend_core_dip_v2"), .075, False, .07, "ma10", .055, 15),
        (("sector_resonance_trend", "inst_vcp_breakout"), .08, True, .075, "ma10", .055, 16),
        (("consumer_dividend_rotation",), .065, False, .06, "ma10", .045, 15),
    ):
        for sid in strategies:
            p = get_exit_profile(sid)
            assert (p.mode, p.hard_stop_pct, p.use_close_struct_stop, p.tp1_pct, p.tp1_fraction,
                    p.trail_ma, p.trail_dd_pct, p.max_hold) == (
                        "split_trail", stop, structure, take, .50, trail, drawdown, days,
                    )
    for sid in (*AUCTIONS, "weak_to_strong", "first_board", "auction_hunter", "broken_board_rebound",
                "hotmoney_resonance"):
        assert get_exit_profile(sid).mode == "t1_close"


def test_single_scan_memo_is_shared_temporarily_and_respects_changed_history(monkeypatch):
    from unittest.mock import Mock

    from app.engines.strategy_arena import stock_dna
    from app.engines.strategy_arena.registry import ranked_scan

    b = market()
    calculate = Mock(wraps=compute_stock_dna)
    monkeypatch.setattr(stock_dna, "compute_stock_dna", calculate)
    ids = {"sector_resonance_trend", "vol_breakout"}
    first = ranked_scan(b, TD, {sid: {} for sid in ids}, {}, display=True)
    assert all(first.values()) and calculate.call_count == 1
    assert b.scan_dna_cache is None
    for day in DAYS[-20:-15]:
        b.bars_by_sym[SYM][day].update(high=10.45)
    second = ranked_scan(b, TD, {sid: {} for sid in ids}, {}, display=True)
    assert not any(second.values()) and calculate.call_count == 2
    assert b.scan_dna_cache is None


def test_tail_veto_cannot_reenter_through_resonance():
    from app.domains.strategy.opportunities import opportunities, resonance

    sid, other = AUCTIONS[0], "vol_breakout"
    b = market(sid)
    b.auction_tick_features_by_date[TD] = {SYM: DUMP}
    scans = {sid: picks(b, sid), other: picks(market(), other)}
    meta = [dict(strategy_id=k, name=k, short_name=k, stage_blocked=False, is_observation_demoted=False,
                 tracking={"guard": {"level": "normal", "weight": 1.}}) for k in scans]
    assert not resonance(scans, meta, "start")[0]
    assert opportunities(scans, meta, "start")[0]["source_strategy"] == other
    blocked, = opportunities({sid: scans[sid]}, meta, "start")
    assert blocked["selection_blocked"] and blocked["core_paused"]
    assert "砸盘" in blocked["protection"]
