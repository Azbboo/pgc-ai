"""Use the directory as an eligibility check, never to reconstruct past industry classifications."""

from collections import defaultdict

from app.domains.market.tradability import TRADABLE_SQL

from .store import rows
from .subtheme_catalog import CATALOG


def constituents(db, day):
    eligible = rows(
        db,
        f"""SELECT q.symbol,d.code,q.amount_yi,q.pct_chg FROM screener_daily_snapshot q
        JOIN stock_directory d USING(symbol)
        WHERE q.trade_date=? AND {TRADABLE_SQL}
          AND q.amount_yi>0 AND isfinite(q.amount_yi) AND isfinite(q.pct_chg)
          AND (d.updated_at>=q.trade_date+INTERVAL '16 hours' OR
               (coalesce(d.list_status,'L')='L' AND upper(d.name) NOT LIKE '%ST%' AND d.name NOT LIKE '%退%'))
        ORDER BY q.symbol""",
        [day],
    )
    by_code = {r["code"]: r for r in eligible}
    # Only the requested session can establish tradability and activity. With
    # no quotes, return empty pools rather than admitting undated directory rows.
    if not by_code:
        return {t.code: [] for t in CATALOG}
    activity = {r["symbol"]: (-r["amount_yi"], -r["pct_chg"], r["symbol"]) for r in by_code.values()}
    names = sorted({c for t in CATALOG for c in t.concept_names})
    extra = defaultdict(set)
    for r in rows(
        db,
        """SELECT symbol,sector_name AS label FROM sector_member_map WHERE trade_date=?
        AND sector_name IN (SELECT unnest(?::VARCHAR[]))
        UNION SELECT symbol,theme_name FROM theme_kpl_members WHERE trade_date=?
        AND theme_name IN (SELECT unnest(?::VARCHAR[]))""",
        [day, names, day, names],
    ):
        if r["symbol"] in activity:
            extra[r["label"]].add(r["symbol"])
    result = {}
    for t in CATALOG:
        anchors = [by_code[k]["symbol"] for k in t.anchors if k in by_code]
        candidates = set().union(*(extra[c] for c in t.concept_names)) - set(anchors)
        # Keep the existing mature-pool ratio and cap even very broad unions at eight.
        limit = min(8, max(10 - len(anchors), len(anchors) // 2))
        result[t.code] = anchors + sorted(candidates, key=activity.__getitem__)[:limit]
    return result
