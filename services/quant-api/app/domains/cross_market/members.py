"""Use the directory as an eligibility check, never to reconstruct past industry classifications."""

from collections import defaultdict

from .store import rows
from .subtheme_catalog import CATALOG


def constituents(db, day):
    eligible = rows(
        db,
        """SELECT s.symbol,s.name,d.code FROM screener_daily_snapshot s
        JOIN stock_directory d USING(symbol)
        WHERE s.trade_date=? AND s.close>0 AND isfinite(s.close) AND s.amount_yi>0
          AND isfinite(s.amount_yi) AND isfinite(s.pct_chg) AND coalesce(s.vol,1)>0
          AND (d.updated_at>=s.trade_date+INTERVAL '16 hours' OR
               (coalesce(d.list_status,'L')='L' AND upper(d.name) NOT LIKE '%ST%' AND d.name NOT LIKE '%退%'))
          AND upper(s.name) NOT LIKE '%ST%' AND s.name NOT LIKE '%退%'
          AND NOT EXISTS (SELECT 1 FROM stock_fundamental_risk f WHERE f.as_of_date=s.trade_date
                          AND f.symbol=s.symbol AND (f.is_suspended OR f.is_st_official))
        ORDER BY s.symbol""",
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
