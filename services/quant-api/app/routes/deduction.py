"""Post-Market Review Summary, Auction Judge, User-Isolated Risk Book, 5-Slot Tracker & Mirror Ledger."""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.auth.security import AuthUser, ensure_user_risk_book, get_current_user, get_optional_user
from app.config import get_settings
from app.connectors.meoz_adapter import MeoZAdapter, MeoZError
from app.schemas import (
    AuctionJudgeRequest,
    AuctionJudgeResponse,
    ConvertSlotToLogRequest,
    RiskBookPayload,
)
from app.services.creative_analytics_service import get_seat_dossier
from app.services.hotmoney_review_service import get_hotmoney_panoramic_review
from app.storage.duckdb_client import DuckDBClient, get_db
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

router = APIRouter(tags=["deduction"])

_review_theme_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


@router.post("/deduction/auction-judge", response_model=AuctionJudgeResponse)
def auction_judge(body: AuctionJudgeRequest) -> AuctionJudgeResponse:
    """09:25 Call Auction 3-factor deterministic scenario matching (A/B/C)."""
    score_map = {"strong": 2, "mid": 1, "nuke": -2}
    total = (
        score_map[body.high_leader_open]
        + score_map[body.core_undertake]
        + score_map[body.est_turnover]
    )

    if body.high_leader_open == "nuke" or body.core_undertake == "nuke" or total <= 0:
        return AuctionJudgeResponse(
            matched_scenario="bear",
            scenario_title="剧本 C · 退潮核按钮防守（空仓/冰点防守）",
            max_position_pct=15,
            directive="高标竞价核按钮或核心承接溃散！严禁抄底任何高位与后排，保留 85% 以上现金，仅观察唯一逆势活口。",
            action_checklist=[
                "撤销全部高开追涨计划，严防开盘 15 分钟踩踏",
                "对已持仓破位标的按止损价无条件纪律清仓",
                "静待 10:30 后大盘分歧出清再决定是否轻仓试错",
            ],
        )

    if total >= 5 and body.est_turnover == "strong":
        return AuctionJudgeResponse(
            matched_scenario="bull",
            scenario_title="剧本 B · 弱转强放量共振（顺势进攻主升）",
            max_position_pct=70,
            directive="高标一字/高开示范 + 核心承接强劲 + 预估成交放量！锁定早盘先手主线龙一分歧承接或容量中军回踩均价黄线加仓。",
            action_checklist=[
                "09:30—09:45 盯紧前排核心开盘承接，优先执行已锁定盯盘计划",
                "持仓沿 5 日均线格局锁仓，不轻易被盘中洗盘震出",
                "14:00 后情绪若再现高潮，严禁追买午后被动跟风补涨后排",
            ],
        )

    return AuctionJudgeResponse(
        matched_scenario="base",
        scenario_title="剧本 A · 高潮次日强分歧（去弱留强·核心回踩低吸）",
        max_position_pct=50,
        directive="情绪高潮后的良性强分歧标准剧本！坚决淘汰后排跟风，只守候主线前排真核回踩 5 日线/分时均价线低吸。",
        action_checklist=[
            "严格执行「买阴不买阳」，现价未进入回踩低吸区间前绝不提前追高 +5%",
            "单笔风险预算严控在 1.5%~2.5%，总仓位上限 <= 50%",
            "对玄学退潮与破位独苗保持零抄底红线",
        ],
    )


def _enrich_slots_with_live_tracking(
    db: DuckDBClient,
    slots: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Enrich user's 5 conditional slots with live price distances and trigger status lamps (prefers real snapshot)."""
    quote_map: dict[str, dict[str, Any]] = {}
    snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if snap_td is not None:
        q_rows = db.fetchall_dicts(
            "SELECT symbol, close, pct_chg FROM screener_daily_snapshot WHERE trade_date = ?",
            [str(snap_td)],
        )
        quote_map = {str(r["symbol"]).upper(): r for r in q_rows}
    else:
        latest_td = db.fetch_scalar("SELECT MAX(trade_date) FROM daily_quotes")
        if latest_td:
            q_rows = db.fetchall_dicts(
                "SELECT symbol, close, pct_chg FROM daily_quotes WHERE trade_date = ?",
                [str(latest_td)],
            )
            quote_map = {str(r["symbol"]).upper(): r for r in q_rows}

    enriched: list[dict[str, Any]] = []
    for idx in range(5):
        raw = slots[idx] if idx < len(slots) else {"slot_idx": idx, "symbol": "", "status": "EMPTY"}
        slot = {
            "slot_idx": idx,
            "symbol": str(raw.get("symbol") or "").strip().upper(),
            "name": str(raw.get("name") or ""),
            "theme": str(raw.get("theme") or ""),
            "trig": round(safe_float(raw.get("trig"), 0.0), 2),
            "stop": round(safe_float(raw.get("stop"), 0.0), 2),
            "target": round(safe_float(raw.get("target"), 0.0), 2),
            "planned_pct": round(safe_float(raw.get("planned_pct"), 0.0), 1),
            "note": str(raw.get("note") or ""),
            "status": str(raw.get("status") or ("WAITING" if raw.get("symbol") else "EMPTY")),
            "locked_at": raw.get("locked_at"),
            "live_price": None,
            "live_chg_pct": None,
            "dist_to_trig_pct": None,
            "dist_to_stop_pct": None,
            "dist_to_target_pct": None,
            "track_signal": "EMPTY",
        }
        sym = slot["symbol"]
        if sym:
            q = quote_map.get(sym)
            live_px = round(safe_float(q["close"], slot["trig"]), 2) if q else slot["trig"]
            live_chg = round(safe_float(q["pct_chg"], 0.0), 2) if q else 0.0
            slot["live_price"] = live_px
            slot["live_chg_pct"] = live_chg
            slot["dist_to_trig_pct"] = safe_pct_change(live_px, slot["trig"], 0.0) if slot["trig"] > 0 else 0.0
            slot["dist_to_stop_pct"] = safe_pct_change(live_px, slot["stop"], 0.0) if slot["stop"] > 0 else 0.0
            slot["dist_to_target_pct"] = safe_pct_change(slot["target"], live_px, 0.0) if live_px > 0 and slot["target"] > 0 else 0.0

            if slot["stop"] > 0 and live_px <= slot["stop"]:
                slot["track_signal"] = "STOP_BREACHED"
            elif slot["target"] > 0 and live_px >= slot["target"]:
                slot["track_signal"] = "TARGET_HIT"
            elif slot["trig"] > 0 and abs(safe_div(live_px - slot["trig"], slot["trig"], 1.0)) <= 0.025:
                slot["track_signal"] = "IN_STRIKE"
            else:
                slot["track_signal"] = "WAITING"
        enriched.append(slot)
    return enriched


def _compute_ledger_analytics(trade_logs: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute Type A (Core Pullback) vs Type B (Chase Laggard) scissor equity curves & win rates."""
    a_logs = [x for x in trade_logs if x.get("mode") == "A_CORE_PULLBACK"]
    b_logs = [x for x in trade_logs if x.get("mode") == "B_CHASE_LAGGARD"]

    def _stats(items: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(items)
        if n == 0:
            return {"count": 0, "win_rate": 0.0, "avg_pnl": 0.0, "cum_return": 0.0}
        wins = sum(1 for x in items if safe_float(x.get("pnl_pct"), 0.0) > 0)
        pnls = [safe_float(x.get("pnl_pct"), 0.0) for x in items]
        equity = 1.0
        for p in pnls:
            equity *= max(0.05, 1.0 + p / 100.0)
        return {
            "count": n,
            "win_rate": round(safe_div(wins, n, 0.0) * 100.0, 1),
            "avg_pnl": round(safe_div(sum(pnls), n, 0.0), 2),
            "cum_return": round((equity - 1.0) * 100.0, 2),
        }

    ordered = sorted(trade_logs, key=lambda x: str(x.get("trade_date") or ""))
    labels: list[str] = ["初始基准"]
    curve_a: list[float] = [0.0]
    curve_b: list[float] = [0.0]
    eq_a = 1.0
    eq_b = 1.0
    for item in ordered:
        pnl = safe_float(item.get("pnl_pct"), 0.0)
        if item.get("mode") == "A_CORE_PULLBACK":
            eq_a *= max(0.05, 1.0 + pnl / 100.0)
        else:
            eq_b *= max(0.05, 1.0 + pnl / 100.0)
        labels.append(f"{str(item.get('trade_date', ''))[5:]} {item.get('name', '')}")
        curve_a.append(round((eq_a - 1.0) * 100.0, 2))
        curve_b.append(round((eq_b - 1.0) * 100.0, 2))

    return {
        "type_a": _stats(a_logs),
        "type_b": _stats(b_logs),
        "scissor_chart": {
            "labels": labels,
            "curve_a_pct": curve_a,
            "curve_b_pct": curve_b,
        },
    }


def _load_risk_book_response(db: DuckDBClient, user_id: str) -> dict[str, Any]:
    ensure_user_risk_book(db, user_id, seed_demo=(user_id == "user-demo-trader"))
    row = db.fetchone_dict("SELECT * FROM user_risk_book WHERE user_id = ?", [user_id])
    assert row is not None
    sop_picks = json.loads(row["sop_picks_json"]) if isinstance(row["sop_picks_json"], str) else (row["sop_picks_json"] or [])
    raw_slots = json.loads(row["slots_json"]) if isinstance(row["slots_json"], str) else (row["slots_json"] or [])
    raw_logs = json.loads(row["trade_logs_json"]) if isinstance(row["trade_logs_json"], str) else (row["trade_logs_json"] or [])

    enriched_slots = _enrich_slots_with_live_tracking(db, raw_slots)
    analytics = _compute_ledger_analytics(raw_logs)
    return {
        "user_id": user_id,
        "sop_regime": str(row.get("sop_regime") or ""),
        "sop_theme": str(row.get("sop_theme") or ""),
        "sop_picks": sop_picks,
        "slots": enriched_slots,
        "trade_logs": raw_logs,
        "analytics": analytics,
        "updated_at": str(row.get("updated_at") or ""),
    }


@router.get("/user/risk-book")
def get_user_risk_book(
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return _load_risk_book_response(db, user.user_id)


@router.put("/user/risk-book")
def update_user_risk_book(
    body: RiskBookPayload,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    blocked_rows = db.fetchall_dicts(
        "SELECT DISTINCT UPPER(symbol) AS sym, name, pool_role FROM stock_selection_pool WHERE pool_role IN ('WATCH_META', 'REJECT')"
    )
    blocked_map = {str(r["sym"]): (str(r["name"]), str(r["pool_role"])) for r in blocked_rows}
    for sl in body.slots:
        sym = sl.symbol.strip().upper()
        if sym and sym in blocked_map:
            b_name, b_role = blocked_map[sym]
            raise HTTPException(
                status_code=422,
                detail=f"风控物理拦截：{b_name}({sym}) 属于 {b_role} 玄学退潮/淘汰后排反例，禁止锁入五格仓位槽！",
            )

    ensure_user_risk_book(db, user.user_id, seed_demo=False)
    slots_clean = [s.model_dump() for s in body.slots[:5]]
    while len(slots_clean) < 5:
        slots_clean.append({"slot_idx": len(slots_clean), "symbol": "", "status": "EMPTY"})

    logs_clean = [lg.model_dump() for lg in body.trade_logs]
    db.execute(
        """
        UPDATE user_risk_book
        SET sop_regime = ?, sop_theme = ?, sop_picks_json = ?,
            slots_json = ?, trade_logs_json = ?, updated_at = ?
        WHERE user_id = ?
        """,
        [
            body.sop_regime,
            body.sop_theme,
            json.dumps(body.sop_picks, ensure_ascii=False),
            json.dumps(slots_clean, ensure_ascii=False),
            json.dumps(logs_clean, ensure_ascii=False),
            datetime.now(UTC).replace(tzinfo=None),
            user.user_id,
        ],
    )
    return _load_risk_book_response(db, user.user_id)


@router.post("/user/slots/{slot_idx}/convert-log")
def convert_slot_to_trade_log(
    slot_idx: int,
    body: ConvertSlotToLogRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """One-click settle a tracked conditional slot into the behavioral discipline trade ledger."""
    if slot_idx < 0 or slot_idx > 4:
        raise HTTPException(status_code=400, detail="仓位槽编号必须为 0~4")
    state = _load_risk_book_response(db, user.user_id)
    slots = state["slots"]
    target_slot = slots[slot_idx]
    if not target_slot.get("symbol"):
        raise HTTPException(status_code=400, detail="该仓位槽为空，无法转为交割日志")

    pnl_pct = safe_pct_change(body.exit_price, body.entry_price, 0.0)
    latest_td = str(
        db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
        or db.fetch_scalar("SELECT MAX(trade_date) FROM market_pulse_daily")
        or "2026-11-27"
    )
    new_entry = {
        "id": f"log-{uuid.uuid4().hex[:8]}",
        "trade_date": latest_td,
        "symbol": target_slot["symbol"],
        "name": target_slot["name"] or target_slot["symbol"],
        "mode": body.mode,
        "entry_price": round(body.entry_price, 2),
        "exit_price": round(body.exit_price, 2),
        "pnl_pct": pnl_pct,
        "note": body.note or f"由五格盯盘计划 #{slot_idx + 1} 跟踪结算转入",
    }

    trade_logs = list(state["trade_logs"]) + [new_entry]
    if body.clear_slot:
        slots[slot_idx] = {
            "slot_idx": slot_idx,
            "symbol": "",
            "name": "",
            "theme": "",
            "trig": 0.0,
            "stop": 0.0,
            "target": 0.0,
            "planned_pct": 0.0,
            "note": "",
            "status": "EMPTY",
            "locked_at": None,
        }

    db.execute(
        """
        UPDATE user_risk_book
        SET slots_json = ?, trade_logs_json = ?, updated_at = ?
        WHERE user_id = ?
        """,
        [
            json.dumps(slots, ensure_ascii=False),
            json.dumps(trade_logs, ensure_ascii=False),
            datetime.now(UTC).replace(tzinfo=None),
            user.user_id,
        ],
    )
    return _load_risk_book_response(db, user.user_id)


def _fetch_themes_for_review_date(db: DuckDBClient, td_iso: str) -> list[dict[str, Any]]:
    """Fetch top 8 strongest themes for a chosen review date using real MeoZ `themedaily_jx` or DuckDB fallback."""
    cfg = get_settings()
    now = time.time()
    cached = _review_theme_cache.get(td_iso)
    if cached and (now - cached[0]) < 300.0 and cfg.has_meoz_api_key():
        return cached[1]

    themes_out: list[dict[str, Any]] = []
    latest_tm_td = db.fetch_scalar("SELECT MAX(trade_date) FROM theme_members_cache")
    mem_map: dict[str, list[str]] = {}
    if latest_tm_td:
        for mr in db.fetchall_dicts(
            "SELECT theme_symbol, symbols_json FROM theme_members_cache WHERE trade_date = ?",
            [str(latest_tm_td)],
        ):
            syms = json.loads(mr["symbols_json"]) if isinstance(mr["symbols_json"], str) else (mr["symbols_json"] or [])
            mem_map[str(mr["theme_symbol"])] = [str(s).split(".")[0] for s in syms]

    snap_dates = {
        str(r["trade_date"])
        for r in db.fetchall_dicts("SELECT DISTINCT trade_date FROM screener_daily_snapshot")
    }
    quote_td = td_iso if td_iso in snap_dates else (max(snap_dates) if snap_dates else "")
    snap_by_code: dict[str, dict[str, Any]] = {}
    zt_by_code: dict[str, int] = {}
    if quote_td:
        for sr in db.fetchall_dicts(
            "SELECT symbol, name, close, pct_chg, amount_yi FROM screener_daily_snapshot WHERE trade_date = ?",
            [quote_td],
        ):
            c6 = str(sr["symbol"]).split(".")[0]
            snap_by_code[c6] = sr
        for lr in db.fetchall_dicts(
            "SELECT symbol, limit_times FROM limit_pool_history WHERE trade_date = ? AND limit_type = 'u' AND is_break = FALSE",
            [quote_td],
        ):
            zt_by_code[str(lr["symbol"]).split(".")[0]] = int(lr.get("limit_times") or 1)

    if cfg.has_meoz_api_key():
        ad = MeoZAdapter(settings=cfg)
        try:
            raw_themes = ad.query("themedaily_jx", params={"tradedate": td_iso.replace("-", "")}, task_id=f"rev-thm-{td_iso}")
        except MeoZError:
            raw_themes = []
        finally:
            ad.close()

        if raw_themes:
            ranked = sorted(raw_themes, key=lambda r: -safe_float(r.get("strength"), 0.0))[:8]
            for r in ranked:
                tsym = str(r.get("theme_symbol") or "")
                tname = str(r.get("theme_name") or tsym)
                raw_net = safe_float(r.get("main_net_amount"), 0.0)
                net_yi = round(raw_net / 1e8, 2)
                codes = mem_map.get(tsym, [])
                zt_cnt = sum(1 for c6 in codes if c6 in zt_by_code)

                cand = [snap_by_code[c6] for c6 in codes if c6 in snap_by_code and "ST" not in str(snap_by_code[c6]["name"]).upper()]
                cand.sort(key=lambda x: (-(zt_by_code.get(str(x["symbol"]).split(".")[0], 0)), -safe_float(x["pct_chg"])))
                leaders = [
                    {
                        "symbol": str(x["symbol"]),
                        "code": str(x["symbol"]).split(".")[0],
                        "name": str(x["name"]),
                        "pct_chg": round(safe_float(x["pct_chg"]), 2),
                        "boards": zt_by_code.get(str(x["symbol"]).split(".")[0], 0),
                    }
                    for x in cand[:2]
                ]
                themes_out.append(
                    {
                        "theme_symbol": tsym,
                        "theme_name": tname,
                        "pct_chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
                        "main_net_yi": net_yi,
                        "strength": round(safe_float(r.get("strength"), 0.0), 0),
                        "zt_count": zt_cnt,
                        "leaders": leaders,
                    }
                )
            _review_theme_cache[td_iso] = (now, themes_out)
            return themes_out

    if quote_td:
        ind_rows = db.fetchall_dicts(
            """
            SELECT COALESCE(d.industry, '综合主线') AS ind,
                   AVG(s.pct_chg) AS avg_pct,
                   SUM(s.amount_yi) AS total_amt
            FROM screener_daily_snapshot s
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            WHERE s.trade_date = ? AND d.industry IS NOT NULL AND d.industry != ''
              AND UPPER(s.name) NOT LIKE '%ST%'
            GROUP BY ind
            ORDER BY avg_pct DESC, total_amt DESC
            LIMIT 8
            """,
            [quote_td],
        )
        for ir in ind_rows:
            ind_name = str(ir["ind"])
            ldr_rows = db.fetchall_dicts(
                """
                SELECT s.symbol, s.name, s.pct_chg
                FROM screener_daily_snapshot s
                JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
                WHERE s.trade_date = ? AND d.industry = ? AND UPPER(s.name) NOT LIKE '%ST%'
                ORDER BY s.pct_chg DESC
                LIMIT 2
                """,
                [quote_td, ind_name],
            )
            themes_out.append(
                {
                    "theme_symbol": ind_name,
                    "theme_name": ind_name,
                    "pct_chg": round(safe_float(ir["avg_pct"]), 2),
                    "main_net_yi": round(safe_float(ir["total_amt"]) * 0.04, 2),
                    "strength": round(safe_float(ir["total_amt"]), 0),
                    "zt_count": sum(1 for x in ldr_rows if zt_by_code.get(str(x["symbol"]).split(".")[0], 0) > 0),
                    "leaders": [
                        {
                            "symbol": str(x["symbol"]),
                            "code": str(x["symbol"]).split(".")[0],
                            "name": str(x["name"]),
                            "pct_chg": round(safe_float(x["pct_chg"]), 2),
                            "boards": zt_by_code.get(str(x["symbol"]).split(".")[0], 0),
                        }
                        for x in ldr_rows
                    ],
                }
            )
        if themes_out:
            return themes_out

    off_rows = db.fetchall_dicts(
        """
        SELECT theme_id, theme_name, sector_gain_pct, net_inflow_yi, heat_score
        FROM theme_rotation_daily
        WHERE trade_date = (SELECT MAX(trade_date) FROM theme_rotation_daily WHERE trade_date <= ?)
        ORDER BY heat_score DESC
        LIMIT 8
        """,
        [td_iso],
    )
    return [
        {
            "theme_symbol": str(r["theme_id"]),
            "theme_name": str(r["theme_name"]),
            "pct_chg": round(safe_float(r["sector_gain_pct"]), 2),
            "main_net_yi": round(safe_float(r["net_inflow_yi"]), 2),
            "strength": round(safe_float(r["heat_score"]) * 100, 0),
            "zt_count": 3,
            "leaders": [],
        }
        for r in off_rows
    ]


@router.get("/review/daily-summary")
def get_daily_review_summary(
    trade_date: str | None = Query(default=None),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Post-Market Daily Review Bundle: Selected-date top themes + user watchlist & research-pool performance."""
    uid = user.user_id if user else ""
    latest_snap = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    latest_pulse = db.fetch_scalar("SELECT MAX(trade_date) FROM market_pulse_daily")
    default_td = str(latest_snap or latest_pulse or "2026-11-27")
    target_td = (trade_date or default_td)[:10]

    has_exact_snap = int(
        db.fetch_scalar("SELECT COUNT(*) FROM screener_daily_snapshot WHERE trade_date = ?", [target_td]) or 0
    ) > 0
    quote_td = target_td if has_exact_snap else str(latest_snap or "")

    top_themes = _fetch_themes_for_review_date(db, target_td)

    wl_rows = (
        db.fetchall_dicts(
            "SELECT symbol, group_name FROM user_watchlists WHERE user_id = ? ORDER BY sort_order ASC, created_at DESC",
            [uid],
        )
        if uid
        else []
    )
    rp_rows = (
        db.fetchall_dicts(
            "SELECT symbol, name, ai_grade, pattern_label FROM user_research_pool WHERE user_id = ? ORDER BY analyzed_at DESC",
            [uid],
        )
        if uid
        else []
    )
    rp_map = {str(r["symbol"]).upper(): r for r in rp_rows}
    wl_set = {str(r["symbol"]).upper() for r in wl_rows}
    ordered_syms: list[str] = []
    for r in rp_rows:
        s = str(r["symbol"]).upper()
        if s not in ordered_syms:
            ordered_syms.append(s)
    for r in wl_rows:
        s = str(r["symbol"]).upper()
        if s not in ordered_syms:
            ordered_syms.append(s)

    my_stocks: list[dict[str, Any]] = []
    if ordered_syms:
        placeholders = ",".join(["?"] * len(ordered_syms))
        dir_rows = db.fetchall_dicts(
            f"SELECT UPPER(symbol) AS sym, name, industry FROM stock_directory WHERE UPPER(symbol) IN ({placeholders})",
            ordered_syms,
        )
        dir_map = {str(r["sym"]): r for r in dir_rows}

        q_map: dict[str, dict[str, Any]] = {}
        lp_map: dict[str, int] = {}
        if quote_td:
            for qr in db.fetchall_dicts(
                f"""
                SELECT UPPER(symbol) AS sym, name, close, pct_chg, amount_yi
                FROM screener_daily_snapshot
                WHERE trade_date = ? AND UPPER(symbol) IN ({placeholders})
                """,
                [quote_td, *ordered_syms],
            ):
                q_map[str(qr["sym"])] = qr
            for lr in db.fetchall_dicts(
                f"""
                SELECT UPPER(symbol) AS sym, limit_times
                FROM limit_pool_history
                WHERE trade_date = ? AND limit_type = 'u' AND is_break = FALSE AND UPPER(symbol) IN ({placeholders})
                """,
                [quote_td, *ordered_syms],
            ):
                lp_map[str(lr["sym"])] = int(lr.get("limit_times") or 1)
        else:
            dq_td = str(db.fetch_scalar("SELECT MAX(trade_date) FROM daily_quotes WHERE trade_date <= ?", [target_td]) or default_td)
            for qr in db.fetchall_dicts(
                f"""
                SELECT UPPER(symbol) AS sym, name, close, pct_chg, turnover_yi AS amount_yi, consec_boards
                FROM daily_quotes
                WHERE trade_date = ? AND UPPER(symbol) IN ({placeholders})
                """,
                [dq_td, *ordered_syms],
            ):
                q_map[str(qr["sym"])] = qr
                lp_map[str(qr["sym"])] = int(qr.get("consec_boards") or 0)

        for sym in ordered_syms[:18]:
            q = q_map.get(sym)
            rp = rp_map.get(sym)
            dm = dir_map.get(sym)
            in_wl = sym in wl_set
            in_rp = rp is not None
            src_tag = "自选+入池" if (in_wl and in_rp) else ("研究池" if in_rp else "自选")
            my_stocks.append(
                {
                    "symbol": sym,
                    "code": sym.split(".")[0],
                    "name": str((q or {}).get("name") or (rp or {}).get("name") or (dm or {}).get("name") or sym),
                    "industry": str((dm or {}).get("industry") or "A股"),
                    "source": src_tag,
                    "ai_grade": str(rp["ai_grade"]) if rp else None,
                    "pattern_label": str(rp["pattern_label"]) if rp else "",
                    "price": round(safe_float((q or {}).get("close"), 0.0), 2) if q else None,
                    "pct_chg": round(safe_float((q or {}).get("pct_chg"), 0.0), 2) if q else None,
                    "amount_yi": round(safe_float((q or {}).get("amount_yi"), 0.0), 1) if q else None,
                    "boards": lp_map.get(sym, 0),
                }
            )
        my_stocks.sort(key=lambda x: (0 if x["ai_grade"] in ("S", "A") else 1, -(x["pct_chg"] if x["pct_chg"] is not None else -999)))

    return {
        "trade_date": target_td,
        "quote_date": quote_td or target_td,
        "is_exact_quote_date": has_exact_snap or (quote_td == ""),
        "top_themes": top_themes,
        "my_stocks": my_stocks,
    }


@router.get("/review/hotmoney-panoramic")
def get_review_hotmoney_panoramic(
    trade_date: str | None = Query(default=None),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Veteran Hot-Money Panoramic Post-Market Review (Emotion Cycle / Mainlines / Height / Dragon-Tiger / Noodles / Script)."""
    return get_hotmoney_panoramic_review(db, trade_date=trade_date)


@router.get("/review/seat-dossier")
def get_review_seat_dossier(
    trader: str = Query(..., min_length=1, max_length=64),
    trade_date: str | None = Query(default=None),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Hot-Money Seat Dossier with multi-day real appearances & next-day open/close premium stats."""
    return get_seat_dossier(db, trader_name=trader, trade_date=trade_date)
