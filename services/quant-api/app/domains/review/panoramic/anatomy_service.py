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
)
from app.storage.duckdb_client import DuckDBClient

from .anatomy_quotes import Row, coverage, latest_quote_date, load_snapshots, roles


def _build_part_payload(part: AnatomyPartSpec, *, track_cum5: float | None, snapshots: dict[str, Row]) -> Row:
    stocks = [
        {**snapshots[sym], "part_note": note}
        for sym, note in dict(part.core_stocks).items()
        if sym in snapshots
    ]
    stats = coverage(stocks, len(dict(part.core_stocks)))
    if stats["cum_5d_pct"] is not None and track_cum5 is not None:
        # Compare the same observations at both endpoints.
        sample = [s["pct_chg"] for s in stocks if s["cum_5d_pct"] is not None]
        stage_key, lag_5d, accel = classify_relative_stage(
            parent_cum5=track_cum5,
            sub_pct=sum(sample) / len(sample),
            sub_cum5=stats["cum_5d_pct"],
            sub_zt=sum(s["boards"] > 0 for s in stocks if s["cum_5d_pct"] is not None),
            sub_net_yi=0.0,
        )
        stage_label, stage_tone, stage_hint = STAGE_META[stage_key]
    else:
        stage_key, stage_label, stage_tone, stage_hint = (
            "UNKNOWN",
            "待核验",
            "muted",
            "暂无完整五日样本，暂不判断相对强弱",
        )
        lag_5d = accel = None
    verified_stocks = roles(stocks, stats["cum_5d_pct"])
    leader = next((s for s in verified_stocks if s["role_type"] == "ANCHOR"), None)
    return {
        **stats,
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
        "lag_vs_track_5d": lag_5d,
        "today_accel": accel,
        "stage_key": stage_key,
        "stage_label": stage_label,
        "stage_tone": stage_tone,
        "stage_hint": stage_hint,
        "leader_name": leader["name"] if leader else "",
        "leader_pct": leader["pct_chg"] if leader else None,
        "low_pos_count": sum(1 for x in verified_stocks if x["role_type"] in ("CATCHUP", "LURK")),
        "stocks": verified_stocks,
    }


def _compute_track_headline(spec: AnatomyTrackSpec, snapshots: dict[str, Row]) -> Row:
    symbols = list(dict.fromkeys(s for part in spec.parts for s, _ in part.core_stocks))
    return {
        **coverage([snapshots[s] for s in symbols if s in snapshots], len(symbols)),
        "track_key": spec.track_key,
        "name": spec.name,
        "short_name": spec.short_name,
        "kind": spec.kind,
        "category_label": spec.category_label,
        "part_count": len(spec.parts),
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
    quote_td = latest_quote_date(db, trade_date)
    dynamic_pairs, _ = load_dynamic_tracks(db, user_id=user_id)
    all_pairs: list[tuple[AnatomyTrackSpec, str]] = [
        *((t, "builtin") for t in ANATOMY_TRACK_SPECS),
        *dynamic_pairs,
    ]
    spec_by_key: dict[str, tuple[AnatomyTrackSpec, str]] = {t.track_key: (t, src) for t, src in all_pairs}

    all_syms = list(dict.fromkeys(sym for t, _ in all_pairs for p in t.parts for sym, _ in p.core_stocks))
    snap_by_sym = load_snapshots(db, quote_td, all_syms)

    tracks_index = [
        {
            **_compute_track_headline(t, snap_by_sym),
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
            snapshots=snap_by_sym,
        )
        for p in spec.parts
    ]

    strongest = max((p for p in parts if p["pct_chg"] is not None), key=lambda x: x["pct_chg"], default=None)
    laggard = max(
        (p for p in parts if p["lag_vs_track_5d"] is not None and p["lag_vs_track_5d"] > 0),
        key=lambda x: x["lag_vs_track_5d"],
        default=None,
    )
    emerging_radar = (
        discover_emerging_unmapped_themes(db, quote_td, [t for t, _ in all_pairs], limit=5)
        if quote_td
        else []
    )

    return {
        "trade_date": quote_td,
        "has_live_quotes": bool(snap_by_sym),
        "cost_disclaimer": "结构与价值占比仅供参考，未逐项核实成本。涨幅按所示交易日、各周期有效样本等权计算，涨停仅统计已确认封板。",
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
            "geo_waypoints": [{"lon": wp[0], "lat": wp[1], "label": wp[2]} for wp in spec.geo_waypoints],
            "causal_root": spec.causal_root,
            "causal_root_sub": spec.causal_root_sub,
            "strongest_part_code": strongest["code"] if strongest else "",
            "strongest_part_name": strongest["name"] if strongest else "",
            "strongest_part_pct": strongest["pct_chg"] if strongest else None,
            "laggard_part_code": laggard["code"] if laggard else "",
            "laggard_part_name": laggard["name"] if laggard else "",
            "laggard_part_lag_5d": laggard["lag_vs_track_5d"] if laggard else None,
            "parts": parts,
        },
    }
