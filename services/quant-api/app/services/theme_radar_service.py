"""100% Real MeoZ 3-Pane Theme Radar Service:
- Left: Top 30 Wind-Mouths (`fengk_kp`) + 240 Curated Themes (`themedaily_jx`) sortable by strength / pct / 5m speed / main net inflow
- Center: Selected theme 5-min intraday curve (`thememinute_jx`) + REAL constituent stocks (`thememembers_jx` x `daily` x `limit_pool`)
- Right: Real 5-min intraday anomaly timeline + multi-day persistence heatmap
"""

from __future__ import annotations

from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.domains.market import theme_observations as facts
from app.infra.redis_client import get_redis_runtime
from app.services.intel_service import get_catalyst_news_feed, get_theme_catalysts
from app.services.market_data_service import fmt_hhmm, get_latest_real_trade_date, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import session_matches
from app.utils.math_safe import safe_div, safe_float


def _fetch_real_theme_bundle(db: DuckDBClient, settings: Settings) -> dict[str, Any]:
    td_iso = get_latest_real_trade_date(settings) if settings.has_meoz_api_key() else ""
    if not td_iso:
        return {
            "trade_date": facts.archive_day(db),
            "themes_daily": [],
            "themes_minute": [],
            "fengk_leaders": [],
        }

    def _load() -> dict[str, Any]:
        td_compact = td_iso.replace("-", "")

        themes_daily: list[dict[str, Any]] = []
        themes_minute: list[dict[str, Any]] = []
        fengk_leaders: list[dict[str, Any]] = []

        ad = get_meoz_adapter(settings)
        try:
            themes_daily = ad.query("themedaily_jx", params={"tradedate": td_compact}, task_id="tr-daily")
        except MeoZError:
            themes_daily = []
        try:
            themes_minute = ad.query("thememinute_jx", params={"tradedate": td_compact}, task_id="tr-min")
        except MeoZError:
            themes_minute = []
        try:
            fengk_leaders = ad.query("fengk_kp", params={"tradedate": td_compact}, task_id="tr-fengk")
        except MeoZError:
            fengk_leaders = []
        ad.close()

        return {
            "trade_date": td_iso,
            "themes_daily": themes_daily,
            "themes_minute": themes_minute,
            "fengk_leaders": fengk_leaders,
        }

    bundle = get_redis_runtime(settings).single_flight(
        f"pgc:theme:radar_bundle:v2:{td_iso}",
        _load,
        ttl_seconds=120.0,
        cache_predicate=lambda b: bool(isinstance(b, dict) and b.get("themes_daily")),
    )
    return (
        bundle
        if isinstance(bundle, dict)
        else {"trade_date": td_iso, "themes_daily": [], "themes_minute": [], "fengk_leaders": []}
    )


def get_theme_radar_board(
    db: DuckDBClient,
    sort_by: str = "strength",
    q: str = "",
    settings: Settings | None = None,
) -> dict[str, Any]:
    cfg = settings or get_settings()
    bundle = _fetch_real_theme_bundle(db, cfg)
    td_iso = bundle["trade_date"]
    raw_daily = facts.observations(db, td_iso, bundle["themes_daily"])
    raw_min = facts.minutes(bundle["themes_minute"], td_iso)
    raw_fengk = [f for f in bundle["fengk_leaders"] if session_matches(f, td_iso)]

    # Market-wide real limit-up / break summary (ST filtered for cross-module consistency)
    lp_stats = db.fetchone_dict(
        """
        SELECT
            COUNT(*) AS observed_count, SUM(CASE WHEN limit_type = 'u' AND is_break = FALSE THEN 1 ELSE 0 END) AS zt_cnt,
            SUM(CASE WHEN limit_type = 'u' AND is_break = TRUE THEN 1 ELSE 0 END) AS break_cnt,
            SUM(CASE WHEN limit_type = 'd' THEN 1 ELSE 0 END) AS dt_cnt,
            MAX(CASE WHEN limit_type = 'u' AND is_break = FALSE THEN limit_times ELSE 0 END) AS max_board
        FROM limit_pool_history
        WHERE trade_date = ? AND UPPER(name) NOT LIKE '%ST%'
        """,
        [td_iso or None],
    )
    zt_cnt = int((lp_stats or {}).get("zt_cnt") or 0)
    brk_cnt = int((lp_stats or {}).get("break_cnt") or 0)
    dt_cnt = int((lp_stats or {}).get("dt_cnt") or 0)
    max_board = int((lp_stats or {}).get("max_board") or 0)
    covered = bool((lp_stats or {}).get("observed_count"))
    break_rate = round(safe_div(brk_cnt, zt_cnt + brk_cnt, 0.0) * 100.0, 1) if zt_cnt + brk_cnt else None

    # Map theme_symbol -> count of limit-up stocks inside that theme
    zt_syms = {
        normalize_symbol(str(r["symbol"]))
        for r in db.fetchall_dicts(
            "SELECT symbol FROM limit_pool_history WHERE trade_date = ? AND limit_type = 'u' AND is_break = FALSE AND UPPER(name) NOT LIKE '%ST%'",
            [td_iso or None],
        )
    }
    mem_rows = db.fetchall_dicts(
        "SELECT theme_symbol, symbols_json FROM theme_members_cache WHERE trade_date = ?",
        [td_iso or None],
    )
    theme_zt_cnt: dict[str, int] = {}
    for mr in mem_rows:
        members = facts.symbols(mr["symbols_json"])
        if members and covered:
            theme_zt_cnt[mr["theme_symbol"]] = sum(sym in zt_syms for sym in members)
    cumulative = facts.rolling(db, td_iso, raw_daily)
    themes = []
    for row in raw_daily:
        code = row["theme_symbol"]
        move = cumulative.get(code)
        themes.append(
            {
                **row,
                "zt_count": theme_zt_cnt.get(code),
                "cum_5d_pct": move,
                "quadrant_tag": facts.classify(move, row["main_net_yi"], row["pct_chg"]),
            }
        )

    kw = q.strip().lower()
    if kw:
        themes = [t for t in themes if kw in t["theme_name"].lower() or kw in t["theme_symbol"].lower()]

    key = {
        "strength": "strength",
        "pct_chg": "pct_chg",
        "chg_speed": "chg_speed",
        "main_net": "main_net_yi",
    }.get(sort_by, "strength")
    themes.sort(
        key=lambda row: (row[key] is None, -(row[key] or 0), -(row["pct_chg"] or 0), row["theme_symbol"])
    )
    # Top 30 wind-mouth leaders from `fengk_kp`
    wind_leaders = [
        {
            "symbol": normalize_symbol(str(f.get("symbol", ""))),
            "name": str(f.get("name") or ""),
            "strength": facts.amount(f.get("strength"), digits=0),
            "pct_chg": facts.amount(f.get("pct_chg")),
            "main_net_yi": facts.amount(f.get("main_net_amount"), scale=1e8),
            "themes": str(f.get("selected_themes") or ""),
        }
        for f in raw_fengk[:12]
    ]

    # Build real intraday timeline from `thememinute_jx` (top momentum surges & drops)
    timeline = []
    seen_tl: set[tuple[str, str]] = set()
    for m in sorted(
        raw_min,
        key=lambda x: (str(x.get("trademin", "")), abs(safe_float(x.get("pct_chg"), 0.0))),
        reverse=True,
    ):
        tmin = str(m.get("trademin") or "")
        tname = str(m.get("theme_name") or "")
        tsym = str(m.get("theme_symbol") or "")
        if not tname or (tmin, tsym) in seen_tl:
            continue
        seen_tl.add((tmin, tsym))
        pct = round(safe_float(m.get("pct_chg"), 0.0), 2)
        spd = round(safe_float(m.get("chg_speed"), 0.0), 2)
        hhmm = f"{tmin[:2]}:{tmin[2:]}" if len(tmin) == 4 else tmin
        kind = "急拉点火" if (pct >= 3.0 or spd >= 1.0) else ("跌幅较大" if pct <= -2.0 else "盘中异动")
        timeline.append(
            {
                "id": f"tl-{tsym}-{tmin}",
                "time": hhmm,
                "theme_symbol": tsym,
                "theme_name": tname,
                "pct_chg": pct,
                "strength": facts.amount(m.get("strength"), digits=0),
                "kind": kind,
            }
        )
        if len(timeline) >= 30:
            break

    return {
        "trade_date": td_iso,
        "market_summary": {
            "zt_count": zt_cnt if covered else None,
            "break_count": brk_cnt if covered else None,
            "break_rate": break_rate,
            "dt_count": dt_cnt if covered else None,
            "max_board": max_board if covered else None,
            "top3_themes": [t["theme_name"] for t in themes[:3]],
        },
        "themes": themes[:50],
        "wind_leaders": wind_leaders,
        "timeline": timeline,
        "catalyst_feed": get_catalyst_news_feed(db, limit=18, as_of=td_iso),
    }


def get_theme_detail(
    db: DuckDBClient,
    theme_symbol: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return 5-min intraday curve & REAL constituent stocks (Limit Leaders / Trend Cores / Laggard Warnings) for a chosen theme."""
    cfg = settings or get_settings()
    bundle = _fetch_real_theme_bundle(db, cfg)
    td_iso = bundle["trade_date"]
    raw_daily = facts.observations(db, td_iso, bundle["themes_daily"])
    raw_min = facts.minutes(bundle["themes_minute"], td_iso)

    meta = next((r for r in raw_daily if str(r.get("theme_symbol")) == theme_symbol), None)
    theme_name = str(meta.get("theme_name")) if meta else theme_symbol

    # Build 5-minute intraday series for selected theme + top 2 strongest themes for comparison
    top_syms = [theme_symbol]
    for r in sorted(raw_daily, key=lambda x: -safe_float(x.get("strength"), 0.0)):
        ts = str(r.get("theme_symbol") or "")
        if ts and ts not in top_syms:
            top_syms.append(ts)
        if len(top_syms) >= 3:
            break

    by_theme_min: dict[str, dict[str, float]] = {s: {} for s in top_syms}
    name_map = {r["theme_symbol"]:r["theme_name"] for r in raw_daily}
    name_map[theme_symbol] = theme_name
    all_mins: set[str] = set()
    for m in raw_min:
        ts = str(m.get("theme_symbol") or "")
        if ts not in by_theme_min:
            continue
        tmin = str(m.get("trademin") or "")
        hhmm = f"{tmin[:2]}:{tmin[2:]}" if len(tmin) == 4 else tmin
        all_mins.add(hhmm)
        by_theme_min[ts][hhmm] = round(safe_float(m.get("pct_chg"), 0.0), 2)
        if m.get("theme_name"):
            name_map[ts] = str(m["theme_name"])

    sorted_mins = sorted(all_mins)
    curves = []
    for ts in top_syms:
        pts = [by_theme_min[ts].get(mm) for mm in sorted_mins]
        curves.append({"theme_symbol": ts, "theme_name": name_map.get(ts, ts), "points": pts})

    # Real constituent stocks via theme_members_cache x screener_daily_snapshot x limit_pool_history
    mem_row = db.fetchone_dict(
        "SELECT symbols_json FROM theme_members_cache WHERE trade_date = ? AND theme_symbol = ?",
        [td_iso or None, theme_symbol],
    )
    norm_syms = facts.symbols(mem_row["symbols_json"]) if mem_row else []

    constituents: list[dict[str, Any]] = []
    if norm_syms:
        placeholders = ",".join(["?"] * len(norm_syms))
        rows = db.fetchall_dicts(
            f"""
            SELECT s.symbol, s.name, s.close, s.pct_chg, s.amount_yi,
                   lp.limit_type, lp.is_break, lp.limit_times, lp.fd_amount_yi, lp.first_time, lp.open_times
            FROM screener_daily_snapshot s
            LEFT JOIN limit_pool_history lp ON lp.symbol = s.symbol AND lp.trade_date = s.trade_date
            WHERE s.trade_date = ? AND s.symbol IN ({placeholders})
              AND isfinite(s.pct_chg) AND s.close>0 AND isfinite(s.close) AND UPPER(s.name) NOT LIKE '%ST%'
            ORDER BY
              CASE WHEN lp.limit_type = 'u' AND lp.is_break = FALSE THEN 0 ELSE 1 END,
              COALESCE(lp.limit_times, 0) DESC,
              s.pct_chg DESC,
              s.amount_yi DESC
            LIMIT 40
            """,
            [td_iso, *norm_syms],
        )
        for r in rows:
            is_zt = r.get("limit_type") == "u" and not r.get("is_break")
            is_brk = bool(r.get("is_break"))
            ftime = fmt_hhmm(str(r.get("first_time") or ""))
            boards = int(r.get("limit_times") or 0) if is_zt else 0
            pct = round(safe_float(r["pct_chg"]), 2)
            amt = round(safe_float(r["amount_yi"]), 2)

            if is_zt and (boards >= 2 or (ftime and ftime <= "11:30")):
                role_group = "前排领涨"
            elif is_zt and ftime >= "14:00":
                role_group = "午后跟风"
            elif is_brk:
                role_group = "炸板警示"
            elif amt >= 10.0 and pct >= 3.0:
                role_group = "容量中军"
            elif pct >= 4.0:
                role_group = "强势助攻"
            else:
                role_group = "板块跟涨" if pct > 0 else "板块成分"

            constituents.append(
                {
                    "symbol": str(r["symbol"]),
                    "code": str(r["symbol"]).split(".")[0],
                    "name": str(r["name"]),
                    "price": round(safe_float(r["close"]), 2),
                    "pctChg": pct,
                    "amountYi": amt if amt > 0 else None,
                    "boards": boards,
                    "firstTime": ftime,
                    "fdAmountYi": facts.amount(r.get("fd_amount_yi"), positive=True),
                    "isBreak": is_brk,
                    "roleGroup": role_group,
                }
            )

    theme_intel = get_theme_catalysts(
        db,
        theme_name=theme_name,
        constituent_symbols=[c["symbol"] for c in constituents] or norm_syms[:40],
        limit=6,
        as_of=td_iso,
    )

    return {
        "trade_date": td_iso,
        "theme_symbol": theme_symbol,
        "theme_name": theme_name,
        "stats": {key: (meta or {}).get(key) for key in ("strength", "pct_chg", "main_net_yi", "amount_yi")},
        "intraday": {"minutes": sorted_mins, "curves": curves},
        "constituents": constituents,
        "catalysts": theme_intel["catalysts"],
        "hot_stocks": theme_intel["hot_stocks"],
        "hot_count": theme_intel["hot_count"],
        "crowded_count": theme_intel["crowded_count"],
    }
