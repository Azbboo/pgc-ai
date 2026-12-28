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
from app.domains.market.sessions import closed_through
from app.engines.call_auction import (
    compute_sector_strength_v3,
    enrich_sector_strength_100,
    fallback_strength_from_legacy_score,
)
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import session_symbol
from app.utils.math_safe import safe_float, safe_pct_change

from .time_rules import frozen_row_at_call, next_session, now_cn, opening_limit, request_day


def get_auction_dates_payload(db: DuckDBClient, *, limit: int = 60) -> dict[str, Any]:
    """Return available historical call-auction trading dates with top theme & emotion metadata."""
    now=now_cn()
    bound=opening_limit(now)
    date_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, COUNT(*) AS stock_count
        FROM daily_auction WHERE trade_date<=? AND m_price>0 AND auc_amt>0 AND auc_vol>0
        GROUP BY trade_date
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [bound,max(5, min(120, int(limit)))],
    )
    if not date_rows:
        return {"dates": [], "latest_date": ""}

    frozen_rows = db.fetchall_dicts(
        """SELECT CAST(trade_date AS VARCHAR) AS td, created_at, updated_at FROM auction_candidates_daily
           WHERE is_frozen = TRUE AND trade_date>=? AND trade_date<=?""",[date_rows[-1]["td"], bound]
    )
    frozen={r["td"] for r in frozen_rows if frozen_row_at_call(r["td"],r.get("created_at"),r.get("updated_at"),now)}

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
        st_key = emo_map.get(d, "") if d<=closed_through(now).isoformat() else ""
        items.append(
            {
                "trade_date": d,
                "stock_count": int(r.get("stock_count") or 0),
                "is_frozen": d in frozen,
                "top_sector_name": t_name,
                "top_sector_score": t_score,
                "emotion_label": stage_zh.get(st_key, ""),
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

    now=now_cn()
    if trade_date:
        td=request_day(trade_date,now).isoformat()
    else:
        latest=db.fetch_scalar("SELECT MAX(trade_date) FROM daily_auction WHERE UPPER(symbol)=? AND trade_date<=?",[sym,opening_limit(now)])
        td=str(latest)[:10] if latest else ""
    session_cap = min(td,opening_limit(now).isoformat())
    ticks = fetch_auction_tick_evolution(sym, td, settings=cfg) if td else []
    if td==now.date().isoformat():
        ticks=[tick for tick in ticks if tick.get("time","")<=now.strftime("%H:%M:%S")]
    pattern_tag, pattern_tone = analyze_auction_tick_pattern(ticks)

    seal_timeline: list[dict[str, Any]] = []
    if td and td<=session_cap:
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
            fd_cache_key = f"pgc:auction:fdtl:v2:{sym}:{td}"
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
                    match=next((r for r in fd_rows if session_symbol(r,td)==sym),None)
                    if match:
                        seal_timeline = extract_fd_minute_timeline(match)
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
        WHERE UPPER(symbol) = ? AND trade_date <= ? AND m_price>0 AND auc_vol>0 AND auc_amt>0 AND auc_pct_chg IS NOT NULL
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [sym,session_cap or "1900-01-01",lim],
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
            WHERE UPPER(symbol) = ? AND trade_date >= ? AND trade_date<=?
            ORDER BY trade_date ASC
            """,
            [sym, dates_list[0],min(td,closed_through(now).isoformat())],
        ):
            snap_by_d[str(sr["td"])[:10]] = sr
    daily_series: list[dict[str, Any]] = []
    for r in auc_rows:
        d = str(r["td"])[:10]
        mp = safe_float(r.get("m_price"), 0.0)
        sq = snap_by_d.get(d)
        cp = safe_float(sq.get("close"), 0.0) if sq else 0.0
        hp = safe_float(sq.get("high"), 0.0) if sq else 0.0
        lp = safe_float(sq.get("low"), 0.0) if sq else 0.0
        nxt = next_session(d)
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
    now=now_cn()
    bound=opening_limit(now)
    td=min(request_day(trade_date,now),bound).isoformat() if trade_date else bound.isoformat()

    rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, theme_code, theme_name, stock_count,
               strong_cnt, strong_ratio, auc_net, auc_buy, auc_sell, bs_ratio, out_ratio,
               avg_chg, avg_vr, sector_score, is_emerging_small, is_fake_strong
        FROM theme_auction_daily
        WHERE (theme_code = ? OR theme_name = ?) AND trade_date <= ?
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [key, key, td, lim],
    )
    rows.reverse()

    members = load_theme_members_for_date(db,td)
    matched_members = [m for m in members if m["theme_code"] == key or m["theme_name"] == key]
    resolved_code = rows[-1]["theme_code"] if rows else (matched_members[0]["theme_code"] if matched_members else key)
    resolved_name = rows[-1]["theme_name"] if rows else (matched_members[0]["theme_name"] if matched_members else key)
    dates = db.fetchall_dicts(
        """SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM daily_auction
           WHERE trade_date<=? AND m_price>0 AND auc_amt>0 AND auc_vol>0 ORDER BY trade_date DESC LIMIT ?""", [td,lim]
    )
    saved={str(r["td"])[:10]:r for r in rows}
    rows=[]
    pairs={}
    for item in reversed(dates):
        d=item["td"]
        # Resolve the membership of each day independently, including changes during the selected period.
        day_members=members if d==td else load_theme_members_for_date(db,d)
        codes=sorted({m["symbol"] for m in day_members if m["theme_code"]==resolved_code})
        if not codes:
            continue
        hit=saved.get(d)
        if not hit:
            observations=db.fetchall_dicts(
                "SELECT * FROM daily_auction WHERE trade_date=? AND m_price>0 AND auc_amt>0 AND auc_vol>0",[d])
            result=compute_sector_strength_v3(observations,day_members,is_live_today=False)
            hit=result["theme_scores"].get(resolved_code)
        if not hit:
            continue
        rows.append({"td":d,**hit})
        if d>closed_through(now).isoformat():
            continue
        marks=",".join("?" for _ in codes)
        pair=db.fetchone_dict(
            f"""SELECT AVG(s.pct_chg) AS close_mean,AVG(s.pct_chg-a.auc_pct_chg) AS premium,
                COUNT(*) AS n FROM daily_auction a JOIN screener_daily_snapshot s
                    ON a.trade_date=s.trade_date AND a.symbol=s.symbol
                WHERE a.trade_date=? AND a.symbol IN ({marks}) AND s.close>0
                AND a.m_price>0 AND a.auc_amt>0 AND a.auc_vol>0
                AND isfinite(s.pct_chg) AND isfinite(a.auc_pct_chg)""",[d,*codes])
        if pair and pair["n"]:
            pairs[d]=pair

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
        pair=pairs.get(d)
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
                "avg_live_chg":round(pair["close_mean"],2) if pair else None,
                "after_auc_premium":round(pair["premium"],2) if pair else None,
                "paired_count":int(pair["n"]) if pair else 0,
            }
        )

    return {
        "theme_code": resolved_code,
        "theme_name": resolved_name,
        "days": len(series),
        "series": series,
    }
