"""Point-in-time constituent coverage, daily totals and independently observed windows."""

from __future__ import annotations

from statistics import fmean
from typing import Any

from app.domains.market.pulse_fields import observed
from app.domains.review.panoramic.evidence import metric
from app.domains.review.panoramic.stock_windows import load_stock_windows
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def latest_quote_date(db: DuckDBClient, trade_date: str | None) -> str:
    until = trade_date or "9999-12-31"
    td = db.fetch_scalar(
        """SELECT MAX(d) FROM (
            SELECT MAX(trade_date) d FROM screener_daily_snapshot WHERE trade_date <= ?
            UNION ALL SELECT MAX(trade_date) d FROM daily_quotes WHERE trade_date <= ?
        ) q""",
        [until, until],
    )
    return str(td)[:10] if td else ""


def load_snapshots(db: DuckDBClient, quote_td: str, symbols: list[str]) -> dict[str, Row]:
    if not quote_td or not symbols:
        return {}
    placeholders = ",".join("?" for _ in symbols)
    daily = not db.fetch_scalar(
        "SELECT 1 FROM screener_daily_snapshot WHERE trade_date=? LIMIT 1", [quote_td]
    )
    table = "daily_quotes" if daily else "screener_daily_snapshot"
    amount = "turnover_yi" if daily else "amount_yi"
    rows = db.fetchall_dicts(
        f"""SELECT UPPER(symbol) AS symbol, name, close, pct_chg, {amount} AS amount_yi
            FROM {table} WHERE trade_date = ? AND UPPER(symbol) IN ({placeholders})
            AND close>0 AND isfinite(close) AND isfinite(pct_chg)""",
        [quote_td, *symbols],
    )
    if not rows:
        return {}
    windows = load_stock_windows(db, quote_td, symbols, daily=daily)
    seals = db.fetchall_dicts(
        f"""SELECT UPPER(symbol) AS symbol, MAX(limit_times) AS boards
            FROM limit_pool_history
            WHERE trade_date = ? AND limit_type='u' AND is_break=FALSE AND UPPER(symbol) IN ({placeholders})
            GROUP BY UPPER(symbol)""",
        [quote_td, *symbols],
    )
    boards = {r["symbol"]: max(1, int(r["boards"] or 1)) for r in seals}
    result = {}
    for r in rows:
        sym = r["symbol"]
        stats = windows.get(sym)
        if not stats:
            continue
        amount_yi = observed(r["amount_yi"])
        result[sym] = {
            "symbol": sym,
            "code": sym.split(".")[0],
            "name": str(r["name"] or sym),
            "price": round(r["close"], 2),
            "pct_chg": round(r["pct_chg"], 2),
            "amount_yi": metric(amount_yi, digits=2) if amount_yi is not None and amount_yi >= 0 else None,
            "boards": boards.get(sym, 0),
            **stats,
        }
    return result


def coverage(stocks: list[Row], universe_count: int) -> Row:
    stats: Row = {
        "universe_count": universe_count,
        "stock_count": len(stocks),
        "up_count": sum(s["pct_chg"] > 0 for s in stocks),
        "zt_count": sum(s["boards"] > 0 for s in stocks),
    }
    for field, key in (("pct_chg", "day_count"), ("cum_5d_pct", "sample_5d"), ("cum_20d_pct", "sample_20d")):
        samples = [s[field] for s in stocks if s[field] is not None]
        stats[field] = round(fmean(samples), 2) if samples else None
        stats[key] = len(samples)
    amounts = [s["amount_yi"] for s in stocks if s["amount_yi"] is not None]
    stats["total_amount_yi"] = round(sum(amounts), 1) if amounts and len(amounts) == len(stocks) else None
    return stats


def roles(stocks: list[Row], mean_5d: float | None) -> list[Row]:
    by_strength = sorted(
        stocks, key=lambda x: (-x["boards"], -x["pct_chg"], -(x["amount_yi"] or 0), x["symbol"])
    )
    ceiling = min(20, max(10, mean_5d + 3.5)) if mean_5d is not None else None
    result = []
    for i, stock in enumerate(by_strength):
        pct, gain = stock["pct_chg"], stock["cum_5d_pct"]
        vm5, vm1 = stock["vol_mult_5d"], stock["vol_mult_1d"]
        ratio = vm5 if vm5 is not None else vm1
        label = "前五日均量" if vm5 is not None else "上一交易日成交量"
        if gain is None or ceiling is None:
            tag, title, note = "PENDING", "待核验", "缺少连续五日行情，暂不判断高低位"
        elif i == 0:
            tag, title = "ANCHOR", "环节领涨"
            move = f"{stock['boards']}板" if stock["boards"] else f"当日 {pct:+.1f}%"
            note = f"{move}，五日 {gain:+.1f}%，按封板和当日表现排序"
        elif gain > ceiling or pct >= 8.8:
            tag, title, note = "HIGH", "高位观察", f"五日 {gain:+.1f}%，当日 {pct:+.1f}%，注意短期波动"
        elif pct >= 1.5 and ((ratio is not None and ratio >= 1.15) or pct >= 3):
            tag, title = "CATCHUP", "低位补涨"
            detail = f"成交量为{label}的 {ratio:.1f} 倍" if ratio is not None else "成交量待核验"
            note = f"五日 {gain:+.1f}%，当日 {pct:+.1f}%，{detail}"
        elif ratio is None:
            tag, title, note = "PENDING", "待核验", "成交量缺失，暂不判断补涨"
        else:
            tag, title = "LURK", "滞涨观察"
            note = f"五日 {gain:+.1f}%，相对五日均线 {stock['ma5_dev_pct']:+.1f}%"
        result.append({**stock, "role": title, "role_type": tag, "reason": f"{stock['part_note']} · {note}"})
    order = {"ANCHOR": 0, "CATCHUP": 1, "LURK": 2, "HIGH": 3, "PENDING": 4}
    return sorted(
        result,
        key=lambda x: (
            order[x["role_type"]],
            -x["pct_chg"] if x["role_type"] == "CATCHUP" else x["cum_5d_pct"] or 0,
        ),
    )
