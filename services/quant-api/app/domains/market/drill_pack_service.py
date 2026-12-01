"""Blind K-Line trading drill pack generator."""

from __future__ import annotations

import random
from typing import Any

from app.config import Settings, get_settings
from app.domains.market.lhb_cache import _board_limit_pct
from app.services.market_data_service import (
    STARTER_ASHARE_DIRECTORY,
    ensure_starter_directory,
    get_universal_kline,
    normalize_symbol,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change


def get_drill_pack(
    db: DuckDBClient,
    symbol: str | None = None,
    mode: str = "random",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Build a realistic A-share K-Line Time-Machine blind trading drill pack from real daily bars."""
    cfg = settings or get_settings()
    ensure_starter_directory(db)
    rng = random.SystemRandom()

    chosen_sym = normalize_symbol(symbol) if symbol and mode != "random" else ""
    if not chosen_sym:
        # Prefer genuine active / dragon stocks from limit_pool_history & kline_cache
        pool_rows = db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS sym, COUNT(*) AS cnt
            FROM limit_pool_history
            WHERE limit_type = 'u' AND NOT is_break
            GROUP BY UPPER(symbol)
            HAVING COUNT(*) >= 2
            ORDER BY cnt DESC
            LIMIT 40
            """
        )
        candidates = [str(r["sym"]) for r in pool_rows if r.get("sym")]
        if len(candidates) < 8:
            kc_rows = db.fetchall_dicts(
                """
                SELECT UPPER(symbol) AS sym, COUNT(*) AS cnt
                FROM kline_cache
                WHERE period = 'day'
                GROUP BY UPPER(symbol)
                HAVING COUNT(*) >= 90
                LIMIT 40
                """
            )
            candidates.extend(str(r["sym"]) for r in kc_rows if r.get("sym"))
        if not candidates:
            candidates = [row[0] for row in STARTER_ASHARE_DIRECTORY]
        # Avoid convertible bonds or indices
        candidates = [
            c
            for c in dict.fromkeys(candidates)
            if not c.split(".")[0].startswith(("11", "12", "88", "399"))
        ]
        chosen_sym = rng.choice(candidates) if candidates else "600410.SH"

    kline = get_universal_kline(db, chosen_sym, "day", "3y", settings=cfg)
    all_bars: list[dict[str, Any]] = kline.get("bars") or []
    stock_name = str(kline.get("name") or chosen_sym)
    industry = str(kline.get("industry") or "A股个股")
    limit_pct = _board_limit_pct(chosen_sym, stock_name)

    total = len(all_bars)
    if total < 25:
        # Graceful edge fallback if extremely new stock
        start_idx = max(5, total // 2)
        window = all_bars
    else:
        context_len = min(55, max(20, total // 2))
        drill_len = min(45, max(15, total - context_len))
        win_len = context_len + drill_len
        if total <= win_len:
            window = all_bars
            start_idx = max(10, len(window) - drill_len)
        else:
            # Scan candidate windows and prefer exciting windows (high volatility / real waves)
            scored_starts: list[tuple[float, int]] = []
            step = max(5, (total - win_len) // 18)
            for s_idx in range(0, total - win_len + 1, step):
                drill_slice = all_bars[s_idx + context_len : s_idx + win_len]
                closes = [safe_float(b["c"]) for b in drill_slice if safe_float(b["c"]) > 0]
                if len(closes) < 10:
                    continue
                hi = max(closes)
                lo = min(closes)
                swing = safe_div(hi - lo, lo, 0.0) * 100.0
                zt_hits = sum(1 for b in drill_slice if safe_float(b.get("pctChg")) >= limit_pct - 0.35)
                scored_starts.append((swing + zt_hits * 12.0, s_idx))

            scored_starts.sort(key=lambda x: -x[0])
            top_pool = scored_starts[: max(1, min(6, len(scored_starts)))]
            pick_start = rng.choice(top_pool)[1] if top_pool else max(0, total - win_len)
            window = all_bars[pick_start : pick_start + win_len]
            start_idx = context_len

    drill_slice = window[start_idx:]
    entry_px = safe_float(window[max(0, start_idx - 1)].get("c"), 1.0)
    exit_px = safe_float(drill_slice[-1].get("c"), entry_px) if drill_slice else entry_px
    buy_hold_pct = round(safe_pct_change(exit_px, entry_px, 0.0), 2)

    closes = [safe_float(b.get("c"), entry_px) for b in drill_slice] or [entry_px]
    max_runup_pct = round(safe_pct_change(max(closes), entry_px, 0.0), 2)
    peak = entry_px
    max_dd = 0.0
    for c in closes:
        if c > peak:
            peak = c
        dd = safe_div(peak - c, max(peak, 1e-6), 0.0) * 100.0
        if dd > max_dd:
            max_dd = dd
    max_dd = round(max_dd, 2)

    zt_in_drill = sum(1 for b in drill_slice if safe_float(b.get("pctChg")) >= limit_pct - 0.35)
    if zt_in_drill >= 3 and max_runup_pct >= 30:
        diff_tag = "主升妖股浪"
    elif buy_hold_pct <= -15 or max_dd >= 28:
        diff_tag = "退潮避雷试炼"
    elif max_runup_pct >= 18:
        diff_tag = "波段强震洗盘"
    else:
        diff_tag = "震荡节奏练盘"

    date_span = (
        f"{drill_slice[0]['iso']} ~ {drill_slice[-1]['iso']}"
        if drill_slice
        else ""
    )

    return {
        "symbol": chosen_sym,
        "code": chosen_sym.split(".")[0],
        "name": stock_name,
        "industry": industry,
        "board_limit_pct": limit_pct,
        "start_idx": start_idx,
        "total_bars": len(window),
        "drill_bars_count": len(drill_slice),
        "date_span": date_span,
        "difficulty_tag": diff_tag,
        "zt_in_drill": zt_in_drill,
        "actual_buy_hold_pct": buy_hold_pct,
        "max_runup_pct": max_runup_pct,
        "max_drawdown_pct": max_dd,
        "bars": window,
    }
