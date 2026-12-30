"""09:25 V6-Steady. Score unrounded observations, rank before any truncation."""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from app.utils.auction_observations import has_match, session_symbol, value_of

from .seal_state_machine import board_limit_pct, upper_limit
from .v6_micro import seal_score
from .v6_sector import best_sector

STAGES = {"ice", "ebb", "diverge", "climax", "start", "ferment"}
HOT = {"climax", "diverge"}
R08 = "r08_weak_to_strong"


def normal_name(name, sym):
    if not isinstance(name, str):
        return False
    text = re.sub(r"\s+", "", name).upper()
    return bool(
        text
        and text not in (sym, sym[:6])
        and "退" not in text
        and "ST" not in text
        and not text.lstrip("*").startswith(("S", "PT"))
    )


def risk_ok(risk, previous):
    if not risk or str(risk.get("as_of_date"))[:10] != previous:
        return False
    flags = {"is_st_official", "is_suspended", "major_risk_flag"}
    flags.update(k for k in risk if "delist" in k or k == "is_st")
    return all(risk.get(k) is False for k in flags)


def dna_ok(ctx):
    dna = ctx.get("dna") or {}
    depth = value_of(dna.get("depth"))
    if depth is None or depth < 0:
        return False
    if depth < 5:
        return True
    rate = value_of(dna.get("scumbag_rate_20d"))
    count = value_of(dna.get("noodle_cnt_20d_auction"))
    return rate is not None and 0 <= rate <= 0.2 and count is not None and 0 <= count <= 1


def price_score(norm, stage):
    if not 0 <= norm <= (5 if stage in HOT else 6.5):
        return 0
    return 20 if norm < 0.5 else 25 if norm < 2 else 30 if norm <= 4.5 else 22 if norm <= 5.5 else 8


def volume_score(vr, pv):
    vr, pv = value_of(vr), value_of(pv)
    if vr is None or vr < 1 or pv is None or not 0 <= pv < 12:
        return 0
    base = 16 if vr < 2 else 22 if vr <= 8 else 18 if vr <= 15 else 12
    return base + (2 if pv < 1.5 else 6 if pv < 4.5 else 1 if pv < 6 else -4 if pv < 10 else -8)


def momentum(norm, obp):
    if obp is None or obp == 0:
        return 0
    if obp > 0:
        return 6 if obp <= 1.2 else 3
    if obp > -0.5:
        return -2
    return (-6 if obp > -1.2 else -10) - (4 if norm > 4 else 0)


def gap_score(ctx, norm, obp):
    boards = value_of(ctx.get("prev_boards")) or 0
    if norm > 5:
        return -12 if boards >= 2 else -8 if boards == 1 else 0
    if not 0.5 <= norm <= 4.5 or obp is None or obp < -0.2:
        return 0
    if ctx.get("prev_was_duanban") or ctx.get("prev_is_broken"):
        return 10
    if boards == 1 and (value_of(ctx.get("prev_open_times")) or 0) >= 1:
        return 7
    if obp >= 0:
        if boards >= 3:
            return 6
        if (
            norm <= 4
            and (value_of(ctx.get("prev_amount_yi")) or 0) >= 15
            and (value_of(ctx.get("prev_pct_chg")) or 0) >= 5
        ):
            return 5
    return 0


def emotion_score(stage, norm, obp):
    if stage in ("ice", "ebb") and 0.5 <= norm <= 4 and obp is not None and obp > 0:
        return 2
    return {"diverge": -4, "climax": -8}.get(stage, 0)


def raw_inputs(row):
    pv = value_of(row.get("auc_to_pre_vol_pct"))
    obp = value_of(row.get("open_bid_pct"))
    return dict(
        raw_auc_pct=value_of(row.get("auc_pct_chg")),
        raw_vr=value_of(row.get("auc_vol_ratio")),
        raw_auc_amt=value_of(row.get("auc_amt")),
        raw_pv=pv,
        pv_present=pv is not None,
        raw_obp=obp,
        obp_present=obp is not None,
    )


def order(c):
    return c["tail_hard_block"], -c["v6_score"], -c["sector_bonus_v6"], -c["auc_amt"], c["symbol"]


def grade(score, stage, norm, vr, obp, hard):
    if hard:
        return "B"
    if score >= (92 if stage in HOT else 88) and norm <= 4.5 and vr <= 15 and obp is not None and obp >= 0:
        return "S"
    return "A" if score >= (78 if stage in HOT else 74) else "B"


def score_stock(row, td, previous, ctx, risk, mv, sectors, stage, resonance, frames, tail):
    sym = session_symbol(row, td)
    raw = raw_inputs(row)
    mv = value_of(mv)
    raw.update(circ_mv_present=mv is not None, circ_mv_yi=mv, prev_context_present=bool(ctx))
    pct, amt, vr, pv, obp = (raw[k] for k in ("raw_auc_pct", "raw_auc_amt", "raw_vr", "raw_pv", "raw_obp"))
    if (
        not sym
        or sym != row["symbol"]
        or not has_match(row)
        or not normal_name(row.get("name"), sym)
        or not normal_name(ctx.get("name"), sym)
        or not risk_ok(risk, previous)
        or mv is None
        or mv < 25
        or amt < 15e6
        or pct < 0
    ):
        return None
    limit = board_limit_pct(sym)
    norm = pct / (1.25 if limit == 20 else 1)
    price = value_of(row["m_price"])
    sector = best_sector(sym, sectors)
    state, seal = seal_score(frames, norm, ctx.get("prev_amount_yi"))
    item = dict(
        symbol=sym,
        name=row["name"],
        code=sym[:6],
        is_observation=False,
        m_price=price,
        auc_amt=amt,
        auc_amt_yi=amt / 1e8,
        auc_vol_ratio=vr,
        auc_pct_chg=pct,
        auc_to_pre_vol_pct=pv,
        open_bid_pct=obp,
        circ_mv_yi=mv,
        auc_net_wan=(value_of(row.get("auc_net")) or 0) / 1e4,
        seal_state=state,
        scorer_version="v6",
        strategy_id="observation",
        strategy_tags=["observation"],
        _raw=raw,
        _frames=frames,
        _risk_date=previous,
        _stage=stage,
        **sector,
        **tail,
    )
    try:
        ref = float(
            (Decimal(str(price)) * 100 / (100 + Decimal(str(pct)))).quantize(Decimal(".01"), ROUND_HALF_UP)
        )
    except InvalidOperation:
        return None
    stated = value_of(row.get("prev_close"))
    if limit >= 29 or ref <= 0 or (stated is not None and stated != ref) or price > upper_limit(sym, ref):
        return dict(item, is_observation=True, verdict_tier="WATCH", hunter_score=0, hunter_grade="B")
    if price == upper_limit(sym, ref):
        return dict(item, strategy_id="locked_limit", strategy_tags=["locked_limit"], is_locked_yizi=True, hunter_grade="B", hunter_score=0, verdict_tier="LOCKED_LIMIT")
    ps, vs = price_score(norm, stage), volume_score(vr, pv)
    if not ps or vs < 12 or not dna_ok(ctx):
        return None
    parts = dict(
        price_v6=ps,
        volume_v6=vs,
        obp_v6=momentum(norm, obp),
        liq_bonus=4 if amt >= 15e7 else 2 if amt >= 5e7 else 0,
        mv_bonus=2 if mv >= 50 else 0,
        exp_gap_v6=gap_score(ctx, norm, obp),
        emotion_v6=emotion_score(stage, norm, obp),
        resonance_v6=6 if sym in resonance else 0,
        seal_v6=seal,
        sector_bonus_v6=sector["sector_bonus_v6"],
        tail_v6=tail["tail_v6"],
    )
    total = max(0, min(100, 20 + sum(parts.values())))
    if total < 60:
        return None
    item.update(strategy_id="v6_steady", strategy_tags=["v6_steady"])
    if parts["resonance_v6"]:
        item["strategy_tags"].append(R08)
    return dict(
        item,
        hunter_grade=grade(total, stage, norm, vr, obp, tail["tail_hard_block"]),
        hunter_score=total,
        v6_score=total,
        score=total,
        _parts=parts,
        main_pool_eligible=True,
    )


def qualify_v6_verdict(c):
    if c.get("is_locked_yizi"):
        return "LOCKED_LIMIT"
    danger = ((c.get("brief") or {}).get("anomaly_safety_distance") or {}).get("risk_level") == "DANGER"
    pro, risk = value_of(c.get("pro_score")), value_of(c.get("k3_risk"))
    if (
        c.get("tail_hard_block")
        or c.get("dual_veto") is not False
        or c.get("gate_passed") is not True
        or danger
        or pro is None
        or risk is None
        or (pro < 15 and risk >= 75)
    ):
        return "HIGH_RISK"
    rank, stage = c.get("main_pool_rank"), c.get("_stage")
    raw = c.get("_raw") or {}
    if (
        c.get("scorer_version") != "v6"
        or c.get("tail_hard_block") is not False
        or not raw.get("prev_context_present")
        or not raw.get("pv_present")
        or not raw.get("circ_mv_present")
        or not c.get("_risk_date")
    ):
        return "WATCH"
    if (
        c.get("main_pool_eligible") is True
        and c.get("is_observation") is False
        and stage in STAGES
        and type(rank) is int
        and 1 <= rank <= 5
        and c.get("_raw")
        and c.get("_parts")
        and (value_of(c.get("v6_score")) or 0) >= (86 if stage == "climax" else 82)
        and (value_of(c.get("dual_ai_prob")) or 0) >= (68 if stage == "ebb" else 55)
    ):
        return "CORE_MEAT"
    return "WATCH"
