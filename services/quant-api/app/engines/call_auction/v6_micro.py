"""Private trajectory evidence. Shared summaries cannot prove comparable sample times."""

import re
from decimal import Decimal

from app.utils.auction_observations import value_of

from .seal_state_machine import evaluate_seal_state, is_20cm_symbol
from .tail_guard import TAIL_PATTERN_LABELS

LABELS = {**TAIL_PATTERN_LABELS, "DATA_MISSING": "尾段缺测", "TAIL_AMBUSH": "尾段暴拉警示"}
TIME = re.compile(r"09:(?:2[0-4]:[0-5][0-9]|25:00)")


def seal_frames(row):
    """Only explicit minute columns, never the generic seal balance or 09:19."""
    out = {}
    for minute, keys in (
        ("0920", ("fa_0920f", "fa_0920", "ztwme_0920")),
        ("0925", ("fa_0925l", "fa_0925", "ztwme_0925")),
    ):
        for key in keys:
            if key in row:
                amount = value_of(row[key])
                if amount is not None and amount >= 0:
                    out["ztwme_" + minute] = amount
                    out["source_" + minute] = key
                break
    return out if len(out) == 4 else {}


def seal_score(frames, norm, prev_amount):
    if not frames or not all(frames.get("source_" + t) for t in ("0920", "0925")):
        return "none", 0
    state, _, _ = evaluate_seal_state(
        frames["ztwme_0920"], frames["ztwme_0925"], prev_amount_yi=prev_amount or 0
    )
    return state, -15 if norm >= 5.5 and state == "gone" else 0


def tail_evidence(sym, ticks, summary=None, *, in_pool=True):
    summary = summary or {}
    points = {}
    for tick in getattr(ticks, "_originals", ticks):
        when = str(tick.get("time") or "")
        if "_pct_source" in tick:
            value = value_of(tick.get("_raw_pct")) if tick["_pct_source"] == "daily_auc_detail" else None
        else:
            value = value_of(tick.get("auc_pct_chg"))
        if TIME.fullmatch(when) and value is not None:
            points[when] = Decimal(str(value))
    times = sorted(points)
    t24 = max((t for t in times if "09:24:00" <= t <= "09:24:05"), default=None)
    t25 = "09:25:00" if "09:25:00" in points else None
    comparable = bool(in_pool and t24 and t25)
    reason = None
    if not in_pool:
        reason = "outside_shared_60"
    elif not times:
        reason = "summary_only" if summary else "no_ticks"
    elif not t24:
        reason = "missing_0924"
    elif not t25:
        reason = "missing_0925"
    change = float(points[t25] - points[t24]) if comparable else None
    drop = float(points[t25] - max(points.values())) if t25 else None
    limit = Decimal("19.7" if is_20cm_symbol(sym) else "9.7")
    smash = bool(
        t25 and limit - points[t25] >= 1 and any(t >= "09:23:00" and points[t] >= limit for t in times)
    )
    severe = (
        smash
        or (drop is not None and drop <= -3.5)
        or (change is not None and change <= -2)
        or (not comparable and (summary.get("tail_pattern") == "SEVERE_DUMP" or summary.get("late_smash_zt")))
    )
    if not comparable:
        pattern, adj = "DATA_MISSING", 0
    elif severe:
        pattern, adj = "SEVERE_DUMP", -18
    elif change <= -0.8 or drop <= -1.5:
        pattern, adj = "MILD_FADE", -8
    elif 0.6 <= change < 1.5 and drop > -0.8:
        pattern, adj = "TAIL_SURGE", 5
    elif change >= 1.8:
        pattern, adj = "TAIL_AMBUSH", 0
    else:
        pattern, adj = "STEADY", 0
    return {
        "tail_pattern": pattern,
        "tail_label": LABELS[pattern],
        "tail_v6": adj,
        "tail_hard_block": bool(severe),
        "tail_warning": "尾段砸盘警示" if severe else "",
        "tail_60s_chg": change,
        "drop_from_0920_peak": drop,
        "late_smash_zt": smash,
        "pct_0920": float(points[times[0]]) if times and times[0][:5] == "09:20" else None,
        "pct_0924": float(points[t24]) if t24 else None,
        "pct_0925": float(points[t25]) if t25 else None,
        "_micro": {
            "times": [times[0], times[-1]] if times else [],
            "t24": t24,
            "t25": t25,
            "comparable": comparable,
            "missing_reason": reason,
            **({"shadow_ambush_adj": -6} if pattern == "TAIL_AMBUSH" else {}),
        },
    }
