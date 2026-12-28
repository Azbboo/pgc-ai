"""Hot-money seat dossier service (multi-day footprints & T+1 open/close premium stats)."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.config import Settings, get_settings
from app.domains.review.panoramic.helpers import _norm_seat_name
from app.domains.review.seat_analytics_service import _build_forward_perf_map
from app.domains.review.seat_window import SeatAmounts, load_seat_window, seat_call
from app.engines.seat_authenticity import (
    DEFAULT_HOT_PROFILE,
    TRADER_PROFILES,
    is_shared_quant_branch,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div


def get_seat_dossier(
    db: DuckDBClient,
    trader_name: str,
    trade_date: str | None = None,
    settings: Settings | None = None,
    *,
    days: int = 30,
    verified_only: bool = False,
) -> dict[str, Any]:
    """Build real multi-day Hot-Money Seat Dossier with T+1/T+3 returns, branches & win rate."""
    cfg = settings or get_settings()
    target = trader_name.strip() or "游资席位"
    try:
        cutoff = date.fromisoformat(trade_date.strip()).isoformat() if trade_date else None
    except ValueError:
        # An invalid replay date must not silently return the latest trades.
        cutoff = date.min.isoformat()
    matched, scanned_days, aliases, replay_cutoff = load_seat_window(
        db, days=days, settings=cfg, as_of_day=cutoff, target=target,
    )
    perf_map = _build_forward_perf_map(
        db, [r["symbol"] for r in matched], min((r["trade_date"] for r in matched), default=""),
        as_of_day=replay_cutoff,
    )
    enriched: list[dict[str, Any]] = []
    branch_counts: dict[str, int] = {}
    amounts = SeatAmounts()
    for ev in matched:
        is_buy, auth = seat_call(ev)
        if verified_only and is_buy and auth["auth_grade"] != "HIGH" and ev["role_type"] not in ("NORMAL", "BRANCH"):
            continue
        amounts.add(ev, is_buy)
        branch_counts[ev["seat_name"]] = branch_counts.get(ev["seat_name"], 0) + 1
        next_open = next_close = t3_close = None
        if is_buy:
            next_open, next_close, t3_close = perf_map.get((ev["symbol"], ev["trade_date"]), (None, None, None))

        next_verdict = "待次日验证"
        if not is_buy:
            next_verdict = "逢高兑现卖出"
        elif next_close is not None:
            if next_close >= 4.0:
                next_verdict = "大肉溢价"
            elif next_close > 0:
                next_verdict = "温和正溢价"
            elif next_close <= -4.5:
                next_verdict = "次日大面核按钮"
            else:
                next_verdict = "次日分歧回落"

        enriched.append(
            {
                "trade_date": ev["trade_date"],
                "symbol": ev["symbol"],
                "code": ev["symbol"].split(".")[0],
                "name": ev["name"],
                "industry": ev["industry"],
                "side": "BUY" if is_buy else "SELL",
                "buy_wan": round(ev["buy_yi"] * 10000, 1),
                "sell_wan": round(ev["sell_yi"] * 10000, 1),
                "net_wan": round(ev["net_yi"] * 10000, 1),
                "seat_name": ev["seat_name"],
                "auth_grade": auth["auth_grade"],
                "auth_label": auth["auth_label"],
                "auth_reason": auth["auth_reason"],
                "event_pct_chg": ev["stock_pct_chg"],
                "next_open_pct": next_open,
                "next_close_pct": next_close,
                "t3_close_pct": t3_close,
                "next_verdict": next_verdict,
            }
        )

    total_cnt = len(enriched)
    buy_events = [x for x in enriched if x["side"] == "BUY"]
    high_cnt = sum(1 for x in enriched if x["auth_grade"] == "HIGH")
    verified_buy_cnt = sum(1 for x in buy_events if x["auth_grade"] == "HIGH")
    high_ratio = round(safe_div(high_cnt, total_cnt, 0.0) * 100.0, 1)
    avg_buy_wan = amounts.avg_buy_wan
    total_net_yi = amounts.total_net_yi

    tracked_open = [x["next_open_pct"] for x in buy_events if x["next_open_pct"] is not None]
    tracked_close = [x["next_close_pct"] for x in buy_events if x["next_close_pct"] is not None]
    tracked_t3 = [x["t3_close_pct"] for x in buy_events if x["t3_close_pct"] is not None]
    next_open_avg = round(safe_div(sum(tracked_open), len(tracked_open), 0.0), 2) if tracked_open else None
    next_close_avg = round(safe_div(sum(tracked_close), len(tracked_close), 0.0), 2) if tracked_close else None
    t3_close_avg = round(safe_div(sum(tracked_t3), len(tracked_t3), 0.0), 2) if tracked_t3 else None
    win_cnt = sum(1 for v in tracked_close if v > 0)
    noodle_cnt = sum(1 for v in tracked_close if v <= -4.0)
    win_rate = round(safe_div(win_cnt, len(tracked_close), 0.0) * 100.0, 1) if tracked_close else None
    noodle_rate = round(safe_div(noodle_cnt, len(tracked_close), 0.0) * 100.0, 1) if tracked_close else None

    # Preferred industries
    ind_agg: dict[str, dict[str, Any]] = {}
    for x in enriched:
        ind = x["industry"] or "A股"
        slot = ind_agg.setdefault(ind, {"industry": ind, "count": 0, "net_wan": 0.0})
        slot["count"] += 1
        slot["net_wan"] = round(slot["net_wan"] + x["net_wan"], 1)
    preferred_industries = sorted(
        ind_agg.values(),
        key=lambda x: (-x["count"], -abs(x["net_wan"])),
    )[:5]

    alias_match = next(
        (a for a in aliases if a.get("trader_name") == target),
        None,
    )
    profile = TRADER_PROFILES.get(target, DEFAULT_HOT_PROFILE)
    profile_hint = str((alias_match or {}).get("note") or profile.style_hint)
    shared_risk = bool((alias_match or {}).get("shared_branch_risk", profile.shared_branch_risk)) or any(
        is_shared_quant_branch(_norm_seat_name(x["seat_name"])) for x in enriched
    )

    # Honest trader style diagnosis
    if "拉萨" in target:
        style_tag = "散户接盘集散席"
        style_tone = "down"
        style_verdict = "东财拉萨系多为中小散户集中席位，若高位集中登买榜需防范次日缺乏合力的踩踏风险。"
    elif total_cnt == 0:
        style_tag = "近期暂未高频现身"
        style_tone = "optic"
        style_verdict = f"近 {max(scanned_days, 1)} 个交易日龙虎榜暂未检索到「{target}」的活跃出手记录。"
    elif high_ratio < 45.0 and total_cnt >= 3:
        style_tag = "警惕混居/蹭席偏多"
        style_tone = "gold"
        style_verdict = (
            f"近 {scanned_days} 日共现身 {total_cnt} 次，但高可信真席占比仅 {high_ratio:.0f}%，"
            "营业部混居或小单蹭席较多，切忌盲目当成大佬本人重仓跟买。"
        )
    elif win_rate is not None and next_close_avg is not None:
        if win_rate >= 60.0 and next_close_avg >= 1.5:
            style_tag = "高溢价格局强席"
            style_tone = "up"
            style_verdict = (
                f"近 {scanned_days} 日买入后次日收盘胜率 {win_rate:.0f}%、平均收益 {next_close_avg:+.2f}%，"
                f"次日开盘平均溢价 {(next_open_avg or 0):+.2f}%，具备真实市场号召力与承接格局。"
            )
        elif (next_open_avg or 0) >= 1.5 and next_close_avg < 0:
            style_tag = "高开兑现一日游"
            style_tone = "gold"
            style_verdict = (
                f"次日开盘虽有 {(next_open_avg or 0):+.2f}% 溢价，但收盘均值回落至 {next_close_avg:+.2f}%，"
                "典型「早盘拉高砸盘兑现」节奏，次日绝不可无脑追高接盘！"
            )
        elif next_close_avg <= -1.5:
            style_tag = "近期胜率承压"
            style_tone = "down"
            style_verdict = (
                f"近期买入次日平均收盘 {next_close_avg:+.2f}%（胜率 {win_rate:.0f}%），"
                "当前阶段该席位溢价偏弱，宜观察承接而非盲从席位名气。"
            )
        else:
            style_tag = "活跃博弈短线席"
            style_tone = "optic"
            style_verdict = (
                f"近 {scanned_days} 日高可信真席占比 {high_ratio:.0f}%，次日收盘胜率 {win_rate:.0f}%，"
                "重在结合主线地位与次日 09:25 竞价强弱决定去留。"
            )
    else:
        style_tag = "活跃追踪席位"
        style_tone = "optic"
        style_verdict = (
            f"近 {scanned_days} 日共捕捉 {total_cnt} 次上榜（高可信真席 {high_cnt} 次），"
            f"典型单笔买入约 {avg_buy_wan:.0f} 万；{profile.style_hint}。"
        )

    return {
        "trader_name": target,
        "trade_date": trade_date or "",
        "scan_days": max(scanned_days, 1),
        "profile_hint": profile_hint,
        "shared_branch_risk": shared_risk,
        "style_tag": style_tag,
        "style_tone": style_tone,
        "style_verdict": style_verdict,
        "branches": [
            {"seat_name": k, "count": v}
            for k, v in sorted(branch_counts.items(), key=lambda kv: -kv[1])
        ],
        "stats": {
            "total_appearances": total_cnt,
            "buy_appearances": len(buy_events),
            "verified_buy_count": verified_buy_cnt,
            "high_conf_count": high_cnt,
            "high_conf_ratio_pct": high_ratio,
            "avg_buy_wan": avg_buy_wan,
            "total_net_yi": total_net_yi,
            "tracked_next_count": len(tracked_close),
            "next_open_avg_pct": next_open_avg,
            "next_close_avg_pct": next_close_avg,
            "t3_close_avg_pct": t3_close_avg,
            "next_win_rate_pct": win_rate,
            "noodle_rate_pct": noodle_rate,
        },
        "preferred_industries": preferred_industries,
        "recent_trades": enriched[:30],
    }


