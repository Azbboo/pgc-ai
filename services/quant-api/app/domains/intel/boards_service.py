"""Hot popularity ranks, daily LHB leaderboard & catalyst news query service."""

from __future__ import annotations

import json
from typing import Any

from app.domains.intel.baseline_seed import _latest_db_trade_date, ensure_intel_baseline_if_empty
from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.intel_crosscheck import evaluate_crowding_and_resonance
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _load_quote_lookup(db: DuckDBClient) -> tuple[str, dict[str, dict[str, Any]], dict[str, int]]:
    """Return latest quote map and limit-up boards map from real snapshot or daily_quotes."""
    snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    quote_map: dict[str, dict[str, Any]] = {}
    board_map: dict[str, int] = {}

    if snap_td is not None:
        td_str = str(snap_td)[:10]
        for r in db.fetchall_dicts(
            """
            WITH ranked AS (
                SELECT trade_date, symbol, name, close, pct_chg, vol, amount_yi,
                       ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS rn
                FROM screener_daily_snapshot
                WHERE trade_date <= ?
            ),
            avg5 AS (
                SELECT symbol, AVG(vol) AS avg5_vol
                FROM ranked
                WHERE rn BETWEEN 2 AND 6
                GROUP BY symbol
            )
            SELECT r.symbol, r.name, r.close, r.pct_chg, r.amount_yi,
                   CASE WHEN a.avg5_vol > 0 THEN r.vol / a.avg5_vol ELSE 1.0 END AS vol_mult
            FROM ranked r
            LEFT JOIN avg5 a ON a.symbol = r.symbol
            WHERE r.rn = 1 AND r.trade_date = ?
            """,
            [td_str, td_str],
        ):
            quote_map[str(r["symbol"]).upper()] = {
                "name": str(r["name"]),
                "price": round(safe_float(r["close"]), 2),
                "pct_chg": round(safe_float(r["pct_chg"]), 2),
                "amount_yi": round(safe_float(r["amount_yi"]), 2),
                "vol_mult": round(safe_float(r.get("vol_mult"), 1.0), 2),
            }
        for lr in db.fetchall_dicts(
            "SELECT symbol, limit_times FROM limit_pool_history WHERE trade_date = ? AND limit_type = 'u' AND is_break = FALSE",
            [td_str],
        ):
            board_map[str(lr["symbol"]).upper()] = int(lr.get("limit_times") or 1)
        return td_str, quote_map, board_map

    q_td = db.fetch_scalar("SELECT MAX(trade_date) FROM daily_quotes")
    td_str = str(q_td)[:10] if q_td else "2026-11-27"
    if q_td:
        for r in db.fetchall_dicts(
            "SELECT symbol, name, close, pct_chg, turnover_yi, vol_mult_5d, consec_boards FROM daily_quotes WHERE trade_date = ?",
            [td_str],
        ):
            sym = str(r["symbol"]).upper()
            quote_map[sym] = {
                "name": str(r["name"]),
                "price": round(safe_float(r["close"]), 2),
                "pct_chg": round(safe_float(r["pct_chg"]), 2),
                "amount_yi": round(safe_float(r["turnover_yi"]), 2),
                "vol_mult": round(safe_float(r.get("vol_mult_5d"), 1.0), 2),
            }
            if int(r.get("consec_boards") or 0) > 0:
                board_map[sym] = int(r["consec_boards"])
    return td_str, quote_map, board_map


def get_hot_rank_board(
    db: DuckDBClient,
    source: str = "ALL",
    limit: int = 30,
    *,
    user_id: str = "",
) -> dict[str, Any]:
    """Return merged hot popularity board enriched with price, LHB & crowding/resonance signals."""
    ensure_intel_baseline_if_empty(db)
    latest_hot_td = db.fetch_scalar("SELECT MAX(trade_date) FROM intel_hot_ranks")
    td_str = str(latest_hot_td)[:10] if latest_hot_td else _latest_db_trade_date(db)

    src_clean = str(source or "ALL").strip().lower()
    if src_clean and src_clean != "all":
        raw_rows = db.fetchall_dicts(
            """
            SELECT source, source_label, symbol, code, name, rank_num, rank_change, heat_score, heat_tag, updated_at
            FROM intel_hot_ranks
            WHERE trade_date = ? AND LOWER(source) = ?
            ORDER BY rank_num ASC, heat_score DESC
            LIMIT ?
            """,
            [td_str, src_clean, limit],
        )
    else:
        raw_rows = db.fetchall_dicts(
            """
            SELECT source, source_label, symbol, code, name, rank_num, rank_change, heat_score, heat_tag, updated_at
            FROM intel_hot_ranks
            WHERE trade_date = ?
            ORDER BY rank_num ASC, heat_score DESC
            """,
            [td_str],
        )

    # Deduplicate by symbol when viewing ALL, aggregating platform badges
    merged: dict[str, dict[str, Any]] = {}
    for r in raw_rows:
        sym = str(r["symbol"]).upper()
        raw_rank = max(1, int(r["rank_num"]))
        if sym not in merged:
            merged[sym] = {
                "symbol": sym,
                "code": str(r["code"]),
                "name": str(r["name"]),
                "origin_rank": raw_rank,
                "rank_change": int(r.get("rank_change") or 0),
                "heat_score": round(safe_float(r.get("heat_score"), 0.0), 1),
                "heat_tag": str(r.get("heat_tag") or ""),
                "sources": [str(r.get("source_label") or r["source"])],
            }
        else:
            merged[sym]["origin_rank"] = min(merged[sym]["origin_rank"], raw_rank)
            merged[sym]["rank_change"] = max(merged[sym]["rank_change"], int(r.get("rank_change") or 0))
            merged[sym]["heat_score"] = max(merged[sym]["heat_score"], round(safe_float(r.get("heat_score"), 0.0), 1))
            lbl = str(r.get("source_label") or r["source"])
            if lbl not in merged[sym]["sources"]:
                merged[sym]["sources"].append(lbl)
            if not merged[sym]["heat_tag"] and r.get("heat_tag"):
                merged[sym]["heat_tag"] = str(r["heat_tag"])

    _, quote_map, board_map = _load_quote_lookup(db)

    latest_lhb_td = db.fetch_scalar("SELECT MAX(trade_date) FROM intel_lhb_summary")
    lhb_map: dict[str, dict[str, Any]] = {}
    if latest_lhb_td:
        for lr in db.fetchall_dicts(
            "SELECT symbol, seat_profile, net_yi FROM intel_lhb_summary WHERE trade_date = ?",
            [str(latest_lhb_td)[:10]],
        ):
            lhb_map[str(lr["symbol"]).upper()] = lr

    anom_td = db.fetch_scalar("SELECT MAX(trade_date) FROM intel_anomaly_watch")
    anom_map: dict[str, str] = {}
    if anom_td:
        for ar in db.fetchall_dicts(
            "SELECT symbol, risk_level FROM intel_anomaly_watch WHERE trade_date = ?",
            [str(anom_td)[:10]],
        ):
            anom_map[str(ar["symbol"]).upper()] = str(ar["risk_level"])

    clip_bull_counts: dict[str, int] = {}
    if user_id:
        for cr in db.fetchall_dicts(
            "SELECT UPPER(symbol) AS sym, COUNT(*) AS cnt FROM intel_clip_mentions WHERE user_id = ? AND stance IN ('BULL', 'PULLBACK') GROUP BY UPPER(symbol)",
            [user_id],
        ):
            clip_bull_counts[str(cr["sym"])] = int(cr["cnt"] or 0)

    items = sorted(
        merged.values(),
        key=lambda x: (x["origin_rank"], -len(x["sources"]), -x["heat_score"]),
    )[:limit]
    enriched: list[dict[str, Any]] = []
    for display_idx, it in enumerate(items, start=1):
        sym = it["symbol"]
        q = quote_map.get(sym, {})
        boards = board_map.get(sym, 0)
        pct = safe_float(q.get("pct_chg"), 0.0)
        price = q.get("price")
        vm = safe_float(q.get("vol_mult"), 1.5)
        lhb = lhb_map.get(sym)
        lhb_profile = str(lhb["seat_profile"]) if lhb else ""
        anom_risk = anom_map.get(sym, "SAFE")
        drv = attribute_stock_drivers(symbol=sym, name=it["name"], consec_boards=boards)

        verdict = evaluate_crowding_and_resonance(
            rank_num=it["origin_rank"],
            rank_change=it["rank_change"],
            pct_chg=pct,
            boards=boards,
            vol_mult=vm,
            clip_bull_cnt=clip_bull_counts.get(sym, 0),
            lhb_profile=lhb_profile,
            anomaly_risk=anom_risk,
            meta_pct=drv.meta_pct,
        )
        enriched.append(
            {
                "symbol": sym,
                "code": it["code"],
                "name": it["name"],
                "rank_num": display_idx,
                "origin_rank": it["origin_rank"],
                "rank_change": it["rank_change"],
                "heat_score": it["heat_score"],
                "heat_tag": it["heat_tag"],
                "sources": it["sources"],
                "price": price,
                "pct_chg": round(pct, 2) if q else None,
                "boards": boards,
                "lhb_profile": lhb_profile,
                "lhb_net_yi": round(safe_float(lhb["net_yi"]), 2) if lhb else None,
                "signal_code": verdict.signal_code,
                "signal_label": verdict.signal_label,
                "crowd_score": verdict.crowd_score,
                "signal_tone": verdict.tone,
                "verdict_text": verdict.verdict_text,
            }
        )

    avail_sources = [
        {"id": str(r["source"]), "label": str(r["source_label"])}
        for r in db.fetchall_dicts(
            "SELECT DISTINCT source, source_label FROM intel_hot_ranks WHERE trade_date = ? ORDER BY source",
            [td_str],
        )
    ]

    return {
        "trade_date": td_str,
        "available_sources": avail_sources,
        "items": enriched,
    }




def get_daily_lhb_board(
    db: DuckDBClient,
    trade_date: str | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    """Daily LHB overview for post-market review and cross-verification."""
    ensure_intel_baseline_if_empty(db)
    td = trade_date
    if td:
        exists = int(db.fetch_scalar("SELECT COUNT(*) FROM intel_lhb_summary WHERE trade_date = ?", [td]) or 0)
        if exists == 0:
            td = None
    if not td:
        latest = db.fetch_scalar("SELECT MAX(trade_date) FROM intel_lhb_summary")
        td = str(latest)[:10] if latest else _latest_db_trade_date(db)

    rows = db.fetchall_dicts(
        """
        SELECT symbol, name, reason, close, pct_chg, buy_yi, sell_yi, net_yi, seat_profile, profile_note
        FROM intel_lhb_summary
        WHERE trade_date = ?
        ORDER BY ABS(net_yi) DESC
        LIMIT ?
        """,
        [td, limit],
    )
    seats_raw = db.fetchall_dicts(
        """
        SELECT symbol, side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi
        FROM intel_lhb_seats
        WHERE trade_date = ?
        ORDER BY side ASC, seat_idx ASC
        """,
        [td],
    )
    seats_map: dict[str, list[dict[str, Any]]] = {}
    for s in seats_raw:
        seats_map.setdefault(str(s["symbol"]).upper(), []).append(s)

    items = []
    for r in rows:
        sym = str(r["symbol"]).upper()
        s_list = seats_map.get(sym, [])
        top_tags = list(
            dict.fromkeys(
                str(s["hot_money_tag"])
                for s in s_list
                if s["side"] == "BUY" and s.get("hot_money_tag")
            )
        )[:3]
        items.append(
            {
                **r,
                "code": sym.split(".")[0],
                "top_buy_tags": top_tags,
                "buy_seats": [s for s in s_list if s["side"] == "BUY"][:3],
                "sell_seats": [s for s in s_list if s["side"] == "SELL"][:2],
            }
        )
    return {"trade_date": td, "items": items}


def get_catalyst_news_feed(
    db: DuckDBClient,
    q: str = "",
    limit: int = 30,
) -> list[dict[str, Any]]:
    ensure_intel_baseline_if_empty(db)
    rows = db.fetchall_dicts(
        """
        SELECT news_id, trade_date, pub_time, source, title, summary, symbols_json, themes_json, sentiment_tag
        FROM intel_catalyst_news
        ORDER BY trade_date DESC, pub_time DESC
        LIMIT 120
        """
    )
    kw = q.strip().lower()
    out: list[dict[str, Any]] = []
    for r in rows:
        syms = json.loads(r["symbols_json"]) if isinstance(r["symbols_json"], str) else (r["symbols_json"] or [])
        themes = json.loads(r["themes_json"]) if isinstance(r["themes_json"], str) else (r["themes_json"] or [])
        if kw:
            hay = f"{r['title']} {r['summary']} {' '.join(themes)} {' '.join(syms)}".lower()
            if kw not in hay:
                continue
        out.append(
            {
                "news_id": str(r["news_id"]),
                "trade_date": str(r["trade_date"])[:10],
                "pub_time": str(r["pub_time"]),
                "source": str(r["source"]),
                "title": str(r["title"]),
                "summary": str(r["summary"]),
                "symbols": syms,
                "themes": themes,
                "sentiment_tag": str(r["sentiment_tag"]),
            }
        )
        if len(out) >= limit:
            break
    return out


def get_theme_catalysts(
    db: DuckDBClient,
    theme_name: str,
    constituent_symbols: list[str] | None = None,
    limit: int = 6,
    *,
    user_id: str = "",
) -> dict[str, Any]:
    """Match catalyst news/reasons and popularity resonance counts for a specific theme."""
    ensure_intel_baseline_if_empty(db)
    syms_set = {normalize_symbol(s) for s in (constituent_symbols or [])}
    t_clean = str(theme_name or "").strip()
    tokens = [tok for tok in (t_clean, t_clean[:2] if len(t_clean) >= 2 else "", t_clean[-2:] if len(t_clean) >= 4 else "") if len(tok) >= 2]

    all_news = get_catalyst_news_feed(db, q="", limit=80)
    matched_news: list[dict[str, Any]] = []
    for item in all_news:
        item_syms = {normalize_symbol(str(s)) for s in item.get("symbols", [])}
        item_themes = " ".join(str(x) for x in item.get("themes", []))
        hay = f"{item['title']} {item['summary']} {item_themes}"
        if (syms_set and (item_syms & syms_set)) or any(tok in hay for tok in tokens):
            matched_news.append(item)
            if len(matched_news) >= limit:
                break

    # Popularity count inside this theme
    hot_board = get_hot_rank_board(db, source="ALL", limit=50, user_id=user_id)
    hot_hits = [
        {
            "symbol": h["symbol"],
            "name": h["name"],
            "rank_num": h["rank_num"],
            "signal_label": h["signal_label"],
            "signal_tone": h["signal_tone"],
        }
        for h in hot_board["items"]
        if h["symbol"] in syms_set or (t_clean and any(tok in h.get("heat_tag", "") for tok in tokens))
    ][:6]

    return {
        "catalysts": matched_news,
        "hot_stocks": hot_hits,
        "hot_count": len(hot_hits),
        "crowded_count": sum(1 for h in hot_hits if h["signal_label"] == "高位一致预警"),
    }
