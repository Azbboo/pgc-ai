"""Exact price boundaries, frozen risk inputs, proposal lineage and relay eligibility."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from app.domains.strategy import impact, performance, repository
from app.domains.strategy import lifecycle_service as life
from app.domains.strategy.bundle_loader import apply_dynamic_qfq_to_bars
from app.domains.strategy.proposal_store import upsert_track_proposals
from app.domains.strategy.verification_service import compute_shadow_forward_eval
from app.domains.strategy.version_params import comparable
from app.domains.trading_agent.market_candidates import build_market_candidates
from app.domains.trading_agent.pick_ranking import RELAY, infer_setup_type, select_balanced_picks
from app.engines.strategy_arena import (
    LEGACY_V1_PARAMS,
    backtest_strategy_params,
    compute_pick_outcome,
    evolution,
    get_exit_profile,
    simulate_dual_track_metrics,
    simulate_trade_exit_on_bundle,
)
from tests.strategy_activation_samples import activate_fixture_versions
from tests.test_strategy_dna_v2 import DAYS, SYM, market, picks
from tests.test_strategy_p2_wave2 import GROWTH
from tests.test_strategy_wave2_exits import DIP, VOL, until
from tests.test_strategy_wave2_watch import AT, DAY, quote
from tests.test_strategy_wave2_watch import db as db


def adjusted_market(entry, ex_close):
    b = market()
    for i, day in enumerate(DAYS[:23]):
        close = ex_close if i == 22 else entry
        b.bars_by_sym[SYM][day].update(open=close, high=close+.1, low=close-.1, close=close, prev_close=close)
    return b


@pytest.mark.parametrize("cutoff", [20, 21, "train"])
def test_exact_tp1_on_day_five_survives_later_split(cutoff):
    b = adjusted_market(12., 11.99)
    bars = b.bars_by_sym[SYM]
    for i in range(16, 20):
        bars[DAYS[i]].update(close=12.10, prev_close=12.10 if i > 16 else 12.)
    bars[DAYS[20]].update(high=12.84, close=11.95, prev_close=12.10)
    bars[DAYS[21]].update(prev_close=11.95)

    def result(length):
        apply_dynamic_qfq_to_bars(b.bars_by_sym, DAYS[:length])
        if cutoff == "train":
            row = dict(symbol=SYM, trade_date=DAYS[15], price=12., grade="A", score=80, rank_idx=1)
            train, _ = evolution._split_is_oos_metrics(
                until(b, length-1), [row], split_date=DAYS[22], max_daily_picks=3, strategy_id=DIP,
            )
            assert train["verified_picks"] == 1
            return train["avg_close_pct"]
        return simulate_trade_exit_on_bundle(until(b, cutoff), SYM, DAYS[15], 12., get_exit_profile(DIP))

    before = result(22)
    if cutoff == "train":
        assert before == 2.98
    else:
        assert before["exit_reason"] == "TRAIL_TP" and before["net_ret_pct"] == 2.98
    assert result(23) == before


def test_exact_hard_stop_touch_survives_later_split():
    b = adjusted_market(10., 7.84)
    bars = b.bars_by_sym[SYM]
    bars[DAYS[16]].update(low=9.25)

    def result(length):
        apply_dynamic_qfq_to_bars(b.bars_by_sym, DAYS[:length])
        return simulate_trade_exit_on_bundle(until(b, 21), SYM, DAYS[15], 10., get_exit_profile(DIP))

    before = result(22)
    assert before["exit_reason"] == "HARD_STOP" and before["net_ret_pct"] == -7.78
    assert result(23) == before


@pytest.mark.parametrize("scale", [.03125, .784, 1., 12.345])
def test_touch_is_inclusive_but_support_requires_a_real_break(scale):
    b = adjusted_market(10., 10.)
    bars = b.bars_by_sym[SYM]
    bars[DAYS[16]].update(high=10.71, close=10.65)
    bars[DAYS[17]].update(open=10.6, high=10.65, low=10.03, close=10.45, prev_close=10.65)
    for d in DAYS[:18]:
        row = bars[d]
        row["qfq_ratio"] = scale
        for k in ("open", "close", "high", "low", "prev_close"):
            row["raw_"+k] = row[k]
            row[k] *= scale
    bars[DAYS[17]]["low"] *= 1 + 2e-15
    ex = simulate_trade_exit_on_bundle(until(b, 17), SYM, DAYS[15], 10., get_exit_profile(DIP))
    assert ex["exit_reason"] == "BE_STOP"
    row = bars[DAYS[16]]
    row.update(high=10.1*scale, close=9.8*scale*(1-2e-15), low=9.7*scale,
               raw_high=10.1, raw_close=9.8, raw_low=9.7)
    args = (until(b, 16), SYM, DAYS[15], 10., get_exit_profile(VOL))
    assert simulate_trade_exit_on_bundle(*args, struct_low=9.8) is None
    row.update(close=9.79*scale, raw_close=9.79)
    assert simulate_trade_exit_on_bundle(*args, struct_low=9.8)["exit_reason"] == "STRUCT_STOP"


@pytest.mark.parametrize(("frozen", "reason", "net"), [(True, "HARD_STOP", -7.78), (False, "TIME", -.30)])
def test_suspension_archive_distinguishes_frozen_null_from_missing(db, frozen, reason, net):
    version = next(v for v in repository.ensure_default_strategy_versions(db)
                   if v["strategy_id"] == DIP and v["status"] == "ACTIVE")
    activate_fixture_versions(db)
    days = [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(205)]
    signal = days[-51]
    # Across 185 sessions only ten valid bars remain at the signal. A longer
    # report can also see pre-suspension bars, which only a legacy row may use.
    db.executemany(
        """INSERT INTO screener_daily_snapshot
        VALUES (?, ?,'样本股份',10.24,10.55,?,10.24,10.24,0,100,10,1)""",
        [(d, "600002.SH" if d in days[20:-60] else SYM, 9.42 if d == days[-50] else 9.93) for d in days],
    )
    scan = repository.load_market_history_bundle(db, max_days=185, use_cache=False, initialize=False)
    assert len(scan.dates) == 185 and sum(d <= signal for d in scan.bars_by_sym[SYM]) == 10
    original = compute_pick_outcome(scan, SYM, signal, 10.24, strategy_id=DIP)
    assert (original["exit_reason"], original["split_trail_ret_pct"]) == ("HARD_STOP", -7.78)
    short = market(DIP)
    short.bars_by_sym[SYM] = {d: short.bars_by_sym[SYM][d] for d in DAYS[-10:]}
    generated, = picks(short, DIP)
    assert generated["factors"]["atr_14_pct"] is None
    factors = generated["factors"] if frozen else {}
    db.execute(
        """INSERT INTO strategy_daily_picks
        (trade_date,version_id,strategy_id,symbol,name,industry,rank_idx,score,grade,entry_close,
         pct_chg,amount_yi,emotion_stage,emotion_temp,sector_zt_count,factors_json,reason_brief)
        VALUES (?,?,?,?,'样本股份','银行',1,85,'A',10.24,0,10,'start',58,0,?,'回踩')""",
        [signal, version["version_id"], DIP, SYM, json.dumps(factors)],
    )
    results = []
    for n in (60, 65):
        row, = performance.get_strategy_history_payload(db, strategy_id=DIP, days=n, as_of=days[-1])["items"]
        board = performance.get_strategy_performance_payload(db, window_days=n, strategy_id=DIP, as_of=days[-1])
        score = next(r for r in board["leaderboard"] if r["version_id"] == version["version_id"])
        results.append((row["exit_reason"], row["split_trail_ret_pct"], score["avg_close_pct"]))
    assert results == [(reason, net, net)] * 2
    expanded = repository.load_market_history_bundle(db, max_days=205, use_cache=False, initialize=False)
    pack = repository._persist_version_picks_and_outcomes(db, expanded, version)
    saved = next(p for p in pack["picks"] if p["symbol"] == SYM and p["trade_date"] == signal)
    assert ("atr_14_pct" in saved["factors"]) is frozen
    assert ("atr_14_pct" in json.loads(saved["factors_json"])) is frozen
    assert (saved["exit_reason"], saved["split_trail_ret_pct"]) == (reason, net)


def test_direct_simulation_distinguishes_null_from_omitted():
    b = adjusted_market(10.24, 10.24)
    for i, day in enumerate(DAYS[:33]):
        b.bars_by_sym[SYM][day].update(high=10.55, low=9.42 if i == 16 else 9.93, close=10.24)
    args = (b, SYM, DAYS[15], 10.24, get_exit_profile(DIP))
    assert simulate_trade_exit_on_bundle(*args)["exit_reason"] == "TIME"
    assert simulate_trade_exit_on_bundle(*args, atr_14_pct=None)["exit_reason"] == "HARD_STOP"
    row = dict(symbol=SYM, trade_date=DAYS[15], price=10.24, grade="A", score=80, rank_idx=1,
               factors={"atr_14_pct": None})
    assert simulate_dual_track_metrics(b, [row], strategy_id=DIP)["avg_close_pct"] == -7.78


def proposal_market():
    b = market()
    days = [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(60)]
    b.dates, b.date_to_idx = days, {d: i for i, d in enumerate(days)}
    b.bars_by_date, b.bars_by_sym = {d: [] for d in days}, {}
    # Eight profitable cohorts and four losing cohorts, three independent
    # signals each. Only excluding the losing stage improves both segments.
    for group, start in enumerate((5, 6, 9, 12, 16, 19, 26, 30, 31, 43, 44, 47)):
        losing = group in {0, 4, 7, 9}
        b.emotion_by_date[days[start]] = {"emotion_stage": "diverge" if losing else "start"}
        for j in range(3):
            sym = f"600{group*3+j+1:03}.SH"
            b.industry_map[sym] = f"行业{j}"
            b.bars_by_sym[sym] = {}
            for i, day in enumerate(days):
                offset = i-start
                bar = dict(symbol=sym, name="样本股份", trade_date=day, open=13., close=13.,
                           high=13.1, low=12.9, prev_close=13., vol=100, pct_chg=0., amount_yi=10.)
                if offset == 0:
                    bar.update(open=12.55, prev_close=12.5, low=12.5, pct_chg=4., vol=200)
                elif losing and offset == 1:
                    bar.update(close=12., low=11.8)
                elif offset == 5:
                    bar.update(close=12.9)
                elif offset == 10:
                    bar.update(high=14.3, close=13.04)
                b.bars_by_sym[sym][day] = bar
                b.bars_by_date[day].append(bar)
    return b


@pytest.mark.parametrize(("action", "tag"), [("adopt", "v1.1"), ("shadow", "v1.1-影")])
def test_real_evolution_retains_parent_exits_on_adoption_and_shadow(db, monkeypatch, action, tag):
    b = proposal_market()
    repository.ensure_default_strategy_versions(db)
    db.execute("UPDATE strategy_versions SET status='ARCHIVED' WHERE strategy_id=?", [VOL])
    db.execute("UPDATE strategy_versions SET status='ACTIVE' WHERE version_id=?", [VOL+"@v1.0"])
    parent = next(v for v in repository.list_strategy_versions(db) if v["version_id"] == VOL+"@v1.0")
    params = parent["params"]
    assert params == LEGACY_V1_PARAMS[VOL]
    base = repository._persist_version_picks_and_outcomes(db, b, parent, force_rescan=True)
    assert base["metrics"]["verified_picks"] == 36
    assert upsert_track_proposals(
        db, b, {VOL: {**base, "version": parent}}, days=60, latest_td=b.dates[-1],
        now=datetime.now(UTC).replace(tzinfo=None), existing_open={}, feedback_ctx={},
    ) == (1, 0)
    proposal, = db.fetchall_dicts("SELECT * FROM strategy_evolution_proposals")
    changed = json.loads(proposal["proposed_params_json"])
    assert {k for k in params if params[k] != changed[k]} == {"blocked_stages"}
    validated = json.loads(proposal["proposed_metrics_json"])
    assert (validated["verified_picks"], validated["avg_close_pct"]) == (24, 4.84)
    monkeypatch.setattr(life, "load_market_history_bundle", lambda *args, **kwargs: b)
    pid = proposal["proposal_id"]
    card = impact.preview(db, pid, action)
    assert card.eligible
    result = life.act_on_proposal(db, pid, action, review_key=card.review_key)
    assert result["rescan_state"] == "done"
    child = next(v for v in repository.list_strategy_versions(db) if v["version_id"] == result["version_id"])
    assert child["version_tag"] == tag and child["params"] == changed
    assert child["summary"]["avg_close_pct"] == validated["avg_close_pct"]
    assert comparable(child, parent)
    outcomes = db.fetchall_tuples(
        "SELECT exit_reason, split_trail_ret_pct FROM strategy_pick_outcomes WHERE version_id=?", [child["version_id"]],
    )
    assert outcomes == [("TRAIL_TP", 4.84)] * 24
    rows, metrics = backtest_strategy_params(b, VOL, changed, version_tag=tag)
    assert metrics["avg_close_pct"] == 4.84 and {r["exit_reason"] for r in rows} == {"TRAIL_TP"}
    assert backtest_strategy_params(b, VOL, changed, version_id=child["version_id"])[1]["avg_close_pct"] == 4.84
    if action == "shadow":
        forward = compute_shadow_forward_eval(
            b, {**child, "created_at": b.dates[0]}, rows, base["picks"], active_version_tag="v1.0",
        )
        assert forward["shadow_avg_close_pct"] == 4.84
    else:
        for state in b.emotion_by_date.values():
            if state["emotion_stage"] == "diverge":
                state["emotion_stage"] = "climax"
        base_rows, base_metrics = backtest_strategy_params(b, VOL, changed, version_tag=tag)
        grandchild = evolution.build_attribution_and_proposal(
            b, VOL, child["version_id"], tag, changed, base_rows, base_metrics,
        )
        assert grandchild["proposed_version_tag"] == "v1.2"
        assert grandchild["proposed_metrics"]["avg_close_pct"] == 4.84
        assert get_exit_profile(VOL, "v1.2", grandchild["proposed_params"]) == get_exit_profile(VOL, "v1.0")
        assert comparable({"strategy_id": VOL, "parent_version_id": child["version_id"],
                           "params": grandchild["proposed_params"]}, child)
    assert get_exit_profile(VOL, tag, changed) == get_exit_profile(VOL, "v1.0")
    assert get_exit_profile(VOL, "v2.0", changed).dynamic and get_exit_profile(VOL, "v3.0", changed).dynamic


@pytest.mark.parametrize(("amount", "pos", "qualified"), [
    (.50, .8, False), (.99, .8, False), (1., .8, False), (4.99, .8, False),
    (5., .649, False), (5., .65, True), (31.01, .8, True),
])
def test_direct_catalyst_and_subtheme_cannot_bypass_watch_floor(db, amount, pos, qualified):
    quote(db, GROWTH, pct=15.5, amount=amount, pos=pos)
    code = "SUB:FINTECH_PAY"
    db.execute(
        """INSERT INTO subtheme_daily_pulse
        (trade_date,subtheme_code,subtheme_name,early_ignition_score,stage,updated_at)
        VALUES(?,?,'金融科技与跨境支付',95,'FERMENTING','2026-12-17 08:00')""", [DAY, code],
    )
    cat = dict(candidate_symbols=[GROWTH], direction="BULL", score=95, subtheme_codes=[code])
    rows = build_market_candidates(db, DAY, [cat], cutoff_cn=AT)
    assert len(rows) == int(qualified)
    assert all(r["quasi_zt_watch"] and infer_setup_type(r) == RELAY for r in rows)
    ranked = [dict(r, grade="A", composite_score=75.7) for r in rows]
    assert not select_balanced_picks(ranked, emotion_stage="冰点")
    assert not select_balanced_picks(ranked, emotion_stage="退潮")
    assert len(select_balanced_picks(ranked, emotion_stage="发酵")) == int(qualified)
