"""Classify malformed and rejected hot lists before the common row flattener."""

import re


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
            if items and not any(isinstance(row, list) and row for row in items):
                return filtered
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
