"""Short-term readings from a *single* intraday observation, separate from the close."""

from __future__ import annotations

from typing import Any

from app.domains.market.emotion_cycle import reading
from app.domains.market.emotion_observations import count, percent
from app.domains.market.pulse_fields import observed
from app.services.market_data_service import normalize_symbol
from app.utils.math_safe import safe_pct_change

Row = dict[str, Any]


def matches_day(row: Row, iso: str) -> bool:
    day = row.get("tradedate") or row.get("trade_date")
    return str(day or "").strip().replace("-", "")[:8] == iso.replace("-", "")


def live_bar(row: Row, iso: str) -> Row | None:
    """Never generate a candle from a quote or carry yesterday into today's screen."""
    if not matches_day(row, iso):
        return None
    symbol = normalize_symbol(str(row.get("symbol") or "")).upper()
    prices = [observed(row.get(k), positive=True) for k in ("open", "high", "low", "close")]
    pre = observed(row.get("pre_close"), row.get("preclose"), positive=True)
    vol, amount = observed(row.get("vol")), observed(row.get("amount"))
    if not symbol or pre is None or None in prices or vol is None or amount is None or min(vol, amount) < 0:
        return None
    op, high, low, close = prices
    if high < max(op, close) or low > min(op, close):
        return None
    return {
        "trade_date": iso, "symbol": symbol, "name": str(row.get("name") or symbol)[:32],
        "open": op, "high": high, "low": low, "close": close, "prev_close": pre,
        "pct_chg": round(observed(row.get("pct_chg"), safe_pct_change(close, pre)), 2),
        "vol": vol, "amount_yi": round(amount / 1e8, 3),
    }


def _eligible(row: Row) -> bool:
    name = str(row.get("name") or "").upper()
    return bool(name) and "ST" not in name and "退" not in name


def intraday_pulse(iso: str, bars: dict[str, Row], limits: dict[str, Row], previous: Row) -> Row:
    samples = [bar for bar in bars.values() if _eligible(bar) and bar.get("trade_date") == iso
               and observed(bar.get("pct_chg")) is not None]
    pool = [item for item in limits.values() if _eligible(item)]
    sealed = [item for item in pool if item.get("limit_type") == "u" and not item.get("is_break")]
    opened = sum(item.get("limit_type") == "u" and bool(item.get("is_break")) for item in pool)
    fell = sum(item.get("limit_type") == "d" and not item.get("is_break") for item in pool)
    up = sum(row["pct_chg"] > 0 for row in samples)
    down = sum(row["pct_chg"] < 0 for row in samples)
    rate = percent(opened, len(sealed) + opened)
    ceiling = max((count(item.get("limit_times")) or 0 for item in sealed), default=0) or None
    deep = sum(row["high"] >= row["prev_close"] * 1.05 and row["close"] <= row["high"] * 0.94
               and row["amount_yi"] >= 1.5 for row in samples) if samples else None
    day = {
        "up_count": up if samples else None, "down_count": down if samples else None,
        "zt_count": len(sealed) if pool else None, "dt_count": fell if pool else None,
        "break_rate_pct": rate, "max_board": ceiling, "l2_up_rate": None, "big_noodle_count": deep,
    }
    temp, key, label, _, tag = reading(day, {
        "temp": previous.get("sentiment_temp"),
        "zt_count": previous.get("limit_up_cnt"), "dt_count": previous.get("limit_down_cnt"),
    })
    return {
        "td": iso, "limit_up_cnt": day["zt_count"], "limit_down_cnt": day["dt_count"],
        "seal_rate": round(100 - rate, 1) if rate is not None else None, "max_board": ceiling,
        "sentiment_temp": temp, "emotion_stage": key, "regime_label": label,
        "observation": {**day, "red_ratio_pct": percent(up, up + down),
                        "coverage_note": f"盘中涨跌样本 {len(samples)} 家 · {tag}" if samples
                        else "暂时只收到涨跌停池，缺少当日涨跌记录。"},
    }
