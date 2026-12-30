"""Statistics for frozen selections with an observed next close. Exclude research backfills."""

from datetime import UTC, date, datetime, time
from typing import Any

from app.domains.market.sessions import closed_through
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import value_of

from .time_rules import frozen_row_at_call, next_session, now_cn
from .v6_samples import samples
from .v6_settlement import RETURNS


def get_auction_outcomes_summary(db:DuckDBClient, *, days:int=30, until: date | None = None)->dict[str,Any]:
    days=max(1,min(120,days))
    now=now_cn()
    if until is not None:
        now = min(now, datetime.combine(until, time.max, tzinfo=now.tzinfo))
    end=closed_through(now)
    stamp=now.astimezone(UTC).replace(tzinfo=None)
    rows=db.fetchall_dicts("""
        SELECT * FROM (
            SELECT CAST(o.trade_date AS VARCHAR) AS trade_date, o.symbol, o.entry_strategy,
               o.ai_prob, o.hunter_score, o.sector_score, o.t0_o2c_pct, o.t1_open_pct,
               o.t1_high_pct, o.t1_close_pct, o.is_t0_zt, o.is_big_meat,
               c.created_at, c.updated_at, DENSE_RANK() OVER (ORDER BY o.trade_date DESC) AS position_day
            FROM auction_ai_outcomes o
            JOIN auction_candidates_daily c ON c.trade_date=o.trade_date AND c.symbol=o.symbol
            WHERE o.trade_date<? AND o.audited_at<=? AND o.t1_close_pct IS NOT NULL
               AND o.t1_open_pct IS NOT NULL AND o.t1_high_pct IS NOT NULL
               AND LEFT(o.outcome_id,3) NOT IN ('cs_', 'a2_') AND LEFT(c.candidate_id,5)<>'auc6_' AND c.is_frozen=TRUE
        ) latest WHERE position_day<=? ORDER BY trade_date DESC, symbol
    """,[end,stamp,days])
    records=[]
    for row in rows:
        td=str(row["trade_date"])[:10]
        following=next_session(td)
        if not following or following>end.isoformat() or not frozen_row_at_call(td,row.get("created_at"),row.get("updated_at"),now):
            continue
        if any(value_of(row.get(key)) is None for key in ("t1_close_pct","t0_o2c_pct")):
            continue
        records.append({k:v for k,v in row.items() if k not in ("position_day","created_at","updated_at")})
    count=len(records)
    bands=db.fetchall_dicts("""
        SELECT band_key,sample_count,empirical_win_rate,band_adjust
        FROM auction_calibration_bands
        WHERE as_of_date=(SELECT MAX(as_of_date) FROM auction_calibration_bands WHERE as_of_date<=? AND updated_at<=?)
            AND updated_at<=? AND sample_count>0 ORDER BY band_key
        """,[end,stamp,stamp])
    v6 = samples(db, before_day=end, cutoff=stamp, closed=end.isoformat(), inclusive=True, days=days)
    summary = {}
    if v6:
        summary["v6"] = {
            "days": days, "total": len(v6), "actual_days": len({r["trade_date"] for r in v6}),
            "big_meat_rate": round(100*sum(r["is_big_meat"] for r in v6)/len(v6),1),
            "avg_t1_close_from_auc": round(sum(r["fv"][RETURNS[2]] for r in v6)/len(v6),2),
            "items": [{**{k:r[k] for k in ("trade_date","symbol","is_big_meat","ai_prob")},
                       **{k:r["fv"][k] for k in RETURNS}} for r in v6[:40]]}
    return {
        **summary,
        "days":days,"total":count,
        "first_date": records[-1]["trade_date"] if records else None,
        "last_date": records[0]["trade_date"] if records else None,
        "actual_days":len({r["trade_date"] for r in records}),
        "big_meat_rate":round(100*sum(bool(r["is_big_meat"]) for r in records)/count,1) if count else None,
        "avg_t0_o2c":round(sum(r["t0_o2c_pct"] for r in records)/count,2) if count else None,
        "avg_t1_close":round(sum(r["t1_close_pct"] for r in records)/count,2) if count else None,
        "items":records[:40],"bands":bands
    }
