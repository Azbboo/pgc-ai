"""Sector Constituent & Core-Leader Ranking Service (ADR-007 Phase 2).

Provides:
  - `attach_core_leaders`: attaches top-N active/leading stocks per sector row.
  - `query_sector_constituents`: returns ranked constituent stocks with 5D return,
    5D volume ratio, turnover, boards, and valuation metrics (read-only resilient).
"""

from __future__ import annotations

from typing import Any

from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def attach_core_leaders(
    db: DuckDBClient,
    td_iso: str,
    rows: list[dict[str, Any]],
    defs_by_code: dict[str, dict[str, Any]],
    top_n: int = 5,
    industries: dict[str, str] | None = None,
) -> None:
    """Attach top `top_n` active/leading stocks per sector for one-click K-line linkage."""
    if not rows or not td_iso:
        return
    bar_map = {
        str(r["symbol"]).upper(): r
        for r in db.fetchall_dicts(
            """
            SELECT UPPER(s.symbol) AS symbol, s.name, s.close, s.pct_chg, s.amount_yi,
                   COALESCE(lp.limit_times, 0) AS boards
            FROM screener_daily_snapshot s
            LEFT JOIN limit_pool_history lp
              ON lp.trade_date = s.trade_date AND UPPER(lp.symbol) = UPPER(s.symbol)
             AND lp.limit_type = 'u' AND lp.is_break = FALSE
            WHERE s.trade_date = ? AND isfinite(s.close) AND s.close>0 AND isfinite(s.pct_chg)
              AND UPPER(s.name) NOT LIKE '%ST%' AND s.name NOT LIKE '%退%'
            """,
            [td_iso],
        )
    }
    for row in rows:
        mems = (defs_by_code.get(str(row["sector_code"])) or {}).get("members") or set()
        candidates = [bar_map[s] for s in mems if s in bar_map]
        candidates.sort(
            key=lambda x: (
                -(1 if int(x.get("boards") or 0) > 0 else 0),
                -int(x.get("boards") or 0),
                -(safe_float(x.get("pct_chg"), 0.0) + min(4.0, safe_float(x.get("amount_yi"), 0.0) * 0.15)),
                str(x["symbol"]),
            )
        )
        row["core_leaders"] = [
            {
                "symbol": str(c["symbol"]),
                "code": str(c["symbol"]).split(".")[0],
                "name": str(c["name"]),
                "industry": (industries or {}).get(c["symbol"], ""),
                "price": round(safe_float(c.get("close")), 2),
                "pct_chg": round(safe_float(c.get("pct_chg")), 2),
                "amount_yi": round(safe_float(c.get("amount_yi")), 2),
                "boards": int(c.get("boards") or 0),
            }
            for c in candidates[:top_n]
        ]


def _load_recent_lhb_by_symbol(
    db: DuckDBClient,
    td_iso: str,
    members: list[str],
) -> dict[str, dict[str, Any]]:
    """Load recent 5-day LHB net buy & tags for sector constituents (offline resilient)."""
    if not members or not td_iso:
        return {}
    clean_mems = sorted({str(m).upper() for m in members if m})
    if not clean_mems:
        return {}
    ph = ",".join(["?"] * len(clean_mems))
    try:
        date_rows = db.fetchall_dicts(
            """
            SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
            FROM screener_daily_snapshot
            WHERE trade_date <= ?
            ORDER BY trade_date DESC
            LIMIT 5
            """,
            [td_iso],
        )
        tds = [str(r["td"])[:10] for r in date_rows if r.get("td")]
        if not tds:
            return {}
        rows = db.fetchall_dicts(
            f"""
            SELECT UPPER(symbol) AS symbol, seat_category, hot_money_tag, net_yi
            FROM intel_lhb_seats
            WHERE trade_date BETWEEN ? AND ? AND UPPER(symbol) IN ({ph})
            ORDER BY trade_date DESC, symbol, side, seat_idx
            """,
            [min(tds), max(tds), *clean_mems],
        )
    except Exception:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        sym = str(r["symbol"]).upper()
        cur = out.setdefault(sym, {"lhb_net_yi": 0.0, "lhb_tags": []})
        cur["lhb_net_yi"] += safe_float(r.get("net_yi"), 0.0)
        cat = str(r.get("seat_category") or "").upper()
        tag = str(r.get("hot_money_tag") or "").strip()
        if not tag and cat == "INSTITUTION":
            tag = "机构"
        elif not tag and cat == "NORTHBOUND":
            tag = "北向"
        if tag and tag not in cur["lhb_tags"] and len(cur["lhb_tags"]) < 2:
            cur["lhb_tags"].append(tag)
    for v in out.values():
        v["lhb_net_yi"] = round(v["lhb_net_yi"], 2)
    return out


def _classify_constituent_tiers(
    item: dict[str, Any],
    *,
    sector_avg_5d: float,
) -> tuple[str, list[str], str]:
    """Assign primary tier role, filter tags & concise trader note for inline theme screening."""
    sym = str(item["symbol"]).upper()
    code = str(item["code"])
    pct = safe_float(item["pct_chg"])
    ret5 = safe_float(item["ret_5d_pct"])
    amt = safe_float(item["amount_yi"])
    vr = safe_float(item["vol_ratio_5d"], 1.0)
    boards = int(item["boards"] or 0)
    is_lhb = bool(item.get("is_lhb"))
    lhb_net = safe_float(item.get("lhb_net_yi"))
    is_20cm = code.startswith(("300", "301", "688", "689")) or sym.endswith(".BJ")

    has_ret = item.get("has_ret_5d", True)
    has_vol = item.get("has_vol_5d", True)
    tags: list[str] = []
    if boards >= 1 or pct >= 7.5:
        tags.append("前排领涨")
    if amt >= 15.0 or (amt >= 8.0 and pct >= 2.0):
        tags.append("容量中军")
    if is_20cm and (pct >= 4.0 or (has_ret and ret5 >= 8.0)):
        tags.append("20cm弹性")
    if has_ret and has_vol and 0.0 <= ret5 <= 12.0 and -2.5 <= pct <= 5.0 and vr >= 1.1:
        tags.append("趋势低吸")
    if is_lhb:
        tags.append("龙虎榜")
    if has_ret and ret5 <= sector_avg_5d - 3.0 and pct >= -1.0 and amt >= 1.5:
        tags.append("滞涨补涨")

    if boards >= 2:
        role = "前排领涨"
        note = f"{boards}连板人气核心，成交 {amt:.1f} 亿"
    elif boards == 1:
        role = "前排领涨"
        note = f"今日涨停先锋，量比 {vr:.1f} 倍"
    elif "容量中军" in tags and pct >= 2.0:
        role = "容量中军"
        note = f"大资金主战场，成交 {amt:.1f} 亿"
    elif "20cm弹性" in tags:
        role = "20cm弹性"
        note = f"高弹性领涨，近5日 {ret5:+.1f}%"
    elif "滞涨补涨" in tags:
        role = "滞涨补涨"
        note = f"相对板块滞涨，量比 {vr:.1f} 倍关注轮动"
    elif "趋势低吸" in tags:
        role = "趋势低吸"
        note = f"稳步走强不追高，近5日 {ret5:+.1f}%"
    else:
        role = "板块成员"
        note = f"成交 {amt:.1f} 亿 · 近5日 {ret5:+.1f}%"

    if ("量比" in note and not has_vol) or ("近5日" in note and not has_ret):
        note = f"成交 {amt:.1f} 亿"
    if is_lhb and lhb_net != 0:
        lhb_tags = item.get("lhb_tags") or []
        tag_txt = "、".join(lhb_tags) if lhb_tags else "龙虎榜"
        note = f"{tag_txt}近5日净买 {lhb_net:+.2f} 亿 · {note}"
    return role, tags, note


def stock_facts(
    db: DuckDBClient, td_iso: str, members: list[str], industries: dict[str, str],
) -> dict[str, dict[str, Any]]:
    """One daily observation per security. Classification depends on the full sector, not the page."""
    if not members:
        return {}
    params: list[Any] = [td_iso, *members, td_iso]
    ph = ",".join(["?"] * len(members))
    query = f"""
        WITH sessions AS (
            SELECT DISTINCT trade_date FROM screener_daily_snapshot
            WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 6
        ),
        ranked AS (
            SELECT s.trade_date, UPPER(s.symbol) AS symbol, s.name, s.close, s.prev_close, s.pct_chg, s.vol, s.amount_yi,
                   ROW_NUMBER() OVER (PARTITION BY UPPER(s.symbol) ORDER BY s.trade_date DESC) AS rn
            FROM screener_daily_snapshot s JOIN sessions USING (trade_date)
            WHERE UPPER(s.symbol) IN ({ph}) AND isfinite(s.close) AND s.close>0
        ),
        cur AS (SELECT * FROM ranked WHERE rn = 1 AND trade_date = ?),
        p5 AS (
            SELECT symbol, CASE WHEN count(*) FILTER (WHERE isfinite(vol) AND vol >= 0)=5
                                    THEN AVG(vol) END AS avg_vol5,
                   MIN(CASE WHEN rn = 6 THEN close END) AS close_5d
            FROM ranked WHERE rn BETWEEN 2 AND 6 GROUP BY symbol
        )
        SELECT c.symbol, c.name, c.close, c.pct_chg, c.amount_yi,
               CASE WHEN c.prev_close>0 AND isfinite(c.prev_close) AND c.vol>0 AND isfinite(c.vol)
                     AND isfinite(c.close/c.prev_close) THEN c.close/c.prev_close END AS return_factor,
               COALESCE(lp.limit_times, 0) AS boards,
               p.close_5d > 0 AS has_ret_5d,
               p.avg_vol5 > 0 AND isfinite(c.vol) AND c.vol>=0 AS has_vol_5d,
               CASE WHEN p.avg_vol5 > 0 THEN ROUND(c.vol / p.avg_vol5, 2) END AS vol_ratio_5d,
               CASE WHEN p.close_5d > 0 THEN ROUND(((c.close / p.close_5d) - 1.0) * 100.0, 2) END AS ret_5d_pct
               {{valuation}}
        FROM cur c
        LEFT JOIN p5 p ON p.symbol = c.symbol
        {{join_valuation}}
        LEFT JOIN limit_pool_history lp
          ON lp.trade_date = c.trade_date AND UPPER(lp.symbol) = c.symbol
         AND lp.limit_type = 'u' AND lp.is_break = FALSE
        WHERE UPPER(c.name) NOT LIKE '%ST%' AND c.name NOT LIKE '%退%'
          AND isfinite(c.pct_chg)
    """
    # Valuations are absent from some older stores.
    try:
        rows = db.fetchall_dicts(query.format(
            valuation=", v.circ_mv_yi, v.pe_ttm, v.dv_ratio",
            join_valuation="LEFT JOIN daily_valuation v ON v.trade_date = c.trade_date AND UPPER(v.symbol) = c.symbol",
        ), params)
    except Exception:
        rows = db.fetchall_dicts(query.format(valuation="", join_valuation=""), params)

    page_members = [r["symbol"] for r in rows]
    ph = ",".join(["?"] * len(page_members)) or "NULL"
    # Best-effort daily main-force net inflow & 5D LHB map for constituents
    mf_map: dict[str, float] = {}
    try:
        cf_rows = db.fetchall_dicts(
            f"SELECT UPPER(symbol) AS symbol, main_net_yi FROM stock_capital_flow_daily WHERE trade_date = ? AND UPPER(symbol) IN ({ph}) AND isfinite(main_net_yi)",
            [td_iso, *page_members],
        )
        for cr in cf_rows:
            if cr.get("main_net_yi") is None:
                continue
            mf_map[str(cr["symbol"]).upper()] = round(safe_float(cr.get("main_net_yi")), 2)
    except Exception:
        mf_map = {}

    lhb_map = _load_recent_lhb_by_symbol(db, td_iso, page_members)
    facts = {}
    for r in rows:
        sym = str(r["symbol"]).upper()
        lhb_info = lhb_map.get(sym)
        amt_yi = round(safe_float(r.get("amount_yi")), 2)
        raw_mf = mf_map.get(sym, 0.0)
        if amt_yi > 0 and abs(raw_mf) > amt_yi * 1.05:
            raw_mf = round(raw_mf / 1e8, 4)
        elif amt_yi <= 0 and abs(raw_mf) > 50.0:
            raw_mf = round(raw_mf / 1e8, 4)
        facts[sym] = {
            "symbol": sym,
            "code": sym.split(".")[0],
            "name": str(r["name"]),
            "industry": industries.get(sym, ""),
            "price": round(safe_float(r.get("close")), 2),
            "pct_chg": round(safe_float(r.get("pct_chg")), 2),
            "return_factor": r["return_factor"],
            "has_mf": sym in mf_map,
            "has_vol_5d": bool(r.get("has_vol_5d")),
            "has_ret_5d": bool(r.get("has_ret_5d")),
            "ret_5d_pct": round(safe_float(r.get("ret_5d_pct")), 2),
            "vol_ratio_5d": round(safe_float(r.get("vol_ratio_5d"), 1.0), 2),
            "amount_yi": amt_yi,
            "mf_net_yi": round(raw_mf, 2),
            "boards": int(r.get("boards") or 0),
            "circ_mv_yi": round(safe_float(r.get("circ_mv_yi")), 1),
            "pe_ttm": round(safe_float(r.get("pe_ttm")), 1),
            "dv_ratio": round(safe_float(r.get("dv_ratio")), 2),
            "is_lhb": lhb_info is not None,
            "lhb_net_yi": lhb_info["lhb_net_yi"] if lhb_info else 0.0,
            "lhb_tags": lhb_info["lhb_tags"] if lhb_info else [],
        }
    return facts


def trend_observations(
    stocks: list[dict[str, Any]],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Do not allow raw pagination or a user's comparison list to change the leaders."""
    ready = [row for row in stocks if row["has_ret_5d"]]
    positive = sorted((row for row in ready if row["ret_5d_pct"] > 0),
                      key=lambda r: (-r["ret_5d_pct"], -r["amount_yi"], r["symbol"]))
    fields = ("symbol", "name", "ret_5d_pct", "amount_yi")
    return sorted(r["symbol"] for r in ready), [{k: r[k] for k in fields} for r in positive[:5]]


def query_sector_constituents(
    db: DuckDBClient,
    *,
    td_iso: str,
    level: str,
    sector_code: str,
    sector_name: str,
    members: list[str],
    limit: int = 40,
    offset: int = 0,
    focus: list[str] | None = None,
    facts: dict[str, dict[str, Any]] | None = None,
    industries: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Return ranked constituent stocks for a SUPER / INDUSTRY / CONCEPT sector."""
    if not members or not td_iso:
        return {
            "trade_date": td_iso,
            "level": level,
            "sector_code": sector_code,
            "sector_name": sector_name,
            "member_count": len(members),
            "items": [],
        }

    archived = facts is not None
    if facts is None:
        facts = stock_facts(db, td_iso, members, industries or {})
    available = [facts[s] for s in sorted(set(members)) if s in facts]
    eligible_count = len(available)
    observed, trend_leaders = trend_observations(available)
    returns = [f["ret_5d_pct"] for f in available if f["has_ret_5d"]]
    sector_avg_5d = sum(returns) / len(returns) if returns else 0.0
    chosen = set(focus or [])
    rows = [f for f in available if not chosen or f["symbol"] in chosen]
    rows.sort(key=lambda f: (-f["boards"], -(f["pct_chg"] + (2.5 if f["amount_yi"] >= 5 else 0)),
                             -f["amount_yi"], f["symbol"]))
    size = max(1, min(100, int(limit)))
    offset = max(0, int(offset))
    items = []
    for row in rows[offset : offset + size]:
        base_item = dict(row)
        role_tag, tier_tags, note = _classify_constituent_tiers(base_item, sector_avg_5d=sector_avg_5d)
        base_item["role_tag"] = role_tag
        base_item["tier_tags"] = tier_tags
        base_item["note"] = note
        items.append(base_item)
    return {
        "trade_date": td_iso,
        "level": level,
        "sector_code": sector_code,
        "sector_name": sector_name,
        "member_count": len(members),
        "eligible_count": eligible_count,
        "trend_count": len(observed),
        "trend_leaders": trend_leaders,
        "archived": archived,
        "offset": offset,
        "has_more": not chosen and offset + len(items) < eligible_count,
        "items": items,
    }
