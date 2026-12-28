"""Classify malformed and rejected hot lists before the common row flattener."""

import math
import re

from app.utils.market_symbols import normalize_symbol

from .lhb_bundle import _pick_first


def hotstock_problem(body) -> tuple[str, int | None] | None:
    if isinstance(body, dict):
        code = body.get("code")
        # Preserve the adapter's existing 401/403 handling and endpoint switches.
        if str(code) in {"401", "403"}:
            return None
        if code is not None and code is not True and str(code) not in {"0", "200"}:
            bounded = re.fullmatch(r"-?[0-9]{1,9}", str(code))
            return "biz_rejected", int(code) if bounded else None
        data = body.get("data", body)
    else:
        data = body

    invalid = ("invalid_schema", None)
    filtered = ("all_filtered", None)
    if isinstance(data, dict):
        if "items" in data or "fields" in data:
            fields, items = data.get("fields"), data.get("items")
            if (
                fields is None
                and isinstance(items, list)
                and items
                and not any(isinstance(v, list) for v in items)
            ):
                return filtered
            if not isinstance(items, list) or not isinstance(fields, list):
                return invalid
            if not all(isinstance(f, str) and f.strip() for f in fields) or len(set(fields)) != len(fields):
                return invalid
            if items and not fields:
                return invalid
            if items:
                rows = [row for row in items if isinstance(row, list) and len(row) == len(fields)]
                if not rows:
                    return filtered
                data["items"] = rows
            return None
        if "records" in data or "list" in data:
            data = data.get("records", data.get("list"))
        elif "data" in body and data.keys() & {"s", "symbol", "ts_code", "code", "stock_code"}:
            return None
    if not isinstance(data, list):
        return invalid
    if data and not any(isinstance(row, dict) for row in data):
        return filtered
    return None


def _number(raw):
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
        raise ValueError
    number = float(raw)
    if not math.isfinite(number):
        raise ValueError
    return number


def ranked_row(row, position):
    """Validate each consumed field before a successful probe can clear the cooldown."""
    if not isinstance(row, dict):
        return None
    raw = _pick_first(row, ("s", "symbol", "ts_code", "code", "stock_code"))
    if not isinstance(raw, (int, str)) or (isinstance(raw, int) and not 100000 <= raw <= 999999):
        return None
    sym = normalize_symbol(raw)
    if not re.fullmatch(r"[034689][0-9]{5}\.(?:SH|SZ|BJ)", sym) or normalize_symbol(sym[:6]) != sym:
        return None
    name = _pick_first(row, ("n", "name", "stock_name", "sec_name"), sym[:6])
    tag = _pick_first(row, ("tag", "concept", "reason", "hot_tag", "source"), "")
    if not isinstance(name, str) or not isinstance(tag, str):
        return None
    try:
        rank = int(_number(_pick_first(row, ("rank", "hot_rank", "rank_num", "order"), position)))
        change = int(_number(_pick_first(row, ("rank_change", "change", "rank_chg", "chg_rank"), 0)))
        heat = _number(
            _pick_first(row, ("value", "heat_score", "hot_value", "heat", "score", "popularity"), 0)
        )
    except (ValueError, OverflowError):
        return None
    return dict(
        source="meoz_hot",
        source_label="全网人气榜",
        symbol=sym,
        code=sym[:6],
        name=name[:32],
        _raw_rank=max(1, rank),
        rank_change=change,
        heat_score=round(heat, 1),
        heat_tag=tag[:64],
    )
