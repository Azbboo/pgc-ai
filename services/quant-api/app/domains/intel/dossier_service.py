"""Per-stock intelligence dossier (LHB seats, crowding, anomaly redline, catalysts & clips)."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from app.domains.echelon.safety_space_service import compute_single_stock_safety
from app.domains.intel.baseline_seed import ensure_intel_baseline_if_empty
from app.domains.intel.boards_service import _load_quote_lookup
from app.domains.market import completed, sessions
from app.domains.market.pulse_fields import observed
from app.domains.sector.catalysts import available_news
from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.intel_crosscheck import evaluate_crowding_and_resonance
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def get_stock_intel_dossier(
    db: DuckDBClient,
    symbol: str,
    user_id: str = "",
    *,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Build complete per-stock intelligence dossier (popularity, crowding, LHB seats, catalysts, redline, clips)."""
    ensure_intel_baseline_if_empty(db)
    sym = normalize_symbol(symbol)
    code = sym.split(".")[0]

    dir_row = db.fetchone_dict(
        "SELECT name, industry FROM stock_directory WHERE UPPER(symbol) = ? OR code = ? LIMIT 1",
        [sym, code],
    )
    stock_name = str(dir_row["name"]) if dir_row else code
    industry = str(dir_row["industry"]) if dir_row else ""

    now = sessions.now_cn()
    cutoff = min(now.date(), date.fromisoformat(as_of)) if as_of else now.date()
    closed = min(cutoff, sessions.closed_through(now))
    quote_day, quote_map, board_map = _load_quote_lookup(db, closed.isoformat() if as_of else None)
    if as_of and cutoff > closed:
        quote_map, board_map = {}, {}
    q = quote_map.get(sym, {})
    if q.get("name"):
        stock_name = str(q["name"])
    price = q.get("price")
    pct_chg = safe_float(q.get("pct_chg"), 0.0)
    vol_mult = q.get("vol_mult")
    boards = board_map.get(sym, 0)

    # 1. Popularity ranks across sources
    latest_hot_td = completed.latest_from(db, "intel_hot_ranks", until_day=cutoff)
    hot_entries = (
        db.fetchall_dicts(
            """
            SELECT source, source_label, rank_num, rank_change, heat_score, heat_tag
            FROM intel_hot_ranks
            WHERE trade_date = ? AND UPPER(symbol) = ? AND rank_num > 0
            ORDER BY rank_num ASC
            """,
            [str(latest_hot_td)[:10], sym],
        )
        if latest_hot_td
        else []
    )
    best_rank = min((int(h["rank_num"]) for h in hot_entries), default=None)
    best_change = hot_entries[0].get("rank_change") if hot_entries else None

    # 2. Recent LHB summary & top 5 buy/sell seats
    lhb_records = db.fetchall_dicts(
        """
        SELECT trade_date, reason, close, pct_chg, buy_yi, sell_yi, net_yi, seat_profile, profile_note
        FROM intel_lhb_summary
        WHERE UPPER(symbol) = ? AND trade_date<=?
        ORDER BY trade_date DESC
        LIMIT 5
        """,
        [sym, closed],
    )
    latest_lhb = lhb_records[0] if lhb_records else None
    lhb_seats: list[dict[str, Any]] = []
    if latest_lhb:
        lhb_td = str(latest_lhb["trade_date"])[:10]
        lhb_seats = db.fetchall_dicts(
            """
            SELECT side, seat_idx, seat_name, hot_money_tag, seat_category, buy_yi, sell_yi, net_yi
            FROM intel_lhb_seats
            WHERE trade_date = ? AND UPPER(symbol) = ?
            ORDER BY side ASC, seat_idx ASC
            """,
            [lhb_td, sym],
        )
        for lr in lhb_records:
            lr["trade_date"] = str(lr["trade_date"])[:10]

    # 3. Regulatory anomaly redline watch (with deterministic 10-day safety space enrichment)
    anom_row = db.fetchone_dict(
        """
        SELECT trade_date, anomaly_type, dev_10d_pct, dev_30d_pct, room_to_trigger_pct, risk_level, forecast_note
        FROM intel_anomaly_watch
        WHERE UPPER(symbol) = ? AND trade_date<=?
        ORDER BY trade_date DESC
        LIMIT 1
        """,
        [sym, cutoff],
    )
    safety_row: dict[str, Any] | None = None
    try:
        safety_sim = compute_single_stock_safety(db, sym, trade_date=as_of)
        cand = safety_sim.get("row")
        if isinstance(cand, dict) and safe_float(cand.get("close"), 0.0) > 0.0:
            safety_row = cand
    except Exception:
        safety_row = None

    if anom_row:
        anom_row["trade_date"] = str(anom_row["trade_date"])[:10]
        if (anom_row.get("risk_level") == "SAFE" and not anom_row.get("forecast_note")
                and not anom_row.get("dev_10d_pct") and not anom_row.get("dev_30d_pct")
                and anom_row.get("room_to_trigger_pct") in (None, 100)):
            anom_row = None

    if safety_row:
        day = str(safety_row.get("as_of_date") or "")[:10]
        d10, d30, room = (observed(safety_row.get(k))
                          for k in ("dev_10d_pct", "dev_30d_pct", "room_to_trigger_pct"))
        risk = safety_row.get("risk_level")
        if (day and day <= cutoff.isoformat() and risk and None not in (d10, d30, room)
                and (not anom_row or day > anom_row["trade_date"])):
            cap = observed(safety_row.get("t1_safe_cap_price"), positive=True)
            line = observed(safety_row.get("t1_trigger_price"), positive=True)
            note = f"10日偏离 {d10:.1f}% / 30日偏离 {d30:.1f}%，距红线余量 {room:.1f}%"
            if cap and line:
                note += f"，次日模拟上限 {cap:.2f} 元（触线 {line:.2f} 元）"
            anom_row = {
                "trade_date": day, "anomaly_type": "异动情景推演",
                "dev_10d_pct": round(d10, 1), "dev_30d_pct": round(d30, 1),
                "room_to_trigger_pct": round(room, 1), "risk_level": risk, "forecast_note": note + "。",
            }
    # No coverage is not evidence of safety. Missing reports stay absent.
    if (
        anom_row
        and safety_row is not None
        and anom_row["trade_date"] == str(safety_row.get("as_of_date"))[:10]
    ):
        anom_row["t1_safe_cap_price"] = safety_row.get("t1_safe_cap_price")
        anom_row["t1_trigger_price"] = safety_row.get("t1_trigger_price")
        anom_row["t1_status"] = safety_row.get("t1_status")
        anom_row["t1_max_safe_pct"] = safety_row.get("t1_max_safe_pct")
        anom_row["consec_safe_limit_days"] = safety_row.get("consec_safe_limit_days")
        anom_row["cum_10d_pct"] = safety_row.get("cum_10d_pct")
        anom_row["ord_anomaly_count_10d"] = safety_row.get("ord_anomaly_count_10d")
        anom_row["ord_anomaly_limit"] = safety_row.get("ord_anomaly_limit")
        anom_row["mini_days"] = [
            {
                "day_idx": d["day_idx"],
                "mmdd": d["mmdd"],
                "label": d["label"],
                "pct_chg": d["pct_chg"],
                "status": d["status"],
            }
            for d in (safety_row.get("days") or [])[:5]
        ]

    # 4. Matched catalyst news & limit-up reasons
    all_news = available_news(db, [as_of])[as_of] if as_of else db.fetchall_dicts(
        """
        SELECT news_id, trade_date, pub_time, source, title, summary, symbols_json, themes_json, sentiment_tag
        FROM intel_catalyst_news WHERE trade_date<=?
          AND (trade_date < ? OR TRY_CAST(pub_time AS TIME) <= ?)
        ORDER BY trade_date DESC, pub_time DESC
        LIMIT 80
        """, [cutoff, now.date(), now.time()]
    )
    catalysts: list[dict[str, Any]] = []
    for n in all_news:
        syms = (
            json.loads(n["symbols_json"]) if isinstance(n["symbols_json"], str) else (n["symbols_json"] or [])
        )
        themes = (
            json.loads(n["themes_json"]) if isinstance(n["themes_json"], str) else (n["themes_json"] or [])
        )
        sym_hit = any(str(s).upper() in (sym, code) for s in syms)
        name_hit = stock_name and stock_name in str(n["title"])
        ind_hit = industry and any(t and (industry in str(t) or str(t) in industry) for t in themes)
        if sym_hit or name_hit or (ind_hit and len(catalysts) < 3):
            catalysts.append(
                {
                    "news_id": str(n["news_id"]),
                    "trade_date": str(n["trade_date"])[:10],
                    "pub_time": str(n["pub_time"]),
                    "source": str(n["source"]),
                    "title": str(n["title"]),
                    "summary": str(n["summary"]),
                    "sentiment_tag": str(n["sentiment_tag"]),
                    "matched_by": "个股催化" if (sym_hit or name_hit) else "板块催化",
                }
            )
            if len(catalysts) >= 6:
                break

    # 5. Related forum/blogger clips mentioning this stock (strictly tenant-isolated; empty for guests)
    related_clips: list[dict[str, Any]] = []
    if user_id:
        related_clips = db.fetchall_dicts(
            """
            SELECT m.clip_id, m.trade_date, m.stance, m.logic_note, m.cross_grade, m.cross_reason,
                   c.source_platform, c.author_name, c.title
            FROM intel_clip_mentions m
            JOIN intel_clips c ON c.clip_id = m.clip_id AND m.user_id=c.user_id
            WHERE UPPER(m.symbol) = ? AND m.user_id = ? AND m.trade_date <= ?
            ORDER BY m.created_at DESC
            LIMIT 6
            """,
            [sym, user_id, cutoff],
        )
        for rc in related_clips:
            rc["trade_date"] = str(rc["trade_date"])[:10]

    clip_bull_cnt = sum(
        1 for rc in related_clips if rc["trade_date"] == quote_day and str(rc.get("stance", "")).upper() in ("BULL", "PULLBACK")
    )
    lhb_profile = (
        str(latest_lhb["seat_profile"]) if latest_lhb and latest_lhb["trade_date"] == quote_day else ""
    )
    drv = attribute_stock_drivers(symbol=sym, name=stock_name, consec_boards=boards)

    can_score = (q.get("pct_chg") is not None and best_rank is not None
                 and str(latest_hot_td)[:10] == quote_day)
    crowding = evaluate_crowding_and_resonance(
        rank_num=best_rank if str(latest_hot_td)[:10] == quote_day else None,
        rank_change=best_change or 0,
        pct_chg=pct_chg,
        boards=boards,
        vol_mult=vol_mult,
        clip_bull_cnt=clip_bull_cnt,
        lhb_profile=lhb_profile,
        anomaly_risk=str((anom_row or {}).get("risk_level") or "")
        if (anom_row or {}).get("trade_date") == quote_day
        else "",
        meta_pct=drv.meta_pct,
    ) if can_score else None

    return {
        "symbol": sym,
        "code": code,
        "name": stock_name,
        "industry": industry,
        "price": price,
        "quote_day": quote_day if q else None,
        "vol_mult": vol_mult,
        "pct_chg": q.get("pct_chg"),
        "boards": boards,
        "popularity": {
            "trade_date":str(latest_hot_td)[:10] if hot_entries else None,
            "best_rank": best_rank,
            "rank_change": best_change,
            "entries": hot_entries,
        },
        "crowding": {
            "trade_date": quote_day,
            "signal_code": crowding.signal_code,
            "signal_label": crowding.signal_label,
            "crowd_score": crowding.crowd_score,
            "tone": crowding.tone,
            "verdict_text": crowding.verdict_text,
        } if crowding else {
            "trade_date": None, "signal_code": "UNAVAILABLE", "signal_label": "待核验",
            "crowd_score": None, "tone": "neutral",
            "verdict_text": "没有同日人气排名和有效行情，暂不判断交易拥挤程度。",
        },
        "anomaly": anom_row,
        "lhb": {
            "latest": latest_lhb,
            "history": lhb_records,
            "buy_seats": [s for s in lhb_seats if s["side"] == "BUY"],
            "sell_seats": [s for s in lhb_seats if s["side"] == "SELL"],
        },
        "catalysts": catalysts,
        "related_clips": related_clips,
    }
