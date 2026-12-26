"""Use membership on the requested day and trailing twenty-session liquidity."""

from collections import defaultdict
from math import fsum

from app.domains.market.tradability import TRADABLE_SQL
from app.domains.sector.membership import member_lists, strip_sector_prefix
from app.domains.sector.sector_source import CAUSAL_SECTOR_SQL

from .flow_guard import CLEAN_MAIN_NET_SQL
from .store import rows
from .subtheme_catalog import CATALOG


def constituents(db, day):
    eligible = rows(
        db,
        f"""WITH recent AS (
            SELECT DISTINCT trade_date FROM screener_daily_snapshot WHERE trade_date<=?
            ORDER BY trade_date DESC LIMIT 20
        ), activity AS (
            SELECT symbol,avg(amount_yi) AS avg_amount FROM screener_daily_snapshot
            JOIN recent USING(trade_date) WHERE isfinite(amount_yi) GROUP BY symbol
        )
        SELECT q.symbol,split_part(q.symbol,'.',1) AS code,a.avg_amount
        FROM screener_daily_snapshot q JOIN activity a USING(symbol)
        WHERE q.trade_date=? AND {TRADABLE_SQL}
          AND q.amount_yi>0 AND isfinite(q.amount_yi) AND isfinite(q.pct_chg)
          AND trim(q.name) NOT IN ('',q.symbol,split_part(q.symbol,'.',1))
        ORDER BY q.symbol""",
        [day, day],
    )
    by_code = {r["code"]: r for r in eligible}
    # Only the requested session can establish tradability. With
    # no quotes, return empty pools rather than admitting undated directory rows.
    if not by_code:
        return {t.code: [] for t in CATALOG}
    activity = {r["symbol"]: (-r["avg_amount"], r["symbol"]) for r in by_code.values()}
    names = sorted({c for t in CATALOG for c in t.concept_names})
    library = defaultdict(set)
    for r in rows(db, """SELECT theme_code,symbol FROM theme_kpl_members
                         WHERE trade_date=? AND source='kpl_lib'""", [day]):
        library[r["theme_code"]].add(r["symbol"])
    extra = defaultdict(set)
    for r in rows(
        db,
        """SELECT symbol,sector_name AS label FROM sector_member_map WHERE trade_date=?
        AND sector_name IN (SELECT unnest(?::VARCHAR[]))
        UNION SELECT symbol,theme_name FROM theme_kpl_members WHERE trade_date=?
        AND theme_code NOT LIKE 'KPLLIB:%' AND theme_name IN (SELECT unnest(?::VARCHAR[]))""",
        [day, names, day, names],
    ):
        if r["symbol"] in activity:
            extra[r["label"]].add(r["symbol"])
    result = {}
    for t in CATALOG:
        anchors = [by_code[k]["symbol"] for k in t.anchors if k in by_code]
        pool = set().union(*(library[f"KPLLIB:{i}"] for i in t.kpl_theme_ids))
        if not pool:
            pool = set().union(*(extra[c] for c in t.concept_names))
        candidates = (pool & activity.keys()) - set(anchors)
        # Keep the existing mature-pool ratio and cap even very broad unions at eight.
        limit = min(8, max(10 - len(anchors), len(anchors) // 2))
        result[t.code] = anchors + sorted(candidates, key=activity.__getitem__)[:limit]
    return result


def dated_concepts(db, day, previous):
    """Use the same dated membership and physical units for both gating and stock selection."""
    concepts = rows(
        db,
        f"""WITH dated AS (
        SELECT * FROM sector_universe_daily WHERE trade_date IN (?,?) AND level='CONCEPT'
        AND {CAUSAL_SECTOR_SQL})
        SELECT a.*,b.rs_5d_pct AS rs_5d_pre FROM dated a JOIN dated b USING(sector_code)
        WHERE a.trade_date=? AND b.trade_date<a.trade_date""",
        [day, previous, day],
    )
    if not concepts:
        return []
    definitions = member_lists(db, day)
    flows = dict(db.fetchall_tuples(
        f"""SELECT symbol, {CLEAN_MAIN_NET_SQL} FROM stock_capital_flow_daily
            JOIN screener_daily_snapshot USING(trade_date,symbol) WHERE trade_date=?""", [day],
    ))
    for p in concepts:
        code = p["sector_code"]
        raw = strip_sector_prefix(code)
        pool = definitions.get(code) or definitions.get(raw) or definitions.get("KPL:" + raw) or []
        p["members"] = pool
        clean = [flows[s] for s in pool if flows.get(s) is not None]
        p["mf_net_yi"] = round(fsum(clean), 5) if clean else None
    return concepts
