"""The US session must both precede D and have closed by the observation clock."""

from datetime import date, time, timedelta
from zoneinfo import ZoneInfo

from app.domains.market.pulse_fields import observed

from .clocks import observation_time
from .store import rows
from .subtheme_catalog import CATALOG, LEADER_NAMES

NY = ZoneInfo("America/New_York")
FRESH_DAYS = 5
HISTORY_START = date(1990, 1, 1)


def last_us_day(day, cutoff_cn=None):
    day = date.fromisoformat(str(day))
    if day <= date.min:
        return date.min
    at = observation_time(cutoff_cn).astimezone(NY)
    return min(
        day - timedelta(days=1),
        at.date() - timedelta(days=int(at.time() < time(16))),
    )


def us_trends(db, day, cutoff_cn=None):
    if date.fromisoformat(str(day)) < HISTORY_START:
        return []
    last = last_us_day(day, cutoff_cn)
    history = rows(
        db,
        """SELECT symbol,trade_date,pct_chg,ret_5d,ret_20d,source,
            lag(pct_chg) OVER w AS prior, above_ma10, above_ma20
        FROM us_sector_etf_daily WHERE trade_date<=? AND trade_date<? AND trade_date>=?
        WINDOW w AS (PARTITION BY symbol ORDER BY trade_date)
        QUALIFY row_number() OVER (PARTITION BY symbol ORDER BY trade_date DESC)=1""",
        [last, day, date.fromordinal(max(1, last.toordinal() - 12))],
    )
    # Older rows are needed for lag only. They must not feed today's score or briefing.
    latest = {r["symbol"]: r for r in history if (last - r["trade_date"]).days <= FRESH_DAYS}

    def asset(sym, name):
        r = latest.get(sym, {})
        return dict(
            symbol=sym,
            name_cn=name,
            us_trade_date=str(r["trade_date"]) if r else None,
            ret_1d=observed(r.get("pct_chg")),
            ret_5d=observed(r.get("ret_5d")),
            ret_20d=observed(r.get("ret_20d")),
            source={"美股行情": "美股行情", "东方财富": "东方财富", "海外财经": "海外财经"}.get(
                r.get("source")
            ),
        )

    results = []
    for t in CATALOG:
        r = latest.get(t.etf, {})
        etf = asset(t.etf, t.name + "ETF")
        one, five = etf["ret_1d"] or 0, etf["ret_5d"] or 0
        sustained = bool(
            one >= 1 and (observed(r.get("prior")) or 0) >= 1 and r.get("above_ma10") and r.get("above_ma20")
        )
        leaders = [asset(s, LEADER_NAMES[s]) for s in t.leaders]
        results.append(
            dict(
                **etf,
                subtheme_code=t.code,
                subtheme_name=t.name,
                leaders=leaders,
                active=abs(one) >= 2 or five >= 4 or sustained,
            )
        )
    return results


def confirmed_themes(db, day, cutoff_cn=None):
    return {
        t["subtheme_code"]
        for t in us_trends(db, day, cutoff_cn)
        if t["active"]
        or any(abs(s["ret_1d"] or 0) >= 3 for s in t["leaders"])
    }
