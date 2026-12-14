"""Point-in-time cross-checks and comparable outcomes for a reader's private clippings."""

from __future__ import annotations

import uuid
from bisect import bisect_right
from collections import defaultdict
from typing import Any

from app.domains.intel.dated_prices import load_quote_lookup
from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.intel_crosscheck import evaluate_clip_mention, evaluate_crowding_and_resonance
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change

Row = dict[str, Any]


def cross_check(db: DuckDBClient, mentions: dict[str, Row], day: str) -> list[Row]:
    """The publication crosses only evidence *on* the chosen date. Later dossier data is irrelevant."""
    if not mentions:
        return []
    _, quotes, boards = load_quote_lookup(db, day)

    def load(sql: str) -> dict[str, Row]:
        return {str(r["symbol"]).upper(): r for r in db.fetchall_dicts(sql, [day])}

    ranks = load("""SELECT symbol,min(rank_num) AS position_n,max(rank_change) AS movement
                  FROM intel_hot_ranks WHERE trade_date=? GROUP BY symbol""")
    seats = load("SELECT symbol,seat_profile FROM intel_lhb_summary WHERE trade_date=?")
    risk = load("SELECT symbol,risk_level FROM intel_anomaly_watch WHERE trade_date=?")
    checked = []
    for sym, mention in list(mentions.items())[:16]:
        quote = quotes.get(sym, {})
        price = quote.get("price")
        pct = quote.get("pct_chg")
        mult = quote.get("vol_mult")
        n = boards.get(sym, 0)
        seat = str(seats.get(sym, {}).get("seat_profile") or "")
        anomaly = str(risk.get(sym, {}).get("risk_level") or "")
        rank = ranks.get(sym, {})
        drv = attribute_stock_drivers(symbol=sym, name=mention["name"], consec_boards=n)
        crowd = evaluate_crowding_and_resonance(
            rank_num=rank.get("position_n"),
            rank_change=int(rank.get("movement") or 0),
            pct_chg=pct or 0,
            boards=n,
            vol_mult=mult,
            lhb_profile=seat,
            anomaly_risk=anomaly,
            meta_pct=drv.meta_pct,
        )
        if price is None or pct is None:
            label = "待核对"
            reason = f"{day} 缺同日行情，已保留原观点。"
            crowd_label = "缺当日行情"
        else:
            label, reason = evaluate_clip_mention(
                stance=mention["stance"],
                pct_chg=pct,
                boards=n,
                vol_mult=mult,
                crowding=crowd,
                lhb_profile=seat,
                anomaly_risk=anomaly,
                meta_pct=drv.meta_pct,
            )
            crowd_label = crowd.signal_label
        checked.append(
            {
                "mention_id": f"cm-{uuid.uuid4().hex[:10]}",
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": mention["name"],
                "stance": mention["stance"],
                "logic_note": mention["logic"] or "原文提及",
                "mention_price": price,
                "pct_chg": pct,
                "boards": n,
                "lhb_profile": seat,
                "crowding_label": crowd_label,
                "cross_grade": label,
                "cross_reason": reason,
            }
        )
    return checked


def outcomes(db: DuckDBClient, mentions: list[Row]) -> dict[tuple[str, str], Row]:
    """Return one measurement per symbol and date. Do not move the third or fifth day over a missing close."""
    pairs = {
        (str(m["symbol"]).upper(), str(m["trade_date"])[:10])
        for m in mentions
        if m.get("symbol") and m.get("trade_date")
    }
    if not pairs:
        return {}
    start = min(day for _, day in pairs)
    observations: dict[str, dict[str, float]] = defaultdict(dict)
    sessions = {
        str(r["d"])[:10]
        for r in db.fetchall_dicts(
            """
        SELECT DISTINCT trade_date AS d FROM screener_daily_snapshot WHERE trade_date>=?
        UNION SELECT DISTINCT trade_date AS d FROM daily_quotes WHERE trade_date>=?
        """,
            [start, start],
        )
    }
    names = sorted({sym for sym, _ in pairs})
    for i in range(0, len(names), 250):
        batch = names[i : i + 250]
        placeholders = ",".join("?" for _ in batch)
        # Do not use adjusted chart caches as if they were official close prices.
        for table in ("daily_quotes", "screener_daily_snapshot"):
            for row in db.fetchall_dicts(
                f"""SELECT trade_date,symbol,close FROM {table}
                WHERE trade_date>=? AND UPPER(symbol) IN ({placeholders})""",
                [start, *batch],
            ):
                close = safe_float(row.get("close"))
                if close > 0:
                    observations[str(row["symbol"]).upper()][str(row["trade_date"])[:10]] = close
    ordered = sorted(sessions)
    last = {s: max(daily) for s, daily in observations.items() if daily}
    result = {}
    for sym, day in pairs:
        daily = observations.get(sym, {})
        base = daily.get(day)
        latest = last.get(sym, "")
        idx = bisect_right(ordered, day)
        row = {
            "mention_price": round(base, 2) if base else None,
            "latest_trade_date": latest if latest > day and base else None,
            "latest_ret_pct": safe_pct_change(daily[latest], base) if base and latest > day else None,
        }
        for n in (3, 5):
            pos = idx + n - 1
            target = daily.get(ordered[pos]) if pos < len(ordered) else None
            row[f"ret_{n}d_pct"] = safe_pct_change(target, base) if base and target else None
        result[sym, day] = row
    return result
