"""Hot-money seat dossier service (multi-day footprints & T+1 open/close premium stats)."""

from __future__ import annotations

from typing import Any

from app.config import Settings, get_settings
from app.domains.market.lhb_cache import _collect_recent_lhb_rows
from app.domains.review.panoramic.helpers import _norm_seat_name
from app.domains.review.seat_analytics_service import _build_forward_perf_map
from app.domains.review.seat_registry import ensure_seed_seat_aliases, list_seat_aliases
from app.engines.seat_authenticity import (
    DEFAULT_HOT_PROFILE,
    TRADER_PROFILES,
    is_shared_quant_branch,
    verify_seat_authenticity,
)
from app.services.market_data_service import (
    ensure_starter_directory,
    get_universal_kline,
    normalize_symbol,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change


def _lookup_next_day_perf(
    db: DuckDBClient,
    symbol: str,
    trade_date: str,
    event_close: float,
    cfg: Settings,
    allow_remote: bool = True,
) -> tuple[float | None, float | None]:
    """Return real (next_open_pct, next_close_pct) for `symbol` on the trading day immediately after `trade_date`."""
    sym = normalize_symbol(symbol)
    rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, open, close, prev_close
        FROM kline_cache
        WHERE UPPER(symbol) = ? AND period = 'day' AND CAST(trade_date AS VARCHAR) >= ?
        ORDER BY trade_date ASC
        LIMIT 3
        """,
        [sym, trade_date],
    )
    if len(rows) < 2 and allow_remote and cfg.has_meoz_api_key():
        try:
            kline = get_universal_kline(db, sym, "day", "6m", settings=cfg)
            bars = kline.get("bars") or []
            rows = [
                {
                    "td": str(b["iso"]),
                    "open": safe_float(b["o"]),
                    "close": safe_float(b["c"]),
                    "prev_close": safe_float(b["prev"]),
                }
                for b in bars
                if str(b.get("iso") or "") >= trade_date
            ][:3]
        except Exception:
            rows = []

    if not rows:
        return None, None

    # Find strictly next trading day after trade_date
    base_close = event_close
    nxt: dict[str, Any] | None = None
    for r in rows:
        r_td = str(r["td"])[:10]
        if r_td == trade_date and base_close <= 0:
            base_close = safe_float(r.get("close"), 0.0)
        elif r_td > trade_date:
            nxt = r
            break

    if not nxt:
        return None, None

    denom = base_close if base_close > 0 else safe_float(nxt.get("prev_close"), 0.0)
    if denom <= 0:
        return None, None

    next_open = safe_float(nxt.get("open"), 0.0)
    next_close = safe_float(nxt.get("close"), 0.0)
    open_pct = round(safe_pct_change(next_open, denom, 0.0), 2) if next_open > 0 else None
    close_pct = round(safe_pct_change(next_close, denom, 0.0), 2) if next_close > 0 else None
    return open_pct, close_pct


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
    ensure_starter_directory(db)
    ensure_seed_seat_aliases(db)
    target = trader_name.strip()
    if not target:
        target = "游资席位"

    all_rows, scanned_days = _collect_recent_lhb_rows(db, cfg, days=max(5, min(90, days)))

    # Stock directory map for industry attribution
    dir_rows = db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, name, industry FROM stock_directory")
    dir_map = {str(r["symbol"]): r for r in dir_rows}

    # Match target trader (by trader_name, alias, partial match, or raw/normalized brokerage branch name)
    target_norm = _norm_seat_name(target)
    matched: list[dict[str, Any]] = []
    for row in all_rows:
        t_lbl = str(row.get("trader_name") or "").strip()
        s_raw = str(row.get("seat_name") or "").strip()
        s_norm = str(row.get("norm_seat_name") or "")
        if (
            t_lbl == target
            or s_raw == target
            or (len(target) >= 2 and (target in t_lbl or target in s_raw))
            or (len(target_norm) >= 4 and target_norm in s_norm)
        ):
            matched.append(row)

    # Deduplicate per (trade_date, symbol) keeping highest active ticket and summing buy/sell across branches of same trader
    by_event: dict[tuple[str, str], dict[str, Any]] = {}
    for r in matched:
        ev_key = (r["trade_date"], r["symbol"])
        if ev_key not in by_event:
            dm = dir_map.get(r["symbol"]) or {}
            by_event[ev_key] = {
                "trade_date": r["trade_date"],
                "symbol": r["symbol"],
                "code": r["code"],
                "name": str(r.get("name") or dm.get("name") or r["symbol"]),
                "industry": str(r.get("industry") or dm.get("industry") or "A股"),
                "role_type": r["role_type"],
                "trader_name": r["trader_name"],
                "seat_name": r["seat_name"],
                "norm_seat_name": r["norm_seat_name"],
                "buy_wan": r["buy_wan"],
                "sell_wan": r["sell_wan"],
                "net_wan": r["net_wan"],
                "stock_pct_chg": r["stock_pct_chg"],
                "stock_close": r["stock_close"],
                "stock_amount_yi": r["stock_amount_yi"],
                "stock_turnover_rate": r["stock_turnover_rate"],
                "reason": r["reason"],
            }
        else:
            ev = by_event[ev_key]
            ev["buy_wan"] = round(ev["buy_wan"] + r["buy_wan"], 1)
            ev["sell_wan"] = round(ev["sell_wan"] + r["sell_wan"], 1)
            ev["net_wan"] = round(ev["net_wan"] + r["net_wan"], 1)
            if r["buy_wan"] > ev["buy_wan"] * 0.5:
                ev["seat_name"] = r["seat_name"]

    events = sorted(
        by_event.values(),
        key=lambda x: (x["trade_date"], abs(x["net_wan"])),
        reverse=True,
    )

    # Batch lookup real T+1 open/close and T+3 close performance first (fast zero-N+1)
    min_td = min((ev["trade_date"] for ev in events), default="")
    perf_map = _build_forward_perf_map(db, [ev["symbol"] for ev in events[:36]], min_td) if min_td else {}

    # Authenticate each event & look up real next-day + T+3 performance
    enriched: list[dict[str, Any]] = []
    remote_budget = 6
    branch_counts: dict[str, int] = {}
    for ev in events[:36]:
        is_buy = ev["net_wan"] >= 0 or ev["buy_wan"] >= ev["sell_wan"]
        auth = verify_seat_authenticity(
            role_type=ev["role_type"],
            trader_name=target if ev["role_type"] == "HOT" else ev["trader_name"],
            norm_seat_name=ev["norm_seat_name"],
            buy_wan=ev["buy_wan"],
            sell_wan=ev["sell_wan"],
            net_wan=ev["net_wan"],
            is_buy_side=is_buy,
            is_buy1_solo=False,
            buy1_ratio=0.0,
            lasa_buy_seat_count=0,
            stock_amount_yi=ev["stock_amount_yi"],
            stock_pct_chg=ev["stock_pct_chg"],
            stock_turnover_rate=ev["stock_turnover_rate"],
        )
        if verified_only and is_buy and auth["auth_grade"] != "HIGH" and ev["role_type"] != "NORMAL":
            continue

        branch_counts[ev["seat_name"]] = branch_counts.get(ev["seat_name"], 0) + 1
        next_open: float | None = None
        next_close: float | None = None
        t3_close: float | None = None
        if is_buy:
            cached_perf = perf_map.get((ev["symbol"], ev["trade_date"]))
            if cached_perf:
                next_open, next_close, t3_close = cached_perf
            if next_close is None:
                allow_rem = remote_budget > 0
                next_open, next_close = _lookup_next_day_perf(
                    db,
                    ev["symbol"],
                    ev["trade_date"],
                    ev["stock_close"],
                    cfg,
                    allow_remote=allow_rem,
                )
                if allow_rem:
                    remote_budget -= 1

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
                "code": ev["code"],
                "name": ev["name"],
                "industry": ev["industry"],
                "side": "BUY" if is_buy else "SELL",
                "buy_wan": ev["buy_wan"],
                "sell_wan": ev["sell_wan"],
                "net_wan": ev["net_wan"],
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
    avg_buy_wan = round(safe_div(sum(x["buy_wan"] for x in buy_events), len(buy_events), 0.0), 1)
    total_net_yi = round(sum(x["net_wan"] for x in enriched) / 10000.0, 2)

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
        (a for a in list_seat_aliases(db, active_only=True) if a.get("trader_name") == target),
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


