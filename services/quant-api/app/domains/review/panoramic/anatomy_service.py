"""Live Data Aggregation Engine for the 5-Track Interactive Hardware Structure & Cost Breakdown.

Aggregates REAL DuckDB daily/snapshot prices, 5-day & 20-day cumulative returns, 5-day volume
multiples, MA5 deviations, and limit-up counts across curated core parts — zero fabricated quotes.
"""

from __future__ import annotations

from typing import Any

from app.domains.review.panoramic.ai_track_factory import discover_emerging_unmapped_themes
from app.domains.review.panoramic.anatomy_specs import (
    ANATOMY_TRACK_SPECS,
    AnatomyPartSpec,
    AnatomyTrackSpec,
    resolve_track_key,
)
from app.domains.review.panoramic.custom_tracks_store import load_dynamic_tracks
from app.domains.review.panoramic.diffusion_stocks import (
    STAGE_META,
    classify_relative_stage,
    load_stock_5d_metrics,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change


def _resolve_latest_quote_date(db: DuckDBClient, trade_date: str | None) -> str:
    if trade_date:
        td = db.fetch_scalar(
            "SELECT CAST(MAX(trade_date) AS VARCHAR) FROM screener_daily_snapshot WHERE trade_date <= ?",
            [trade_date],
        )
        if td:
            return str(td)[:10]
        td2 = db.fetch_scalar(
            "SELECT CAST(MAX(trade_date) AS VARCHAR) FROM daily_quotes WHERE trade_date <= ?",
            [trade_date],
        )
        if td2:
            return str(td2)[:10]
    td = db.fetch_scalar("SELECT CAST(MAX(trade_date) AS VARCHAR) FROM screener_daily_snapshot")
    if td:
        return str(td)[:10]
    td2 = db.fetch_scalar("SELECT CAST(MAX(trade_date) AS VARCHAR) FROM daily_quotes")
    return str(td2)[:10] if td2 else str(trade_date or "")


def _load_symbols_snapshot_and_20d(
    db: DuckDBClient,
    quote_td: str,
    symbols: list[str],
) -> tuple[dict[str, dict[str, Any]], dict[str, float], dict[str, int]]:
    """Return `(snap_by_sym, cum20_by_sym, boards_by_sym)` for the requested symbols as of `quote_td`."""
    if not quote_td or not symbols:
        return {}, {}, {}

    placeholders = ",".join("?" for _ in symbols)
    snap_by_sym: dict[str, dict[str, Any]] = {}
    cum20_by_sym: dict[str, float] = {}
    boards_by_sym: dict[str, int] = {}

    snap_cnt = int(
        db.fetch_scalar("SELECT COUNT(*) FROM screener_daily_snapshot WHERE trade_date = ?", [quote_td]) or 0
    )
    if snap_cnt > 0:
        rows = db.fetchall_dicts(
            f"""
            SELECT UPPER(symbol) AS symbol, name, close, pct_chg, amount_yi
            FROM screener_daily_snapshot
            WHERE trade_date = ? AND UPPER(symbol) IN ({placeholders})
            """,
            [quote_td, *symbols],
        )
        for r in rows:
            snap_by_sym[str(r["symbol"])] = r

        rows20 = db.fetchall_dicts(
            f"""
            WITH recent AS (
                SELECT UPPER(symbol) AS sym, close, prev_close, pct_chg,
                       ROW_NUMBER() OVER (PARTITION BY UPPER(symbol) ORDER BY trade_date DESC) AS rn
                FROM screener_daily_snapshot
                WHERE trade_date <= ? AND UPPER(symbol) IN ({placeholders})
            )
            SELECT sym,
                   MAX(CASE WHEN rn = 1 THEN close END) AS c1,
                   MAX(CASE WHEN rn = 20 THEN prev_close END) AS base20,
                   SUM(CASE WHEN rn <= 20 THEN pct_chg ELSE 0 END) AS sum20
            FROM recent
            WHERE rn <= 20
            GROUP BY sym
            """,
            [quote_td, *symbols],
        )
        for r in rows20:
            c1 = safe_float(r.get("c1"), 0.0)
            b20 = safe_float(r.get("base20"), 0.0)
            c20 = safe_pct_change(c1, b20, safe_float(r.get("sum20"), 0.0)) if b20 > 0 else safe_float(r.get("sum20"), 0.0)
            cum20_by_sym[str(r["sym"])] = round(c20, 2)
    else:
        # Offline seed fallback via daily_quotes + stock_directory
        q_rows = db.fetchall_dicts(
            f"""
            SELECT UPPER(q.symbol) AS symbol,
                   COALESCE(d.name, q.symbol) AS name,
                   q.close, q.pct_chg,
                   COALESCE(q.amount_yi, 0.0) AS amount_yi
            FROM daily_quotes q
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(q.symbol)
            WHERE q.trade_date = ? AND UPPER(q.symbol) IN ({placeholders})
            """,
            [quote_td, *symbols],
        )
        for r in q_rows:
            snap_by_sym[str(r["symbol"])] = r

    zt_rows = db.fetchall_dicts(
        f"""
        SELECT UPPER(symbol) AS symbol, MAX(limit_times) AS boards
        FROM limit_pool_history
        WHERE trade_date = ? AND limit_type = 'u' AND COALESCE(is_break, FALSE) = FALSE
          AND UPPER(symbol) IN ({placeholders})
        GROUP BY UPPER(symbol)
        """,
        [quote_td, *symbols],
    )
    for r in zt_rows:
        boards_by_sym[str(r["symbol"])] = max(1, int(r.get("boards") or 1))

    return snap_by_sym, cum20_by_sym, boards_by_sym


def _build_part_payload(
    part: AnatomyPartSpec,
    *,
    track_cum5: float,
    snap_by_sym: dict[str, dict[str, Any]],
    stock_5d_map: dict[str, dict[str, float]],
    cum20_by_sym: dict[str, float],
    boards_by_sym: dict[str, int],
) -> dict[str, Any]:
    raw_stocks: list[dict[str, Any]] = []
    for sym, note in part.core_stocks:
        row = snap_by_sym.get(sym)
        if not row:
            continue
        close = safe_float(row.get("close"), 0.0)
        if close <= 0:
            continue
        pct = round(safe_float(row.get("pct_chg"), 0.0), 2)
        amt = round(safe_float(row.get("amount_yi"), 0.0), 2)
        m5 = stock_5d_map.get(sym) or {}
        cum5 = round(safe_float(m5.get("cum_5d_pct"), pct), 2)
        vm5 = round(safe_float(m5.get("vol_mult_5d"), 1.0), 2)
        ma5_dev = round(safe_float(m5.get("ma5_dev_pct"), 0.0), 2)
        cum20 = round(safe_float(cum20_by_sym.get(sym), cum5), 2)
        boards = boards_by_sym.get(sym, 0)
        raw_stocks.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": str(row.get("name") or sym),
                "part_note": note,
                "price": round(close, 2),
                "pct_chg": pct,
                "cum_5d_pct": cum5,
                "cum_20d_pct": cum20,
                "vol_mult_5d": vm5,
                "ma5_dev_pct": ma5_dev,
                "amount_yi": amt,
                "boards": boards,
            }
        )

    n = len(raw_stocks)
    avg_pct = round(safe_div(sum(s["pct_chg"] for s in raw_stocks), n, 0.0), 2) if n else 0.0
    avg_5d = round(safe_div(sum(s["cum_5d_pct"] for s in raw_stocks), n, 0.0), 2) if n else 0.0
    avg_20d = round(safe_div(sum(s["cum_20d_pct"] for s in raw_stocks), n, 0.0), 2) if n else 0.0
    total_amt_yi = round(sum(s["amount_yi"] for s in raw_stocks), 1)
    zt_count = sum(1 for s in raw_stocks if s["boards"] >= 1 or s["pct_chg"] >= 9.85)
    up_count = sum(1 for s in raw_stocks if s["pct_chg"] > 0)

    stage_key, lag_5d, accel = classify_relative_stage(
        parent_cum5=track_cum5,
        sub_pct=avg_pct,
        sub_cum5=avg_5d,
        sub_zt=zt_count,
        sub_net_yi=0.0,
    )
    stage_label, stage_tone, stage_hint = STAGE_META[stage_key]

    # Pick anchor (highest board / strongest today) + verify 5D position for remaining stocks
    verified_stocks: list[dict[str, Any]] = []
    if raw_stocks:
        ranked_anchor = sorted(
            raw_stocks,
            key=lambda x: (1 if x["boards"] > 0 else 0, x["boards"], x["pct_chg"], x["amount_yi"]),
            reverse=True,
        )
        anchor_sym = ranked_anchor[0]["symbol"]
        max_low_5d = min(20.0, max(10.0, avg_5d + 3.5))

        for s in ranked_anchor:
            if s["symbol"] == anchor_sym:
                role, role_type = "部位锚标", "ANCHOR"
                reason = (
                    f"{s['part_note']} · {s['boards']}板领涨（5日 {s['cum_5d_pct']:+.1f}%），锚定本环节强弱"
                    if s["boards"] >= 1
                    else f"{s['part_note']} · 今日 {s['pct_chg']:+.1f}% 成交 {s['amount_yi']:.1f} 亿，本环节风向标"
                )
            elif s["cum_5d_pct"] > max_low_5d or s["pct_chg"] >= 8.8:
                role, role_type = "高位观察", "HIGH"
                reason = f"{s['part_note']} · 近5日已涨 {s['cum_5d_pct']:+.1f}%（偏高），只看分歧低吸勿追高"
            elif s["pct_chg"] >= 1.5 and (s["vol_mult_5d"] >= 1.15 or s["pct_chg"] >= 3.0):
                role, role_type = "低位补涨", "CATCHUP"
                reason = f"{s['part_note']} · 5日仅 {s['cum_5d_pct']:+.1f}%，今日放量 {s['vol_mult_5d']:.1f}x 启动补涨"
            else:
                role, role_type = "滞涨潜伏", "LURK"
                reason = f"{s['part_note']} · 5日 {s['cum_5d_pct']:+.1f}% 贴近 5 日线({s['ma5_dev_pct']:+.1f}%)，承接稳健"

            verified_stocks.append({**s, "role": role, "role_type": role_type, "reason": reason})

        order_w = {"ANCHOR": 0, "CATCHUP": 1, "LURK": 2, "HIGH": 3}
        verified_stocks.sort(key=lambda x: (order_w.get(x["role_type"], 9), -x["pct_chg"] if x["role_type"] == "CATCHUP" else x["cum_5d_pct"]))

    return {
        "part_id": part.part_id,
        "code": part.code,
        "name": part.name,
        "tier_label": part.tier_label,
        "cost_share_pct": part.cost_share_pct,
        "cost_range_label": part.cost_range_label,
        "hotspot_x": part.hotspot_x,
        "hotspot_y": part.hotspot_y,
        "callout_side": part.callout_side,
        "callout_y": part.callout_y,
        "accent": part.accent,
        "barrier_tag": part.barrier_tag,
        "description": part.description,
        "geo_lon": part.geo_lon,
        "geo_lat": part.geo_lat,
        "geo_region": part.geo_region,
        "causal_bridge": part.causal_bridge,
        "causal_effect": part.causal_effect,
        "pct_chg": avg_pct,
        "cum_5d_pct": avg_5d,
        "cum_20d_pct": avg_20d,
        "lag_vs_track_5d": lag_5d,
        "today_accel": accel,
        "total_amount_yi": total_amt_yi,
        "zt_count": zt_count,
        "up_count": up_count,
        "stock_count": n,
        "stage_key": stage_key,
        "stage_label": stage_label,
        "stage_tone": stage_tone,
        "stage_hint": stage_hint,
        "leader_name": verified_stocks[0]["name"] if verified_stocks else "",
        "leader_pct": verified_stocks[0]["pct_chg"] if verified_stocks else 0.0,
        "low_pos_count": sum(1 for x in verified_stocks if x["role_type"] in ("CATCHUP", "LURK")),
        "stocks": verified_stocks,
    }


def _compute_track_headline(
    spec: AnatomyTrackSpec,
    snap_by_sym: dict[str, dict[str, Any]],
    stock_5d_map: dict[str, dict[str, float]],
    cum20_by_sym: dict[str, float],
    boards_by_sym: dict[str, int],
) -> dict[str, Any]:
    uniq_syms = list(dict.fromkeys(sym for p in spec.parts for sym, _ in p.core_stocks))
    live = [snap_by_sym[s] for s in uniq_syms if s in snap_by_sym and safe_float(snap_by_sym[s].get("close"), 0.0) > 0]
    n = len(live)
    avg_pct = round(safe_div(sum(safe_float(r.get("pct_chg"), 0.0) for r in live), n, 0.0), 2) if n else 0.0
    avg_5d = (
        round(
            safe_div(
                sum(safe_float((stock_5d_map.get(str(r["symbol"])) or {}).get("cum_5d_pct"), r.get("pct_chg", 0.0)) for r in live),
                n,
                0.0,
            ),
            2,
        )
        if n
        else 0.0
    )
    avg_20d = (
        round(
            safe_div(
                sum(safe_float(cum20_by_sym.get(str(r["symbol"])), (stock_5d_map.get(str(r["symbol"])) or {}).get("cum_5d_pct", 0.0)) for r in live),
                n,
                0.0,
            ),
            2,
        )
        if n
        else 0.0
    )
    amt_yi = round(sum(safe_float(r.get("amount_yi"), 0.0) for r in live), 1)
    zt_cnt = sum(
        1
        for r in live
        if boards_by_sym.get(str(r["symbol"]), 0) >= 1 or safe_float(r.get("pct_chg"), 0.0) >= 9.85
    )
    return {
        "track_key": spec.track_key,
        "name": spec.name,
        "short_name": spec.short_name,
        "kind": spec.kind,
        "category_label": spec.category_label,
        "part_count": len(spec.parts),
        "stock_count": n,
        "pct_chg": avg_pct,
        "cum_5d_pct": avg_5d,
        "cum_20d_pct": avg_20d,
        "total_amount_yi": amt_yi,
        "zt_count": zt_cnt,
    }


def build_hardware_anatomy_payload(
    db: DuckDBClient,
    *,
    track_key: str | None = None,
    theme_hint: str | None = None,
    trade_date: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Build live panoramic teardown payload (21 built-in + public + user-private tracks + unmapped radar)."""
    quote_td = _resolve_latest_quote_date(db, trade_date)
    dynamic_pairs, _ = load_dynamic_tracks(db, user_id=user_id)
    all_pairs: list[tuple[AnatomyTrackSpec, str]] = [
        *((t, "builtin") for t in ANATOMY_TRACK_SPECS),
        *dynamic_pairs,
    ]
    spec_by_key: dict[str, tuple[AnatomyTrackSpec, str]] = {t.track_key: (t, src) for t, src in all_pairs}

    all_syms = list(
        dict.fromkeys(sym for t, _ in all_pairs for p in t.parts for sym, _ in p.core_stocks)
    )
    snap_by_sym, cum20_by_sym, boards_by_sym = _load_symbols_snapshot_and_20d(db, quote_td, all_syms)
    stock_5d_map = load_stock_5d_metrics(db, quote_td)

    tracks_index = [
        {
            **_compute_track_headline(t, snap_by_sym, stock_5d_map, cum20_by_sym, boards_by_sym),
            "source": src,
        }
        for t, src in all_pairs
    ]

    chosen_key: str | None = None
    if track_key and track_key in spec_by_key:
        chosen_key = track_key
    elif theme_hint:
        clean_hint = str(theme_hint).strip()
        if clean_hint in spec_by_key:
            chosen_key = clean_hint
        else:
            best_len = 0
            for t, _ in all_pairs:
                for kw in t.match_keywords:
                    if kw and kw in clean_hint and len(kw) > best_len:
                        best_len = len(kw)
                        chosen_key = t.track_key
    if not chosen_key or chosen_key not in spec_by_key:
        chosen_key = resolve_track_key(theme_hint)

    spec, active_source = spec_by_key[chosen_key]
    headline = next(x for x in tracks_index if x["track_key"] == chosen_key)

    parts = [
        _build_part_payload(
            p,
            track_cum5=headline["cum_5d_pct"],
            snap_by_sym=snap_by_sym,
            stock_5d_map=stock_5d_map,
            cum20_by_sym=cum20_by_sym,
            boards_by_sym=boards_by_sym,
        )
        for p in spec.parts
    ]

    # Identify today's strongest part and most lagging (best ambush) part for quick veteran insight
    strongest = max(parts, key=lambda x: x["pct_chg"]) if parts else None
    laggard = max(parts, key=lambda x: x["lag_vs_track_5d"]) if parts else None
    emerging_radar = discover_emerging_unmapped_themes(db, quote_td, [t for t, _ in all_pairs], limit=5)

    return {
        "trade_date": quote_td,
        "has_live_quotes": bool(snap_by_sym),
        "cost_disclaimer": "部位价值量占比为行业公开拆解参考区间，涨跌幅与5日位阶均为实盘成分股实时聚合",
        "tracks_index": tracks_index,
        "emerging_radar": emerging_radar,
        "active_track": {
            **headline,
            "source": active_source,
            "subtitle": spec.subtitle,
            "unit_cost_ref": spec.unit_cost_ref,
            "weight_label": spec.weight_label,
            "geo_origin": (
                {"lon": spec.geo_origin[0], "lat": spec.geo_origin[1], "label": spec.geo_origin[2]}
                if spec.geo_origin
                else None
            ),
            "geo_waypoints": [
                {"lon": wp[0], "lat": wp[1], "label": wp[2]} for wp in spec.geo_waypoints
            ],
            "causal_root": spec.causal_root,
            "causal_root_sub": spec.causal_root_sub,
            "strongest_part_code": strongest["code"] if strongest else "",
            "strongest_part_name": strongest["name"] if strongest else "",
            "strongest_part_pct": strongest["pct_chg"] if strongest else 0.0,
            "laggard_part_code": laggard["code"] if laggard else "",
            "laggard_part_name": laggard["name"] if laggard else "",
            "laggard_part_lag_5d": laggard["lag_vs_track_5d"] if laggard else 0.0,
            "parts": parts,
        },
    }
