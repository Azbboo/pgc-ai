"""15:35 Call-Auction Outcome Settlement, Probability Band Calibration & 120d Cold-Start Backfill."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

from app.engines.call_auction import compute_sector_strength_v3, score_auction_hunter_candidates
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change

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


def get_latest_calibration_map(db: DuckDBClient) -> dict[str, float]:
    """Return latest `{band_key: band_adjust}` from OLTP `auction_calibration_bands`."""
    latest = db.fetch_scalar("SELECT MAX(as_of_date) FROM auction_calibration_bands")
    if not latest:
        return {}
    rows = db.fetchall_dicts(
        """
        SELECT band_key, sample_count, band_adjust
        FROM auction_calibration_bands
        WHERE as_of_date = ?
        """,
        [str(latest)[:10]],
    )
    out: dict[str, float] = {}
    for r in rows:
        if int(r.get("sample_count") or 0) >= 20:
            out[str(r["band_key"])] = round(safe_float(r.get("band_adjust"), 0.0), 1)
    return out


def settle_auction_outcomes(db: DuckDBClient, *, trade_date: str | None = None) -> dict[str, Any]:
    """Settle T+0 (open-to-close) & T+1 outcomes for frozen `auction_candidates_daily`."""
    if getattr(db, "read_only", False):
        return {"settled": 0, "reason": "read_only"}

    cand_rows = db.fetchall_dicts(
        """
        SELECT candidate_id, CAST(trade_date AS VARCHAR) AS td, symbol, strategy_tags_json,
               hunter_score, sector_score, dual_ai_prob, seal_state, verdict_tier
        FROM auction_candidates_daily
        WHERE is_frozen = TRUE
          AND verdict_tier != 'LOCKED_LIMIT'
        ORDER BY trade_date DESC
        LIMIT 600
        """
    )
    if trade_date:
        cand_rows = [r for r in cand_rows if str(r["td"])[:10] <= trade_date[:10]]
    if not cand_rows:
        return {"settled": 0}

    # Fetch ordered OLAP dates & bars in single-layer DuckDB queries
    snap_dates = [
        str(r["td"])[:10]
        for r in db.fetchall_dicts("SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM screener_daily_snapshot ORDER BY trade_date ASC")
    ]
    if not snap_dates:
        return {"settled": 0}
    date_pos = {d: i for i, d in enumerate(snap_dates)}

    min_td = min(str(r["td"])[:10] for r in cand_rows)
    bar_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, open, high, close, prev_close
        FROM screener_daily_snapshot
        WHERE trade_date >= ?
        """,
        [min_td],
    )
    bars_map: dict[tuple[str, str], dict[str, Any]] = {
        (str(r["td"])[:10], str(r["symbol"]).upper()): r for r in bar_rows
    }
    lim_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol
        FROM limit_pool_history
        WHERE trade_date >= ? AND limit_type = 'u' AND is_break = FALSE
        """,
        [min_td],
    )
    zt_set = {(str(r["td"])[:10], str(r["symbol"]).upper()) for r in lim_rows}

    now = datetime.now(UTC).replace(tzinfo=None)
    settled = 0
    for c in cand_rows:
        td = str(c["td"])[:10]
        sym = str(c["symbol"]).upper()
        b0 = bars_map.get((td, sym))
        if not b0:
            continue
        o0 = safe_float(b0.get("open"), 0.0)
        c0 = safe_float(b0.get("close"), 0.0)
        if o0 <= 0 or c0 <= 0:
            continue
        t0_o2c = round(safe_pct_change(c0, o0), 2)
        is_t0_zt = (td, sym) in zt_set

        idx = date_pos.get(td)
        t1_open = None
        t1_high = None
        t1_close = None
        if idx is not None and idx + 1 < len(snap_dates):
            td1 = snap_dates[idx + 1]
            b1 = bars_map.get((td1, sym))
            if b1:
                o1 = safe_float(b1.get("open"), 0.0)
                h1 = safe_float(b1.get("high"), 0.0)
                c1 = safe_float(b1.get("close"), 0.0)
                # On T+1, exchange-published prev_close is exact split/ex-dividend adjusted c0
                pc1 = safe_float(b1.get("prev_close"), 0.0)
                t1_base = pc1 if pc1 > 0 else c0
                if o1 > 0:
                    t1_open = round(safe_pct_change(o1, t1_base), 2)
                if h1 > 0:
                    t1_high = round(safe_pct_change(h1, t1_base), 2)
                if c1 > 0:
                    t1_close = round(safe_pct_change(c1, t1_base), 2)

        is_big_meat = bool(is_t0_zt or (t1_high is not None and t1_high >= 5.0) or (t1_close is not None and t1_close >= 4.0))
        try:
            tags = json.loads(str(c.get("strategy_tags_json") or "[]"))
        except Exception:
            tags = []
        entry_strategy = str(tags[0]) if tags else "auction_hunter"
        oid = f"out_{td}_{sym}"
        fv = {
            "hunter_score": safe_float(c.get("hunter_score"), 0.0),
            "sector_score": int(c.get("sector_score") or 10),
            "seal_state": str(c.get("seal_state") or "none"),
            "t0_o2c_pct": t0_o2c,
        }
        d_obj = date.fromisoformat(td)
        db.execute(
            "DELETE FROM auction_ai_outcomes WHERE outcome_id = ? OR (trade_date = ? AND symbol = ?)",
            [oid, d_obj, sym],
        )
        db.execute(
            """
            INSERT INTO auction_ai_outcomes
            (outcome_id, trade_date, symbol, entry_strategy, ai_prob, hunter_score, sector_score,
             t0_o2c_pct, t1_open_pct, t1_high_pct, t1_close_pct, is_t0_zt, is_big_meat,
             feature_vector_json, audited_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                oid,
                d_obj,
                sym,
                entry_strategy,
                safe_float(c.get("dual_ai_prob"), 0.0),
                safe_float(c.get("hunter_score"), 0.0),
                int(c.get("sector_score") or 10),
                t0_o2c,
                t1_open,
                t1_high,
                t1_close,
                is_t0_zt,
                is_big_meat,
                json.dumps(fv, ensure_ascii=False),
                now,
            ],
        )
        settled += 1
    return {"settled": settled}


def recompute_calibration_bands(db: DuckDBClient, *, as_of_date: str | None = None) -> list[dict[str, Any]]:
    """Calibrate probability bands from settled outcomes (`sample_count >= 20`, conservative upward cap)."""
    if getattr(db, "read_only", False):
        return []
    rows = db.fetchall_dicts(
        """
        SELECT ai_prob, hunter_score, sector_score, is_big_meat, t1_close_pct
        FROM auction_ai_outcomes
        WHERE t1_close_pct IS NOT NULL
        ORDER BY trade_date DESC
        LIMIT 2000
        """
    )
    if not rows:
        return []

    target_td = (as_of_date or str(db.fetch_scalar("SELECT MAX(trade_date) FROM auction_ai_outcomes") or date.today().isoformat()))[:10]
    buckets: dict[str, list[dict[str, Any]]] = {k: [] for k, _lo, _hi, _mid in _BAND_DEFS}
    for r in rows:
        bkey = _band_for_prob(safe_float(r.get("ai_prob"), 50.0))
        buckets[bkey].append(r)

    # Dynamic statistical factor weights computed from real settled data
    avg_meat_rate = sum(1 for r in rows if r.get("is_big_meat")) / float(len(rows))
    high_sec = [r for r in rows if int(r.get("sector_score") or 10) >= 16]
    high_sec_rate = (sum(1 for r in high_sec if r.get("is_big_meat")) / float(len(high_sec))) if high_sec else avg_meat_rate
    dyn_weights = {
        "sector_edge_pct": round((high_sec_rate - avg_meat_rate) * 100.0, 2),
        "sample_total": len(rows),
    }

    now = datetime.now(UTC).replace(tzinfo=None)
    out: list[dict[str, Any]] = []
    for key, _lo, _hi, mid in _BAND_DEFS:
        items = buckets[key]
        cnt = len(items)
        emp_wr = round((sum(1 for x in items if x.get("is_big_meat")) / float(cnt)) * 100.0, 2) if cnt > 0 else mid
        if cnt >= 20:
            raw_diff = emp_wr - mid
            # Conservative calibration: full downward correction, capped +3.0 upward
            adj = round(max(-18.0, min(3.0, raw_diff)), 1)
        else:
            adj = 0.0
        cid = f"cal_{target_td}_{key}"
        as_of_obj = date.fromisoformat(target_td)
        db.execute(
            "DELETE FROM auction_calibration_bands WHERE calib_id = ? OR (as_of_date = ? AND band_key = ?)",
            [cid, as_of_obj, key],
        )
        db.execute(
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

    auc_dates = [
        str(r["td"])[:10]
        for r in db.fetchall_dicts(
            "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM daily_auction ORDER BY trade_date DESC LIMIT ?",
            [max(10, int(max_days))],
        )
    ]
    if len(auc_dates) < 2:
        return 0
    auc_dates.sort()
    snap_dates = [
        str(r["td"])[:10]
        for r in db.fetchall_dicts("SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM screener_daily_snapshot ORDER BY trade_date ASC")
    ]
    date_pos = {d: i for i, d in enumerate(snap_dates)}
    now = datetime.now(UTC).replace(tzinfo=None)
    written = 0

    for td in auc_dates[:-1]:
        idx = date_pos.get(td)
        if idx is None or idx == 0 or idx + 1 >= len(snap_dates):
            continue
        prev_td = snap_dates[idx - 1]
        next_td = snap_dates[idx + 1]
        auc_rows = db.fetchall_dicts("SELECT * FROM daily_auction WHERE trade_date = ?", [td])
        if not auc_rows:
            continue
        kpl_rows = db.fetchall_dicts("SELECT theme_code, theme_name, symbol FROM theme_kpl_members WHERE trade_date = ?", [td])
        sec_res = compute_sector_strength_v3(auc_rows, kpl_rows, is_live_today=False)
        val_rows = db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, circ_mv_yi FROM daily_valuation WHERE trade_date = ?", [td])
        val_map = {str(v["symbol"]): v for v in val_rows}
        prev_bars = db.fetchall_dicts(
            "SELECT UPPER(symbol) AS symbol, name, amount_yi FROM screener_daily_snapshot WHERE trade_date = ?",
            [prev_td],
        )
        prev_ctx = {str(p["symbol"]): {"name": p["name"], "prev_amount_yi": p["amount_yi"]} for p in prev_bars}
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
            for r in db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, open, close FROM screener_daily_snapshot WHERE trade_date = ?", [td])
        }
        b1_map = {
            str(r["symbol"]).upper(): r
            for r in db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, open, high, close, prev_close FROM screener_daily_snapshot WHERE trade_date = ?", [next_td])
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
            if o0 <= 0 or c0 <= 0:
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
            if db.fetch_scalar("SELECT 1 FROM auction_ai_outcomes WHERE trade_date = ? AND symbol = ? LIMIT 1", [d_obj, sym]):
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
