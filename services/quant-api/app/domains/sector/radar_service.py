"""Dual-Engine Sector Discovery & Resonance Radar Domain Service (ADR-007 Phase 2).

Computes, persists, and serves `sector_universe_daily` across 3 levels:
  - SUPER (12 L1 Super-Sectors, led by SUPER_CONSUMER 大消费)
  - INDUSTRY (Fine-grained sub-industries)
  - CONCEPT (Curated JX/KPL concept themes)

Safe on read-only DuckDB API replicas (computes on-the-fly from OLAP snapshots if
`sector_universe_daily` has not been materialized yet, with zero DB writes).
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import date, timedelta
from typing import Any

from app.domains.review.panoramic.diffusion_taxonomy import NOISE_THEME_TOKENS
from app.domains.sector.constituent_service import attach_core_leaders, query_sector_constituents
from app.domains.sector.super_sectors import (
    SUPER_SECTORS,
    normalize_theme_key,
    resolve_super_sector_for_industry,
    resolve_super_sector_for_theme_name,
)
from app.engines.sector_resonance import LIFECYCLE_LABELS_CN, compute_sector_universe_series
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _safe_fetchall(db: DuckDBClient, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    try:
        return db.fetchall_dicts(sql, params)
    except Exception:
        return []


def _safe_scalar(db: DuckDBClient, sql: str, params: list[Any] | None = None) -> Any:
    try:
        return db.fetch_scalar(sql, params)
    except Exception:
        return None


def _load_sector_inputs_from_db(
    db: DuckDBClient,
    *,
    days: int = 30,
    end_trade_date: str | None = None,
) -> dict[str, Any]:
    """Load strictly causal OLAP inputs `<= end_trade_date` for resonance calculation."""
    if end_trade_date:
        date_rows = db.fetchall_dicts(
            """
            SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
            FROM screener_daily_snapshot
            WHERE trade_date <= ?
            ORDER BY trade_date DESC
            LIMIT ?
            """,
            [end_trade_date, max(10, int(days))],
        )
    else:
        date_rows = db.fetchall_dicts(
            """
            SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
            FROM screener_daily_snapshot
            ORDER BY trade_date DESC
            LIMIT ?
            """,
            [max(10, int(days))],
        )
    dates = sorted(str(r["td"])[:10] for r in date_rows if r.get("td"))
    if not dates:
        return {"dates": []}
    min_td, max_td = dates[0], dates[-1]

    dir_rows = db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, COALESCE(industry, '') AS industry FROM stock_directory")
    industry_map: dict[str, str] = {}
    short_to_full: dict[str, str] = {}
    for r in dir_rows:
        sym = str(r["symbol"]).upper()
        if sym:
            industry_map[sym] = str(r.get("industry") or "").strip()
            short_to_full[sym.split(".")[0]] = sym

    bars_by_date: dict[str, list[dict[str, Any]]] = {d: [] for d in dates}
    bar_amt_by_td_sym: dict[tuple[str, str], float] = {}
    for r in db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name, close, pct_chg, amount_yi
        FROM screener_daily_snapshot
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, max_td],
    ):
        td = str(r["td"])[:10]
        if td in bars_by_date:
            bars_by_date[td].append(r)
            bar_amt_by_td_sym[(td, str(r["symbol"]).upper())] = safe_float(r.get("amount_yi"), 0.0)

    def _sanitize_mf_yi(raw_yi: float, amt_yi: float, *, fallback_cap_yi: float = 50.0) -> float:
        """Self-heal historical undivided RMB flows (<1e5 yuan) stored directly into *_yi columns."""
        if amt_yi > 0 and abs(raw_yi) > amt_yi * 1.05:
            return round(raw_yi / 1e8, 4)
        if amt_yi <= 0 and abs(raw_yi) > fallback_cap_yi:
            return round(raw_yi / 1e8, 4)
        return round(raw_yi, 4)

    limits_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name, limit_type, is_break, limit_times
        FROM limit_pool_history
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, max_td],
    ):
        limits_by_date.setdefault(str(r["td"])[:10], {})[str(r["symbol"]).upper()] = r

    capital_flow_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, main_net_yi
        FROM stock_capital_flow_daily
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, max_td],
    ):
        td_s = str(r["td"])[:10]
        sym_u = str(r["symbol"]).upper()
        amt_u = bar_amt_by_td_sym.get((td_s, sym_u), 0.0)
        r["main_net_yi"] = _sanitize_mf_yi(safe_float(r.get("main_net_yi"), 0.0), amt_u, fallback_cap_yi=50.0)
        capital_flow_by_date.setdefault(td_s, {})[sym_u] = r

    etf_flow_by_date: dict[str, list[dict[str, Any]]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, etf_symbol, super_sector_id, est_net_inflow_yi
        FROM etf_daily_flow
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, max_td],
    ):
        etf_flow_by_date.setdefault(str(r["td"])[:10], []).append(r)

    theme_flow_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for r in _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, theme_code, theme_name, mf_net_yi, amount_yi
        FROM theme_daily_flow
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, max_td],
    ):
        r["mf_net_yi"] = _sanitize_mf_yi(
            safe_float(r.get("mf_net_yi"), 0.0),
            safe_float(r.get("amount_yi"), 0.0),
            fallback_cap_yi=500.0,
        )
        theme_flow_by_date.setdefault(str(r["td"])[:10], {})[str(r["theme_code"])] = r

    # Rolling 72h policy/catalyst counts per SUPER sector from OLAP `intel_catalyst_news`
    catalyst_counts_by_date: dict[str, dict[str, int]] = {}
    since_cat = (date.fromisoformat(min_td) - timedelta(days=3)).isoformat()
    news_rows = _safe_fetchall(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, title, themes_json, sentiment_tag
        FROM intel_catalyst_news
        WHERE trade_date BETWEEN ? AND ?
        """,
        [since_cat, max_td],
    )
    news_hits_by_day: dict[str, dict[str, int]] = {}
    for nr in news_rows:
        if "利空" in str(nr.get("sentiment_tag") or ""):
            continue
        ntd = str(nr["td"])[:10]
        text_blob = str(nr.get("title") or "") + " " + str(nr.get("themes_json") or "")
        for spec in SUPER_SECTORS:
            if any(kw in text_blob for kw in spec.theme_keywords):
                news_hits_by_day.setdefault(ntd, {})[spec.sector_id] = news_hits_by_day.get(ntd, {}).get(spec.sector_id, 0) + 1
    for td in dates:
        d_cur = date.fromisoformat(td)
        win_days = {(d_cur - timedelta(days=offset)).isoformat() for offset in range(3)}
        agg_c: dict[str, int] = {}
        for wd in win_days:
            for sid, cnt in news_hits_by_day.get(wd, {}).items():
                agg_c[sid] = agg_c.get(sid, 0) + cnt
        if agg_c:
            catalyst_counts_by_date[td] = agg_c

    # Build sector definitions across SUPER / INDUSTRY / CONCEPT
    super_defs: dict[str, dict[str, Any]] = {
        spec.sector_id: {"sector_name": spec.name, "parent_sector_id": spec.sector_id, "members": set()}
        for spec in SUPER_SECTORS
    }
    ind_defs: dict[str, dict[str, Any]] = {}
    for sym, ind in industry_map.items():
        if not ind or ind == "A股":
            continue
        sup = resolve_super_sector_for_industry(ind)
        parent_id = sup[0] if sup else ""
        ind_code = f"IND:{ind}"
        ind_defs.setdefault(ind_code, {"sector_name": ind, "parent_sector_id": parent_id, "members": set()})["members"].add(sym)
        if sup:
            super_defs[sup[0]]["members"].add(sym)

    # Concept definitions from latest `sector_member_map` or `theme_members_cache`
    def _is_noise(name: str) -> bool:
        s = str(name or "").strip()
        if not s:
            return True
        if any(tok in s for tok in NOISE_THEME_TOKENS):
            return True
        return len(s) >= 6 and s[:-1].isdigit() and s[-1].lower() in ("k", "c")

    concept_defs: dict[str, dict[str, Any]] = {}
    sm_td = _safe_scalar(db, "SELECT MAX(trade_date) FROM sector_member_map WHERE trade_date <= ? AND level = 'CONCEPT'", [max_td])
    if sm_td:
        raw_concepts: dict[str, dict[str, Any]] = {}
        for r in _safe_fetchall(
            db,
            "SELECT sector_code, sector_name, parent_sector_id, UPPER(symbol) AS symbol FROM sector_member_map WHERE trade_date = ? AND level = 'CONCEPT'",
            [str(sm_td)],
        ):
            nm = str(r.get("sector_name") or r["sector_code"]).strip()
            if _is_noise(nm):
                continue
            c = str(r["sector_code"]).strip()
            raw_concepts.setdefault(
                c, {"sector_name": nm, "parent_sector_id": str(r.get("parent_sector_id") or ""), "members": set()}
            )["members"].add(str(r["symbol"]))

        # Deduplicate duplicate namespace codes (e.g. `801676k` and `KPL:801676k` both named `地产链`)
        by_norm_name: dict[str, str] = {}
        ordered_codes = sorted(
            raw_concepts.keys(),
            key=lambda code: (1 if code.upper().startswith("KPL:") else 0, -len(raw_concepts[code]["members"]), code),
        )
        for c in ordered_codes:
            entry = raw_concepts[c]
            norm_nm = normalize_theme_key(entry["sector_name"]) or entry["sector_name"]
            if norm_nm in by_norm_name:
                canon_code = by_norm_name[norm_nm]
                concept_defs[canon_code]["members"].update(entry["members"])
                if not concept_defs[canon_code]["parent_sector_id"] and entry["parent_sector_id"]:
                    concept_defs[canon_code]["parent_sector_id"] = entry["parent_sector_id"]
            else:
                by_norm_name[norm_nm] = c
                concept_defs[c] = entry
    else:
        tm_td = _safe_scalar(db, "SELECT MAX(trade_date) FROM theme_members_cache WHERE trade_date <= ?", [max_td])
        if tm_td:
            tf_names: dict[str, str] = {}
            for sql_q, q_params in (
                ("SELECT theme_code AS code, theme_name AS name FROM theme_daily_flow WHERE trade_date <= ? ORDER BY trade_date DESC", [max_td]),
                ("SELECT DISTINCT theme_code AS code, theme_name AS name FROM theme_kpl_members WHERE trade_date <= ?", [max_td]),
                ("SELECT DISTINCT theme_code AS code, theme_name AS name FROM theme_auction_daily WHERE trade_date <= ?", [max_td]),
            ):
                for nr in _safe_fetchall(db, sql_q, q_params):
                    kc = str(nr.get("code") or "")
                    kn = str(nr.get("name") or "").strip()
                    if kc and kn and kc not in tf_names:
                        tf_names[kc] = kn
            for r in _safe_fetchall(db, "SELECT theme_symbol, symbols_json FROM theme_members_cache WHERE trade_date = ?", [str(tm_td)]):
                c = str(r["theme_symbol"])
                nm = tf_names.get(c, c)
                if _is_noise(nm):
                    continue
                sup = resolve_super_sector_for_theme_name(nm)
                try:
                    raw_syms = json.loads(str(r.get("symbols_json") or "[]"))
                except Exception:
                    raw_syms = []
                mem_set = {short_to_full[str(s).upper().split(".")[0]] for s in raw_syms if str(s).upper().split(".")[0] in short_to_full}
                if len(mem_set) >= 5:
                    concept_defs[c] = {"sector_name": nm, "parent_sector_id": sup[0] if sup else "", "members": mem_set}

    return {
        "dates": dates,
        "industry_map": industry_map,
        "bars_by_date": bars_by_date,
        "limits_by_date": limits_by_date,
        "capital_flow_by_date": capital_flow_by_date,
        "etf_flow_by_date": etf_flow_by_date,
        "theme_flow_by_date": theme_flow_by_date,
        "catalyst_counts_by_date": catalyst_counts_by_date,
        "defs_by_level": {"SUPER": super_defs, "INDUSTRY": ind_defs, "CONCEPT": concept_defs},
    }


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
        if not sdefs:
            continue
        rows = compute_sector_universe_series(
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
        all_rows.extend(rows)

    if not all_rows:
        return 0
    batch = [
        (
            date.fromisoformat(r["trade_date"]),
            r["level"],
            r["sector_code"],
            r["sector_name"],
            r["parent_sector_id"],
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
            safe_float(r["etf_net_5d_yi"]),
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


def get_dual_engine_sector_board(
    db: DuckDBClient,
    *,
    level: str = "CONCEPT",
    trade_date: str | None = None,
    sort_by: str = "resonance",
    stage_filter: str = "ALL",
    q: str = "",
    limit: int = 40,
) -> dict[str, Any]:
    """Return unified sector resonance board (CONCEPT / INDUSTRY), dynamic Top 6 mainlines & anomaly pulses."""
    lvl = str(level or "CONCEPT").upper()
    if lvl not in ("SUPER", "INDUSTRY", "CONCEPT"):
        lvl = "CONCEPT"

    inp = _load_sector_inputs_from_db(db, days=30, end_trade_date=trade_date)
    dates = inp.get("dates") or []
    if not dates:
        return {"trade_date": trade_date or "", "level": lvl, "focus_top5": [], "sectors": [], "sector_pulses": []}
    td_iso = dates[-1]

    sdefs = inp["defs_by_level"].get(lvl) or {}
    # Graceful fallback when offline snapshot lacks hydrated concept Chinese names
    if lvl == "CONCEPT" and not sdefs:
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
    today_rows = [r for r in computed if r["trade_date"] == td_iso]

    # Attach 15-day cumulative sparkline & dominant industry per sector
    spark_dates = dates[-15:] if len(dates) > 15 else dates
    hist_by_code: dict[str, dict[str, float]] = {}
    for r in computed:
        if r["trade_date"] in spark_dates:
            hist_by_code.setdefault(r["sector_code"], {})[r["trade_date"]] = safe_float(r.get("close_idx"), 100.0)

    for row in today_rows:
        code = row["sector_code"]
        dmap = hist_by_code.get(code, {})
        first_idx = next((dmap[d] for d in spark_dates if d in dmap), 100.0)
        sp: list[float] = []
        last_v = 0.0
        for d in spark_dates:
            if d in dmap and first_idx > 0:
                last_v = round(((dmap[d] / first_idx) - 1.0) * 100.0, 2)
            sp.append(last_v)
        row["sparkline"] = sp
        mems = (sdefs.get(code) or {}).get("members") or set()
        if lvl == "INDUSTRY":
            row["related_industry"] = row["sector_name"]
        else:
            ind_cnt = Counter(inp["industry_map"].get(m, "") for m in mems if inp["industry_map"].get(m))
            row["related_industry"] = ind_cnt.most_common(1)[0][0] if ind_cnt else ""

    attach_core_leaders(db, td_iso, today_rows, sdefs, top_n=5)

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
                "event_time": "14:55" if st == "CROWDED" else "10:30",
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

    filtered = list(today_rows)
    if stage_filter and stage_filter.upper() != "ALL":
        sf = stage_filter.upper()
        filtered = [r for r in filtered if r["lifecycle_stage"] == sf]
    kw = q.strip().lower()
    if kw:
        filtered = [r for r in filtered if kw in str(r["sector_name"]).lower() or kw in str(r["sector_code"]).lower()]

    sort_map = {
        "resonance": lambda x: (-x["resonance_score"], -x["rs_5d_pct"]),
        "pct_1d": lambda x: (-x["avg_pct"], -x["zt_cnt"], -x["resonance_score"]),
        "rs_5d": lambda x: (-x["rs_5d_pct"], -x["resonance_score"]),
        "rs_20d": lambda x: (-x["rs_20d_pct"], -x["resonance_score"]),
        "mf_net": lambda x: (-x["mf_net_yi"], -x["mf_net_5d_yi"], -x["amount_yi"]),
        "intraday": lambda x: (-(x["avg_pct"] * 0.7 + x["vol_ratio_5d"] * 2.0 + x["zt_cnt"] * 1.2), -x["resonance_score"]),
        "red_ratio": lambda x: (-x["red_ratio_pct"], -x["avg_pct"]),
        "vol_ratio": lambda x: (-x["vol_ratio_5d"], -x["resonance_score"]),
        "amount": lambda x: (-x["amount_yi"], -x["resonance_score"]),
    }
    filtered.sort(key=sort_map.get(sort_by, sort_map["resonance"]))

    return {
        "trade_date": td_iso,
        "level": lvl,
        "focus_top5": focus_top5,
        "sectors": filtered[: max(1, min(120, int(limit)))],
        "sector_pulses": pulses[:12],
    }


def get_sector_constituents(
    db: DuckDBClient,
    sector_code: str,
    *,
    level: str = "CONCEPT",
    trade_date: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Return ranked constituent stocks for a CONCEPT / INDUSTRY / SUPER sector (resolves by code or name)."""
    lvl = str(level or "CONCEPT").upper()
    inp = _load_sector_inputs_from_db(db, days=25, end_trade_date=trade_date)
    dates = inp.get("dates") or []
    if not dates:
        return {"trade_date": trade_date or "", "level": lvl, "sector_code": sector_code, "sector_name": sector_code, "member_count": 0, "items": []}
    td_iso = dates[-1]

    sdef = None
    resolved_code = sector_code
    resolved_lvl = lvl
    norm_q = normalize_theme_key(sector_code)
    bare_code = sector_code[4:] if sector_code.upper().startswith("KPL:") else sector_code
    for try_lvl in [lvl] + [lv for lv in ("CONCEPT", "INDUSTRY", "SUPER") if lv != lvl]:
        level_map = inp["defs_by_level"].get(try_lvl) or {}
        if sector_code in level_map:
            resolved_lvl, resolved_code, sdef = try_lvl, sector_code, level_map[sector_code]
            break
        if bare_code in level_map:
            resolved_lvl, resolved_code, sdef = try_lvl, bare_code, level_map[bare_code]
            break
        if f"IND:{sector_code}" in level_map:
            resolved_lvl, resolved_code, sdef = try_lvl, f"IND:{sector_code}", level_map[f"IND:{sector_code}"]
            break
        for c_key, sd in level_map.items():
            nm = str(sd.get("sector_name") or "")
            if nm == sector_code or (norm_q and normalize_theme_key(nm) == norm_q):
                resolved_lvl, resolved_code, sdef = try_lvl, c_key, sd
                break
        if sdef is not None:
            break

    if not sdef:
        return {"trade_date": td_iso, "level": lvl, "sector_code": sector_code, "sector_name": sector_code, "member_count": 0, "items": []}
    mems = list(sdef.get("members") or [])
    return query_sector_constituents(
        db,
        td_iso=td_iso,
        level=resolved_lvl,
        sector_code=resolved_code,
        sector_name=str(sdef["sector_name"]),
        members=mems,
        limit=limit,
    )
