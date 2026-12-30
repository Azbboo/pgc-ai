"""Point-in-time qualification, complete risk scans and finite global assignment."""

import copy
import json
from itertools import permutations
from math import inf, nan

import pytest

from app.domains.cross_market import candidates as cross
from app.domains.cross_market import latent_selector, service, subtheme_pulse
from app.domains.market.sessions import recent_sessions
from app.domains.review.panoramic import clean_mainlines as clean
from app.domains.review.panoramic import focus_qualification as q
from app.domains.review.panoramic.focus_ai_ranker import allocate, candidates
from app.domains.review.panoramic.ladder_and_noodles import _dissect_theme_roles
from app.domains.review.panoramic.offline_fallback import _build_offline_panoramic
from tests.test_review_briefing_camps import DAY, SYM, strategy
from tests.test_review_briefing_camps import db as db

CODE = "SUB:ROBOTICS"
PULSE = dict(
    subtheme_code=CODE,
    stage="CROWDED",
    rs_1d_pct=1.2,
    red_ratio_pct=65,
    avg_pct=2,
    zt_cnt=2,
    mf_net_yi=0,
    vol_ratio_5d=1.2,
    rs_20d_pct=18,
    rs_5d_pct=8,
    rank_delta_3d=4,
    catalyst_cnt_72h=1,
    strategy_cluster_cnt=1,
    us_etf_ret_1d=4,
    us_etf_ret_5d=4,
)


@pytest.mark.parametrize(
    "overrides,allowed",
    [
        ({}, True),
        ({"vol_ratio_5d": 2.4}, False),
        ({"vol_ratio_5d": 2.4, "red_ratio_pct": 75}, True),
        ({"avg_pct": 0.99, "vol_ratio_5d": 1.5}, False),
        ({"avg_pct": 1.49, "vol_ratio_5d": 1.8}, False),
        ({"avg_pct": 1.5, "vol_ratio_5d": 1.8}, True),
        ({"mf_net_yi": -0.01}, False),
        ({"mf_net_yi": None}, True),
        ({"mf_net_yi": None, "red_ratio_pct": 64.99}, False),
        ({"vol_ratio_5d": None}, False),
        ({"vol_ratio_5d": nan}, False),
        ({"mf_net_yi": inf}, False),
        ({"rs_1d_pct": 1.19}, False),
        ({"avg_pct": 1.9, "zt_cnt": 1}, False),
        ({"red_ratio_pct": 59.99}, False),
    ],
)
def test_continuation(overrides, allowed):
    pulse = {**PULSE, **overrides}
    for key in ("dt_count", "dt_cnt"):
        assert clean.continuation(pulse, "ferment", {key: 34}, "NEUTRAL") == allowed
        assert not clean.continuation(pulse, "start", {key: 35}, "BULL")
        assert not clean.continuation(pulse, "start", {key: None}, "BULL")
        assert not clean.continuation(pulse, "start", {key: 3}, "BEAR")
        for blocked in ("ice", "ebb", "unknown", ""):
            assert not clean.continuation(pulse, blocked, {key: 3}, "BULL")


def test_membership_dedup_big_library_exclusion_and_two_pass(db, monkeypatch):
    big = [dict(theme_code="KPLLIB:84", symbol=f"600{i:03d}.SH", source="kpl_lib") for i in range(251)]
    narrow = [dict(sector_code="880675", symbol=f"601{i:03d}.SH") for i in range(10)]
    active = {r["symbol"] for r in narrow} | {SYM, "600002.SH"}
    pulse = copy.deepcopy(PULSE)

    def inputs():
        return (
            subtheme_pulse.classify(pulse),
            latent_selector.select_latent(db, DAY, [pulse], {CODE: active}),
            service.arena_clusters(db, DAY, pulses=[pulse]),
        )

    before = inputs()
    responses = iter([big + [big[0]], narrow, []])
    monkeypatch.setattr(clean, "rows", lambda *args: next(responses))
    members, _, counts, _ = clean.membership(
        db, DAY, active, {"880675": {"sector_name": "机器人减速器", "member_count": 10}}
    )
    assert counts[CODE] == 251 and SYM not in members[CODE] and "601000.SH" in members[CODE]
    args = clean.nomination(members, [pulse], "start", dict(dt_count=1), "BULL")
    chosen = {"600002.SH": dict(symbol="600002.SH", pct_chg=3)}

    def add(sym, *tags, **fields):
        chosen.setdefault(sym, dict(symbol=sym, pct_chg=3)).update(fields)

    monkeypatch.setattr(cross, "resolve_pulses", lambda *a, **k: ([pulse], []))
    cross.add_subtheme_candidates(
        db,
        DAY,
        [],
        chosen,
        add,
        [dict(sym=s, pct_chg=3, amount_yi=2) for s in [SYM, "601000.SH", "600002.SH"]],
        pools={CODE: active},
        pulses=[pulse],
        **args,
    )
    assert SYM not in chosen and "subtheme_codes" not in chosen["600002.SH"]
    assert chosen["601000.SH"]["subtheme_codes"] == [CODE] and not chosen["601000.SH"].get("us_confirmation")
    assert inputs() == before and pulse == PULSE and before[0][0] == "CROWDED"


def test_unique_anchor_and_no_fake_history():
    sym = clean.BY_CODE[CODE].anchors[0]
    from app.utils.market_symbols import normalize_symbol

    sym = normalize_symbol(sym)
    pools = {"other": [sym], CODE: [sym]}
    assert clean.owner_map([dict(theme_symbol=c) for c in pools], pools, {}) == {sym: CODE}
    assert clean.history_stats({DAY: dict(avg_pct=9)}, [DAY])["cum_5d_pct"] is None
    for changes in (dict(trend_pos="下降通道"), dict(tier_tag="超跌反抽"), dict(pct_chg=0, zt_count=1)):
        assert not clean.eligible_line(dict(trend_pos="", tier_tag="", pct_chg=3, zt_count=3) | changes)


def test_pair_index_alignment_and_quotas():
    up = list(range(1, 26))
    down = up[::-1]
    for a, b, expected in [
        (up, up, "BULL"),
        (down, down, "BEAR"),
        (down, up, "NEUTRAL"),
        (up, up[:-1], "UNKNOWN"),
        (up, up[:-1] + [nan], "UNKNOWN"),
        (up, [None] + up[1:], "UNKNOWN"),
    ]:
        assert q.regime(dict(zip(q.INDEXES, [a, b], strict=True))) == expected
    for stage, index, cap in [
        ("unknown", "BULL", (0, 0, 0)),
        ("ice", "BULL", (2, 3, 0)),
        ("ebb", "NEUTRAL", (2, 3, 0)),
        ("climax", "BULL", (2, 3, 1)),
        ("start", "UNKNOWN", (2, 3, 0)),
        ("start", "NEUTRAL", (4, 4, 2)),
        ("climax", "BEAR", (2, 3, 0)),
    ]:
        policy = q.quota_policy(stage, index)
        assert tuple(policy[k] for k in "ABC") == cap
        assert bool(candidates({"x": dict(symbol=SYM, name="甲", lanes=["C"])}, policy)) == bool(cap[2])
    assert all(q.quota_policy(s, "BEAR")["C"] == 0 for s in q.STAGES)


def facts(**patch):
    return (
        dict(
            symbol=SYM,
            name="样本",
            role="空间高度",
            mainline_tag="前排",
            tradable=True,
            close=10,
            ma5=10,
            ma20=9,
            ma20_5d_ago=9,
            ret_5d=5,
            turnover_rate=2,
            main_net_yi=0.5,
            amount_yi=20,
            pct_chg=5,
            high=11,
            low=9,
            institutional_days=[-1499, 2500, 2100],
            inst_wan=1500,
            hot_wan=13500,
            raw_total_wan=15000,
            is_sealed_1b=True,
            resonance=True,
            lasa_seat_count=1,
            seats_verified=True,
            opened=True,
            latent={"a": 1},
            trend=dict(grade="A", score=70),
        )
        | patch
    )


GOOD = q.quota_policy("start", "BULL")
WEAK = q.quota_policy("ice", "BULL")


@pytest.mark.parametrize(
    "patch",
    [
        dict(locked=True),
        dict(pct_chg=-2),
        dict(close=9.849),
        dict(lasa_seat_count=2),
        dict(raw_total_wan=14999.99),
        dict(raw_total_wan=None),
        dict(resonance=None),
        dict(is_sealed_1b=None),
        dict(seats_verified=False),
        dict(turnover_rate=25, main_net_yi=-0.6),
        dict(turnover_rate=25, main_net_yi=None),
        dict(turnover_rate=None, main_net_yi=-0.6, amount_yi=None),
        dict(turnover_rate=25, main_net_yi=-0.6, amount_yi=0),
    ],
)
def test_global_a_veto(patch):
    assert q.a_sources(facts(), GOOD) == ["A1", "A2", "A3"]
    assert q.a_sources(facts(**patch), GOOD) == []
    assert q.a_sources(facts(), WEAK) == []
    assert q.a_sources(facts(is_sealed_1b=False), WEAK) == ["A1", "A2", "A3"]


def test_other_limit_rows_do_not_clear_unknown_first_board():
    row = {"symbol": "600001.SH", "close": 11, "prev_close": 10}
    assert q.first_board(row, None, True) is None
    assert q.first_board(row, {"limit_times": 0, "is_break": False}, True) is None
    assert q.first_board(row, {"limit_times": 1}, True) is None
    assert q.first_board(row, {"limit_times": 1, "is_break": False}, True)
    assert q.first_board(row, {"limit_times": 2, "is_break": False}, True) is False
    row["close"] = 10.99
    assert q.first_board(row, None, True) is False
    assert q.first_board(row, None, False) is None
    assert q.first_board({"close": 10}, None, True) is None


def test_risk_and_b_boundaries():
    assert q.qualify(facts(), GOOD) == ["A1", "A2", "A3", "B1", "B2", "B3", "C"]
    assert q.qualify(facts(soft=True), GOOD) == ["C"]
    assert q.qualify(facts(hard=True, soft=True), GOOD) == []
    assert not q.qualify(facts(soft=True), WEAK)
    assert q.distribution_excluded(facts(turnover_rate=None, main_net_yi=0))
    assert q.distribution_excluded(facts(turnover_rate=26, main_net_yi=-0.5999))
    for v in (10, 14, None):
        assert not any(lane.startswith("B") for lane in q.qualify(facts(ret_5d=v), q.quota_policy("climax", "BULL")))
    for v in (7.5, 60, 69.99, nan, inf):
        assert "B3" not in q.qualify(facts(trend=dict(grade="A", score=v)), GOOD)
    for k, v in [
        ("ma20_5d_ago", None),
        ("turnover_rate", 1.99),
        ("amount_yi", 40),
        ("main_net_yi", 0.499),
        ("ret_5d", -2.01),
        ("ret_5d", 18),
        ("pct_chg", 7.01),
        ("pct_chg", -0.01),
    ]:
        assert not q.qualifies_b1(facts(**{k: v}), "start")
    assert q.qualifies_b1(facts(symbol="300001.SZ", pct_chg=11), "start")
    roles = _dissect_theme_roles([facts(symbol="600002.SH", amount_yi=99), facts()], {}, {}, stage="start")
    assert [r["symbol"] for r in roles if r["role"] == "容量中军"] == [SYM]
    assert "C" not in q.qualify(facts(role="炸板警示"), GOOD)


def test_41st_anomaly_and_archive_grade(db):
    for i in range(1, 42):
        strategy(db, f"600{i:03d}.SH", 100 - i)
    sym = "600041.SH"
    db.executemany(
        """INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        VALUES(?,?,'样本',10,11,10,10.8,10,8,10,8)""",
        [(d, sym) for d in recent_sessions(DAY, 10)],
    )
    focus = _build_offline_panoramic(db, DAY)["focus_watchlist"]
    assert sym in focus["hard_blocked_symbols"] and "严重异动预警" in focus["avoid_zone"][0]["tags"]
    version = {q.TREND: "day"}
    db.execute("UPDATE strategy_daily_picks SET strategy_id=?,score=70,grade='A' WHERE symbol=?", [q.TREND, sym])
    assert not q.trend_signals(db, DAY, version)
    for blocked in [True, False]:
        record = {"versions": {q.TREND: dict(version_id="day", stage_blocked=blocked)}, "signals": {q.TREND: [sym]}}
        db.execute(
            "INSERT OR REPLACE INTO strategy_close_archive VALUES (?,'[]','forward-1',?,?)",
            [DAY, json.dumps(record), q.cutoff(DAY)],
        )
        assert bool(q.trend_signals(db, DAY, version)) != blocked
    db.execute("UPDATE strategy_daily_picks SET score=7.5")
    assert not q.trend_signals(db, DAY, version)


def test_r1_finite_fallback_independent_of_iteration():
    policy = q.quota_policy("climax", "BULL")
    pool = candidates(
        {i: facts(symbol=f"60000{i}.SH", lanes=["B1", "C"] if i < 3 else ["C"]) for i in range(1, 4)}, policy
    )

    def vote(i, action, target):
        return dict(symbol=f"60000{i}.SH", ai_verdict=action, requested_tier=target)

    for action, expected in [("PROMOTE", ["B", "B", "C"]), ("KEEP", ["B", "C", "RESERVE"])]:
        decisions = [vote(1, "KEEP", "B"), vote(2, "DEMOTE", "C"), vote(3, action, "C")]
        for shuffled in permutations(pool):
            rows = allocate(shuffled, policy, list(reversed(decisions)))
            assert [r["final_tier"] for r in rows] == expected
            if action == "PROMOTE":
                assert rows[1]["decision_code"] == "TARGET_FULL_FALLBACK"
    assert all(
        r["final_tier"] == "REJECTED" for r in allocate(pool, policy, [vote(i, "REJECT", None) for i in range(1, 4)])
    )
    for wrong in (vote(3, "PROMOTE", "A"), vote(3, "KEEP", "B"), vote(1, "KEEP", "B")):
        with pytest.raises(ValueError):
            allocate(pool, policy, decisions[:2] + [wrong])
    pool[2]["quant_facts"]["soft"] = True
    with pytest.raises(ValueError):
        allocate(pool, policy, decisions[:2] + [vote(3, "PROMOTE", "B")])


def test_two_way_swap_and_ineligible_move():
    pool = candidates(
        {i: facts(symbol=f"60000{i}.SH", lanes=lanes) for i, lanes in [(1, ["A1", "B1"]), (2, ["B1", "A2"])]}, GOOD
    )
    votes = [
        dict(symbol="600001.SH", ai_verdict="DEMOTE", requested_tier="B"),
        dict(symbol="600002.SH", ai_verdict="PROMOTE", requested_tier="A"),
    ]
    assert [r["final_tier"] for r in allocate(pool, GOOD, votes)] == ["B", "A"]
    pool[1]["eligible_tiers"] = ["B"]
    assert allocate(pool, GOOD, votes)[1]["decision_code"] == "TARGET_INELIGIBLE_FALLBACK"


def seed_resealed_leader(db, day):
    db.execute(
        """INSERT INTO market_pulse_daily VALUES
           (?, '12-14', 3100, 1, 1, 1, 10000, 50, 5, 70, 4, 1, 30, 60, '发酵', '[]')""",
        [day],
    )
    db.execute("INSERT INTO market_emotion_daily(trade_date,zt_cnt,up_cnt) VALUES(?,50,3100)", [day])
    db.executemany(
        "INSERT INTO index_benchmark_daily(trade_date,symbol,close) VALUES(?,?,?)",
        [(d, s, 2000 + i) for i, d in enumerate(recent_sessions(day, 25)) for s in q.INDEXES],
    )
    db.execute(
        """INSERT INTO sector_universe_daily
        (trade_date,level,sector_code,sector_name,parent_sector_id,member_count,avg_pct,red_ratio_pct)
        VALUES (?,'CONCEPT','narrow','燃气轮机','lag1-v1:',10,3,90)""",
        [day],
    )
    db.executemany(
        """INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol)
        VALUES (?,'CONCEPT','narrow','燃气轮机',?)""",
        [(day, s) for s in ["600005.SH", *(f"60500{i}.SH" for i in range(9))]],
    )
    db.execute(
        """INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        VALUES (?,'600005.SH','样本股',10,11,10,11,10,10,1000,8)""",
        [day],
    )
    db.execute(
        """UPDATE limit_pool_history SET is_break=false,open_times=1,first_time='10:00',
        limit_times=1,pct_chg=10 WHERE symbol='600005.SH' AND trade_date=?""",
        [day],
    )
