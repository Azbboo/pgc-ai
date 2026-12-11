"""Call-Auction Calendar, Stock Dual-Dimension History (09:15-09:25 + N-day) & Sector N-day History."""

from __future__ import annotations

from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.connectors.meoz_flagship import fetch_auction_tick_evolution
from app.domains.auction.sector_members_helper import (
    analyze_auction_tick_pattern,
    extract_fd_minute_timeline,
    load_theme_members_for_date,
)
from app.domains.market.directory_service import normalize_symbol
from app.engines.call_auction import (
    compute_sector_strength_v3,
    enrich_sector_strength_100,
    fallback_strength_from_legacy_score,
)
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change


def get_auction_dates_payload(db: DuckDBClient, *, limit: int = 60) -> dict[str, Any]:
    """Return available historical call-auction trading dates with top theme & emotion metadata."""
    date_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, COUNT(*) AS stock_count
        FROM daily_auction
        GROUP BY trade_date
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [max(5, min(120, int(limit)))],
    )
    if not date_rows:
        return {"dates": [], "latest_date": ""}

    frozen_rows = db.fetchall_dicts(
        "SELECT CAST(trade_date AS VARCHAR) AS td, COUNT(*) AS cnt FROM auction_candidates_daily WHERE is_frozen = TRUE GROUP BY trade_date"
    )
    frozen_map = {str(r["td"])[:10]: int(r.get("cnt") or 0) for r in frozen_rows}

    top_sec_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, theme_name, sector_score
        FROM theme_auction_daily
        ORDER BY trade_date DESC, sector_score DESC, auc_net DESC
        """
    )
    top_sec_map: dict[str, tuple[str, int]] = {}
    for r in top_sec_rows:
        d = str(r["td"])[:10]
        if d not in top_sec_map:
            top_sec_map[d] = (str(r.get("theme_name") or ""), int(r.get("sector_score") or 10))

    emo_rows = db.fetchall_dicts("SELECT CAST(trade_date AS VARCHAR) AS td, emotion_stage FROM market_emotion_daily")
    emo_map = {str(r["td"])[:10]: str(r.get("emotion_stage") or "") for r in emo_rows}
    stage_zh = {"ice": "冰点", "start": "启动", "ferment": "发酵", "climax": "高潮", "diverge": "分歧", "ebb": "退潮"}

    items = []
    for r in date_rows:
        d = str(r["td"])[:10]
        t_name, t_score = top_sec_map.get(d, ("", 0))
        st_key = emo_map.get(d, "")
        items.append(
            {
                "trade_date": d,
                "stock_count": int(r.get("stock_count") or 0),
                "is_frozen": frozen_map.get(d, 0) > 0,
                "top_sector_name": t_name,
                "top_sector_score": t_score,
                "emotion_label": stage_zh.get(st_key, st_key),
            }
        )
    return {"dates": items, "latest_date": items[0]["trade_date"] if items else ""}


def get_stock_auction_history_payload(
    db: DuckDBClient,
    symbol: str,
    *,
    trade_date: str | None = None,
    days: int = 10,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return dual-dimension auction history: micro 09:15-09:25 ticks + macro N-day auction series."""
    cfg = settings or get_settings()
    sym = normalize_symbol(symbol)
    if not sym:
        return {
            "symbol": symbol,
            "name": symbol,
            "trade_date": trade_date or "",
            "ticks": [],
            "pattern_tag": "暂无数据",
            "pattern_tone": "neutral",
            "seal_timeline": [],
            "daily_series": [],
        }

    td = (trade_date or "").strip()[:10]
    if not td:
        latest = db.fetch_scalar("SELECT MAX(trade_date) FROM daily_auction WHERE UPPER(symbol) = ?", [sym])
        td = str(latest)[:10] if latest else ""

    ticks = fetch_auction_tick_evolution(sym, td, settings=cfg) if td else []
    pattern_tag, pattern_tone = analyze_auction_tick_pattern(ticks)

    seal_timeline: list[dict[str, Any]] = []
    if td:
        fd_local = db.fetchone_dict(
            "SELECT ztwme_0920, ztwme_0925 FROM daily_auction_fd_frames WHERE trade_date = ? AND UPPER(symbol) = ?",
            [td, sym],
        )
        if fd_local:
            if safe_float(fd_local.get("ztwme_0920"), 0.0) > 0:
                seal_timeline.append({"time": "09:20", "seal_wan": round(safe_float(fd_local["ztwme_0920"]) / 1e4, 1)})
            if safe_float(fd_local.get("ztwme_0925"), 0.0) > 0:
                seal_timeline.append({"time": "09:25", "seal_wan": round(safe_float(fd_local["ztwme_0925"]) / 1e4, 1)})
        if not seal_timeline and cfg.has_meoz_api_key():
            rt = get_redis_runtime(cfg)
            fd_cache_key = f"pgc:auction:fdtl:{sym}:{td}"
            cached_tl = rt.get_json(fd_cache_key)
            if isinstance(cached_tl, list):
                seal_timeline = cached_tl
            else:
                ad = get_meoz_adapter(cfg)
                try:
                    fd_rows = ad.query(
                        "daily_auc_fd",
                        params={"tradedate": td.replace("-", ""), "symbols": sym.split(".")[0]},
                        task_id="auc-fdtl",
                    )
                    if fd_rows:
                        seal_timeline = extract_fd_minute_timeline(fd_rows[0])
                        if seal_timeline:
                            rt.set_json(fd_cache_key, seal_timeline, ttl_seconds=600.0)
                except MeoZError:
                    pass
                finally:
                    ad.close()

    lim = max(3, min(30, int(days)))
    auc_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, name, m_price, auc_pct_chg,
               auc_amt, auc_vol_ratio, auc_to_pre_vol_pct, auc_net
        FROM daily_auction
        WHERE UPPER(symbol) = ? AND (? = '' OR trade_date <= ?)
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [sym, td, td or "2099-12-31", lim],
    )
    auc_rows.reverse()
    dates_list = [str(r["td"])[:10] for r in auc_rows if r.get("td")]
    stock_name = str(auc_rows[-1].get("name") or sym) if auc_rows else sym

    snap_by_d: dict[str, dict[str, Any]] = {}
    if dates_list:
        for sr in db.fetchall_dicts(
            """
            SELECT CAST(trade_date AS VARCHAR) AS td, open, high, low, close, pct_chg
            FROM screener_daily_snapshot
            WHERE UPPER(symbol) = ? AND trade_date >= ?
            ORDER BY trade_date ASC
            """,
            [sym, dates_list[0]],
        ):
            snap_by_d[str(sr["td"])[:10]] = sr
    all_snap_dates = sorted(snap_by_d.keys())
    next_date_map = {all_snap_dates[i]: all_snap_dates[i + 1] for i in range(len(all_snap_dates) - 1)}

    daily_series: list[dict[str, Any]] = []
    for r in auc_rows:
        d = str(r["td"])[:10]
        mp = safe_float(r.get("m_price"), 0.0)
        sq = snap_by_d.get(d)
        cp = safe_float(sq.get("close"), 0.0) if sq else 0.0
        hp = safe_float(sq.get("high"), 0.0) if sq else 0.0
        lp = safe_float(sq.get("low"), 0.0) if sq else 0.0
        nxt = next_date_map.get(d)
        nxt_c = safe_float(snap_by_d[nxt].get("close"), 0.0) if (nxt and nxt in snap_by_d) else 0.0
        daily_series.append(
            {
                "trade_date": d,
                "mmdd": d[5:],
                "m_price": round(mp, 2),
                "auc_pct_chg": round(safe_float(r.get("auc_pct_chg"), 0.0), 2),
                "auc_amt_yi": round(safe_float(r.get("auc_amt"), 0.0) / 1e8, 3),
                "auc_vol_ratio": round(safe_float(r.get("auc_vol_ratio"), 0.0), 2),
                "auc_to_pre_vol_pct": round(safe_float(r.get("auc_to_pre_vol_pct"), 0.0), 2),
                "auc_net_wan": round(safe_float(r.get("auc_net"), 0.0) / 1e4, 1),
                "close_price": round(cp, 2) if cp > 0 else None,
                "day_pct_chg": round(safe_float(sq.get("pct_chg"), 0.0), 2) if (sq and cp > 0) else None,
                "after_auc_pct": round(safe_pct_change(cp, mp), 2) if (cp > 0 and mp > 0) else None,
                "high_from_auc_pct": round(safe_pct_change(hp, mp), 2) if (hp > 0 and mp > 0) else None,
                "low_from_auc_pct": round(safe_pct_change(lp, mp), 2) if (lp > 0 and mp > 0) else None,
                "t1_close_pct": round(safe_pct_change(nxt_c, mp), 2) if (nxt_c > 0 and mp > 0) else None,
            }
        )

    return {
        "symbol": sym,
        "name": stock_name,
        "trade_date": td,
        "ticks": ticks,
        "pattern_tag": pattern_tag,
        "pattern_tone": pattern_tone,
        "seal_timeline": seal_timeline,
        "daily_series": daily_series,
    }


def get_sector_auction_history_payload(
    db: DuckDBClient,
    theme_code: str,
    *,
    trade_date: str | None = None,
    days: int = 10,
) -> dict[str, Any]:
    """Return N-day sector auction strength, strong count, net amount & post-auction premium series."""
    key = theme_code.strip()
    lim = max(3, min(30, int(days)))
    td = (trade_date or "").strip()[:10]
    if not td:
        latest = db.fetch_scalar("SELECT MAX(trade_date) FROM daily_auction")
        td = str(latest)[:10] if latest else ""

    rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, theme_code, theme_name, stock_count,
               strong_cnt, strong_ratio, auc_net, auc_buy, auc_sell, bs_ratio, out_ratio,
               avg_chg, avg_vr, sector_score, is_emerging_small, is_fake_strong
        FROM theme_auction_daily
        WHERE (theme_code = ? OR theme_name = ?) AND (? = '' OR trade_date <= ?)
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [key, key, td, td or "2099-12-31", lim],
    )
    rows.reverse()

    members = load_theme_members_for_date(db, td or "2099-12-31")
    matched_members = [m for m in members if m["theme_code"] == key or m["theme_name"] == key]
    resolved_code = rows[-1]["theme_code"] if rows else (matched_members[0]["theme_code"] if matched_members else key)
    resolved_name = rows[-1]["theme_name"] if rows else (matched_members[0]["theme_name"] if matched_members else key)
    member_syms = {m["symbol"] for m in members if m["theme_code"] == resolved_code}

    if len(rows) < 3 and member_syms:
        date_rows = db.fetchall_dicts(
            "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM daily_auction WHERE (? = '' OR trade_date <= ?) ORDER BY trade_date DESC LIMIT ?",
            [td, td or "2099-12-31", lim],
        )
        dates_asc = sorted(str(r["td"])[:10] for r in date_rows if r.get("td"))
        computed_rows: list[dict[str, Any]] = []
        for d in dates_asc:
            auc_rows = db.fetchall_dicts("SELECT * FROM daily_auction WHERE trade_date = ?", [d])
            sec_res = compute_sector_strength_v3(auc_rows, members, is_live_today=False)
            hit = sec_res["theme_scores"].get(resolved_code)
            if hit:
                computed_rows.append({"td": d, **hit})
        if computed_rows:
            rows = computed_rows

    live_avg_by_day: dict[str, float] = {}
    if rows and member_syms:
        d_min = str(rows[0]["td"])[:10]
        d_max = str(rows[-1]["td"])[:10]
        ph = ",".join("?" for _ in member_syms)
        s_rows = db.fetchall_dicts(
            f"""
            SELECT CAST(trade_date AS VARCHAR) AS td, AVG(pct_chg) AS avg_live
            FROM screener_daily_snapshot
            WHERE trade_date >= ? AND trade_date <= ? AND UPPER(symbol) IN ({ph}) AND close > 0
            GROUP BY trade_date
            """,
            [d_min, d_max, *sorted(member_syms)],
        )
        live_avg_by_day = {str(r["td"])[:10]: round(safe_float(r.get("avg_live"), 0.0), 2) for r in s_rows}

    # Cross-sectionally enrich historical rows with 0~100 strength score per trade_date
    strength_by_day: dict[str, tuple[int, str]] = {}
    dates_needing_score = [str(r["td"])[:10] for r in rows if "strength_score" not in r]
    if dates_needing_score:
        ph_d = ",".join("?" for _ in dates_needing_score)
        day_all_rows = db.fetchall_dicts(
            f"""
            SELECT CAST(trade_date AS VARCHAR) AS td, theme_code, theme_name, stock_count,
                   strong_cnt, strong_ratio, auc_net, auc_buy, auc_sell, bs_ratio, out_ratio,
                   avg_chg, avg_vr, sector_score, is_emerging_small, is_fake_strong
            FROM theme_auction_daily
            WHERE trade_date IN ({ph_d})
            """,
            dates_needing_score,
        )
        by_day: dict[str, list[dict[str, Any]]] = {}
        for dr in day_all_rows:
            by_day.setdefault(str(dr["td"])[:10], []).append(dr)
        for d_key, d_list in by_day.items():
            enriched = enrich_sector_strength_100(d_list, sort_output=False)
            hit = next(
                (x for x in enriched if x.get("theme_code") == resolved_code or x.get("theme_name") == resolved_name),
                None,
            )
            if hit:
                strength_by_day[d_key] = (
                    int(hit.get("strength_score") or 50),
                    str(hit.get("strength_grade") or "B"),
                )

    series = []
    for r in rows:
        d = str(r["td"])[:10]
        avg_auc = round(safe_float(r.get("avg_chg"), 0.0), 2)
        avg_live = live_avg_by_day.get(d)
        if "strength_score" in r and r.get("strength_score") is not None:
            s100 = int(r["strength_score"])
            sgrade = str(r.get("strength_grade") or "B")
        elif d in strength_by_day:
            s100, sgrade = strength_by_day[d]
        else:
            s100, sgrade, _ = fallback_strength_from_legacy_score(int(r.get("sector_score") or 10))
        series.append(
            {
                "trade_date": d,
                "mmdd": d[5:],
                "sector_score": int(r.get("sector_score") or 10),
                "strength_score": s100,
                "strength_grade": sgrade,
                "strong_cnt": int(r.get("strong_cnt") or 0),
                "stock_count": int(r.get("stock_count") or 0),
                "auc_net_wan": round(safe_float(r.get("auc_net"), 0.0) / 1e4, 1),
                "avg_auc_chg": avg_auc,
                "avg_live_chg": avg_live,
                "after_auc_premium": round(avg_live - avg_auc, 2) if avg_live is not None else None,
            }
        )

    return {
        "theme_code": resolved_code,
        "theme_name": resolved_name,
        "days": len(series),
        "series": series,
    }
