"""2A settlement on the first match. No V5 return column ever receives a V6 observation."""

import json
from datetime import UTC
from decimal import Decimal

from app.engines.strategy_arena.signal_prices import step_split_ratio
from app.utils.auction_observations import value_of

from .case_evidence import decode_routing
from .lease import lock_target_day
from .time_rules import next_session
from .v6_evidence import BatchChanged, original_batch

FIELDS = ("open", "high", "close")
RETURNS = tuple(f"t1_{k}_from_auc_pct" for k in FIELDS)
BASE = "auc_v2"


def positive(v):
    n = value_of(v)
    return n if n and n > 0 else None


def proven_ratio(b0, b1):
    """Recheck which branch of step_split_ratio supplied a ratio, including a true 1."""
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
        and 0.05 <= f0 / f1 <= 5
        and ratio == f0 / f1
        and abs(ratio - 1) > 0.0001
        and abs(100 * (close / (prev * ratio) - 1) - pct) <= 2.5
    ):
        return ratio, "adjustment"
    return None


def observe(match, b0, b1, prior=None):
    prior = prior or {}
    out = dict.fromkeys(RETURNS)
    out.update(status="missing_bar", is_big_meat=False)
    if not b1:
        return out
    if b1.get("is_suspended") or ("vol" in b1 and not positive(b1["vol"])):
        return dict(out, status="no_trade")
    proof = proven_ratio(b0 or {}, b1)
    if not proof or not positive(match):
        return dict(out, status="unverified_ratio")
    ratio, source = proof
    base = Decimal(str(match)) * Decimal(str(ratio))
    if not positive(base):
        return dict(out, status="invalid_base")
    if prior.get("buy_base") and prior["buy_base"] != float(base):
        return dict(out, status="conflicting_basis")
    old = prior.get("t1_bar", {})
    raw = {k: positive(b1.get(k)) for k in FIELDS}
    if old and any(v and old.get(k) and old[k] != v for k, v in raw.items()):
        return dict(out, status="conflicting_prices")
    raw = {k: v or positive(old.get(k)) for k, v in raw.items()}
    if raw["high"] and raw["high"] < max(raw["open"] or 0, raw["close"] or 0):
        return dict(out, status="invalid_high")
    evidence = dict(
        t0_close=positive(b0.get("close")),
        t1_prev_close=positive(b1.get("prev_close")),
        factor0=positive(b0.get("adj_factor")),
        factor1=positive(b1.get("adj_factor")),
        pct_chg=value_of(b1.get("pct_chg")),
    )
    out.update(
        buy_base=float(base), ratio=ratio, ratio_source=source, basis=evidence, t1_bar=raw, status="partial"
    )
    for key, field in zip(RETURNS, FIELDS, strict=True):
        if raw[field]:
            out[key] = value_of(100 * (Decimal(str(raw[field])) / base - 1))
    if all(out[k] is not None for k in RETURNS):
        meat = Decimal(str(raw["high"])) >= base * Decimal("1.05") and Decimal(
            str(raw["close"])
        ) >= base * Decimal("1.02")
        out.update(status="complete", is_big_meat=meat)
    return out


def _bars(db, td, due):
    return {
        (str(r["trade_date"])[:10], r["symbol"]): r
        for r in db.fetchall_dicts(
            """
        SELECT s.trade_date,s.symbol,s.open,s.high,s.close,s.prev_close,s.pct_chg,s.vol,
               coalesce(a.adj_factor,s.adj_factor) AS adj_factor,f.is_suspended
        FROM screener_daily_snapshot s LEFT JOIN stock_adj_factors a
          ON s.trade_date=a.trade_date AND s.symbol=a.symbol
        LEFT JOIN stock_fundamental_risk f ON s.trade_date=f.as_of_date AND s.symbol=f.symbol
        WHERE s.trade_date IN (?,?)""",
            [td, due or td],
        )
    }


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
        bars = _bars(db, td, due)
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
