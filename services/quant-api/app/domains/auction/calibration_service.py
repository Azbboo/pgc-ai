"""15:35 Call-Auction Outcome Settlement, Probability Band Calibration & 120d Cold-Start Backfill."""

from __future__ import annotations

import json
import threading
from datetime import UTC, date, datetime
from typing import Any

from app.domains.market.sessions import closed_through
from app.engines.call_auction import compute_sector_strength_v3, score_auction_hunter_candidates
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import has_match, value_of
from app.utils.math_safe import safe_float, safe_pct_change

from .time_rules import frozen_row_at_call, next_session, now_cn, prior_session, utc_stamp

_SETTLE_LOCK = threading.RLock()

_BAND_DEFS: list[tuple[str, float, float, float]] = [
    ("0_40", 0.0, 40.0, 30.0),
    ("40_50", 40.0, 50.0, 45.0),
    ("50_60", 50.0, 60.0, 55.0),
    ("60_70", 60.0, 70.0, 65.0),
    ("70_80", 70.0, 80.0, 75.0),
    ("80_100", 80.0, 101.0, 88.0),
]


def _band_for_prob(prob: float) -> str:
    for key, lo, hi, _mid in _BAND_DEFS:
        if lo <= prob < hi:
            return key
    return "80_100" if prob >= 80.0 else "0_40"


def get_latest_calibration_map(db: DuckDBClient, *, opening_day: str | None = None) -> dict[str, float]:
    """Return latest `{band_key: band_adjust}` from OLTP `auction_calibration_bands`."""
    day_bound = opening_day or now_cn().date().isoformat()
    cutoff = utc_stamp(opening_day, 9, 15) if opening_day else datetime.now(UTC).replace(tzinfo=None)
    op = "<" if opening_day else "<="
    rows = db.fetchall_dicts(
        f"""
        SELECT band_key, sample_count, band_adjust FROM (
          SELECT band_key, sample_count, band_adjust, DENSE_RANK() OVER (ORDER BY as_of_date DESC) AS pos
          FROM auction_calibration_bands WHERE as_of_date {op} ? AND updated_at < ?
        ) latest WHERE pos=1
        """,
        [day_bound, cutoff],
    )
    out: dict[str, float] = {}
    for r in rows:
        if int(r.get("sample_count") or 0) >= 20:
            out[str(r["band_key"])] = round(safe_float(r.get("band_adjust"), 0.0), 1)
    return out


def _same_outcome(existing: dict[str, Any] | None, vals: dict[str, Any]) -> bool:
    if not existing or str(existing.get("outcome_id") or "").startswith("cs_"):
        return False
    return all(
        existing.get(k) == vals[k]
        for k in (
            "entry_strategy", "ai_prob", "hunter_score", "sector_score",
            "t0_o2c_pct", "t1_open_pct", "t1_high_pct", "t1_close_pct",
            "is_t0_zt", "is_big_meat", "feature_vector_json",
        )
    )


def _calibration_needed(db: DuckDBClient, end: date, now: datetime) -> bool:
    latest_out = db.fetch_scalar(
        """SELECT MAX(o.audited_at) FROM auction_ai_outcomes o
           JOIN auction_candidates_daily c ON c.trade_date=o.trade_date AND c.symbol=o.symbol
           WHERE o.t1_close_pct IS NOT NULL AND o.trade_date<? AND o.audited_at<=?
             AND LEFT(o.outcome_id,3)<>'cs_' AND c.is_frozen=TRUE AND c.verdict_tier!='LOCKED_LIMIT'""",
        [end, now],
    )
    if not latest_out:
        return False
    latest_cal = db.fetch_scalar(
        "SELECT MAX(updated_at) FROM auction_calibration_bands WHERE as_of_date = ?",
        [end],
    )
    return latest_cal is None or latest_cal < latest_out


def _settle_summary(
    *, settled: int, unchanged: int, pending: int, cal_needed: bool, has_settleable: bool,
    t0_day: str, t1_due_day: str | None, eligible: dict[str, int], excluded: dict[str, int],
    t0_s: int = 0, t0_m: int = 0, t1_s: int = 0, t1_m: int = 0,
) -> dict[str, Any]:
    state = (
        "pending_bars" if pending
        else "settled" if settled
        else "already_settled" if unchanged
        else "no_settleable_targets"
    )
    return {
        "settled": settled, "unchanged": unchanged, "pending_missing_bars": pending,
        "complete": pending == 0, "has_settleable": has_settleable,
        "calibration_needed": cal_needed, "outcome_state": state,
        "t0_day": t0_day, "t1_due_day": t1_due_day,
        "t0_eligible": eligible.get(t0_day, 0), "t0_settled": t0_s, "t0_missing_bars": t0_m,
        "t0_missing_archive": int(eligible.get(t0_day, 0) == 0),
        "t0_excluded": excluded.get(t0_day, 0),
        "t1_eligible": eligible.get(t1_due_day or "", 0), "t1_settled": t1_s, "t1_missing_bars": t1_m,
        "t1_missing_archive": int(bool(t1_due_day) and eligible.get(t1_due_day or "", 0) == 0),
        "t1_excluded": excluded.get(t1_due_day or "", 0),
    }


def settle_auction_outcomes(db: DuckDBClient, *, trade_date: str | None = None) -> dict[str, Any]:
    """Settle T+0 (open-to-close) & T+1 outcomes for frozen `auction_candidates_daily`."""
    if getattr(db, "read_only", False):
        return {"settled": 0, "reason": "read_only", "complete": False}

    at = now_cn()
    end = closed_through(at)
    if trade_date:
        end = min(end, date.fromisoformat(trade_date))
    t0_day, t1_due_day = end.isoformat(), prior_session(end.isoformat())
    due_days = [d for d in (t0_day, t1_due_day) if d]
    ph_due = ",".join("?" for _ in due_days)

    with _SETTLE_LOCK:
        day_rows = db.fetchall_dicts(
            f"SELECT CAST(trade_date AS VARCHAR) AS td, is_frozen, verdict_tier, created_at, updated_at FROM auction_candidates_daily WHERE trade_date IN ({ph_due})",
            due_days,
        )
        excluded_by_day: dict[str, int] = {d: 0 for d in due_days}
        eligible_by_day: dict[str, int] = {d: 0 for d in due_days}
        for r in day_rows:
            d = str(r["td"])[:10]
            ok = bool(r.get("is_frozen")) and r.get("verdict_tier") != "LOCKED_LIMIT" and frozen_row_at_call(d, r.get("created_at"), r.get("updated_at"), at)
            (eligible_by_day if ok else excluded_by_day)[d] += 1

        cand_rows = [
            r
            for r in db.fetchall_dicts(
                f"""SELECT c.candidate_id, CAST(c.trade_date AS VARCHAR) AS td, c.symbol, c.strategy_tags_json,
                           c.hunter_score, c.sector_score, c.dual_ai_prob, c.seal_state, c.verdict_tier,
                           c.created_at, c.updated_at
                    FROM auction_candidates_daily c
                    LEFT JOIN auction_ai_outcomes o
                      ON o.trade_date = c.trade_date AND UPPER(o.symbol) = UPPER(c.symbol) AND LEFT(o.outcome_id,3)<>'cs_'
                    WHERE c.is_frozen = TRUE AND c.trade_date <= ? AND c.verdict_tier != 'LOCKED_LIMIT'
                      AND (c.trade_date IN ({ph_due}) OR o.outcome_id IS NULL OR o.t1_close_pct IS NULL)
                    ORDER BY c.trade_date DESC, c.symbol""",
                [end, *due_days],
            )
            if frozen_row_at_call(str(r["td"])[:10], r.get("created_at"), r.get("updated_at"), at)
        ]
        now = at.astimezone(UTC).replace(tzinfo=None)
        if not cand_rows:
            return _settle_summary(
                settled=0, unchanged=0, pending=0, cal_needed=_calibration_needed(db, end, now),
                has_settleable=False, t0_day=t0_day, t1_due_day=t1_due_day,
                eligible=eligible_by_day, excluded=excluded_by_day,
            )

        min_td = min(str(r["td"])[:10] for r in cand_rows)
        bars_map = {
            (str(r["td"])[:10], str(r["symbol"]).upper()): r
            for r in db.fetchall_dicts(
                "SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, open, high, close, prev_close FROM screener_daily_snapshot WHERE trade_date >= ? AND trade_date <= ?",
                [min_td, end],
            )
        }
        zt_set = {
            (str(r["td"])[:10], str(r["symbol"]).upper())
            for r in db.fetchall_dicts(
                "SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol FROM limit_pool_history WHERE trade_date >= ? AND trade_date <= ? AND limit_type = 'u' AND is_break = FALSE",
                [min_td, end],
            )
        }

        settled = unchanged = pending = t0_s = t0_m = t1_s = t1_m = 0
        for c in cand_rows:
            td, sym = str(c["td"])[:10], str(c["symbol"]).upper()
            td1 = next_session(td)
            t1_due = bool(td1 and td1 <= t0_day)
            d_obj = date.fromisoformat(td)
            b0 = bars_map.get((td, sym))
            o0, c0 = (safe_float(b0.get("open")), safe_float(b0.get("close"))) if b0 else (0.0, 0.0)
            if not b0 or o0 <= 0 or c0 <= 0:
                existing_out = db.fetchone_dict(
                    "SELECT t1_close_pct FROM auction_ai_outcomes WHERE trade_date=? AND UPPER(symbol)=? AND LEFT(outcome_id,3)<>'cs_' LIMIT 1",
                    [d_obj, sym],
                )
                if existing_out and (not t1_due or existing_out.get("t1_close_pct") is not None):
                    unchanged += 1
                    t0_s += int(td == t0_day)
                    t1_s += int(td == t1_due_day and existing_out.get("t1_close_pct") is not None)
                    continue
                pending += 1
                t0_m += int(td == t0_day)
                continue
            t0_o2c, is_t0_zt = round(safe_pct_change(c0, o0), 2), (td, sym) in zt_set
            t1_open = t1_high = t1_close = None
            if t1_due and (b1 := bars_map.get((td1, sym))):
                o1, h1, c1 = safe_float(b1.get("open")), safe_float(b1.get("high")), safe_float(b1.get("close"))
                pc1 = safe_float(b1.get("prev_close"), 0.0)
                t1_base = pc1 if pc1 > 0 else c0
                t1_open = round(safe_pct_change(o1, t1_base), 2) if o1 > 0 else None
                t1_high = round(safe_pct_change(h1, t1_base), 2) if h1 > 0 else None
                t1_close = round(safe_pct_change(c1, t1_base), 2) if c1 > 0 else None
            try:
                tags = json.loads(str(c.get("strategy_tags_json") or "[]"))
            except Exception:
                tags = []
            oid = f"out_{td}_{sym}"
            fv_json = json.dumps(
                {"hunter_score": safe_float(c.get("hunter_score")), "sector_score": int(c.get("sector_score") or 10),
                 "seal_state": str(c.get("seal_state") or "none"), "t0_o2c_pct": t0_o2c},
                ensure_ascii=False,
            )
            with db.oltp_transaction() as tx:
                existing = tx.fetchone_dict(
                    """SELECT outcome_id, entry_strategy, ai_prob, hunter_score, sector_score,
                              t0_o2c_pct, t1_open_pct, t1_high_pct, t1_close_pct,
                              is_t0_zt, is_big_meat, feature_vector_json
                       FROM auction_ai_outcomes
                       WHERE trade_date = ? AND UPPER(symbol) = ? AND LEFT(outcome_id,3)<>'cs_' LIMIT 1""",
                    [d_obj, sym],
                )
                if existing and existing.get("t1_close_pct") is not None and t1_close is None:
                    t1_open, t1_high, t1_close = existing["t1_open_pct"], existing["t1_high_pct"], existing["t1_close_pct"]
                if t1_due and t1_close is None:
                    pending += 1
                    t1_m += int(td == t1_due_day)
                vals = {
                    "entry_strategy": str(tags[0]) if tags else "auction_hunter",
                    "ai_prob": safe_float(c.get("dual_ai_prob")), "hunter_score": safe_float(c.get("hunter_score")),
                    "sector_score": int(c.get("sector_score") or 10), "t0_o2c_pct": t0_o2c,
                    "t1_open_pct": t1_open, "t1_high_pct": t1_high, "t1_close_pct": t1_close,
                    "is_t0_zt": is_t0_zt,
                    "is_big_meat": bool(is_t0_zt or (t1_high is not None and t1_high >= 5.0) or (t1_close is not None and t1_close >= 4.0)),
                    "feature_vector_json": fv_json,
                }
                if _same_outcome(existing, vals):
                    unchanged += 1
                else:
                    tx.execute("DELETE FROM auction_ai_outcomes WHERE outcome_id = ? OR (trade_date = ? AND symbol = ?)", [oid, d_obj, sym])
                    tx.execute(
                        """INSERT INTO auction_ai_outcomes
                           (outcome_id, trade_date, symbol, entry_strategy, ai_prob, hunter_score, sector_score,
                            t0_o2c_pct, t1_open_pct, t1_high_pct, t1_close_pct, is_t0_zt, is_big_meat,
                            feature_vector_json, audited_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        [oid, d_obj, sym, vals["entry_strategy"], vals["ai_prob"], vals["hunter_score"],
                         vals["sector_score"], vals["t0_o2c_pct"], vals["t1_open_pct"], vals["t1_high_pct"],
                         vals["t1_close_pct"], vals["is_t0_zt"], vals["is_big_meat"], vals["feature_vector_json"], now],
                    )
                    settled += 1
                t0_s += int(td == t0_day)
                t1_s += int(td == t1_due_day and t1_close is not None)

        return _settle_summary(
            settled=settled, unchanged=unchanged, pending=pending, cal_needed=_calibration_needed(db, end, now),
            has_settleable=True, t0_day=t0_day, t1_due_day=t1_due_day,
            eligible=eligible_by_day, excluded=excluded_by_day, t0_s=t0_s, t0_m=t0_m, t1_s=t1_s, t1_m=t1_m,
        )


def recompute_calibration_bands(db: DuckDBClient, *, as_of_date: str | None = None) -> list[dict[str, Any]]:
    """Calibrate probability bands from settled outcomes (`sample_count >= 20`, conservative upward cap)."""
    if getattr(db, "read_only", False):
        return []
    at = now_cn()
    end = closed_through(at)
    target_td = min(end.isoformat(), as_of_date or end.isoformat())
    rows = db.fetchall_dicts(
        """
        SELECT o.trade_date, o.ai_prob, o.hunter_score, o.sector_score, o.is_big_meat, o.t1_close_pct,
               o.t0_o2c_pct, c.created_at, c.updated_at
        FROM auction_ai_outcomes o
        JOIN auction_candidates_daily c ON c.trade_date=o.trade_date AND c.symbol=o.symbol
        WHERE o.t1_close_pct IS NOT NULL AND o.trade_date<? AND o.audited_at<=?
          AND LEFT(o.outcome_id,3)<>'cs_' AND c.is_frozen=TRUE AND c.verdict_tier!='LOCKED_LIMIT'
        ORDER BY o.trade_date DESC, o.outcome_id
        LIMIT 2000
        """,
        [target_td, at.astimezone(UTC).replace(tzinfo=None)],
    )
    rows = [
        r
        for r in rows
        if (n := next_session(str(r["trade_date"])[:10]))
        and n <= target_td
        and frozen_row_at_call(str(r["trade_date"])[:10], r.get("created_at"), r.get("updated_at"), at)
        and all(value_of(r[k]) is not None for k in ("ai_prob", "t1_close_pct", "t0_o2c_pct"))
        and 0 <= r["ai_prob"] <= 100
    ]
    if not rows:
        return []
    buckets: dict[str, list[dict[str, Any]]] = {k: [] for k, _lo, _hi, _mid in _BAND_DEFS}
    for r in rows:
        bkey = _band_for_prob(safe_float(r.get("ai_prob"), 50.0))
        buckets[bkey].append(r)

    # Dynamic statistical factor weights computed from real settled data
    avg_meat_rate = sum(1 for r in rows if r.get("is_big_meat")) / float(len(rows))
    high_sec = [r for r in rows if int(r.get("sector_score") or 10) >= 16]
    high_sec_rate = (
        (sum(1 for r in high_sec if r.get("is_big_meat")) / float(len(high_sec)))
        if high_sec
        else avg_meat_rate
    )
    dyn_weights = {
        "sector_edge_pct": round((high_sec_rate - avg_meat_rate) * 100.0, 2),
        "sample_total": len(rows),
    }

    now = at.astimezone(UTC).replace(tzinfo=None)
    out: list[dict[str, Any]] = []
    with db.oltp_transaction() as tx:
        for key, _lo, _hi, mid in _BAND_DEFS:
            items = buckets[key]
            cnt = len(items)
            emp_wr = (
                round((sum(1 for x in items if x.get("is_big_meat")) / float(cnt)) * 100.0, 2)
                if cnt > 0
                else 0.0
            )
            if cnt >= 20:
                raw_diff = emp_wr - mid
                # Conservative calibration: full downward correction, capped +3.0 upward
                adj = round(max(-18.0, min(3.0, raw_diff)), 1)
            else:
                adj = 0.0
            cid = f"cal_{target_td}_{key}"
            as_of_obj = date.fromisoformat(target_td)
            tx.execute(
                "DELETE FROM auction_calibration_bands WHERE calib_id = ? OR (as_of_date = ? AND band_key = ?)",
                [cid, as_of_obj, key],
            )
            tx.execute(
                """
                INSERT INTO auction_calibration_bands
                (calib_id, as_of_date, band_key, sample_count, empirical_win_rate, band_adjust,
                 dynamic_factor_weights_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    cid,
                    as_of_obj,
                    key,
                    cnt,
                    emp_wr,
                    adj,
                    json.dumps(dyn_weights, ensure_ascii=False),
                    now,
                ],
            )
            out.append(
                {
                    "band_key": key,
                    "sample_count": cnt,
                    "empirical_win_rate": emp_wr,
                    "band_adjust": adj,
                }
            )
    return out


def backfill_cold_start_outcomes(db: DuckDBClient, *, max_days: int = 120) -> int:
    """Replay historical `daily_auction` + `screener_daily_snapshot` days to populate cold-start case library."""
    if getattr(db, "read_only", False):
        return 0
    existing = int(db.fetch_scalar("SELECT COUNT(*) FROM auction_ai_outcomes") or 0)
    if existing >= 20:
        return existing

    last_close = closed_through(now_cn()).isoformat()
    auc_dates = [
        str(r["td"])[:10]
        for r in db.fetchall_dicts(
            "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM daily_auction WHERE trade_date<=? ORDER BY trade_date DESC LIMIT ?",
            [last_close, max(10, int(max_days))],
        )
    ]
    if len(auc_dates) < 2:
        return 0
    auc_dates.sort()
    now = datetime.now(UTC).replace(tzinfo=None)
    written = 0

    for td in auc_dates[:-1]:
        prev_td = prior_session(td)
        next_td = next_session(td)
        if not prev_td or not next_td or next_td > last_close:
            continue
        auc_rows = db.fetchall_dicts(
            "SELECT * FROM daily_auction WHERE trade_date = ? AND auc_amt>0 AND auc_vol>0 AND m_price>0", [td]
        )
        auc_rows = [r for r in auc_rows if has_match(r)]
        if not auc_rows:
            continue
        kpl_rows = db.fetchall_dicts(
            "SELECT theme_code, theme_name, symbol FROM theme_kpl_members WHERE theme_code NOT LIKE 'KPLLIB:%' AND trade_date = ?", [td]
        )
        sec_res = compute_sector_strength_v3(auc_rows, kpl_rows, is_live_today=False)
        val_rows = db.fetchall_dicts(
            "SELECT UPPER(symbol) AS symbol, circ_mv_yi FROM daily_valuation WHERE trade_date = ?", [prev_td]
        )
        val_map = {str(v["symbol"]): v for v in val_rows}
        prev_bars = db.fetchall_dicts(
            "SELECT UPPER(symbol) AS symbol, name, amount_yi FROM screener_daily_snapshot WHERE trade_date = ?",
            [prev_td],
        )
        prev_ctx = {
            str(p["symbol"]): {"name": p["name"], "prev_amount_yi": p["amount_yi"]} for p in prev_bars
        }
        buyable, _bell = score_auction_hunter_candidates(
            auc_rows,
            sector_result=sec_res,
            fd_map={},
            prev_ctx=prev_ctx,
            valuation_map=val_map,
        )
        if not buyable:
            continue
        b0_map = {
            str(r["symbol"]).upper(): r
            for r in db.fetchall_dicts(
                "SELECT UPPER(symbol) AS symbol, open, close FROM screener_daily_snapshot WHERE trade_date = ?",
                [td],
            )
        }
        b1_map = {
            str(r["symbol"]).upper(): r
            for r in db.fetchall_dicts(
                "SELECT UPPER(symbol) AS symbol, open, high, close, prev_close FROM screener_daily_snapshot WHERE trade_date = ?",
                [next_td],
            )
        }
        zt_set = {
            str(r["symbol"]).upper()
            for r in db.fetchall_dicts(
                "SELECT UPPER(symbol) AS symbol FROM limit_pool_history WHERE trade_date = ? AND limit_type = 'u' AND is_break = FALSE",
                [td],
            )
        }
        for cand in buyable[:10]:
            sym = cand["symbol"]
            b0 = b0_map.get(sym)
            b1 = b1_map.get(sym)
            if not b0 or not b1:
                continue
            o0, c0 = safe_float(b0.get("open")), safe_float(b0.get("close"))
            o1, h1, c1 = safe_float(b1.get("open")), safe_float(b1.get("high")), safe_float(b1.get("close"))
            pc1 = safe_float(b1.get("prev_close"), 0.0)
            t1_base = pc1 if pc1 > 0 else c0
            if min(o0, c0, c1, h1, o1) <= 0:
                continue
            t0_o2c = round(safe_pct_change(c0, o0), 2)
            t1_open = round(safe_pct_change(o1, t1_base), 2) if o1 > 0 else 0.0
            t1_high = round(safe_pct_change(h1, t1_base), 2) if h1 > 0 else 0.0
            t1_close = round(safe_pct_change(c1, t1_base), 2) if c1 > 0 else 0.0
            is_zt = sym in zt_set
            is_meat = bool(is_zt or t1_high >= 5.0 or t1_close >= 4.0)
            fv = {
                "auc_pct_chg": cand["auc_pct_chg"],
                "hunter_score": cand["hunter_score"],
                "sector_score": cand["sector_score"],
            }
            d_obj = date.fromisoformat(td)
            if db.fetch_scalar(
                "SELECT 1 FROM auction_ai_outcomes WHERE trade_date = ? AND symbol = ? LIMIT 1", [d_obj, sym]
            ):
                continue
            db.execute(
                """
                INSERT INTO auction_ai_outcomes
                (outcome_id, trade_date, symbol, entry_strategy, ai_prob, hunter_score, sector_score,
                 t0_o2c_pct, t1_open_pct, t1_high_pct, t1_close_pct, is_t0_zt, is_big_meat,
                 feature_vector_json, audited_at)
                VALUES (?, ?, ?, 'auction_hunter', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    f"cs_{td}_{sym}",
                    d_obj,
                    sym,
                    round(cand["hunter_score"] * 0.72, 1),
                    cand["hunter_score"],
                    cand["sector_score"],
                    t0_o2c,
                    t1_open,
                    t1_high,
                    t1_close,
                    is_zt,
                    is_meat,
                    json.dumps(fv, ensure_ascii=False),
                    now,
                ],
            )
            written += 1
    return written
