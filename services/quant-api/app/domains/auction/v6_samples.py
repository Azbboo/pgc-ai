"""Page first, validate original, maturity and completeness before applying any quota."""

from datetime import UTC, timedelta

from app.utils.auction_observations import value_of

from .case_evidence import decode_routing
from .time_rules import next_session, utc_stamp
from .v6_evidence import BatchChanged, original_batch
from .v6_settlement import BASE, FIELDS, RETURNS, calculate, positive, valid_trade


def _complete(row, td, due, fv, origin):
    if not fv or not origin:
        return False
    candidate, routing = origin
    sym = row["symbol"]
    part = routing["v6_original"]
    if (
        row["outcome_id"] != f"a2_{td}_{sym}"
        or fv.get("status") != "complete"
        or fv.get("trade_date") != td
        or fv.get("t1_date") != due
        or fv.get("symbol") != sym
        or fv.get("scorer_version") != "v6"
        or fv.get("settlement_base_version") != BASE
        or fv.get("batch_id") != routing["batch_id"]
        or fv.get("candidate_id") != candidate["candidate_id"]
        or fv.get("main_pool_rank") != part["main_pool_rank"]
        or not part["main_pool_eligible"]
        or fv.get("m_price") != part["frozen_match"]["m_price"]
        or fv.get("dual_ai_raw") != candidate["dual_ai_raw"]
        or value_of(fv.get("dual_ai_raw")) is None
        or not 0 <= fv["dual_ai_raw"] <= 100
        or fv.get("is_big_meat") is not row["is_big_meat"]
        or fv.get("auc_pct_chg") != part["frozen_match"]["auc_pct_chg"]
        or any(row["t1_" + k + "_pct"] is not None for k in FIELDS)
        or any(value_of(fv.get(k)) is None for k in RETURNS)
        or fv.get("ratio_source") not in ("exchange", "adjustment")
        or not positive(fv.get("ratio"))
        or not isinstance(fv.get("t1_bar"), dict)
        or not positive(fv.get("buy_base"))
    ):
        return False
    closing = fv.get("closing")
    if not isinstance(closing, list) or len(closing) != 2:
        return False
    closes = (fv["basis"]["t0_close"], fv["t1_bar"]["close"])
    for day, proof, close in zip((td, due), closing, closes, strict=True):
        if not isinstance(proof, dict) or proof.get("symbol") != sym or proof.get("day") != day:
            return False
        if not valid_trade(proof) or proof["close"] != close:
            return False
        if proof.get("source") == "historical_before_receipts":
            if proof.get("receipt_id") is not None or row["audited_at"] < utc_stamp(day, 0, 0) + timedelta(
                days=1
            ):
                return False
        elif proof.get("source") not in ("full_batch", "verified_symbol") or not proof.get("receipt_id"):
            return False
    computed = calculate(fv["m_price"], fv["t1_bar"], fv["basis"])
    return all(fv.get(k) == v for k, v in computed.items())


def samples(db, *, before_day, closed, cutoff, limit=None, days=None, inclusive=False):
    offset, result, seen, dates = 0, [], set(), set()
    op = "<=" if inclusive else "<"
    at = cutoff.replace(tzinfo=UTC)
    last, batch = None, {}
    while True:
        page = db.fetchall_dicts(
            rf"""
            SELECT *, COUNT(*) OVER (PARTITION BY trade_date,UPPER(symbol)) AS copies
            FROM auction_ai_outcomes WHERE outcome_id LIKE 'a2\_%' ESCAPE '\'
              AND trade_date < ? AND audited_at {op} ?
            ORDER BY trade_date DESC, outcome_id LIMIT 256 OFFSET ?""",
            [before_day, cutoff, offset],
        )
        for r in page:
            td = str(r["trade_date"])[:10]
            due = next_session(td)
            key = (td, r["symbol"].upper())
            if (
                not due
                or due > closed
                or key in seen
                or r["copies"] != 1
                or r["audited_at"] < utc_stamp(due, 15, 5)
            ):
                continue
            if td != last:
                last = td
                try:
                    _, originals = original_batch(db, td, at)
                    batch = {c["symbol"]: (c, route) for _, c, _, route in originals}
                except BatchChanged:
                    batch = {}
            fv = decode_routing(r["feature_vector_json"])
            try:
                valid = _complete(r, td, due, fv, batch.get(r["symbol"]))
            except (KeyError, ValueError, TypeError, ArithmeticError):
                valid = False
            if not valid:
                continue
            dates.add(td)
            if days and len(dates) > days:
                return result
            seen.add(key)
            result.append(dict(r, trade_date=td, fv=fv))
            if limit and len(result) >= limit:
                return result
        if len(page) < 256:
            return result
        offset += len(page)
