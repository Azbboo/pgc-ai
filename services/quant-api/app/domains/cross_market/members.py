"""Use the directory as an eligibility check, never to reconstruct past industry classifications."""

from collections import defaultdict

from app.domains.market.tradability import TRADABLE_SQL

from .store import rows
from .subtheme_catalog import CATALOG


def constituents(db, day):
    eligible = rows(
        db,
        f"""SELECT q.symbol,q.name,d.code FROM screener_daily_snapshot q
        JOIN stock_directory d USING(symbol)
        WHERE q.trade_date=? AND {TRADABLE_SQL}
          AND q.amount_yi>0 AND isfinite(q.amount_yi) AND isfinite(q.pct_chg)
          AND (d.updated_at>=q.trade_date+INTERVAL '16 hours' OR
               (coalesce(d.list_status,'L')='L' AND upper(d.name) NOT LIKE '%ST%' AND d.name NOT LIKE '%退%'))
        ORDER BY q.symbol""",
        [day],
    )
    by_code = {r["code"]: r["symbol"] for r in eligible}
    allowed = set(by_code.values())
    names = sorted({c for t in CATALOG for c in t.concepts})
    extra = defaultdict(set)
    for r in rows(
        db,
        """SELECT symbol,sector_name AS label FROM sector_member_map WHERE trade_date=?
        AND sector_name IN (SELECT unnest(?::VARCHAR[]))
        UNION SELECT symbol,theme_name FROM theme_kpl_members WHERE trade_date=?
        AND theme_name IN (SELECT unnest(?::VARCHAR[]))""",
        [day, names, day, names],
    ):
        if r["symbol"] in allowed:
            extra[r["label"]].add(r["symbol"])
    result = {}
    for t in CATALOG:
        anchors = [by_code[k] for k in t.anchors if k in by_code]
        supplement = sorted(set().union(*(extra[c] for c in t.concepts)) - set(anchors))
        # Exact narrow concepts may supplement at most one third of a mature pool.
        result[t.code] = (anchors + supplement[: max(10 - len(anchors), len(anchors) // 2)])[:35]
    return result
