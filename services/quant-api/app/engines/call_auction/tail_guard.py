"""Auction trajectory features and the one-time adjustment to static scores."""

from __future__ import annotations

import re
from typing import Any

from app.engines.call_auction.seal_state_machine import is_20cm_symbol
from app.utils.math_safe import clamp, safe_float

TAIL_PATTERN_LABELS = {
    "SEVERE_DUMP": "尾段砸盘警示",
    "MILD_FADE": "尾段回落",
    "TAIL_SURGE": "尾段抢筹",
    "STEADY": "尾段平稳",
}
TAIL_TRAJECTORY_FIELDS = (
    "tail_pattern",
    "tail_label",
    "tail_60s_chg",
    "drop_from_0920_peak",
    "pct_0920",
    "pct_0924",
    "pct_0925",
    "late_smash_zt",
    "tail_summary",
)
_AUCTION_TIME = re.compile(r"09:(?:(?:1[5-9]|2[0-4]):[0-5][0-9]|25:00)")


def classify_tail_pattern(
    *, tail_60s_chg: float, drop_from_0920_peak: float, um_side_0925: str, late_smash_zt: bool
) -> str:
    if late_smash_zt or tail_60s_chg <= -2.0 or drop_from_0920_peak <= -3.5:
        return "SEVERE_DUMP"
    if tail_60s_chg <= -0.8 or drop_from_0920_peak <= -1.5:
        return "MILD_FADE"
    if tail_60s_chg >= 0.8 and drop_from_0920_peak > -0.8 and (um_side_0925 == "b" or tail_60s_chg >= 1.2):
        return "TAIL_SURGE"
    return "STEADY"


def _side(raw: Any) -> str:
    side = str(raw or "").strip().lower()
    return side if side in ("b", "s") else ""


def format_tail_feature_row(row: dict[str, Any]) -> dict[str, Any]:
    """Keep archived and freshly computed features identical, without storage metadata."""
    if not row:
        return {}
    values = {
        key: round(safe_float(row.get(key)), 2)
        for key in (
            "tail_60s_chg",
            "drop_from_0920_peak",
            "peak_pct_0920_0925",
            "pct_0920",
            "pct_0924",
            "pct_0925",
        )
    }
    side = _side(row.get("um_side_0925"))
    smash = bool(row.get("late_smash_zt"))
    pattern = str(row.get("tail_pattern") or "").strip().upper()
    if pattern not in TAIL_PATTERN_LABELS:
        pattern = classify_tail_pattern(
            tail_60s_chg=values["tail_60s_chg"],
            drop_from_0920_peak=values["drop_from_0920_peak"],
            um_side_0925=side,
            late_smash_zt=smash,
        )
    return {
        "symbol": str(row.get("symbol") or "").strip().upper(),
        **values,
        "um_side_0925": side,
        "um_vol_ratio": round(safe_float(row.get("um_vol_ratio")), 3),
        "late_smash_zt": smash,
        "tail_pattern": pattern,
        "tail_label": TAIL_PATTERN_LABELS[pattern],
        "tail_summary": (
            f"09:20 {values['pct_0920']:+.1f}% → 09:24 {values['pct_0924']:+.1f}% → 09:25 {values['pct_0925']:+.1f}%"
        ),
        "tick_count": max(0, int(safe_float(row.get("tick_count")))),
    }


def extract_auction_tick_features(symbol: str, ticks: list[dict[str, Any]]) -> dict[str, Any]:
    if not ticks:
        return {}
    valid = sorted(
        (t for t in ticks if isinstance(t, dict) and _AUCTION_TIME.fullmatch(str(t.get("time") or ""))),
        key=lambda t: t["time"],
    )
    if not valid:
        return {}
    post20 = [t for t in valid if t["time"] >= "09:20:00"] or valid
    last = valid[-1]
    pct_0920 = round(safe_float(post20[0].get("auc_pct_chg")), 2)
    pct_0925 = round(safe_float(last.get("auc_pct_chg")), 2)
    pre_0924 = [t for t in post20 if t["time"] <= "09:24:05"]
    pct_0924 = round(safe_float(pre_0924[-1].get("auc_pct_chg"), pct_0920), 2) if pre_0924 else pct_0920
    peak = round(max(safe_float(t.get("auc_pct_chg")) for t in post20), 2)
    zt_thresh = 19.7 if is_20cm_symbol(symbol) else 9.7
    late_smash = (
        any(t["time"] >= "09:23:00" and safe_float(t.get("auc_pct_chg")) >= zt_thresh for t in post20)
        and zt_thresh - pct_0925 >= 1.0
    )
    return format_tail_feature_row(
        {
            "symbol": symbol,
            "pct_0920": pct_0920,
            "pct_0924": pct_0924,
            "pct_0925": pct_0925,
            "peak_pct_0920_0925": peak,
            "tail_60s_chg": pct_0925 - pct_0924,
            "drop_from_0920_peak": min(0.0, pct_0925 - peak),
            "um_side_0925": last.get("um_side"),
            "um_vol_ratio": safe_float(last.get("unmatched_vol")) / max(safe_float(last.get("vol")), 1.0),
            "late_smash_zt": late_smash,
            "tick_count": len(valid),
        }
    )


def anti_nuke_only(cand: dict[str, Any]) -> bool:
    tags = cand.get("strategy_tags") or [cand.get("strategy_id")]
    return set(tags) == {"r09_anti_nuke"}


def compute_tail_score_adjustment(
    tail_feat: dict[str, Any] | None, *, exempt_anti_nuke: bool = False
) -> tuple[int, bool, str]:
    if not tail_feat or safe_float(tail_feat.get("tick_count")) <= 0:
        return 0, False, ""
    pattern = tail_feat.get("tail_pattern")
    chg = safe_float(tail_feat.get("tail_60s_chg"))
    if pattern == "SEVERE_DUMP" and not exempt_anti_nuke:
        note = "09:24涨停尾段砸开" if tail_feat.get("late_smash_zt") else f"尾段砸盘警示(尾60s {chg:+.1f}%)"
        return -18, True, note
    if pattern == "MILD_FADE" and not exempt_anti_nuke:
        return -8, False, f"尾段回落(尾60s {chg:+.1f}%)"
    if pattern == "TAIL_SURGE":
        return 6, False, ""
    return 0, False, ""


def apply_tail_guard_to_candidate(cand: dict[str, Any], tail_feat: dict[str, Any] | None) -> dict[str, Any]:
    """Preserve the original score on re-entry, including when overlaying stored scores."""
    out = dict(cand)
    already_applied = bool(cand.get("_tail_guard_applied"))
    feat = tail_feat if tail_feat and safe_float(tail_feat.get("tick_count")) > 0 else {}
    delta, hard_block, warning = compute_tail_score_adjustment(feat, exempt_anti_nuke=anti_nuke_only(cand))
    if delta and not already_applied:
        base = safe_float(cand.get("hunter_score"))
        hunter = round(clamp(base + delta, 0.0, 100.0), 1)
        out["hunter_score"] = hunter
        out["score"] = round(clamp(safe_float(cand.get("score"), base) + delta, 0.0, 100.0), 1)
        threshold = 85 if cand.get("strategy_id") in ("r08_weak_to_strong", "r03_leader_relay") else 95
        out["hunter_grade"] = "S" if hunter >= threshold else ("A" if hunter >= 70 else "B")
    if hard_block:
        out["hunter_grade"] = "B"

    # Missing ticks must never be described as a steady trajectory.
    metadata = {
        key: safe_float(feat[key]) if feat.get(key) is not None else None
        for key in ("tail_60s_chg", "drop_from_0920_peak", "pct_0920", "pct_0924", "pct_0925")
    }
    metadata.update(
        tail_pattern=feat.get("tail_pattern") or "",
        tail_label=TAIL_PATTERN_LABELS.get(feat.get("tail_pattern"), ""),
        tail_summary=feat.get("tail_summary") or "",
        late_smash_zt=bool(feat.get("late_smash_zt")),
        tail_hard_block=hard_block,
        tail_warning=warning,
    )
    for key, value in metadata.items():
        if not already_applied or key not in out:
            out[key] = value
    out["_tail_guard_applied"] = True
    return out
