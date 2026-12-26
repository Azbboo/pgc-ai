"""Layer 2 Objective Scoring & Layer 3 Live/Personalized Overlay for UnifiedSelectionEngine."""

from __future__ import annotations

import json
from typing import Any

from app.domains.cross_market.flow_guard import CLEAN_MAIN_NET_SQL, sanitize_main_net_yi
from app.domains.market.sessions import now_cn
from app.domains.sector.super_sectors import normalize_theme_key
from app.engines.unified_selection.models import Layer2ObjectiveBreakdown, Layer3OverlaySummary
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _parse_json_list(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    try:
        val = json.loads(str(raw or "[]"))
        return val if isinstance(val, list) else []
    except Exception:
        return []


def compute_layer2_objective(
    db: DuckDBClient,
    symbol: str,
    *,
    trade_date: str,
    strategy_track: str = "SHORT_TERM",
    sym_themes_map: dict[str, list[tuple[str, str]]] | None = None,
    theme_flow_map: dict[str, dict[str, Any]] | None = None,
    lhb_seats_rows: list[dict[str, Any]] | None = None,
    lhb_summary_row: dict[str, Any] | None = None,
    seat_winrate_map: dict[str, dict[str, Any]] | None = None,
    capital_flow_row: dict[str, Any] | None = None,
    etf_net_5d_yi: float | None = None,
    sector_row: dict[str, Any] | None = None,
) -> Layer2ObjectiveBreakdown:
    """Compute strictly backtestable Layer-2 bonuses: theme flow, LHB (hotmoney+inst+northbound), capital/ETF & sector resonance."""
    sym = str(symbol or "").upper()
    is_trend = str(strategy_track or "").upper() == "TREND_ROTATION"
    theme_bonus = 0.0
    matched_themes: list[str] = []

    if trade_date:
        if sym_themes_map is not None:
            t_pairs = sym_themes_map.get(sym, [])
        else:
            t_pairs = []
            seen_t: set[tuple[str, str]] = set()
            for mr in db.fetchall_dicts(
                """
                SELECT sector_code, sector_name
                FROM sector_member_map
                WHERE trade_date = ? AND UPPER(symbol) = ? AND level IN ('CONCEPT', 'INDUSTRY')
                """,
                [trade_date, sym],
            ):
                pair = (str(mr["sector_code"]), str(mr.get("sector_name") or mr["sector_code"]))
                if pair not in seen_t:
                    seen_t.add(pair)
                    t_pairs.append(pair)
            kpl_rows = db.fetchall_dicts(
                "SELECT theme_code, theme_name FROM theme_kpl_members WHERE theme_code NOT LIKE 'KPLLIB:%' AND trade_date = ? AND UPPER(symbol) = ?",
                [trade_date, sym],
            )
            for r in kpl_rows:
                pair = (str(r["theme_code"]), str(r.get("theme_name") or r["theme_code"]))
                if pair not in seen_t:
                    seen_t.add(pair)
                    t_pairs.append(pair)
            if not t_pairs:
                mem_rows = db.fetchall_dicts(
                    "SELECT theme_symbol, symbols_json FROM theme_members_cache WHERE trade_date = ?",
                    [trade_date],
                )
                sym_short = sym.split(".")[0]
                for mr in mem_rows:
                    syms = _parse_json_list(mr.get("symbols_json"))
                    if any(str(x).upper().split(".")[0] == sym_short for x in syms):
                        tcode = str(mr["theme_symbol"])
                        t_pairs.append((tcode, tcode))

        if theme_flow_map is None and t_pairs:
            tf_rows = db.fetchall_dicts(
                "SELECT theme_code, theme_name, above_ma10, mf_net_yi FROM theme_daily_flow WHERE trade_date = ?",
                [trade_date],
            )
            tf_map: dict[str, dict[str, Any]] = {}
            for r in tf_rows:
                tf_map[str(r["theme_code"])] = r
                nk = normalize_theme_key(str(r.get("theme_name") or ""))
                if nk:
                    tf_map.setdefault(f"NAME:{nk}", r)
        else:
            tf_map = dict(theme_flow_map or {})
            for r in list(tf_map.values()):
                if isinstance(r, dict):
                    nk = normalize_theme_key(str(r.get("theme_name") or ""))
                    if nk:
                        tf_map.setdefault(f"NAME:{nk}", r)

        best_bonus = 0.0
        has_weak_only = False
        for tcode, tname in t_pairs:
            raw_code = tcode.removeprefix("KPL:").removeprefix("IND:")
            nk = normalize_theme_key(tname)
            tf = tf_map.get(tcode) or tf_map.get(raw_code) or (tf_map.get(f"NAME:{nk}") if nk else None)
            if not tf:
                continue
            if tf.get("above_ma10") is None:
                continue
            above_ma10 = bool(tf["above_ma10"])
            mf_net = safe_float(tf.get("mf_net_yi"), 0.0)
            disp_name = str(tf.get("theme_name") or tname)
            if above_ma10 and mf_net > 0:
                matched_themes.append(disp_name)
                cand = 8.0 if mf_net >= 5.0 else 6.0
                best_bonus = max(best_bonus, cand)
            elif not above_ma10 and mf_net < -2.0:
                has_weak_only = True
        if best_bonus > 0:
            theme_bonus = best_bonus
        elif has_weak_only:
            theme_bonus = -4.0

    # LHB verified 30D hot-money win-rate + Institutional / Northbound seat bonus
    lhb_bonus = 0.0
    inst_nb_bonus = 0.0
    matched_traders: list[str] = []
    inst_buy_cnt = 0
    nb_buy_cnt = 0
    seats = lhb_seats_rows
    if seats is None and trade_date:
        seats = db.fetchall_dicts(
            """
            SELECT side, seat_category, hot_money_tag
            FROM intel_lhb_seats
            WHERE trade_date <= ? AND UPPER(symbol) = ?
            ORDER BY trade_date DESC, seat_idx ASC
            LIMIT 10
            """,
            [trade_date, sym],
        )

    sw_map = seat_winrate_map or {}
    for sr in seats or []:
        if str(sr.get("side") or "").upper() != "BUY":
            continue
        cat = str(sr.get("seat_category") or "").upper()
        if cat == "INSTITUTION":
            inst_buy_cnt += 1
            continue
        if cat == "NORTHBOUND":
            nb_buy_cnt += 1
            continue
        if cat != "HOT_MONEY":
            continue
        trader = str(sr.get("hot_money_tag") or "").strip()
        if not trader:
            continue
        perf = sw_map.get(trader)
        if not perf:
            continue
        win_rate = safe_float(perf.get("t1_win_rate"), 0.0)
        calls = int(perf.get("tracked_calls") or 0)
        if win_rate >= 55.0 and calls >= 3:
            matched_traders.append(trader)
            lhb_bonus = max(lhb_bonus, 6.0 if win_rate >= 65.0 else 4.0)

    if inst_buy_cnt >= 2:
        inst_nb_bonus += 6.0 if is_trend else 4.5
        matched_traders.append(f"机构席位({inst_buy_cnt}家)")
    elif inst_buy_cnt == 1:
        inst_nb_bonus += 3.5 if is_trend else 2.5
        matched_traders.append("机构席位")
    if nb_buy_cnt >= 1:
        inst_nb_bonus += 3.5 if is_trend else 2.5
        matched_traders.append("北向资金")
    inst_nb_bonus = min(8.0, inst_nb_bonus)

    # Capital flow & sector ETF share-flow bonus
    cap_etf_bonus = 0.0
    cf = capital_flow_row
    if cf is None and trade_date:
        try:
            cf = db.fetchone_dict(
                f"""
                SELECT {CLEAN_MAIN_NET_SQL} AS main_net_yi, amount_yi, northbound_net_yi, margin_net_buy_yi
                FROM stock_capital_flow_daily f LEFT JOIN screener_daily_snapshot s USING(trade_date,symbol)
                WHERE trade_date = ? AND UPPER(symbol) = ?
                """,
                [trade_date, sym],
            )
        except Exception:
            cf = None
    if cf:
        mn = sanitize_main_net_yi(cf.get("main_net_yi"), cf.get("amount_yi")) or 0.0
        nb = safe_float(cf.get("northbound_net_yi"), 0.0)
        mg = safe_float(cf.get("margin_net_buy_yi"), 0.0)
        if mn >= 0.5:
            cap_etf_bonus += 3.0
        elif mn >= 0.15:
            cap_etf_bonus += 1.5
        elif mn <= -1.0:
            cap_etf_bonus -= 2.0
        if nb >= 0.3:
            cap_etf_bonus += 2.0
        if mg >= 0.2:
            cap_etf_bonus += 1.0
    if etf_net_5d_yi is not None and (sector_row or {}).get("has_etf_5d"):
        if safe_float(etf_net_5d_yi) >= 1.5:
            cap_etf_bonus += 2.5
        elif safe_float(etf_net_5d_yi) >= 0.3:
            cap_etf_bonus += 1.5
    cap_etf_bonus = max(-3.0, min(6.0, cap_etf_bonus))

    # Four-dimensional sector resonance bonus
    sec_res_bonus = 0.0
    matched_super_sector = ""
    if sector_row:
        matched_super_sector = str(sector_row.get("sector_name") or sector_row.get("sector_code") or "")
        st = str(sector_row.get("lifecycle_stage") or "NEUTRAL").upper()
        rscore = safe_float(sector_row.get("resonance_score"), 0.0)
        if st == "EMERGING":
            sec_res_bonus = 6.0 if is_trend else 4.0
        elif st == "FERMENTING":
            sec_res_bonus = 5.0 if is_trend else 3.5
        elif st == "CROWDED":
            sec_res_bonus = -4.0
        elif rscore >= 65.0:
            sec_res_bonus = 3.0

    badge = str((lhb_summary_row or {}).get("seat_profile") or "")
    if matched_traders and not badge:
        badge = matched_traders[0] if any(k in matched_traders[0] for k in ("机构", "北向")) else f"高胜率游资({matched_traders[0]})"

    return Layer2ObjectiveBreakdown(
        theme_flow_bonus=round(theme_bonus, 1),
        lhb_winrate_bonus=round(lhb_bonus, 1),
        inst_northbound_bonus=round(inst_nb_bonus, 1),
        capital_etf_bonus=round(cap_etf_bonus, 1),
        sector_resonance_bonus=round(sec_res_bonus, 1),
        matched_super_sector=matched_super_sector,
        matched_theme_names=list(dict.fromkeys(matched_themes))[:4],
        matched_traders=list(dict.fromkeys(matched_traders))[:4],
        lhb_auth_badge=badge,
    )


def build_layer3_overlay(
    db: DuckDBClient,
    symbol: str,
    *,
    trade_date: str,
    user_id: str = "",
    news_rows: list[dict[str, Any]] | None = None,
) -> Layer3OverlaySummary:
    """Build live-only & tenant-isolated Layer-3 overlay (catalysts, KOL consensus, episodic memories)."""
    sym = str(symbol or "").upper()
    sym_short = sym.split(".")[0]

    # 1. Catalyst tags (OLAP: intel_catalyst_news)
    catalyst_tags: list[str] = []
    n_rows = news_rows
    if n_rows is None and trade_date:
        n_rows = db.fetchall_dicts(
            """
            SELECT title, symbols_json, sentiment_tag
            FROM intel_catalyst_news
            WHERE trade_date <= ?
            ORDER BY trade_date DESC, pub_time DESC
            LIMIT 60
            """,
            [trade_date],
        )
    for nr in n_rows or []:
        syms = _parse_json_list(nr.get("symbols_json"))
        if any(str(s).upper().split(".")[0] == sym_short for s in syms):
            tag = str(nr.get("sentiment_tag") or "")
            title = str(nr.get("title") or "")[:36]
            catalyst_tags.append(f"{tag}:{title}" if tag else title)
            if len(catalyst_tags) >= 3:
                break

    # 2. KOL consensus badge (pure OLTP join: stock_kol_reviews + kol_scorecards)
    kol_badge = ""
    if trade_date:
        kol_rows = db.fetchall_dicts(
            """
            SELECT r.stance, r.author_name, COALESCE(k.t1_win_rate, 0.0) AS t1_win_rate
            FROM stock_kol_reviews r
            LEFT JOIN kol_scorecards k ON k.author_id = r.author_id
            WHERE UPPER(r.symbol) = ? AND r.trade_date <= ?
            ORDER BY r.trade_date DESC, r.published_at DESC
            LIMIT 8
            """,
            [sym, trade_date],
        )
        if kol_rows:
            bulls = sum(1 for kr in kol_rows if str(kr.get("stance") or "").upper() == "BULL")
            bears = sum(1 for kr in kol_rows if str(kr.get("stance") or "").upper() == "BEAR")
            if bulls >= 2 and bears == 0:
                kol_badge = f"KOL偏多共识({bulls}位)"
            elif bears >= 1 and bears >= bulls:
                kol_badge = f"KOL分歧预警({bears}偏空)"

    # The general stock diagnosis can be reused across workspaces. Personal case
    # notes and journal entries are never authorized by choosing a stock.
    mem_alerts: list[str] = []
    if user_id and trade_date == now_cn().date().isoformat():
        mem_rows = db.fetchall_dicts(
            """
            SELECT title
            FROM agent_episodic_memories m
            WHERE NOT EXISTS (SELECT 1 FROM agent_decision_ledger d
                  WHERE d.decision_id=m.source_decision_id AND d.audit_status='INVALID_REF')
              AND is_active=TRUE AND market='CN_A' AND scope='PLATFORM' AND user_id=''
              AND trade_date<=? AND (pattern_tag LIKE ? OR title LIKE ?)
            ORDER BY weight DESC, created_at DESC
            LIMIT 3
            """,
            [trade_date, f"%{sym_short}%", f"%{sym_short}%"],
        )
        mem_alerts = ["公开复盘 · " + str(mr["title"])[:60] for mr in mem_rows if mr.get("title")]

    return Layer3OverlaySummary(
        catalyst_tags=catalyst_tags,
        kol_consensus_badge=kol_badge,
        personal_memory_alerts=mem_alerts[:3],
    )
