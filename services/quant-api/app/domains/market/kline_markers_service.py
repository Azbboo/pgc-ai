"""K-Line DNA markers service (LHB seat footprints, breakouts & key inflections)."""

from __future__ import annotations

from typing import Any

from app.config import Settings, get_settings
from app.domains.market.lhb_cache import _board_limit_pct, _collect_recent_lhb_rows
from app.engines.seat_authenticity import verify_seat_authenticity
from app.services.market_data_service import get_universal_kline, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change


def get_stock_kline_markers(
    db: DuckDBClient,
    symbol: str,
    range_key: str = "1y",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Compute real K-line DNA markers (板/炸/真席买/游资出) aligned to daily candle dates."""
    cfg = settings or get_settings()
    sym = normalize_symbol(symbol)
    kline = get_universal_kline(db, sym, "day", range_key, settings=cfg)
    bars: list[dict[str, Any]] = kline.get("bars") or []
    name = str(kline.get("name") or sym)
    limit_pct = _board_limit_pct(sym, name)
    zt_thr = limit_pct - 0.35
    break_close_thr = limit_pct * 0.68

    bar_by_date: dict[str, dict[str, Any]] = {str(b["iso"]): b for b in bars if b.get("iso")}

    # 1. Official limit_pool_history records for this stock
    lp_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times
        FROM limit_pool_history
        WHERE UPPER(symbol) = ?
        ORDER BY trade_date ASC
        """,
        [sym],
    )
    lp_map: dict[str, dict[str, Any]] = {str(r["td"])[:10]: r for r in lp_rows}

    # 2. Historical Dragon-Tiger seats (DB + cached recent MeoZ days)
    lhb_rows, _ = _collect_recent_lhb_rows(db, cfg, days=10, symbol_filter=sym)
    lhb_by_date: dict[str, list[dict[str, Any]]] = {}
    for row in lhb_rows:
        lhb_by_date.setdefault(row["trade_date"], []).append(row)

    markers: list[dict[str, Any]] = []
    zt_count = 0
    zb_count = 0
    lhb_count = 0
    high_conf_lhb_count = 0

    for b in bars:
        td = str(b.get("iso") or "")
        if not td:
            continue
        prev = safe_float(b.get("prev"), 0.0)
        close = safe_float(b.get("c"), 0.0)
        high = safe_float(b.get("h"), 0.0)
        pct = safe_float(b.get("pctChg"), 0.0)
        amt_yi = safe_float(b.get("turnoverYi"), 0.0)
        high_pct = safe_pct_change(high, prev, 0.0) if prev > 0 else pct

        lp = lp_map.get(td)
        is_zt = False
        is_zb = False
        boards = 0

        if lp:
            if bool(lp.get("is_break")):
                is_zb = True
            elif str(lp.get("limit_type") or "") == "u":
                is_zt = True
                boards = int(lp.get("limit_times") or 1)
        else:
            if pct >= zt_thr and close > 0:
                is_zt = True
            elif high_pct >= zt_thr and pct <= break_close_thr and close > 0:
                is_zb = True

        if is_zt:
            zt_count += 1
        if is_zb:
            zb_count += 1

        day_seats = lhb_by_date.get(td, [])
        annotated_seats: list[dict[str, Any]] = []
        if day_seats:
            lhb_count += 1
            buy_seats = [s for s in day_seats if s["side"] == "BUY"]
            total_buy = sum(s["buy_wan"] for s in buy_seats)
            top_buy = max((s["buy_wan"] for s in buy_seats), default=0.0)
            lasa_cnt = sum(1 for s in buy_seats if s["role_type"] == "LASA")

            for s in day_seats:
                is_buy = s["side"] == "BUY"
                buy1_ratio = safe_div(s["buy_wan"], max(total_buy, 1e-6), 0.0) if is_buy else 0.0
                auth = verify_seat_authenticity(
                    role_type=s["role_type"],
                    trader_name=s["trader_name"],
                    norm_seat_name=s["norm_seat_name"],
                    buy_wan=s["buy_wan"],
                    sell_wan=s["sell_wan"],
                    net_wan=s["net_wan"],
                    is_buy_side=is_buy,
                    is_buy1_solo=(is_buy and s["buy_wan"] >= top_buy and buy1_ratio >= 0.45),
                    buy1_ratio=buy1_ratio,
                    lasa_buy_seat_count=lasa_cnt,
                    stock_amount_yi=amt_yi or s["stock_amount_yi"],
                    stock_pct_chg=pct,
                    stock_turnover_rate=s["stock_turnover_rate"],
                )
                annotated_seats.append(
                    {
                        "side": s["side"],
                        "seat_name": s["seat_name"],
                        "trader_name": s["trader_name"],
                        "role_type": s["role_type"],
                        "buy_wan": s["buy_wan"],
                        "sell_wan": s["sell_wan"],
                        "net_wan": s["net_wan"],
                        "auth_grade": auth["auth_grade"],
                        "auth_label": auth["auth_label"],
                        "auth_reason": auth["auth_reason"],
                    }
                )

            annotated_seats.sort(key=lambda x: -max(x["buy_wan"], x["sell_wan"]))
            net_total_wan = round(sum(x["net_wan"] for x in annotated_seats), 1)
            high_buys = [
                x for x in annotated_seats if x["side"] == "BUY" and x["auth_grade"] == "HIGH" and x["role_type"] in ("HOT", "INST")
            ]
            if high_buys:
                high_conf_lhb_count += 1
            lead = high_buys[0] if high_buys else annotated_seats[0]
            is_net_buy = net_total_wan >= 0

            kind = "lhb_buy" if is_net_buy else "lhb_sell"
            short_prefix = "板·" if is_zt else ("炸·" if is_zb else "")
            short_label = (
                f"{short_prefix}真席买"
                if (is_net_buy and high_buys)
                else (f"{short_prefix}榜买" if is_net_buy else f"{short_prefix}游资出")
            )
            title = (
                f"{lead['trader_name']} 领衔净买 {net_total_wan:+.0f}万"
                if is_net_buy
                else f"{lead['trader_name']} 等龙虎榜净出 {net_total_wan:+.0f}万"
            )
            detail = (
                f"{td} 收{close:.2f} ({pct:+.2f}%) · "
                f"{'涨停上榜' if is_zt else ('炸板上榜' if is_zb else '龙虎上榜')} · "
                f"头号席位 {lead['trader_name']}({lead['auth_label']})"
            )
            markers.append(
                {
                    "date": td,
                    "kind": kind,
                    "short_label": short_label,
                    "title": title,
                    "detail": detail,
                    "pct_chg": round(pct, 2),
                    "close": round(close, 2),
                    "top_seat": lead["trader_name"],
                    "auth_label": lead["auth_label"],
                    "auth_grade": lead["auth_grade"],
                    "net_wan": net_total_wan,
                    "seats": annotated_seats[:8],
                }
            )
        elif is_zt:
            b_lbl = f"{boards}板" if boards >= 2 else "板"
            detail = f"{td} 封死涨停 {close:.2f} ({pct:+.2f}%) · 成交 {amt_yi:.1f}亿"
            if lp and lp.get("first_time"):
                detail += f" · 首封 {lp['first_time']}"
            markers.append(
                {
                    "date": td,
                    "kind": "zt",
                    "short_label": b_lbl,
                    "title": f"涨停基因（{b_lbl}）",
                    "detail": detail,
                    "pct_chg": round(pct, 2),
                    "close": round(close, 2),
                    "top_seat": "",
                    "auth_label": "",
                    "auth_grade": "",
                    "net_wan": 0.0,
                    "seats": [],
                }
            )
        elif is_zb:
            markers.append(
                {
                    "date": td,
                    "kind": "zb",
                    "short_label": "炸",
                    "title": "盘中炸板回落",
                    "detail": f"{td} 触及涨停后炸板回落，收 {close:.2f} ({pct:+.2f}%) · 成交 {amt_yi:.1f}亿",
                    "pct_chg": round(pct, 2),
                    "close": round(close, 2),
                    "top_seat": "",
                    "auth_label": "",
                    "auth_grade": "",
                    "net_wan": 0.0,
                    "seats": [],
                }
            )

    # Keep the most informative markers if extremely dense (cap to latest 45 markers so chart stays crisp)
    if len(markers) > 45:
        markers = markers[-45:]

    latest_dna = "暂无明显涨停/龙虎记忆"
    if high_conf_lhb_count > 0:
        latest_dna = f"近周期 {zt_count} 次涨停 · {high_conf_lhb_count} 次高可信真席留痕"
    elif zt_count >= 3:
        latest_dna = f"强股性活跃标的 · 近周期 {zt_count} 次涨停 / {zb_count} 次炸板"
    elif zt_count > 0:
        latest_dna = f"具备资金记忆 · 近周期 {zt_count} 次涨停 / {zb_count} 次炸板"
    elif zb_count > 0:
        latest_dna = f"谨防冲高抛压 · 近周期 {zb_count} 次触板回落"

    return {
        "symbol": sym,
        "name": name,
        "board_limit_pct": limit_pct,
        "summary": {
            "zt_count": zt_count,
            "zb_count": zb_count,
            "lhb_count": lhb_count,
            "high_conf_lhb_count": high_conf_lhb_count,
            "latest_dna_tag": latest_dna,
        },
        "markers": markers,
        "bar_count": len(bar_by_date),
    }


