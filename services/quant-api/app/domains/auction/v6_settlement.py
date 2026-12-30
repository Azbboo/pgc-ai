"""2A settlement on the first match. No V5 return column ever receives a V6 observation."""

import json
from datetime import UTC
from decimal import Decimal, localcontext

from app.domains.market.marks import receipt_binding
from app.domains.market.sessions import CN, now_cn
from app.engines.strategy_arena.signal_prices import step_split_ratio
from app.infra.redis_client import get_redis_runtime
from app.utils.auction_observations import value_of

from .case_evidence import decode_routing
from .lease import lock_target_day
from .time_rules import next_session, utc_stamp
from .v6_evidence import BatchChanged, original_batch

FIELDS = ("open", "high", "close")
RETURNS = tuple(f"t1_{k}_from_auc_pct" for k in FIELDS)
BASE = "auc_v2"


def positive(v):
    n = value_of(v)
    return n if n and n > 0 else None


def proven_ratio(b0, b1):
    """Verify the selected branch. A neutral fallback alone cannot prove a 1:1 basis."""
    prev, close = positive(b0.get("close")), positive(b1.get("close"))
    pc, pct = positive(b1.get("prev_close")), value_of(b1.get("pct_chg"))
    if not prev:
        return None
    ratio = step_split_ratio(b0, b1)
    if pc and 0.05 <= pc / prev <= 5:
        if close and pct is not None and abs(100 * (close / pc - 1) - pct) > 2.5:
            return None
        expected = 1.0 if abs(pc / prev - 1) <= 0.0001 else pc / prev
        if expected == ratio and (pct or abs(pc / prev - 1) <= 0.65):
            return ratio, "exchange"
    f0, f1 = positive(b0.get("adj_factor")), positive(b1.get("adj_factor"))
    if (
        f0
        and f1
        and close
        and pct is not None
        and b0.get("factor_observed") is True
        and b1.get("factor_observed") is True
        and 0.05 <= f0 / f1 <= 5
        and ratio == f0 / f1
        and abs(100 * (close / (prev * ratio) - 1) - pct) <= 2.5
    ):
        return ratio, "adjustment"
    return None


def calculate(match, raw, proof):
    """Shared write and read validation, including merged partial quotes."""
    out = dict.fromkeys(RETURNS)
    out.update(status="unverified_ratio", is_big_meat=False)
    b0 = dict(close=proof["t0_close"], adj_factor=proof["factor0"], factor_observed=proof["observed0"])
    b1 = dict(
        close=raw["close"],
        prev_close=proof["t1_prev_close"],
        adj_factor=proof["factor1"],
        factor_observed=proof["observed1"],
        pct_chg=proof["pct_chg"],
    )
    if any((positive(proof[f"factor{i}"]) is not None) is not proof[f"observed{i}"] for i in (0, 1)):
        return out
    checked = proven_ratio(b0, b1)
    if not positive(match) or not checked:
        return out
    if raw["high"] and raw["high"] < max(raw["open"] or 0, raw["close"] or 0):
        return dict(out, status="invalid_high")
    ratio, source = checked
    if source == "adjustment":
        num, den = proof["factor0"], proof["factor1"]
    elif ratio == 1.0:
        num, den = 1, 1
    else:
        num, den = proof["t1_prev_close"], proof["t0_close"]
    with localcontext() as ctx:
        ctx.prec = 64
        numerator = Decimal(str(match)) * Decimal(str(num))
        denominator = Decimal(str(den))
        base = positive(numerator / denominator)
        if not base:
            return dict(out, status="invalid_base")
        out.update(buy_base=base, ratio=ratio, ratio_source=source, basis=proof, t1_bar=raw, status="partial")
        prices = {}
        for key, field in zip(RETURNS, FIELDS, strict=True):
            if positive(raw[field]):
                prices[field] = Decimal(str(raw[field])) * denominator
                out[key] = value_of(100 * (prices[field] - numerator) / numerator)
        if value_of(proof["pct_chg"]) is not None and all(out[k] is not None for k in RETURNS):
            meat = prices["high"] * 100 >= numerator * 105 and prices["close"] * 100 >= numerator * 102
            out.update(status="complete", is_big_meat=meat)
    return out


def valid_trade(proof):
    """Same positive trade and suspension proof for either side of a settled sample."""
    suspended = proof.get("is_suspended", True)
    return bool(
        (suspended is False or suspended is None)
        and positive(proof.get("vol"))
        and "amount_yi" in proof
        and all(proof.get(k) is None or positive(proof[k]) for k in ("amount", "amount_yi"))
        and positive(proof.get("close"))
    )


def _closing(bar, close):
    receipt = bar.get("close_proof")
    if not isinstance(receipt, dict) or not receipt.get("day") or not receipt.get("symbol"):
        return None
    if receipt["day"] != str(bar.get("trade_date", receipt["day"]))[:10] or (
        bar.get("symbol", receipt["symbol"]) != receipt["symbol"]
    ):
        return None
    if receipt.get("source") == "historical_before_receipts":
        if receipt.get("receipt_id") is not None:
            return None
    elif receipt.get("source") not in ("full_batch", "verified_symbol") or not receipt.get("receipt_id"):
        return None
    return dict(
        receipt,
        vol=bar.get("vol"),
        amount_yi=bar.get("amount_yi", bar.get("amount")),
        is_suspended=bar.get("is_suspended"),
        close=close,
    )


def observe(match, b0, b1, prior=None):
    prior = prior or {}
    out = dict.fromkeys(RETURNS)
    out.update(status="missing_bar", is_big_meat=False)
    if not b0 or not b1:
        return out
    old = prior.get("t1_bar", {})
    closing = [
        _closing(b0, positive(b0.get("close"))),
        _closing(b1, positive(b1.get("close")) or old.get("close")),
    ]
    if (
        not all(closing)
        or closing[0]["symbol"] != closing[1]["symbol"]
        or next_session(closing[0]["day"]) != closing[1]["day"]
    ):
        return dict(out, status="unconfirmed_close")
    for index, bar in enumerate((b0, b1)):
        if not valid_trade(closing[index]) or (bar.get("amount") is not None and not positive(bar["amount"])):
            return dict(out, status="no_trade" if index else "t0_unconfirmed_trade")
    proof = dict(
        t0_close=positive(b0.get("close")),
        t1_prev_close=positive(b1.get("prev_close")),
        pct_chg=value_of(b1.get("pct_chg")),
    )
    for i, b in enumerate((b0, b1)):
        factor = positive(b.get("adj_factor")) if b.get("factor_observed") is True else None
        proof.update({f"factor{i}": factor, f"observed{i}": factor is not None})
    raw = {k: positive(b1.get(k)) for k in FIELDS}

    def conflict(reason):
        return dict(prior, status=reason, is_big_meat=False)

    if old:
        for k in ("t0_close", "t1_prev_close", "pct_chg", "factor0", "factor1"):
            v = prior["basis"].get(k)
            if k.startswith("factor") and prior["basis"].get("observed" + k[-1]) is not True:
                continue
            if v is None:
                continue
            if proof[k] is not None and proof[k] != v:
                return conflict("conflicting_basis")
            proof[k] = v
            if k.startswith("factor"):
                proof["observed" + k[-1]] = True
        if any(v and old.get(k) and old[k] != v for k, v in raw.items()):
            return conflict("conflicting_prices")
        raw = {k: v or positive(old.get(k)) for k, v in raw.items()}
    result = calculate(match, raw, proof)
    if old and (result.get("buy_base") != prior.get("buy_base") or not result.get("t1_bar")):
        return conflict("conflicting_basis")
    if result["status"] == "unverified_ratio":
        result["basis"] = proof
    if result.get("t1_bar"):
        result["closing"] = closing
    return result


def _confirmed(row, day, at, meta):
    """A full replacement proves all rows. Partial batches require their exact symbol list."""
    proof = dict(day=day, symbol=row["symbol"], receipt_id=row["receipt_id"])
    if not row["receipt_id"]:
        first = row["first_receipt"]
        if day < at.astimezone(CN).date().isoformat() and (not first or day < str(first)[:10]):
            return dict(proof, source="historical_before_receipts")
        return None
    started, received = row["requested_at"], row["received_at"]
    if not (
        row["is_close"]
        and row["accepted"]
        and utc_stamp(day, 15, 0).replace(tzinfo=UTC) <= started <= received <= at
    ):
        return None
    if row["accepted"] == row["total"]:
        return dict(proof, source="full_batch")
    if not isinstance(meta, dict) or meta.get("trade_date") != day or meta.get("is_closed_final") is not True:
        return None
    verified = meta.get("verified_symbols")
    if (
        isinstance(verified, list)
        and all(isinstance(s, str) for s in verified)
        and meta.get("receipt_id") == row["receipt_id"]
        and meta.get("receipt_count") == row["n"]
        and meta.get("accepted") == row["accepted"] == len(set(verified)) == len(verified)
        and row["symbol"] in verified
        and meta.get("receipt_binding") == receipt_binding(meta)
    ):
        return dict(proof, source="verified_symbol")
    return None


def _bars(db, td, due, at=None, symbols=None):
    at = at or now_cn()
    # One DuckDB statement binds prices, scope and latest receipt to one snapshot generation.
    args = [td, due or td, td, due or td]
    restriction = ""
    if symbols is not None:
        restriction = " WHERE s.symbol IN (SELECT unnest(?::VARCHAR[]))"
        args.append(symbols)
    rows = getattr(db, "olap", db).fetchall_dicts(
        """WITH receipts AS (
             SELECT *,count(*) OVER (PARTITION BY trade_date) n FROM market_feed_receipts
             WHERE trade_date IN (?,?) QUALIFY row_number() OVER (PARTITION BY trade_date ORDER BY rowid DESC)=1
           ), quotes AS (
             SELECT *,count(*) OVER (PARTITION BY trade_date) total FROM screener_daily_snapshot
             WHERE trade_date IN (?,?))
        SELECT s.trade_date,s.symbol,s.open,s.high,s.close,s.prev_close,s.pct_chg,s.vol,s.amount_yi,s.total,
               a.adj_factor,a.adj_factor>0 AS factor_observed,f.is_suspended,
               b.receipt_id,b.requested_at,b.received_at,b.is_close,b.accepted,b.n,
               (SELECT min(trade_date) FROM market_feed_receipts) first_receipt
        FROM quotes s LEFT JOIN stock_adj_factors a
          ON s.trade_date=a.trade_date AND s.symbol=a.symbol
        LEFT JOIN stock_fundamental_risk f ON s.trade_date=f.as_of_date AND s.symbol=f.symbol
        LEFT JOIN receipts b ON s.trade_date=b.trade_date"""
        + restriction,
        args,
    )
    batches, results = {}, {}
    for row in rows:
        day = str(row["trade_date"])[:10]
        if day not in batches and row["is_close"] and row["accepted"] != row["total"]:
            batches[day] = get_redis_runtime().get_json(f"pgc:screener:last_sync:{day}")
        row["close_proof"] = _confirmed(row, day, at, batches.get(day))
        results[(day, row["symbol"])] = row
    return results


def _save(tx, td, due, row, routing, bars, sealed, stamp):
    sym = row["symbol"]
    part = routing["v6_original"]
    origin = part["origin"]
    oid = f"a2_{td}_{sym}"
    prior = tx.fetchone_dict(
        "SELECT * FROM auction_ai_outcomes WHERE trade_date=? AND UPPER(symbol)=?", [td, sym]
    )
    prev = decode_routing(prior["feature_vector_json"]) if prior else {}
    identity = dict(
        scorer_version="v6",
        settlement_base_version=BASE,
        batch_id=routing["batch_id"],
        candidate_id=row["candidate_id"],
        trade_date=td,
        symbol=sym,
        t1_date=due,
        main_pool_rank=part["main_pool_rank"],
        m_price=part["frozen_match"]["m_price"],
        dual_ai_raw=row["dual_ai_raw"],
    )
    if prior:
        if (
            prior["outcome_id"] != oid
            or not prev
            or any(prev.get(k) != v for k, v in identity.items())
            or any(prior["t1_" + k + "_pct"] is not None for k in FIELDS)
        ):
            raise BatchChanged("Conflicting outcome version or original")
        if prev.get("status") == "complete":
            return False, False
    b0, b1 = bars.get((td, sym)), bars.get((due, sym))
    obs = observe(identity["m_price"], b0, b1, prev)
    if prev.get("t1_bar") and not obs.get("t1_bar"):
        obs = {**prev, "status": obs["status"]}
    fv = dict(identity, **obs)
    fv.update(
        auc_pct_chg=origin["auc_pct_chg"],
        role_label=origin["brief"]["role_label"],
        prev_boards=origin["brief"]["prev_boards"],
    )
    pending = fv["status"] != "complete"
    if not pending:
        # A completed record will never be overwritten. Require the exact reader's validation first.
        from .v6_samples import _complete

        sample = dict(
            outcome_id=oid,
            symbol=sym,
            audited_at=stamp,
            is_big_meat=fv["is_big_meat"],
            t1_open_pct=None,
            t1_high_pct=None,
            t1_close_pct=None,
        )
        if not _complete(sample, td, due, fv, (row, routing)):
            raise BatchChanged("Inconsistent settlement evidence")
    if prev == fv:
        return False, pending
    data = json.dumps(fv, ensure_ascii=False, allow_nan=False)
    if prior:
        tx.execute(
            """UPDATE auction_ai_outcomes SET feature_vector_json=?, is_big_meat=?, audited_at=?,
                      is_t0_zt=? WHERE outcome_id=?""",
            [data, fv["is_big_meat"], stamp, sealed, oid],
        )
    else:
        tx.execute(
            """INSERT INTO auction_ai_outcomes
            (outcome_id,trade_date,symbol,entry_strategy,ai_prob,hunter_score,sector_score,
             t1_open_pct,t1_high_pct,t1_close_pct,is_t0_zt,is_big_meat,feature_vector_json,audited_at)
            VALUES (?,?,?,?,?,?,?,NULL,NULL,NULL,?,?,?,?)""",
            [
                oid,
                td,
                sym,
                "auction_hunter",
                row["dual_ai_prob"],
                row["hunter_score"],
                row["sector_score"],
                sealed,
                fv["is_big_meat"],
                data,
                stamp,
            ],
        )
    return True, pending


def settle_v6(db, end, at):
    days = db.fetchall_tuples(
        """SELECT DISTINCT trade_date FROM auction_candidates_daily
        WHERE is_frozen AND LEFT(candidate_id,5)='auc6_' AND trade_date<=?
        AND verdict_tier!='LOCKED_LIMIT' ORDER BY trade_date""",
        [end],
    )
    result = {"settled": 0, "unchanged": 0, "pending": 0, "conflicts": []}
    for (day,) in db.fetchall_tuples(
        """SELECT DISTINCT c.trade_date FROM auction_candidates_daily c
        JOIN auction_ai_outcomes o ON o.trade_date=c.trade_date AND UPPER(o.symbol)=UPPER(c.symbol)
        WHERE c.is_frozen AND c.trade_date<=? AND LEFT(c.candidate_id,5)<>'auc6_'
        AND LEFT(o.outcome_id,3)='a2_'""",
        [end],
    ):
        result["conflicts"].append(dict(trade_date=str(day)[:10], reason="V6 outcome on legacy original"))
    for (day,) in days:
        td = str(day)[:10]
        due = next_session(td)
        if not due or due > end.isoformat():
            continue
        symbols = [
            sym
            for (sym,) in db.fetchall_tuples(
                "SELECT symbol FROM auction_candidates_daily WHERE trade_date=? AND is_frozen", [td]
            )
        ]
        bars = _bars(db, td, due, at, symbols)
        sealed = {
            s
            for (s,) in db.fetchall_tuples(
                "SELECT symbol FROM limit_pool_history WHERE trade_date=? AND limit_type='u' AND NOT is_break",
                [td],
            )
        }
        try:
            with db.oltp_transaction() as tx:
                lock_target_day(tx, td)
                _, batch = original_batch(tx, td, at)
                updates = [
                    _save(
                        tx,
                        td,
                        due,
                        r,
                        route,
                        bars,
                        r["symbol"] in sealed,
                        at.astimezone(UTC).replace(tzinfo=None),
                    )
                    for _, r, _, route in batch
                    if route["v6_original"]["main_pool_eligible"]
                ]
        except BatchChanged as exc:
            result["conflicts"].append({"trade_date": td, "reason": str(exc)})
            continue
        for written, pending in updates:
            result["settled" if written else "unchanged"] += 1
            result["pending"] += int(pending)
    return result


def combine_settlement(old, new):
    if not any(new.values()):
        return old
    if not old["has_settleable"]:
        old["calibration_needed"] = False
    pending = new["pending"] + len(new["conflicts"])
    old.update(
        v6=new,
        v5_settled=old["settled"],
        settled=old["settled"] + new["settled"],
        unchanged=old["unchanged"] + new["unchanged"],
        has_settleable=True,
        pending_missing_bars=old["pending_missing_bars"] + pending,
        complete=old["complete"] and not pending,
    )
    old["outcome_state"] = (
        "version_conflict"
        if new["conflicts"]
        else "pending_bars"
        if not old["complete"]
        else "settled"
        if old["settled"]
        else "already_settled"
    )
    return old


def reserve_day(tx, td, sym=None):
    lock_target_day(tx, td)
    if tx.fetch_scalar(
        """SELECT 1 FROM auction_candidates_daily WHERE trade_date=? AND is_frozen
                           AND LEFT(candidate_id,5)='auc6_' LIMIT 1""",
        [td],
    ):
        return True
    return bool(
        tx.fetch_scalar(
            "SELECT 1 FROM auction_ai_outcomes WHERE trade_date=? AND LEFT(outcome_id,3)='a2_'"
            + (" AND UPPER(symbol)=?" if sym else "")
            + " LIMIT 1",
            [td, sym] if sym else [td],
        )
    )
