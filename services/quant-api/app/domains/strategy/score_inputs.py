"""Small read-only projections for one opening and one close. No full-history rescans."""

import json
from collections import deque

from duckdb import CatalogException

from app.domains.market.pulse_fields import observed
from app.engines.strategy_arena.scoring import History, Samples, clock


def atr_reference(bars_by_sym, days):
    """Use unadjusted input before QFQ. Keep one sorted cross-section per decision close."""
    by_day = {day: [] for day in days}
    for bars in bars_by_sym.values():
        ranges = deque(maxlen=14)
        # Avoid walking all 70 warm-up sessions for a one-day request.
        # A suspended symbol may need more than the last 15 dates.
        if len(days) <= 2:
            for day in days:
                if day not in bars:
                    continue
                ranges.clear()
                for d, bar in reversed(bars.items()):
                    if d > day or bar.prev_close <= 0 or bar.low <= 0 or bar.high < bar.low:
                        continue
                    prior = bar.prev_close
                    ranges.append((max(bar.high, prior) - min(bar.low, prior)) / prior)
                    if len(ranges) == 14:
                        by_day[day].append(round(sum(ranges) / 14, 10))
                        break
            continue
        for d, bar in bars.items():
            h, low, prior = bar.high, bar.low, bar.prev_close
            if prior <= 0 or low <= 0 or h < low:
                continue
            ranges.append((max(h, prior) - min(low, prior)) / prior)
            if d in by_day and len(ranges) == 14:
                by_day[d].append(round(sum(ranges) / 14, 10))
    for pool in by_day.values():
        pool.sort()
    return by_day


def score_history(db, dates: list[str], versions: dict[str, dict], *, keep_existing=False) -> History:
    """Read only the daily comparison set, one vector per version, never its returns."""
    if not dates:
        return {}
    result: History = {}
    for d, sid, vid, raw, phase in db.fetchall_tuples(
        """SELECT trade_date, strategy_id, version_id, try(json_extract(factors_json, '$.score_samples')),
                  try(json_extract_string(factors_json, '$.score_clock'))
           FROM strategy_daily_picks WHERE rank_idx=1 AND trade_date BETWEEN ? AND ?
           AND version_id IN (SELECT unnest(?::VARCHAR[]))""",
        [dates[0], dates[-1], [v.get("version_id") for v in versions.values()]],
    ):
        if versions.get(sid, {}).get("version_id") != vid:
            continue
        if keep_existing:
            result.setdefault(str(d)[:10], {})[sid] = []
        if not raw:
            continue
        values = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(values, dict):
            result.setdefault(str(d)[:10], {})[sid] = {
                k: [x for v in arr if (x := observed(v)) is not None] for k, arr in values.items()
                if isinstance(arr, list)
            }
        elif isinstance(values, list):
            mode = (versions[sid].get("params") or {}).get("entry_mode")
            result.setdefault(str(d)[:10], {})[sid] = Samples(
                (x for v in values if (x := observed(v)) is not None), phase or clock(sid, mode),
            )
    return result


def daily_batches(db, bundle, versions, *, force: bool, limit: int, evaluate):
    """Group by signal date before persisting by version. Keep only selected rows."""
    from app.engines.strategy_arena.registry import ranked_scan

    days = bundle.evaluation_dates
    first = bundle.date_to_idx[days[0]]
    history = score_history(db, bundle.dates[max(0, first - 25):], versions, keep_existing=True)
    ready = {sid: {} for sid in versions}
    for day in days:
        todo = {sid: ver for sid, ver in versions.items()
                if force or day == days[-1] or sid not in history.get(day, {})}
        if not todo:
            continue
        scans = ranked_scan(bundle, day, todo, history, evaluate=evaluate)
        for sid, picks in scans.items():
            ready[sid][day] = picks[:limit]
    # This verifier owns an uncached bundle. Evolution rebuilds each mutation independently of
    # these frozen baseline samples.
    bundle.score_history.update(history)
    return ready


def with_history(db, bundle, day: str, versions: dict[str, dict]):
    from dataclasses import replace

    from app.engines.strategy_arena.models import BUILTIN_UPGRADES, LIVE_STRATEGY_IDS

    end = bundle.date_to_idx[day]
    if not versions:
        versions = {s: {"version_id": s + "@" + BUILTIN_UPGRADES.get(s, {}).get("version_tag", "v1.0")}
                    for s in LIVE_STRATEGY_IDS}
    history = score_history(db, bundle.dates[max(0, end - 25):end], versions)
    return replace(bundle, score_history=history)


def cross_strength(db, start: str, end: str) -> dict[str, dict[str, float]]:
    """Require both dated legs, matching the published ETF and the preceding US close."""
    try:
        rows = db.fetchall_tuples(
            """SELECT p.trade_date, p.subtheme_code, p.stage, u.pct_chg, u.ret_5d
               FROM subtheme_daily_pulse p JOIN us_sector_etf_daily u
                 ON u.symbol=p.us_etf_symbol AND u.trade_date=p.us_trade_date
               WHERE p.trade_date BETWEEN ? AND ? AND u.trade_date < p.trade_date
                 AND p.trade_date - u.trade_date <= 5""", [start, end],
        )
    except CatalogException:
        return {}
    result = {}
    for d, code, stage, one, five in rows:
        if not stage or observed(one, five) is None:
            continue
        strong = (observed(one) or 0) >= 2 or (observed(five) or 0) >= 4
        rising = stage in {"IGNITION", "EARLY_IGNITION", "FERMENTING"}
        result.setdefault(str(d)[:10], {})[code] = .5 + .25 * rising + .25 * strong
    return result
