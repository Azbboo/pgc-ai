"""Dual-Engine Sector Discovery & Resonance Radar Domain Service (ADR-007 Phase 2).

Computes, persists, and serves `sector_universe_daily` across 3 levels:
  - SUPER (12 L1 Super-Sectors, led by SUPER_CONSUMER 大消费)
  - INDUSTRY (Fine-grained sub-industries)
  - CONCEPT (Curated JX/KPL concept themes)

Safe on read-only DuckDB API replicas (computes on-the-fly from OLAP snapshots if
`sector_universe_daily` has not been materialized yet, with zero DB writes).
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from datetime import date
from typing import Any

from app.domains.sector.archive import overlay_history, rank_history, read_closes, read_universe
from app.domains.sector.constituent_service import attach_core_leaders, query_sector_constituents
from app.domains.sector.discovery import discovery_details, discovery_page
from app.domains.sector.inputs import _load_sector_inputs_from_db
from app.domains.sector.membership import resolve_sector_def, strip_sector_prefix
from app.domains.sector.rotation import trailing_returns
from app.domains.sector.sector_source import PARENT_PREFIX
from app.engines.sector_resonance import LIFECYCLE_LABELS_CN, compute_sector_universe_series
from app.infra.snapshot_cache import snapshot_cache
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def refresh_sector_universe(
    db: DuckDBClient,
    *,
    days: int = 30,
    end_trade_date: str | None = None,
) -> int:
    """Compute and persist `sector_universe_daily` across SUPER / INDUSTRY / CONCEPT (write-DB only)."""
    if getattr(db, "read_only", False):
        return 0
    inp = _load_sector_inputs_from_db(db, days=days, end_trade_date=end_trade_date)
    dates = inp.get("dates") or []
    if not dates:
        return 0

    all_rows: list[dict[str, Any]] = []
    for lvl in ("SUPER", "INDUSTRY", "CONCEPT"):
        sdefs = inp["defs_by_level"].get(lvl) or {}
        if not any(inp["definitions"][lvl].values()):
            continue
        rows = compute_sector_universe_series(
            dates=dates,
            level=lvl,
            sector_defs=sdefs,
            definitions=inp["definitions"][lvl],
            bars_by_date=inp["bars_by_date"],
            limits_by_date=inp["limits_by_date"],
            industry_map=inp["industry_map"],
            industries_by_date=inp["industries_by_date"],
            capital_flow_by_date=inp["capital_flow_by_date"],
            prior_etf_day=inp.get("prior_etf_day"),
            etf_flow_by_date=inp["etf_flow_by_date"],
            theme_flow_by_date=inp["theme_flow_by_date"],
            catalyst_counts_by_date=inp["catalyst_counts_by_date"],
        )
        all_rows.extend(rows)

    if not all_rows:
        return 0
    batch = [
        (
            date.fromisoformat(r["trade_date"]),
            r["level"],
            r["sector_code"],
            r["sector_name"],
            PARENT_PREFIX + r["parent_sector_id"],
            int(r["member_count"]),
            int(r["adv_count"]),
            safe_float(r["red_ratio_pct"]),
            safe_float(r["avg_pct"]),
            safe_float(r["median_pct"]),
            safe_float(r["rs_1d_pct"]),
            safe_float(r["rs_5d_pct"]),
            safe_float(r["rs_20d_pct"]),
            safe_float(r["amount_yi"]),
            safe_float(r["vol_ratio_5d"]),
            safe_float(r["mkt_amt_share_pct"]),
            safe_float(r["mf_net_yi"]),
            safe_float(r["mf_net_5d_yi"]),
            r["etf_net_5d_yi"] if r.get("has_etf_5d") else None,
            int(r["zt_cnt"]),
            int(r["zt_sub_industries"]),
            int(r["catalyst_cnt_72h"]),
            safe_float(r["close_idx"]),
            bool(r["above_ma10"]),
            bool(r["above_ma20"]),
            int(r["rank_today"]),
            int(r["rank_delta_3d"]),
            safe_float(r["resonance_score"]),
            str(r["lifecycle_stage"]),
        )
        for r in all_rows
    ]
    db.executemany(
        """
        INSERT OR REPLACE INTO sector_universe_daily
        (trade_date, level, sector_code, sector_name, parent_sector_id, member_count, adv_count,
         red_ratio_pct, avg_pct, median_pct, rs_1d_pct, rs_5d_pct, rs_20d_pct, amount_yi,
         vol_ratio_5d, mkt_amt_share_pct, mf_net_yi, mf_net_5d_yi, etf_net_5d_yi, zt_cnt,
         zt_sub_industries, catalyst_cnt_72h, close_idx, above_ma10, above_ma20, rank_today,
         rank_delta_3d, resonance_score, lifecycle_stage)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        batch,
    )
    return len(batch)


def _build_board(
    db: DuckDBClient, lvl: str, end: str | None, directory_projection: bool,
) -> dict[str, Any]:
    inp = _load_sector_inputs_from_db(
        db, days=50, end_trade_date=end, directory_projection=directory_projection,
    )
    dates = inp.get("dates") or []
    if not dates:
        return {}
    td_iso = dates[-1]

    stored = read_closes(db, dates[max(0, len(dates) - 15)], td_iso, lvl)
    sdefs = inp["defs_by_level"].get(lvl) or {}
    if lvl == "CONCEPT" and not sdefs and td_iso not in stored:
        lvl = "INDUSTRY"
        sdefs = inp["defs_by_level"].get(lvl) or {}
        stored = read_closes(db, dates[max(0, len(dates) - 15)], td_iso, lvl)

    computed = overlay_history(rank_history(inp, lvl), stored)
    today_rows = [r for r in computed if r["trade_date"] == td_iso]

    spark_dates = dates[-15:]
    hist_by_code: dict[str, dict[str, float]] = {}
    for record in computed:
        if record["trade_date"] in spark_dates:
            hist_by_code.setdefault(record["sector_code"], {})[record["trade_date"]] = record["avg_pct"]

    for row in today_rows:
        row.setdefault("archived", False)
        # Only the public board needs a number for its fixed-decimal display.
        if not row.get("has_etf_5d"):
            row["etf_net_5d_yi"] = 0.
        code = row["sector_code"]
        row["sparkline"] = trailing_returns(hist_by_code.get(code, {}), spark_dates)
        mems = ((stored[td_iso] if td_iso in stored else sdefs).get(code) or {}).get("members") or set()
        if lvl == "INDUSTRY":
            row["related_industry"] = row["sector_name"]
        else:
            ind_cnt = Counter(inp["industry_map"].get(m, "") for m in sorted(mems) if inp["industry_map"].get(m))
            row["related_industry"] = ind_cnt.most_common(1)[0][0] if ind_cnt else ""

    if td_iso not in stored:
        attach_core_leaders(db, td_iso, today_rows, sdefs, industries=inp["industry_map"])

    # Dynamic Top 6 True Mainlines (no hardcoded 12 buckets)
    mainline_ranked = sorted(
        today_rows,
        key=lambda r: -(
            safe_float(r.get("resonance_score"))
            + safe_float(r.get("rs_5d_pct")) * 1.2
            + int(r.get("zt_cnt") or 0) * 1.5
            + max(-5.0, min(10.0, safe_float(r.get("mf_net_5d_yi")) * 0.1))
        ),
    )
    focus_top5 = [r for r in mainline_ranked if r["lifecycle_stage"] in ("EMERGING", "FERMENTING")][:6]
    if len(focus_top5) < 5:
        seen_c = {r["sector_code"] for r in focus_top5}
        for r in mainline_ranked:
            if r["sector_code"] not in seen_c:
                focus_top5.append(r)
                seen_c.add(r["sector_code"])
            if len(focus_top5) >= 6:
                break

    # Build real sector anomaly pulses for right-pane radar
    pulses: list[dict[str, Any]] = []
    for r in today_rows[:8]:
        st = r["lifecycle_stage"]
        if (
            st == "NEUTRAL"
            and abs(safe_float(r["rs_1d_pct"])) < 1.2
            and abs(safe_float(r["avg_pct"])) < 2.0
            and safe_float(r["vol_ratio_5d"]) < 1.25
        ):
            continue
        kind = "IGNITE" if st in ("EMERGING", "FERMENTING") else ("BLEED" if st == "CROWDED" else "ROTATION")
        leader = (r.get("core_leaders") or [{}])[0]
        pulses.append(
            {
                "event_id": f"pulse-{lvl}-{r['sector_code']}-{td_iso}",
                "event_time": "日线",
                "theme_id": r["sector_code"],
                "sector_name": r["sector_name"],
                "anomaly_kind": kind,
                "lifecycle_stage": st,
                "lifecycle_label": LIFECYCLE_LABELS_CN.get(st, "轮动观察"),
                "sector_gain_pct": r["avg_pct"],
                "zt_count": r["zt_cnt"],
                "igniter_symbol": str(leader.get("symbol") or ""),
                "headline": f"{r['sector_name']}·{LIFECYCLE_LABELS_CN.get(st, '轮动')}（共振 {r['resonance_score']:.0f} 分 / 红盘 {r['red_ratio_pct']:.0f}%）",
                "detail_note": r.get("reason_brief") or "",
                "source_url": "",
            }
        )

    definitions = stored[td_iso] if td_iso in stored else sdefs
    return {
        "trade_date": td_iso, "level": lvl, "focus_top5": focus_top5, "sector_pulses": pulses[:12],
        "coverage": ("archived" if td_iso in stored else "no_members" if not sdefs
                     else "thin" if not today_rows else "computed"),
        "rows": today_rows,
        "ranked": sorted(today_rows, key=lambda r: (-r["resonance_score"], -r["rs_5d_pct"])),
        "details": discovery_details(today_rows, computed),
        "membership": {code: sorted(item.get("members") or []) for code, item in definitions.items()},
    }


def get_dual_engine_sector_board(
    db: DuckDBClient,
    *,
    level: str = "CONCEPT",
    trade_date: str | None = None,
    sort_by: str = "resonance",
    stage_filter: str = "ALL",
    q: str = "",
    limit: int = 40,
    track: str | None = None,
    include_members: bool = False,
    as_of: str | None = None,
    directory_projection: bool = False,
    offset: int = 0,
) -> dict[str, Any]:
    """Project a private, date-bounded cross-section. Copy only the public page."""
    lvl = str(level or "CONCEPT").upper()
    if lvl not in ("SUPER", "INDUSTRY", "CONCEPT"):
        lvl = "CONCEPT"

    def board(end: str | None) -> dict[str, Any]:
        return snapshot_cache(
            db, "sector_board", (lvl, end, directory_projection),
            lambda: _build_board(db, lvl, end, directory_projection),
            trade_date=end, swr=True, max_entries=6, copy_result=lambda value: value,
        )

    end = trade_date or as_of
    if end:
        latest = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
        if latest and end >= str(latest):
            end = None
    base = board(end)
    # A publication can race the MAX query. Reapply the original fence before exposing any rows.
    bound = trade_date or as_of
    if end is None and bound and base.get("trade_date", "") > bound:
        base = board(bound)
    if (not base or (trade_date and base["trade_date"] != trade_date)
            or (as_of and base["trade_date"] > as_of)):
        return {"trade_date": trade_date or "", "level": lvl, "focus_top5": [],
                "coverage": "no_quotes", "sectors": [], "sector_pulses": []}

    # Keep the original input order for ties on non-default sort keys.
    sort_map = {
        "pct_1d": lambda x: (-x["avg_pct"], -x["zt_cnt"], -x["resonance_score"]),
        "rs_5d": lambda x: (-x["rs_5d_pct"], -x["resonance_score"]),
        "rs_20d": lambda x: (-x["rs_20d_pct"], -x["resonance_score"]),
        "mf_net": lambda x: (-x["mf_net_yi"], -x["mf_net_5d_yi"], -x["amount_yi"]),
        "intraday": lambda x: (-(x["avg_pct"] * 0.7 + x["vol_ratio_5d"] * 2.0 + x["zt_cnt"] * 1.2), -x["resonance_score"]),
        "red_ratio": lambda x: (-x["red_ratio_pct"], -x["avg_pct"]),
        "vol_ratio": lambda x: (-x["vol_ratio_5d"], -x["resonance_score"]),
        "amount": lambda x: (-x["amount_yi"], -x["resonance_score"]),
    }
    sort_key = sort_map.get(sort_by)
    filtered = base["rows"] if sort_key else base["ranked"]
    if stage_filter and stage_filter.upper() != "ALL":
        sf = stage_filter.upper()
        filtered = [r for r in filtered if r["lifecycle_stage"] == sf]
    kw = strip_sector_prefix(q).lower()
    if kw:
        filtered = [r for r in filtered if kw in str(r["sector_name"]).lower() or kw in str(r["sector_code"]).lower()]

    if sort_key:
        filtered = sorted(filtered, key=sort_key)

    size = max(1, min(120, int(limit)))
    start = max(0, int(offset))
    page = {"sectors": filtered[start : start + size]}
    if track:
        page = discovery_page(filtered, base["details"], track=track, limit=size, offset=start)

    if include_members:
        # One definition per displayed row. Never pass holdings to a shared market query.
        page["membership"] = {
            row["sector_code"]: base["membership"].get(row["sector_code"], [])
            for row in page["sectors"]
        }

    return deepcopy({
        **{k: base[k] for k in ("trade_date", "level", "focus_top5", "coverage", "sector_pulses")},
        **page,
    })


def get_sector_constituents(
    db: DuckDBClient,
    sector_code: str,
    *,
    level: str = "CONCEPT",
    trade_date: str | None = None,
    limit: int = 50,
    offset: int = 0,
    focus: list[str] | None = None,
) -> dict[str, Any]:
    """Return ranked constituent stocks for a CONCEPT / INDUSTRY / SUPER sector (resolves by code or name)."""
    lvl = str(level or "CONCEPT").upper()
    inp = _load_sector_inputs_from_db(db, days=10, end_trade_date=trade_date)
    dates = inp.get("dates") or []
    if not dates or (trade_date and dates[-1] != trade_date):
        return {"trade_date": trade_date or "", "level": lvl, "sector_code": sector_code, "sector_name": sector_code, "member_count": 0, "items": []}
    td_iso = dates[-1]

    resolved_lvl, resolved_code, sdef = resolve_sector_def(inp["defs_by_level"], sector_code, lvl)
    if not sdef:
        return {"trade_date": td_iso, "level": lvl, "sector_code": sector_code, "sector_name": sector_code, "member_count": 0, "items": []}
    stored = read_closes(db, td_iso, td_iso, resolved_lvl).get(td_iso, {}).get(resolved_code)
    mems = list((stored or sdef).get("members") or [])
    return query_sector_constituents(
        db,
        td_iso=td_iso,
        level=resolved_lvl,
        sector_code=resolved_code,
        sector_name=str((stored or sdef)["sector_name"]),
        facts=read_universe(db, td_iso, stocks=True),
        industries=inp["industry_map"],
        members=mems,
        focus=focus,
        limit=limit,
        offset=offset,
    )
