"""Validate exactly the examples selected before the opening decision."""

import json
from datetime import date
from hashlib import sha256

from app.utils.auction_observations import value_of


def decode_routing(value) -> dict | None:
    try:
        data = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def case_digest(cases: list[dict]) -> str:
    encoded = json.dumps(cases, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return sha256(encoded.encode("utf-8")).hexdigest()


def _complete(case, td):
    if not isinstance(case, dict):
        return False
    for key in ("outcome_id", "trade_date", "symbol", "entry_strategy", "record_type"):
        if not isinstance(case.get(key), str) or not case[key].strip():
            return False
    day = date.fromisoformat(case["trade_date"])
    if day.isoformat() != case["trade_date"] or day >= date.fromisoformat(td):
        return False
    for key in ("t0_o2c_pct", "t1_open_pct", "t1_close_pct"):
        if type(case.get(key)) not in (int, float) or value_of(case[key]) is None:
            return False
    return all(type(case.get(k)) is bool for k in ("is_t0_zt", "is_big_meat"))


def verified_cases(td: str, references, routing: dict | None) -> list[dict] | None:
    if routing is None or routing.get("case_inputs_invalid"):
        return None
    try:
        expected = json.loads(references) if isinstance(references, str) else references
        cases = routing.get("case_inputs", [])
        if not isinstance(cases, list) or not all(_complete(c, td) for c in cases):
            return None
        if [case["outcome_id"] for case in cases] != expected:
            return None
        digest = case_digest(cases)
        if "case_inputs_sha256" in routing and routing["case_inputs_sha256"] != digest:
            return None
        return cases
    except (TypeError, ValueError, OverflowError):
        return None
