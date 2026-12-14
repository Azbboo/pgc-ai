"""Unified Theme & Industry Multi-Day Trend, Capital Flow & LHB Aggregation Service.

Replaces the split `12-Super-Sector` vs `Short-Term Wind` backend fragmentation by serving:
  - `get_sector_history_payload`: 5/10/20/60D sector cumulative trend vs HS300/SH benchmark,
    daily main-force net inflow, market turnover crowding share, 5D LHB hotmoney/institution
    breakdown, linked ETF flow, catalysts & optional 5m intraday curve.
  - `get_mainlines_compare_payload`: Dynamic Top 5~6 true market mainlines (zero hardcoded buckets)
    with synchronized multi-day comparison curves.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from app.domains.market.pulse_fields import local_pulses
from app.domains.review.panoramic.diffusion_taxonomy import NOISE_THEME_TOKENS
from app.domains.sector.archive import overlay_history, rank_history, read_closes
from app.domains.sector.catalysts import available_news
from app.domains.sector.inputs import _load_sector_inputs_from_db
from app.domains.sector.membership import resolve_sector_def as _resolve_sector_def
from app.domains.sector.minutes import sector_curves
from app.domains.sector.rotation import comparison
from app.domains.sector.super_sectors import CURATED_SECTOR_ETFS
from app.engines.sector_resonance import LIFECYCLE_LABELS_CN
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

MAINLINE_PALETTE: tuple[str, ...] = (
    "#F23645",
    "#F59E0B",
    "#38BDF8",
    "#C084FC",
    "#089981",
    "#FB7185",
)


def is_noise_concept_name(name: str) -> bool:
    """Filter out broad style, regional, and financial-report pseudo-concepts."""
    s = str(name or "").strip()
    if not s:
        return True
    if any(tok in s for tok in NOISE_THEME_TOKENS):
        return True
    # Filter raw unresolved numeric codes like '801001k' if no human name exists
    return len(s) >= 6 and s[:-1].isdigit() and s[-1].lower() in ("k", "c")


def _load_benchmark_returns(
    db: DuckDBClient,
    dates: list[str],
) -> tuple[str, dict[str, float]]:
    """Load daily pct_chg for HS300 (preferred) or SH Index across `dates` (offline resilient)."""
    if not dates:
        return "沪深300", {}
    min_td, max_td = dates[0], dates[-1]
    pct_by_td: dict[str, float] = {}
    bench_name = "沪深300"
    try:
        rows = db.fetchall_dicts(
            """
            SELECT CAST(trade_date AS VARCHAR) AS td, pct_chg
            FROM index_benchmark_daily
            WHERE symbol = '000300.SH' AND trade_date BETWEEN ? AND ?
            ORDER BY trade_date ASC
            """,
            [min_td, max_td],
        )
        for r in rows:
            if r.get("pct_chg") is not None:
                pct_by_td[str(r["td"])[:10]] = safe_float(r.get("pct_chg"), 0.0)
    except Exception:
        pct_by_td = {}

    if not all(d in pct_by_td for d in dates[1:]):
        bench_name = "上证指数"
        pct_by_td = {row["iso"]: row["shPct"] for row in local_pulses(db, len(dates), until=max_td)
                     if row["iso"] in dates and row["shPct"] is not None}
    return bench_name, pct_by_td


def _compound_cum_pct_from_daily(dates: list[str], daily_pct: dict[str, float]) -> dict[str, float]:
    """Compound daily returns anchored at 0.0% on `dates[0]`."""
    out: dict[str, float] = {}
    nav = 1.0
    for i, td in enumerate(dates):
        if i == 0:
            out[td] = 0.0
            continue
        if td not in daily_pct:
            break
        nav *= 1.0 + daily_pct[td] / 100.0
        out[td] = round((nav - 1.0) * 100.0, 2)
    return out


def _aggregate_sector_lhb_5d(
    db: DuckDBClient,
    members: list[str],
    recent_dates: list[str],
) -> dict[str, Any]:
    """Aggregate recent 5-day Dragon-Tiger Board (LHB) hotmoney/institution/northbound flows."""
    empty = {
        "lhb_hotmoney_5d_yi": 0.0,
        "lhb_inst_5d_yi": 0.0,
        "lhb_north_5d_yi": 0.0,
        "lhb_active_stocks": [],
    }
    if not members or not recent_dates:
        return empty
    min_td, max_td = recent_dates[0], recent_dates[-1]
    clean_mems = sorted({str(m).upper() for m in members if m})[:400]
    if not clean_mems:
        return empty
    ph = ",".join(["?"] * len(clean_mems))
    try:
        rows = db.fetchall_dicts(
            f"""
            SELECT CAST(s.trade_date AS VARCHAR) AS td, UPPER(s.symbol) AS symbol,
                   COALESCE(d.name, UPPER(s.symbol)) AS stock_name,
                   s.seat_category, s.hot_money_tag, s.net_yi
            FROM intel_lhb_seats s
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            WHERE s.trade_date BETWEEN ? AND ? AND UPPER(s.symbol) IN ({ph})
            """,
            [min_td, max_td, *clean_mems],
        )
    except Exception:
        return empty

    hm_net = 0.0
    inst_net = 0.0
    north_net = 0.0
    by_sym: dict[str, dict[str, Any]] = {}
    for r in rows:
        cat = str(r.get("seat_category") or "").upper()
        net = safe_float(r.get("net_yi"), 0.0)
        sym = str(r.get("symbol") or "").upper()
        if cat == "HOT_MONEY":
            hm_net += net
        elif cat == "INSTITUTION":
            inst_net += net
        elif cat == "NORTHBOUND":
            north_net += net
        item = by_sym.setdefault(
            sym,
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": str(r.get("stock_name") or sym),
                "net_yi": 0.0,
                "tags": [],
                "latest_date": str(r.get("td") or "")[:10],
            },
        )
        item["net_yi"] += net
        item["latest_date"] = max(item["latest_date"], str(r.get("td") or "")[:10])
        tag = str(r.get("hot_money_tag") or "").strip()
        if not tag and cat == "INSTITUTION":
            tag = "机构专用"
        elif not tag and cat == "NORTHBOUND":
            tag = "陆股通"
        if tag and tag not in item["tags"] and len(item["tags"]) < 3:
            item["tags"].append(tag)

    active = sorted(by_sym.values(), key=lambda x: -abs(x["net_yi"]))[:6]
    for a in active:
        a["net_yi"] = round(a["net_yi"], 2)
    return {
        "lhb_hotmoney_5d_yi": round(hm_net, 2),
        "lhb_inst_5d_yi": round(inst_net, 2),
        "lhb_north_5d_yi": round(north_net, 2),
        "lhb_active_stocks": active,
    }


def _match_sector_etf(
    db: DuckDBClient,
    parent_sector_id: str,
    recent_dates: list[str],
    sector_name: str = "",
) -> tuple[str, float]:
    """Return linked sector ETF name and 5D estimated net inflow if available."""
    if not recent_dates:
        return "", 0.0
    etf_name = ""
    matched_sym = ""
    if sector_name:
        for esym, nm, _sup_id, sub in CURATED_SECTOR_ETFS:
            if any(tok and tok in sub for tok in (sector_name[:2], sector_name[-2:])) or sector_name in sub:
                etf_name, matched_sym = nm, esym
                break
    if not etf_name and parent_sector_id:
        for esym, nm, sup_id, _sub in CURATED_SECTOR_ETFS:
            if sup_id == parent_sector_id:
                etf_name, matched_sym = nm, esym
                break
    if not etf_name:
        return "", 0.0
    try:
        if matched_sym:
            rows = db.fetchall_dicts(
                "SELECT SUM(est_net_inflow_yi) AS net_5d FROM etf_daily_flow WHERE etf_symbol = ? AND trade_date BETWEEN ? AND ?",
                [matched_sym, recent_dates[0], recent_dates[-1]],
            )
            net_5d = round(safe_float((rows[0] if rows else {}).get("net_5d"), 0.0), 2)
            if net_5d != 0.0:
                return etf_name, net_5d
        if parent_sector_id:
            rows = db.fetchall_dicts(
                "SELECT SUM(est_net_inflow_yi) AS net_5d FROM etf_daily_flow WHERE super_sector_id = ? AND trade_date BETWEEN ? AND ?",
                [parent_sector_id, recent_dates[0], recent_dates[-1]],
            )
            net_5d = round(safe_float((rows[0] if rows else {}).get("net_5d"), 0.0), 2)
        else:
            net_5d = 0.0
    except Exception:
        net_5d = 0.0
    return etf_name, net_5d


def _load_sector_catalysts(
    db: DuckDBClient,
    sector_name: str,
    related_industry: str,
    max_td: str,
) -> list[dict[str, str]]:
    """Fetch up to 5 recent catalyst news items relevant to this theme/industry."""
    if not max_td:
        return []
    tokens = [t for t in (sector_name, related_industry) if t and len(t) >= 2]
    if not tokens:
        return []
    rows = available_news(db, [max_td])[max_td]
    hits: list[dict[str, str]] = []
    seen: set[str] = set()
    for r in rows:
        title = str(r.get("title") or "").strip()
        if not title or title in seen:
            continue
        blob = f"{title} {r.get('themes_json') or ''}"
        if any(tok in blob for tok in tokens):
            seen.add(title)
            hits.append(
                {
                    "trade_date": str(r.get("td") or "")[:10],
                    "title": title,
                    "sentiment": str(r.get("sentiment_tag") or "中性"),
                }
            )
            if len(hits) >= 5:
                break
    return hits


def get_sector_history_payload(
    db: DuckDBClient,
    sector_code: str,
    *,
    level: str = "CONCEPT",
    days: int = 60,
    intraday: bool = True,
    trade_date: str | None = None,
) -> dict[str, Any]:
    """Return multi-day trend vs benchmark, daily capital flow, LHB breakdown, catalysts & intraday curve."""
    req_days = max(5, min(90, int(days)))
    load_days = max(50, req_days + 21)
    inp = _load_sector_inputs_from_db(db, days=load_days, end_trade_date=trade_date)
    dates = inp.get("dates") or []
    if not dates or (trade_date and dates[-1] != trade_date):
        return {"trade_date": trade_date or "", "sector_code": sector_code, "series": [], "intraday_curve": [], "capital_summary": {}, "catalysts": []}

    resolved_lvl, resolved_code, sdef = _resolve_sector_def(inp["defs_by_level"], sector_code, level)
    if not sdef:
        return {
            "trade_date": dates[-1],
            "level": resolved_lvl,
            "sector_code": sector_code,
            "sector_name": sector_code,
            "benchmark_name": "沪深300",
            "series": [],
            "intraday_curve": [],
            "capital_summary": {},
            "catalysts": [],
        }

    stored = read_closes(db, dates[-min(req_days,len(dates))], dates[-1], resolved_lvl, only=resolved_code)
    computed = overlay_history(rank_history(inp, resolved_lvl), stored)
    sdef = stored.get(dates[-1], {}).get(resolved_code, sdef)
    # Keep the true cross-sectional rank and only use a contiguous trailing window.
    rows = {r["trade_date"]: r for r in computed if r["sector_code"] == resolved_code}
    win_rows: list[dict[str, Any]] = []
    for td in reversed(dates[-req_days:]):
        if td not in rows:
            break
        win_rows.insert(0, rows[td])
    win_dates = [r["trade_date"] for r in win_rows]

    bench_name, bench_daily_pct = _load_benchmark_returns(db, win_dates)
    bench_cum = _compound_cum_pct_from_daily(win_dates, bench_daily_pct)

    returns = _compound_cum_pct_from_daily(win_dates, {r["trade_date"]: r["avg_pct"] for r in win_rows})
    series: list[dict[str, Any]] = []
    for r in win_rows:
        td = r["trade_date"]
        cum_pct = returns[td]
        c_idx = 100.0 + cum_pct
        b_cum = bench_cum.get(td)
        series.append(
            {
                "trade_date": td,
                "mmdd": td[5:],
                "archived": bool(r.get("archived")), "has_limits": r["has_limits"],
                "close_idx": round(c_idx, 2),
                "cum_pct": cum_pct,
                "bench_cum_pct": b_cum,
                "excess_pct": round(cum_pct - b_cum, 2) if b_cum is not None else None,
                "pct_chg": round(safe_float(r.get("avg_pct")), 2),
                "red_ratio_pct": round(safe_float(r.get("red_ratio_pct")), 1),
                "zt_cnt": int(r.get("zt_cnt") or 0),
                "amount_yi": round(safe_float(r.get("amount_yi")), 1),
                "mkt_amt_share_pct": round(safe_float(r.get("mkt_amt_share_pct")), 2),
                "mf_net_yi": round(r["mf_net_yi"], 2) if r["has_mf"] else None,
                "vol_ratio_5d": round(safe_float(r.get("vol_ratio_5d"), 1.0), 2),
                "resonance_score": round(safe_float(r.get("resonance_score")), 1),
            }
        )

    latest_r = win_rows[-1] if win_rows else {}
    members = sorted(str(m).upper() for m in (sdef.get("members") or set()))
    ind_counter = Counter(inp["industry_map"].get(m, "") for m in members if inp["industry_map"].get(m))
    related_industry = (
        str(sdef["sector_name"])
        if resolved_lvl == "INDUSTRY"
        else (ind_counter.most_common(1)[0][0] if ind_counter else "")
    )

    recent_5d = win_dates[-5:] if win_dates else []
    recent_20d = win_dates[-20:] if win_dates else []
    lhb_agg = _aggregate_sector_lhb_5d(db, members, recent_5d)
    etf_name, etf_net_5d = _match_sector_etf(
        db,
        str(sdef.get("parent_sector_id") or ""),
        recent_5d,
        sector_name=str(sdef.get("sector_name") or ""),
    )

    mf_1d = round(safe_float(latest_r.get("mf_net_yi")), 2)
    mf_5d = round(sum(safe_float(r.get("mf_net_yi")) for r in win_rows[-5:]), 2)
    mf_20d = round(sum(safe_float(r.get("mf_net_yi")) for r in win_rows[-20:]), 2)
    share_now = round(safe_float(latest_r.get("mkt_amt_share_pct")), 2)
    share_5d_ago = round(safe_float(win_rows[-5].get("mkt_amt_share_pct"), share_now), 2) if len(win_rows) >= 5 else share_now

    curves = sector_curves(
        db, dates[-1], {resolved_code: members}, archived=dates[-1] in stored,
    ) if intraday else {}

    catalysts = _load_sector_catalysts(db, str(sdef["sector_name"]), related_industry, dates[-1])
    st = str(latest_r.get("lifecycle_stage") or "NEUTRAL")

    return {
        "trade_date": dates[-1],
        "level": resolved_lvl,
        "sector_code": resolved_code,
        "sector_name": str(sdef["sector_name"]),
        "related_industry": related_industry,
        "member_count": len(members),
        "lifecycle_stage": st,
        "lifecycle_label": LIFECYCLE_LABELS_CN.get(st, "中性轮动"),
        "reason_brief": str(latest_r.get("reason_brief") or ""),
        "benchmark_name": bench_name,
        "has_benchmark": len(win_dates) > 1 and all(d in bench_daily_pct for d in win_dates[1:]),
        "pct_1d": round(safe_float(latest_r.get("avg_pct")), 2),
        "pct_5d": round(safe_float(latest_r.get("rs_5d_pct")), 2),
        "pct_20d": round(safe_float(latest_r.get("rs_20d_pct")), 2),
        "red_ratio_pct": round(safe_float(latest_r.get("red_ratio_pct")), 1),
        "zt_cnt": int(latest_r.get("zt_cnt") or 0),
        "resonance_score": round(safe_float(latest_r.get("resonance_score")), 1),
        "series": series,
        "intraday_curve": curves.get(resolved_code, []), "intraday_archived": dates[-1] in stored,
        "capital_summary": {
            "mf_1d_yi": mf_1d,
            "mf_5d_yi": mf_5d,
            "mf_20d_yi": mf_20d,
            "amount_1d_yi": round(safe_float(latest_r.get("amount_yi")), 1),
            "vol_ratio_5d": round(safe_float(latest_r.get("vol_ratio_5d"), 1.0), 2),
            "mkt_share_1d_pct": share_now,
            "mkt_share_delta_5d": round(share_now - share_5d_ago, 2),
            "etf_name": etf_name,
            "etf_net_5d_yi": etf_net_5d,
            "window_days_lhb": len(recent_5d),
            "window_days_mf": len(recent_20d),
            **lhb_agg,
        },
        "catalysts": catalysts,
    }


def get_mainlines_compare_payload(
    db: DuckDBClient,
    *,
    level: str = "CONCEPT",
    days: int = 20,
    top_n: int = 6,
    selected: str | None = None,
    intraday: bool = False,
    trade_date: str | None = None,
) -> dict[str, Any]:
    """Dynamically surface Top 5~6 true market mainlines with synchronized multi-day comparison curves."""
    lvl = str(level or "CONCEPT").upper()
    if lvl not in ("CONCEPT", "INDUSTRY", "SUPER"):
        lvl = "CONCEPT"
    req_days = max(5, min(60, int(days)))
    inp = _load_sector_inputs_from_db(db, days=max(50, req_days + 21), end_trade_date=trade_date)
    dates = inp.get("dates") or []
    if not dates or (trade_date and dates[-1] != trade_date):
        return {"trade_date": trade_date or "", "level": lvl, "dates": [], "benchmark": [], "mainlines": []}

    sdefs = inp["defs_by_level"].get(lvl) or {}
    if lvl == "CONCEPT":
        sdefs = {c: d for c, d in sdefs.items() if not is_noise_concept_name(str(d.get("sector_name") or ""))}
        if not sdefs:
            lvl = "INDUSTRY"
            sdefs = inp["defs_by_level"].get("INDUSTRY") or {}

    stored = read_closes(db, dates[0], dates[-1], lvl)
    computed = overlay_history(rank_history(inp, lvl), stored)
    td_iso = dates[-1]
    today_rows = [r for r in computed if r["trade_date"] == td_iso and r["sector_code"] in sdefs]
    # Dynamic true mainline ranking: resonance + 5D RS + ZT breadth + capital flow
    today_rows.sort(
        key=lambda r: -(
            safe_float(r.get("resonance_score")) * 1.0
            + safe_float(r.get("rs_5d_pct")) * 1.2
            + int(r.get("zt_cnt") or 0) * 1.5
            + max(-5.0, min(10.0, safe_float(r.get("mf_net_5d_yi")) * 0.1))
        )
    )
    picked = today_rows[: max(3, min(8, int(top_n)))]
    if selected and not any(r["sector_code"] == selected for r in picked):
        pinned = next((r for r in today_rows if r["sector_code"] == selected), None)
        if pinned:
            picked = [pinned, *picked[:-1]]
    picked_codes = {r["sector_code"] for r in picked}

    groups = {c: stored.get(td_iso, sdefs).get(c, {}).get("members", []) for c in picked_codes}
    curves = sector_curves(db, td_iso, groups, archived=td_iso in stored) if intraday else {}
    win_dates = dates[-req_days:] if len(dates) > req_days else dates
    bench_name, bench_daily = _load_benchmark_returns(db, win_dates)
    bench_cum = _compound_cum_pct_from_daily(win_dates, bench_daily)

    by_code: dict[str, dict[str, dict[str, Any]]] = {}
    for r in computed:
        c = r["sector_code"]
        if c in picked_codes:
            by_code.setdefault(c, {})[r["trade_date"]] = r

    mainlines: list[dict[str, Any]] = []
    for idx, row in enumerate(picked):
        code = row["sector_code"]
        day_map = by_code.get(code, {})
        st = str(row.get("lifecycle_stage") or "NEUTRAL")
        mainlines.append(
            {
                "sector_code": code,
                "sector_name": str(row["sector_name"]),
                "level": lvl,
                "color": MAINLINE_PALETTE[idx % len(MAINLINE_PALETTE)],
                "lifecycle_stage": st,
                "lifecycle_label": LIFECYCLE_LABELS_CN.get(st, "中性轮动"),
                "pct_1d": round(safe_float(row.get("avg_pct")), 2),
                "pct_5d": round(safe_float(row.get("rs_5d_pct")), 2),
                "pct_20d": round(safe_float(row.get("rs_20d_pct")), 2),
                **comparison(day_map, win_dates),
                "intraday_curve": curves.get(code, []),
                "mf_1d_yi": round(safe_float(row.get("mf_net_yi")), 2),
                "mf_5d_yi": round(safe_float(row.get("mf_net_5d_yi")), 2),
                "mkt_amt_share_pct": round(safe_float(row.get("mkt_amt_share_pct")), 2),
                "zt_cnt": int(row.get("zt_cnt") or 0),
                "red_ratio_pct": round(safe_float(row.get("red_ratio_pct")), 1),
                "resonance_score": round(safe_float(row.get("resonance_score")), 1),
            }
        )

    return {
        "trade_date": td_iso,
        "level": lvl,
        "intraday_archived": td_iso in stored,
        "days": len(win_dates),
        "dates": win_dates,
        "mmdd_labels": [d[5:] for d in win_dates],
        "benchmark_name": bench_name,
        "has_benchmark": len(win_dates) > 1 and all(d in bench_daily for d in win_dates[1:]),
        "benchmark_series": [bench_cum.get(d) for d in win_dates],
        "mainlines": mainlines,
    }
