"""Page first, validate original, maturity and completeness before applying any quota."""

from datetime import UTC
from decimal import Decimal

from app.utils.auction_observations import value_of

from .case_evidence import decode_routing
from .time_rules import next_session, utc_stamp
from .v6_evidence import BatchChanged, original_batch
from .v6_settlement import BASE, FIELDS, RETURNS, positive, proven_ratio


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
    raw = fv["t1_bar"]
    proof = fv.get("basis")
    if not isinstance(proof, dict) or proven_ratio(
        dict(close=proof.get("t0_close"), adj_factor=proof.get("factor0")),
        dict(
            close=raw.get("close"),
            prev_close=proof.get("t1_prev_close"),
            adj_factor=proof.get("factor1"),
            pct_chg=proof.get("pct_chg"),
        ),
    ) != (fv["ratio"], fv["ratio_source"]):
        return False
    base = Decimal(str(fv["m_price"])) * Decimal(str(fv["ratio"]))
    if float(base) != fv["buy_base"] or not all(positive(raw.get(k)) for k in FIELDS):
        return False
    prices = [Decimal(str(raw[k])) for k in FIELDS]
    if prices[1] < max(prices) or any(
        float(100 * (v / base - 1)) != fv[k] for k, v in zip(RETURNS, prices, strict=True)
    ):
        return False
    return (prices[1] >= base * Decimal("1.05") and prices[2] >= base * Decimal("1.02")) == row["is_big_meat"]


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
