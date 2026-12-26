"""Small, dated views. Only the requested security's bars enter the signal engine."""

from __future__ import annotations

import json
import math
from typing import Any

from duckdb import CatalogException

from app.domains.cross_market.flow_guard import CLEAN_MAIN_NET_SQL
from app.domains.market.chan_service import compact_chan, get_chan_overlay
from app.domains.market.pulse_fields import observed
from app.domains.review.panoramic.capital_camps import CAMPS
from app.engines.call_auction import tail_guard
from app.engines.strategy_arena import chan_structure, evaluators_structure, stock_dna
from app.engines.strategy_arena.chan_overlay import analyze_chan_overlay
from app.engines.strategy_arena.models import MarketHistoryBundle
from app.engines.strategy_arena.signal_prices import PRICE_FIELDS, step_split_ratio
from app.services.hotmoney_review_service import get_hotmoney_panoramic_review

Row = dict[str, Any]


# When a full dossier exceeds the model budget, keep an observation from each
# evidence source, including adverse evidence. Coordinates travel in their own SSE.
_DETAIL_KEYS = {
    "anchors", "watch_note_cn", "summary", "reason_cn", "tail_summary", "summary_cn",
    "seat_idx", "matched_by", "recent_5d", "hot_money_tag",
}
_ESSENTIAL = {
    "stock_dna": {"depth", "dna_score", "dna_tag", "zt_cnt_20d", "broken_rate_20d", "seal_rate_40d"},
    "auction_snapshot": {"trade_date", "auc_pct_chg", "auc_net", "auc_vol_ratio", "kp_nuke_flag",
                         "seal_state", "tail_label", "late_smash_zt", "tail_60s_chg", "hard_block"},
    "lhb_buy_seats": {"seat_name", "seat_category", "net_yi"},
    "lhb_sell_seats": {"seat_name", "seat_category", "net_yi"},
    "catalysts": {"trade_date", "title"},
    "theme_flow": {"theme_name", "mf_net_yi", "pct_chg"},
    "signal": {"signal_type", "support_price", "shrink_ratio_pct"},
    "latest_forecast": {"ann_date", "type", "p_change_min", "p_change_max"},
}


def compact_tool_payload(value: Any, max_chars: int = 4200) -> str:
    """Shrink across sources in layers. Never split numeric price bands."""
    def dump(obj):
        return json.dumps(obj, ensure_ascii=False, default=str, separators=(",", ":"))

    def shrink(obj, limits, key=""):
        size, width, level = limits
        if isinstance(obj, dict):
            keep = _ESSENTIAL.get(key) if level >= 2 else None
            return {k: shrink(v, limits, k) for k, v in obj.items() if v is not None
                    and (keep is None or k in keep)
                    and not (level and k == "anchors" and key == "chan")
                    and not (level >= 2 and k in _DETAIL_KEYS and key)
                    and not (level >= 3 and k in {"snapshot_deviation_pct", "range_60d", "range_20d"})}
        if isinstance(obj, (tuple, list)):
            pair = len(obj) == 2 and all(isinstance(v, (int, float)) for v in obj)
            items = obj if pair else obj[-size:] if key == "recent_5d" else obj[:size]
            return [shrink(v, limits, key) for v in items]
        if isinstance(obj, str):
            return obj[:160] if key == "overlay_summary_cn" else obj[:width]
        if isinstance(obj, float) and not math.isfinite(obj):
            return None
        return obj

    for limits in (
        (12, 720, 0), (6, 180, 1), (2, 72, 1), (1, 40, 1), (1, 36, 2), (1, 18, 2), (1, 12, 3)
    ):
        small = shrink(value, limits)
        text = dump(small)
        if len(text) <= max_chars:
            return text
    # Unknown providers can supply unbounded maps. Remove the largest secondary
    # detail first, independent of top-level insertion order.
    if isinstance(small, dict):
        protected = {"chan", "pivot", "latest_pivot", "latest_signal", "latest_divergence", "stock_dna",
                     "hard_block", "is_st", "is_suspended", "risk_alerts", "camp_net_yi", "main_flow_5d"}
        while len(text) > max_chars:
            choices = [(len(dump(v)) + len(k), source, k) for source, row in small.items()
                       if isinstance(row, dict) and len(row) > 1
                       for k, v in row.items() if k not in protected]
            if not choices:
                break
            _, source, key = max(choices)
            del small[source][key]
            text = dump(small)
    return text if len(text) <= max_chars else "{}"


def bind_chart_evidence(dossier: Row, chart: Row) -> Row:
    """Separate the screening strategy's legacy interval from the displayed chart."""
    structure = dict(dossier.get("structure") or {})
    snapshot = structure.get("chan") or {}
    legacy = {"pivot", "direction", "signal", "summary"}
    strategy = {k: v for k, v in snapshot.items() if k in legacy}
    if strategy:
        structure["strategy_chan"] = strategy
    structure["chan"] = {k: v for k, v in chart.items() if k not in legacy}
    return {**dossier, "structure": structure}


def tail_snapshot(db, sym: str, day: str = "") -> Row:
    try:
        row = db.fetchone_dict(
            "SELECT * FROM daily_auction_tick_features WHERE symbol=? "
            + ("AND trade_date=? " if day else "AND trade_date<=CURRENT_DATE ")
            + "ORDER BY trade_date DESC LIMIT 1",
            [sym, day] if day else [sym],
        )
    except CatalogException:
        return {}
    if not row:
        return {}
    feature = tail_guard.format_tail_feature_row(row)
    _, block, _ = tail_guard.compute_tail_score_adjustment(feature)
    if not feature.get("tick_count"):
        return {}
    return {**feature, "trade_date": str(row["trade_date"])[:10], "hard_block": block}


def load_camps(db, day: str) -> Row:
    try:
        review = get_hotmoney_panoramic_review(db, trade_date=day)
        camps = review.get("capital_camps") or {}
        if review.get("trade_date") == day and camps.get("data_date", day) == day:
            return camps
    except Exception:
        pass
    return {}


def capital_evidence(db, sym: str, day: str, camps: Row | None = None) -> Row:
    section = load_camps(db, day) if camps is None else camps
    net = {
        c["camp_label"]: r["net_yi"]
        for c in section.get("camps") or []
        for r in c.get("top_stocks") or []
        if r["symbol"] == sym
    }
    for key, amount in (section.get("stock_net_wan", {}).get(sym) or {}).items():
        if key in CAMPS:
            net[CAMPS[key][0]] = round(amount / 10000, 4)
    matches = {
        k: [r["evidence"] for r in section.get(k) or [] if r.get("symbol") == sym]
        for k in ("resonance_locks", "capital_traps", "multi_day_accumulations")
    }
    streak = [r for r in section.get("multi_day_accumulations") or [] if r.get("symbol") == sym]
    missing = False
    try:
        flow = db.fetchall_dicts(
            f"""SELECT CAST(trade_date AS VARCHAR) AS day,{CLEAN_MAIN_NET_SQL} AS main_net_yi FROM stock_capital_flow_daily f LEFT JOIN screener_daily_snapshot s USING(trade_date,symbol)
               WHERE symbol=? AND trade_date<=? ORDER BY trade_date DESC LIMIT 5""",
            [sym, day],
        )
    except CatalogException:
        flow, missing = [], True
    by_symbol = (section.get("stock_signals") or {}).get(sym, {})
    for field in matches:
        if field in by_symbol:
            matches[field] = by_symbol[field]
    return {
        "trade_date": day,
        "camp_net_yi": net,
        **matches,
        "main_flow_5d": flow,
        "main_flow_missing": missing,
        "three_day_buy": by_symbol.get("three_day_buy", streak[0].get("days_count") == 3 if streak else None),
    }


def stock_structure(db, sym: str, day: str, price: float | None = None) -> Row:
    rows = db.fetchall_dicts(
        """SELECT CAST(trade_date AS VARCHAR) AS trade_date,open,high,low,close,prev_close,
           pct_chg,vol,amount_yi,adj_factor FROM screener_daily_snapshot
           WHERE symbol=? AND trade_date<=? ORDER BY trade_date DESC LIMIT 120""",
        [sym, day],
    )
    history = {}
    for row in rows:
        if not all(observed(row[k], positive=True) for k in ("open", "high", "low", "close", "vol")):
            continue
        history[row["trade_date"]] = row
    if day not in history:
        if any(row["trade_date"] == day for row in rows):
            return {}  # A known suspension is not a missing snapshot.
        try:
            overlay = get_chan_overlay(db, sym, as_of=day)
        except Exception:
            return {}
        if not overlay.bar_count:
            return {}
        chan = compact_chan(overlay.model_dump(), overlay.period, overlay.adjust_mode, overlay.adj_applied)
        pivot = chan["latest_pivot"]
        chan.update(pivot=[pivot["zd"], pivot["zg"]] if pivot else None,
                    direction=overlay.strokes[-1].direction if overlay.strokes else None,
                    signal=None, summary=overlay.summary_cn)
        return {"trade_date": overlay.latest_trade_date, "chan": chan}
    days = sorted(history)
    limits = db.fetchall_dicts(
        """SELECT trade_date,limit_type,is_break FROM limit_pool_history
           WHERE symbol=? AND trade_date BETWEEN ? AND ?""",
        [sym, days[0], day],
    )
    bundle = MarketHistoryBundle(
        dates=days,
        date_to_idx={d: i for i, d in enumerate(days)},
        bars_by_date={d: [history[d]] for d in days},
        bars_by_sym={sym: history},
        limits_by_date={str(r["trade_date"])[:10]: {sym: r} for r in limits},
        industry_map={},
        pulse_by_date={},
        lhb_by_date={},
        hot_by_date={},
    )
    bars = []
    scale = 1.0
    applied = False
    for d in reversed(days):
        bar = history[d]
        if bars:
            scale *= step_split_ratio(bar, history[bars[-1]["trade_date"]])
            applied = applied or scale != 1.0
        bars.append(
            {
                **bar,
                **{
                    k: bar[k] * scale for k in PRICE_FIELDS if observed(bar.get(k), positive=True) is not None
                },
            }
        )
    bars.reverse()
    merged = chan_structure.merge_klines(bars)
    strokes = chan_structure.build_strict_strokes(merged, chan_structure.detect_fractals(merged))
    pivots = chan_structure.detect_pivots(strokes, include_confirmation=True)
    signal = chan_structure.evaluate_chan_buy_signal(bars)
    chan = {
        **compact_chan(analyze_chan_overlay(bars), "day", "qfq", applied),
        "pivot": [round(pivots[-1][key], 2) for key in ("zd", "zg")] if pivots else None,
        "direction": strokes[-1]["direction"] if strokes else None,
        "signal": signal,
        "summary": signal["summary_cn"] if signal else "本日未确认二买或三买",
    }
    dna = stock_dna.compute_stock_dna(bundle, sym, len(days))
    if dna["depth"] < 5:
        dna = {"depth": dna["depth"], "dna_tag": dna["dna_tag"]}
    else:
        if dna["depth"] >= 20:
            broken = sum(
                stock_dna.is_bar_broken_board(sym, history[d], bundle.limits_by_date.get(d, {}).get(sym))
                for d in days[-20:]
            )
            attempts = broken + dna["zt_cnt_20d"]
            dna["broken_rate_20d"] = broken / attempts if attempts else None
        attempts = dna["zt_cnt_40d"] + dna["broken_cnt_40d"]
        dna["broken_rate_40d"] = dna["broken_cnt_40d"] / attempts if attempts else None
        if not dna["up_follow_cnt"]:
            dna["up_follow_avg"] = None
    close = bars[-1]["close"]
    result = {
        "trade_date": day,
        "chan": chan,
        "stock_dna": dna,
        "breakout_pullback": evaluators_structure.breakout_pullback(bars, max_box_ratio=1.20),
        "recent_5d": [
            {k: r[k] for k in ("trade_date", "close", "vol", "pct_chg", "amount_yi")} for r in bars[-5:]
        ],
    }
    for n in (20, 60):
        if len(bars) >= n:
            low, high = min(r["low"] for r in bars[-n:]), max(r["high"] for r in bars[-n:])
            result[f"range_{n}d"] = dict(
                low=round(low, 2),
                high=round(high, 2),
                position_pct=round(100 * (close - low) / (high - low), 2) if high > low else None,
            )
    if price and close > 0:
        result["snapshot_deviation_pct"] = round((price / close - 1) * 100, 2)
    return result
