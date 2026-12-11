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

from app.domains.review.panoramic.diffusion_taxonomy import NOISE_THEME_TOKENS
from app.domains.sector.radar_service import _load_sector_inputs_from_db
from app.domains.sector.super_sectors import CURATED_SECTOR_ETFS, normalize_theme_key
from app.engines.sector_resonance import LIFECYCLE_LABELS_CN, compute_sector_universe_series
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
            pct_by_td[str(r["td"])[:10]] = safe_float(r.get("pct_chg"), 0.0)
    except Exception:
        pct_by_td = {}

    if len(pct_by_td) < max(2, len(dates) // 2):
        bench_name = "上证指数"
        pct_by_td = {}
        try:
            rows = db.fetchall_dicts(
                """
                SELECT CAST(trade_date AS VARCHAR) AS td, sh_pct
                FROM market_pulse_daily
                WHERE trade_date BETWEEN ? AND ?
                ORDER BY trade_date ASC
                """,
                [min_td, max_td],
            )
            for r in rows:
                pct_by_td[str(r["td"])[:10]] = safe_float(r.get("sh_pct"), 0.0)
        except Exception:
            pass
    return bench_name, pct_by_td


def _compound_cum_pct_from_daily(dates: list[str], daily_pct: dict[str, float]) -> dict[str, float]:
    """Compound daily returns anchored at 0.0% on `dates[0]`."""
    out: dict[str, float] = {}
    nav = 1.0
    for i, td in enumerate(dates):
        if i == 0:
            out[td] = 0.0
            continue
        r = daily_pct.get(td, 0.0)
        nav *= max(0.7, min(1.3, 1.0 + r / 100.0))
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
    try:
        rows = db.fetchall_dicts(
            """
            SELECT CAST(trade_date AS VARCHAR) AS td, title, themes_json, sentiment_tag
            FROM intel_catalyst_news
            WHERE trade_date <= ?
            ORDER BY trade_date DESC
            LIMIT 80
            """,
            [max_td],
        )
    except Exception:
        return []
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


def _resolve_sector_def(
    defs_by_level: dict[str, dict[str, dict[str, Any]]],
    sector_code: str,
    level: str,
) -> tuple[str, str, dict[str, Any] | None]:
    """Resolve sector definition by exact code or Chinese name across CONCEPT / INDUSTRY / SUPER."""
    target_lvl = str(level or "CONCEPT").upper()
    order = [target_lvl] + [lv for lv in ("CONCEPT", "INDUSTRY", "SUPER") if lv != target_lvl]
    norm_q = normalize_theme_key(sector_code)
    bare_code = sector_code[4:] if sector_code.upper().startswith("KPL:") else sector_code
    for lv in order:
        sdefs = defs_by_level.get(lv) or {}
        if sector_code in sdefs:
            return lv, sector_code, sdefs[sector_code]
        if bare_code in sdefs:
            return lv, bare_code, sdefs[bare_code]
        if f"IND:{sector_code}" in sdefs:
            return lv, f"IND:{sector_code}", sdefs[f"IND:{sector_code}"]
        for code, sd in sdefs.items():
            nm = str(sd.get("sector_name") or "")
            if nm == sector_code or (norm_q and normalize_theme_key(nm) == norm_q):
                return lv, code, sd
    return target_lvl, sector_code, None


def get_sector_history_payload(
    db: DuckDBClient,
    sector_code: str,
    *,
    level: str = "CONCEPT",
    days: int = 60,
    trade_date: str | None = None,
) -> dict[str, Any]:
    """Return multi-day trend vs benchmark, daily capital flow, LHB breakdown, catalysts & intraday curve."""
    req_days = max(5, min(90, int(days)))
    load_days = max(35, req_days + 10)
    inp = _load_sector_inputs_from_db(db, days=load_days, end_trade_date=trade_date)
    dates = inp.get("dates") or []
    if not dates:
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

    computed = compute_sector_universe_series(
        dates=dates,
        level=resolved_lvl,
        sector_defs={resolved_code: sdef},
        bars_by_date=inp["bars_by_date"],
        limits_by_date=inp["limits_by_date"],
        industry_map=inp["industry_map"],
        capital_flow_by_date=inp["capital_flow_by_date"],
        etf_flow_by_date=inp["etf_flow_by_date"],
        theme_flow_by_date=inp["theme_flow_by_date"],
        catalyst_counts_by_date=inp["catalyst_counts_by_date"],
    )
    computed.sort(key=lambda r: r["trade_date"])
    win_rows = computed[-req_days:] if len(computed) > req_days else computed
    win_dates = [r["trade_date"] for r in win_rows]

    bench_name, bench_daily_pct = _load_benchmark_returns(db, win_dates)
    bench_cum = _compound_cum_pct_from_daily(win_dates, bench_daily_pct)

    base_idx = safe_float(win_rows[0].get("close_idx"), 100.0) if win_rows else 100.0
    series: list[dict[str, Any]] = []
    for r in win_rows:
        td = r["trade_date"]
        c_idx = safe_float(r.get("close_idx"), base_idx)
        cum_pct = round(((c_idx / base_idx) - 1.0) * 100.0, 2) if base_idx > 0 else 0.0
        b_cum = bench_cum.get(td, 0.0)
        series.append(
            {
                "trade_date": td,
                "mmdd": td[5:],
                "close_idx": round(c_idx, 2),
                "cum_pct": cum_pct,
                "bench_cum_pct": b_cum,
                "excess_pct": round(cum_pct - b_cum, 2),
                "pct_chg": round(safe_float(r.get("avg_pct")), 2),
                "red_ratio_pct": round(safe_float(r.get("red_ratio_pct")), 1),
                "zt_cnt": int(r.get("zt_cnt") or 0),
                "amount_yi": round(safe_float(r.get("amount_yi")), 1),
                "mkt_amt_share_pct": round(safe_float(r.get("mkt_amt_share_pct")), 2),
                "mf_net_yi": round(safe_float(r.get("mf_net_yi")), 2),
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

    # Best-effort 5m intraday pulse curve when concept code matches live theme_radar_service
    intraday_curve: list[dict[str, Any]] = []
    if resolved_lvl == "CONCEPT":
        try:
            from app.services.theme_radar_service import get_theme_radar_detail

            det = get_theme_radar_detail(resolved_code)
            raw_curve = det.get("intraday_curve") or []
            if isinstance(raw_curve, list) and raw_curve:
                intraday_curve = [
                    {
                        "time": str(pt.get("time") or ""),
                        "pct_chg": round(safe_float(pt.get("pct_chg")), 2),
                        "chg_speed": round(safe_float(pt.get("chg_speed")), 2),
                        "strength": round(safe_float(pt.get("strength")), 1),
                    }
                    for pt in raw_curve
                    if pt.get("time")
                ]
        except Exception:
            intraday_curve = []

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
        "pct_1d": round(safe_float(latest_r.get("avg_pct")), 2),
        "pct_5d": round(safe_float(latest_r.get("rs_5d_pct")), 2),
        "pct_20d": round(safe_float(latest_r.get("rs_20d_pct")), 2),
        "red_ratio_pct": round(safe_float(latest_r.get("red_ratio_pct")), 1),
        "zt_cnt": int(latest_r.get("zt_cnt") or 0),
        "resonance_score": round(safe_float(latest_r.get("resonance_score")), 1),
        "series": series,
        "intraday_curve": intraday_curve,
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
    trade_date: str | None = None,
) -> dict[str, Any]:
    """Dynamically surface Top 5~6 true market mainlines with synchronized multi-day comparison curves."""
    lvl = str(level or "CONCEPT").upper()
    if lvl not in ("CONCEPT", "INDUSTRY"):
        lvl = "CONCEPT"
    req_days = max(5, min(60, int(days)))
    inp = _load_sector_inputs_from_db(db, days=max(30, req_days + 5), end_trade_date=trade_date)
    dates = inp.get("dates") or []
    if not dates:
        return {"trade_date": trade_date or "", "level": lvl, "dates": [], "benchmark": [], "mainlines": []}

    sdefs = inp["defs_by_level"].get(lvl) or {}
    if lvl == "CONCEPT":
        sdefs = {c: d for c, d in sdefs.items() if not is_noise_concept_name(str(d.get("sector_name") or ""))}
        if not sdefs:
            lvl = "INDUSTRY"
            sdefs = inp["defs_by_level"].get("INDUSTRY") or {}

    computed = compute_sector_universe_series(
        dates=dates,
        level=lvl,
        sector_defs=sdefs,
        bars_by_date=inp["bars_by_date"],
        limits_by_date=inp["limits_by_date"],
        industry_map=inp["industry_map"],
        capital_flow_by_date=inp["capital_flow_by_date"],
        etf_flow_by_date=inp["etf_flow_by_date"],
        theme_flow_by_date=inp["theme_flow_by_date"],
        catalyst_counts_by_date=inp["catalyst_counts_by_date"],
    )
    td_iso = dates[-1]
    today_rows = [r for r in computed if r["trade_date"] == td_iso]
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
    picked_codes = {r["sector_code"] for r in picked}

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
        first_row = next((day_map[d] for d in win_dates if d in day_map), row)
        base_idx = safe_float(first_row.get("close_idx"), 100.0)
        cum_series: list[float] = []
        mf_series: list[float] = []
        last_cum = 0.0
        for td in win_dates:
            dr = day_map.get(td)
            if dr:
                c_idx = safe_float(dr.get("close_idx"), base_idx)
                last_cum = round(((c_idx / base_idx) - 1.0) * 100.0, 2) if base_idx > 0 else 0.0
                mf_series.append(round(safe_float(dr.get("mf_net_yi")), 2))
            else:
                mf_series.append(0.0)
            cum_series.append(last_cum)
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
                "cum_window_pct": cum_series[-1] if cum_series else 0.0,
                "mf_1d_yi": round(safe_float(row.get("mf_net_yi")), 2),
                "mf_5d_yi": round(safe_float(row.get("mf_net_5d_yi")), 2),
                "mkt_amt_share_pct": round(safe_float(row.get("mkt_amt_share_pct")), 2),
                "zt_cnt": int(row.get("zt_cnt") or 0),
                "red_ratio_pct": round(safe_float(row.get("red_ratio_pct")), 1),
                "resonance_score": round(safe_float(row.get("resonance_score")), 1),
                "cum_series": cum_series,
                "mf_series": mf_series,
            }
        )

    return {
        "trade_date": td_iso,
        "level": lvl,
        "days": len(win_dates),
        "dates": win_dates,
        "mmdd_labels": [d[5:] for d in win_dates],
        "benchmark_name": bench_name,
        "benchmark_series": [bench_cum.get(d, 0.0) for d in win_dates],
        "mainlines": mainlines,
    }
