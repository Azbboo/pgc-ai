"""Validate exactly the examples selected before the opening decision."""

import json
from datetime import date
from hashlib import sha256

from app.utils.auction_observations import value_of
from app.utils.math_safe import safe_float

from .time_rules import prior_session, utc_stamp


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
    fields = ("t0_o2c_pct", "t1_open_pct", "t1_close_pct")
    if case["outcome_id"].startswith("a2_"):
        if (case.get("scorer_version") != "v6" or case.get("settlement_base_version") != "auc_v2"
                or case["trade_date"] >= (prior_session(td) or "")):
            return False
        fields = ("t1_open_from_auc_pct", "t1_high_from_auc_pct", "t1_close_from_auc_pct")
    for key in fields:
        if type(case.get(key)) not in (int, float) or value_of(case[key]) is None:
            return False
    return all(type(case.get(k)) is bool for k in ("is_t0_zt", "is_big_meat"))


def checked_inputs(td: str, references, cases) -> list[dict] | None:
    """Check the selector output before its first write, without trusting an archived copy."""
    try:
        expected = json.loads(references) if isinstance(references, str) else references
        if not isinstance(cases, list) or not all(_complete(c, td) for c in cases):
            return None
        return cases if [case["outcome_id"] for case in cases] == expected else None
    except (TypeError, ValueError, OverflowError):
        return None


def _legacy_matches(db, td: str, cases: list[dict]) -> bool:
    # As in retrieve_similar_cases, T+1 must have closed before this opening.
    previous = prior_session(td)
    if db is None or not previous:
        return False
    ids = [case["outcome_id"] for case in cases]
    placeholders = ",".join("?" for _ in ids)
    try:
        rows = db.fetchall_dicts(
            f"""SELECT outcome_id, CAST(trade_date AS VARCHAR) AS trade_date, symbol, entry_strategy,
                       t0_o2c_pct, t1_open_pct, t1_close_pct, is_t0_zt, is_big_meat
                FROM auction_ai_outcomes
                WHERE outcome_id IN ({placeholders}) AND trade_date < ?
                  AND audited_at < ? AND t1_close_pct IS NOT NULL AND LEFT(outcome_id,3)<>'a2_' """,
            [*ids, previous, utc_stamp(td, 9, 15)],
        )
    except Exception:
        # A missing or unavailable independent source cannot authenticate legacy evidence.
        return False
    originals = {}
    for row in rows:
        oid = str(row["outcome_id"])
        originals[oid] = {
            "outcome_id": oid,
            "trade_date": str(row["trade_date"])[:10],
            "record_type": "历史复算" if oid.startswith("cs_") else "原始竞价跟踪",
            "symbol": str(row["symbol"]),
            "entry_strategy": str(row["entry_strategy"]),
            "t0_o2c_pct": round(safe_float(row.get("t0_o2c_pct"), 0.0), 2),
            "t1_open_pct": round(safe_float(row.get("t1_open_pct"), 0.0), 2),
            "t1_close_pct": round(safe_float(row.get("t1_close_pct"), 0.0), 2),
            "is_t0_zt": bool(row.get("is_t0_zt")),
            "is_big_meat": bool(row.get("is_big_meat")),
        }
    return len(originals) == len(ids) and cases == [originals.get(oid) for oid in ids]


def verified_cases(td: str, references, routing: dict | None, *, db=None) -> list[dict] | None:
    if routing is None or routing.get("case_inputs_invalid"):
        return None
    cases = checked_inputs(td, references, routing.get("case_inputs", []))
    if cases is None:
        return None
    if "case_inputs_sha256" not in routing:
        return cases if not cases or _legacy_matches(db, td, cases) else None
    digest = routing["case_inputs_sha256"]
    if not isinstance(digest, str) or not digest:
        return None
    try:
        return cases if digest == case_digest(cases) else None
    except (TypeError, ValueError, OverflowError):
        return None
