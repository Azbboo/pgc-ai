"""Parse daily Dragon-Tiger data before the archive discards source ranks and reasons."""

from __future__ import annotations

from collections import defaultdict
from math import isfinite
from typing import Any

from app.domains.review.lhb_reports import complete_reports, reconciled_reports, report_key
from app.domains.review.seat_registry import normalize_seat_pattern, resolve_seat_identity
from app.engines.seat_authenticity import verify_seat_authenticity
from app.services.market_data_service import normalize_symbol
from app.utils.math_safe import safe_float

Row = dict[str, Any]


def classify_lhb_seat(
    seat_name: str,
    api_hot_tag: str = "",
    *,
    alias_rows: list[dict[str, Any]] | None = None,
    hm_entries: list[tuple[str, str, str]] | None = None,
) -> tuple[str, str]:
    """Classify an LHB brokerage seat via the unified 4-layer seat registry."""
    name = str(seat_name or "").strip()
    tag = str(api_hot_tag or "").strip()
    role_type, trader_label, _desc, _meta = resolve_seat_identity(
        name,
        alias_rows=alias_rows,
        hm_entries=hm_entries,
    )
    cat_map = {
        "INST": "INSTITUTION",
        "NORTH": "NORTHBOUND",
        "LASA": "RETAIL_QUANT",
        "QUANT": "RETAIL_QUANT",
        "HOT": "HOT_MONEY",
    }
    if role_type in cat_map:
        cat = cat_map[role_type]
        if role_type == "LASA":
            return cat, "拉萨散户席位"
        if role_type == "QUANT":
            return cat, trader_label or "量化/混居席位"
        if role_type == "HOT":
            return cat, trader_label
        return cat, tag or trader_label
    if tag and tag not in ("-", "—", "无", "普通营业部"):
        return "HOT_MONEY", tag
    return "NORMAL", ""


def _pick_first(row: dict[str, Any], keys: tuple[str, ...], default: Any = None) -> Any:
    for k in keys:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return default


def _to_yi(raw_val: Any) -> float:
    """Convert raw RMB amount in yuan from MeoZ LHB endpoints safely to 亿元."""
    val = safe_float(raw_val, 0.0)
    return round(val / 1e8, 4)


def _merge_reports(rows: list[Row]) -> list[Row]:
    # A report can repeat the same list under a second reason. Within one
    # reason retain distinct ranks, even for identical institutional amounts.
    ranks = defaultdict(lambda: defaultdict(dict))
    for i, row in enumerate(rows):
        key = (row["sym"], row["side"], row["sname"], row["buy_yi"], row["sell_yi"])
        ranks[key][row["reason"]].setdefault(row["rank"] or ("position", i), i)
    keep = {i for reports in ranks.values() for i in max(reports.values(), key=len).values()}
    return [r for i, r in enumerate(rows) if i in keep]


def parse_lhb_bundle(
    trade_date_iso: str,
    stock_raw: list[Row],
    seat_raw: list[Row],
    hot_money_map: dict[str, str],
    alias_rows: list[Row] | None,
    local_hm_entries: list[tuple[str, str, str]],
    stock_ctx_map: dict[str, Row] | None,
) -> tuple[list[Row], list[Row]]:
    def same_day(row: Row) -> bool:
        day = row.get("tradedate") or row.get("trade_date") or trade_date_iso
        return str(day)[:10].replace("-", "") == trade_date_iso[:10].replace("-", "")

    summary_rows, seat_rows = [], []
    keys = defaultdict(set)
    summary_ctx: dict[str, dict[str, Any]] = {}
    for r in stock_raw:
        if not same_day(r):
            continue
        raw_sym = str(_pick_first(r, ("symbol", "ts_code", "code"), ""))
        sym = normalize_symbol(raw_sym)
        if len(sym) < 6:
            continue
        buy_raw = _pick_first(r, ("lhb_buy", "buy_amount", "buy", "l_buy"))
        buy_yi = _to_yi(buy_raw)
        sell_raw = _pick_first(r, ("lhb_sell", "sell_amount", "sell", "l_sell"))
        sell_yi = _to_yi(sell_raw)
        net_raw = _pick_first(r, ("net_buy_amount", "net_amount", "net_buy", "lhb_net"), None)
        complete = all(
            not isinstance(x, bool) and isfinite(safe_float(x, float("nan")))
            for x in (buy_raw, sell_raw, net_raw)
        )
        net_yi = _to_yi(net_raw) if net_raw is not None else round(buy_yi - sell_yi, 3)
        row_sum = {
            "symbol": sym,
            "reports_merged": True,
            "name": str(_pick_first(r, ("name", "stock_name"), sym.split(".")[0]))[:32],
            "reason": str(_pick_first(r, ("reason", "on_reason", "list_reason"), "龙虎榜上榜"))[:256],
            "close": round(safe_float(_pick_first(r, ("close", "price"), 0.0), 0.0), 2),
            "pct_chg": round(safe_float(_pick_first(r, ("pct_chg", "chg_pct", "change_pct"), 0.0), 0.0), 2),
            "buy_yi": buy_yi,
            "sell_yi": sell_yi,
            "net_yi": net_yi,
            "amounts_complete": complete,
        }
        keys[sym].add(report_key(r, trade_date_iso))
        if sym in summary_ctx:
            previous = summary_ctx[sym]
            if not complete or any(previous[k] != row_sum[k] for k in ("buy_yi", "sell_yi", "net_yi")):
                previous["amounts_complete"] = False
            continue
        summary_rows.append(row_sum)
        summary_ctx[sym] = row_sum

    # Pre-count Lasa seats on buy side per symbol for authenticity verification
    buy_lasa_cnt: dict[str, int] = {}
    buy_amt_by_sym: dict[str, list[tuple[str, float]]] = {}
    parsed_raw_seats: list[dict[str, Any]] = []
    for r in seat_raw:
        if not same_day(r):
            continue
        raw_sym = str(_pick_first(r, ("symbol", "ts_code", "code"), ""))
        sym = normalize_symbol(raw_sym)
        if len(sym) < 6:
            continue
        raw_side = str(_pick_first(r, ("side", "direction", "type", "bs_flag"), "")).strip().upper()
        side = "SELL" if raw_side in ("SELL", "S", "1", "2", "卖出", "卖") else "BUY"
        sname = str(_pick_first(r, ("seat_name", "dept_name", "exalter", "org_name"), "未知营业部"))[:128]
        api_tag = str(_pick_first(r, ("hot_money", "hot_money_name", "tag"), "")) or hot_money_map.get(
            sname, ""
        )
        role_type, trader_label, _desc, _meta = resolve_seat_identity(
            sname,
            alias_rows=alias_rows,
            hm_entries=local_hm_entries,
        )
        cat, display_tag = classify_lhb_seat(
            sname,
            api_tag,
            alias_rows=alias_rows,
            hm_entries=local_hm_entries,
        )
        buy_raw = _pick_first(r, ("buy_amount", "buy", "buy_amt"))
        buy_yi = _to_yi(buy_raw)
        sell_raw = _pick_first(r, ("sell_amount", "sell", "sell_amt"))
        sell_yi = _to_yi(sell_raw)
        net_raw = _pick_first(r, ("net_amount", "net_buy", "net_amt"), None)
        complete = all(
            not isinstance(x, bool) and isfinite(safe_float(x, float("nan")))
            for x in (buy_raw, sell_raw, net_raw)
        )
        net_yi = _to_yi(net_raw) if net_raw is not None else round(buy_yi - sell_yi, 3)
        complete = complete and raw_side in (
            "BUY",
            "B",
            "0",
            "买入",
            "买",
            "SELL",
            "S",
            "1",
            "2",
            "卖出",
            "卖",
        )
        key = report_key(r, trade_date_iso)
        parsed_raw_seats.append(
            {
                "sym": sym,
                "side": side,
                "sname": sname,
                "reason": key[2],
                "report_key": key,
                "amounts": tuple(safe_float(x) for x in (buy_raw, sell_raw, net_raw)),
                "rank": _pick_first(r, ("seat_idx", "rank", "seat_rank", "rank_num")),
                "role_type": role_type,
                "display_tag": display_tag,
                "cat": cat,
                "buy_yi": buy_yi,
                "sell_yi": sell_yi,
                "net_yi": net_yi,
                "amounts_complete": complete,
            }
        )

    # Check the source reports before renumbering. Repeated reasons can hide
    # a missing rank or a contradictory copy inside the multiset merge.
    reports = defaultdict(list)
    for row in parsed_raw_seats:
        rank = str(row["rank"] or "")
        sym = row["sym"]
        if not row["amounts_complete"] or abs(row["buy_yi"] - row["sell_yi"] - row["net_yi"]) > 0.00015001:
            if sym in summary_ctx:
                summary_ctx[sym]["amounts_complete"] = False
        if rank.isascii() and rank.isdigit() and len(rank) <= 3:
            row["rank"] = int(rank)
        else:
            row["rank"] = None
        reports[sym].append(
            dict(row, symbol=sym, seat_idx=row["rank"], seat_name=row["sname"], seat_category=row["cat"])
        )
    unbalanced = set()
    for sym, summary in summary_ctx.items():
        if not complete_reports(keys[sym], reports[sym]):
            summary["amounts_complete"] = False
        elif not reconciled_reports(summary, reports[sym]):
            summary["amounts_complete"] = False
            unbalanced.add(sym)
    # Persisting a cross-reason union would discard the evidence of the mismatch.
    parsed_raw_seats = _merge_reports([r for r in parsed_raw_seats if r["sym"] not in unbalanced])
    for ps in parsed_raw_seats:
        if ps["side"] == "BUY":
            sym = ps["sym"]
            if ps["role_type"] == "LASA":
                buy_lasa_cnt[sym] = buy_lasa_cnt.get(sym, 0) + 1
            buy_amt_by_sym.setdefault(sym, []).append((ps["sname"], ps["buy_yi"]))

    per_sym_side_idx: dict[tuple[str, str], int] = {}
    for ps in parsed_raw_seats:
        sym = ps["sym"]
        side = ps["side"]
        idx_key = (sym, side)
        next_idx = per_sym_side_idx.get(idx_key, 0) + 1
        per_sym_side_idx[idx_key] = next_idx

        sctx = (stock_ctx_map or {}).get(sym, {})
        sum_row = summary_ctx.get(sym, {})
        stock_amt_yi = safe_float(sctx.get("amount_yi"), 0.0)
        stock_pct = safe_float(sctx.get("pct_chg"), safe_float(sum_row.get("pct_chg"), 0.0))
        stock_turn = safe_float(sctx.get("turnover_rate"), 0.0)
        b_list = buy_amt_by_sym.get(sym, [])
        b_total = sum(x[1] for x in b_list)
        buy1_ratio = (ps["buy_yi"] / b_total) if (side == "BUY" and b_total > 0) else 0.0
        is_buy1_solo = bool(side == "BUY" and next_idx == 1 and buy1_ratio >= 0.45)

        auth = verify_seat_authenticity(
            role_type=ps["role_type"],
            trader_name=ps["display_tag"],
            norm_seat_name=normalize_seat_pattern(ps["sname"]),
            buy_wan=ps["buy_yi"] * 10000.0,
            sell_wan=ps["sell_yi"] * 10000.0,
            net_wan=ps["net_yi"] * 10000.0,
            is_buy_side=(side == "BUY"),
            is_buy1_solo=is_buy1_solo,
            buy1_ratio=buy1_ratio,
            lasa_buy_seat_count=buy_lasa_cnt.get(sym, 0),
            stock_amount_yi=stock_amt_yi,
            stock_pct_chg=stock_pct,
            stock_turnover_rate=stock_turn,
        )
        seat_rows.append(
            {
                "symbol": sym,
                "side": side,
                "seat_idx": next_idx,
                "seat_name": ps["sname"],
                "hot_money_tag": ps["display_tag"][:64],
                "seat_category": ps["cat"],
                "buy_yi": ps["buy_yi"],
                "sell_yi": ps["sell_yi"],
                "net_yi": ps["net_yi"],
                "amounts_complete": ps["amounts_complete"],
                "auth_grade": str(auth.get("auth_grade") or "NORMAL"),
                "auth_label": str(auth.get("auth_label") or ""),
            }
        )

    return summary_rows, seat_rows
