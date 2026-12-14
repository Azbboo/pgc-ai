"""Dated observations shared by lightweight diagnosis and multi-perspective research."""

from __future__ import annotations

from datetime import date
from math import prod
from typing import Any

from app.domains.market.pulse_fields import observed
from app.domains.market.sessions import now_cn, prior_session, session_day

Row = dict[str, Any]


def _day(row: Row) -> str:
    value = str(row.get("iso") or row.get("trade_date") or row.get("t") or "")[:10]
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return ""


def price_evidence(k: Row) -> Row:
    """Chart geometry can use partial windows. Research requires complete lookbacks."""
    q = k.get("quote") or {}
    bars = k.get("bars") or []
    day = _day(bars[-1]) if bars else ""
    price = observed(q.get("price"), positive=True)
    # A live snapshot may legitimately be ahead of the latest daily close.
    expected = _day({"iso": k.get("latest_trade_date")}) if k.get("latest_trade_date") else day
    last = observed(bars[-1].get("c"), bars[-1].get("close"), positive=True) if bars else None
    if (not day or day != expected or day > now_cn().date().isoformat() or k.get("data_origin") == "unavailable"
            or not session_day(date.fromisoformat(day)) or k.get("period", "day") != "day"
            or bars[-1].get("hasTrades") is not True
            or price is None or last is None or (k.get("is_closed_final") and price != last)):
        day, bars, price, q = "", [], None, {}
    # Ignore any history preceding an undated, duplicated or invalid observation.
    size, end = 0, None
    for bar in reversed(bars):
        stamp = _day(bar)
        if (not stamp or (end and stamp != prior_session(end)) or bar.get("hasTrades") is not True
                or not observed(bar.get("c"), bar.get("close"), positive=True)):
            break
        end, size = stamp, size + 1

    def lookback(n: int) -> float | None:
        if size < n:
            return None
        # Reference prices include ex-rights changes. Never bridge price gaps using raw prior closes.
        ratios = [observed(b.get("referenceRatio"), positive=True) for b in bars[-n:]]
        if None in ratios:
            return None
        factor = observed(prod(ratios) * (price / last), positive=True)
        change = observed((factor - 1) * 100) if factor else None
        return round(change, 2) if change is not None else None

    bins = [b for b in k.get("chip_bins") or [] if observed(b.get("price"), positive=True)
            and observed(b.get("weight"), positive=True)]
    peak = max(bins, key=lambda b: float(b["weight"])) if bins and day and size >= min(len(bars), 60) else {}
    origin = {"offline": "本地日线", "cached": "缓存日线"}.get(k.get("data_origin"), "日线快照")
    basis = "前复权" if k.get("adj_applied") else "未复权"
    return {
        "as_of": day, "quote_available": bool(day), "observations": size,
        "basis": f"{origin} · {day} · {basis} · {size} 根" if day else "日线资料暂缺",
        "price": price, "pct_chg": observed(q.get("pctChg"))
        if size and observed(bars[-1].get("referenceRatio"), positive=True) else None,
        "vol_mult": observed(q.get("volMult"), positive=True) if size >= 6 else None,
        "turnover_yi": observed(q.get("turnoverYi")) if q.get("turnoverKnown") is not False else None,
        **{"ma" + str(n): observed(q.get("ma" + str(n)), positive=True) if size >= n else None
           for n in (5, 10, 20, 60)},
        **{key: observed(q.get(key)) if size >= 35 and size == len(bars) else None for key in ("dif", "dea", "macd")},
        "peak_chip_price": observed(peak.get("price"), positive=True),
        "ret_5d": lookback(5), "ret_10d": lookback(10),
    }


def intel_evidence(dossier: Row, day: str) -> Row:
    """Keep recent dated events, never substitute an earlier rank, seat or forecast."""
    def same_day(row: Row | None) -> Row:
        return row if row and day and _day(row) == day else {}

    lhb_full = dossier.get("lhb") or {}
    lhb = same_day(lhb_full.get("latest"))
    anom = same_day(dossier.get("anomaly"))
    pop = same_day(dossier.get("popularity"))
    crowd = (dossier.get("crowding") or {}) if day and dossier.get("quote_day") == day else {}
    cats = [
        {key: c.get(key) for key in ("trade_date", "title", "source", "matched_by")}
        for c in dossier.get("catalysts") or []
        if isinstance(c, dict) and c.get("title") and "" < _day(c) <= day
    ][:3]
    return {
        "hot_rank": pop.get("best_rank"),
        "crowd_label": crowd.get("signal_label"), "crowd_score": observed(crowd.get("crowd_score")),
        "crowd_verdict": crowd.get("verdict_text"),
        "lhb_profile": lhb.get("seat_profile"), "lhb_note": lhb.get("profile_note"),
        "lhb_net_yi": observed(lhb.get("net_yi")),
        "lhb_buy_seats": (lhb_full.get("buy_seats") or [])[:3] if lhb else [],
        "lhb_sell_seats": (lhb_full.get("sell_seats") or [])[:3] if lhb else [],
        "anomaly_risk": anom.get("risk_level"), "anomaly_note": anom.get("forecast_note"),
        "anomaly_room_pct": observed(anom.get("room_to_trigger_pct")),
        **{key: observed(anom.get(key)) for key in ("t1_safe_cap_price", "dev_10d_pct", "dev_30d_pct")},
        "catalysts": cats,
        "top_catalyst": (" · ".join(str(cats[0].get(k) or "") for k in ("trade_date", "matched_by", "title"))) if cats else "",
    }
