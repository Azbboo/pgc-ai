"""Research Pool V3 Buy-Point & Defense Lifecycle State Machine Service (PGC-S03)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import HTTPException

from app.domains.audit.logger import write_audit_log
from app.domains.market import completed, sessions
from app.domains.market.pulse_fields import observed
from app.domains.membership.entitlement import get_user_quota_lock
from app.domains.monitor.service import active_plain_id, create_user_monitor_rule
from app.domains.screener.pool_defense import restart
from app.domains.screener.pool_records import current
from app.domains.sector.super_sectors import normalize_theme_key
from app.domains.trading_agent.profile_service import lock_member
from app.engines.v3_buy_lifecycle import (
    ENTRY_MODE_LABELS_CN,
    LIFECYCLE_LABELS_CN,
    compute_v3_defense_levels,
    evaluate_v3_pool_state,
)
from app.services.market_data_service import get_universal_kline
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _load_v3_market_and_theme_ctx(
    db: DuckDBClient,
    symbols: list[str],
    as_of: str | None = None,
) -> tuple[bool | None, dict[str, tuple[bool | None, float | None]]]:
    """Read OLAP market regime & theme capital flow strictly without cross-layer SQL joins."""
    day = as_of or completed.latest_from(db, "theme_daily_flow")
    if not day:
        return None, {}
    market_ok = None
    try:
        emo = db.fetchone_dict(
            "SELECT emotion_stage,index_regime FROM market_emotion_daily WHERE trade_date=?", [day]
        )
        if emo:
            regime = str(emo.get("index_regime") or "").upper()
            stage = str(emo.get("emotion_stage") or "").lower()
            if regime or stage:
                market_ok = regime != "BEAR" and stage not in ("ebb","ice","退潮","冰点")
    except Exception:
        market_ok = None

    theme_by_sym: dict[str, tuple[bool | None, float | None]] = {}
    clean_syms = list(dict.fromkeys(str(s).upper() for s in symbols if s))
    if not clean_syms:
        return market_ok, theme_by_sym

    try:
        tf_td = sm_td = km_td = day
        if tf_td:
            ph = ",".join(["?"] * len(clean_syms))
            m_rows: list[dict[str, Any]] = []
            if sm_td:
                m_rows.extend(
                    db.fetchall_dicts(
                        f"""
                        SELECT UPPER(symbol) AS sym, sector_code AS theme_code, sector_name AS theme_name
                        FROM sector_member_map
                        WHERE trade_date = ? AND level IN ('CONCEPT', 'INDUSTRY') AND UPPER(symbol) IN ({ph})
                        """,
                        [str(sm_td), *clean_syms],
                    )
                )
            if km_td:
                m_rows.extend(
                    db.fetchall_dicts(
                        f"""
                        SELECT UPPER(symbol) AS sym, theme_code, theme_name
                        FROM theme_kpl_members
                        WHERE trade_date = ? AND UPPER(symbol) IN ({ph})
                        """,
                        [str(km_td), *clean_syms],
                    )
                )
            tf_rows = db.fetchall_dicts(
                "SELECT theme_code, theme_name, above_ma10, mf_net_yi FROM theme_daily_flow WHERE trade_date = ?",
                [str(tf_td)],
            )
            tf_map: dict[str, dict[str, Any]] = {}
            for r in tf_rows:
                tf_map[str(r["theme_code"])] = r
                nk = normalize_theme_key(str(r.get("theme_name") or ""))
                if nk:
                    tf_map.setdefault(f"NAME:{nk}", r)
            for mr in m_rows:
                sym = str(mr["sym"])
                tcode = str(mr["theme_code"])
                raw_code = tcode.removeprefix("KPL:").removeprefix("IND:")
                nk = normalize_theme_key(str(mr.get("theme_name") or ""))
                tf = tf_map.get(tcode) or tf_map.get(raw_code) or (tf_map.get(f"NAME:{nk}") if nk else None)
                if not tf:
                    continue
                abv = tf.get("above_ma10")
                net = observed(tf.get("mf_net_yi"))
                prev = theme_by_sym.get(sym)
                if prev is None or (net is not None and (prev[1] is None or net > prev[1])):
                    theme_by_sym[sym] = (abv, round(net,2) if net is not None else None)
    except Exception:
        pass
    return market_ok, theme_by_sym


def _calc_watch_days(added_at: Any, latest_td: str | None) -> int:
    try:
        if isinstance(added_at, datetime):
            start_d = added_at.date()
        elif isinstance(added_at, date):
            start_d = added_at
        elif isinstance(added_at, str) and len(added_at) >= 10:
            start_d = date.fromisoformat(added_at[:10])
        else:
            return 0
        if not latest_td:
            return 0
        end_d = date.fromisoformat(str(latest_td)[:10])
        if isinstance(added_at, datetime):
            added = added_at if added_at.tzinfo else added_at.replace(tzinfo=UTC)
            start_d = added.astimezone(sessions.CN).date()
        count = 0
        while end_d > start_d and count < 30 and end_d.year in sessions.CONFIRMED:
            if sessions.session_day(end_d):
                count += 1
            end_d -= timedelta(days=1)
        return count
    except Exception:
        return 0


def advance_user_research_pool_lifecycle(db: DuckDBClient, user_id: str) -> int:
    """Evaluate all active WATCHING/TRIGGERED/HOLDING research pool rows against latest V3 rules."""
    rows = db.fetchall_dicts(
        """
        SELECT pool_id, symbol, name, ai_grade, ai_summary_json, strike_low, stop_price,
               lifecycle_stage, entry_mode, entry_price, entry_date,
               tp1_price, trailing_stop, watch_days, exit_reason, added_at, stage_updated_at, analyzed_at
        FROM user_research_pool p
        WHERE user_id = ? AND NOT EXISTS (
          SELECT 1 FROM user_battle_plan_meta m WHERE m.user_id=p.user_id AND m.symbol=p.symbol
            AND m.plan_status IN ('AI_PENDING','AI_ARCHIVED')
        )
        """,
        [user_id],
    )
    if not rows:
        return 0

    syms = [str(r["symbol"]).upper() for r in rows]
    day,_ = completed.quote_source(db)
    if not day:
        return 0
    latest_td = day.isoformat()
    market_ok, theme_map = _load_v3_market_and_theme_ctx(db, syms, latest_td)
    from app.domains.market.radar_service import auction_map_for_day
    auc_map = auction_map_for_day(db, latest_td, syms)

    now = datetime.now(UTC).replace(tzinfo=None)
    updated = 0
    for r in rows:
        cur_stage = str(r.get("lifecycle_stage") or "WATCHING").upper()
        if (not r.get("strike_low") and cur_stage!="HOLDING") or r["ai_grade"] == "PENDING" or cur_stage in ("EXITED", "ELIMINATED"):
            continue
        sym = str(r["symbol"]).upper()
        summary = (
            json.loads(r["ai_summary_json"])
            if isinstance(r.get("ai_summary_json"), str)
            else (r.get("ai_summary_json") or {})
        )
        try:
            kdata = get_universal_kline(db, sym, period="day", range_key="3m")
            q = kdata["quote"]
            bars = kdata.get("bars") or []
        except Exception:
            continue
        if not bars or str(bars[-1]["iso"])[:10] != latest_td:
            continue
        last_b = bars[-1]
        prev_b = bars[-2] if len(bars) >= 2 else None
        bar_dict = {
            "open": safe_float(last_b.get("o"), q["price"]),
            "high": safe_float(last_b.get("h"), q["price"]),
            "low": safe_float(last_b.get("l"), q["price"]),
            "close": safe_float(last_b.get("c"), q["price"]),
            "pct_chg": safe_float(q.get("pctChg"), 0.0),
        }
        prev_dict = (
            {
                "open": safe_float(prev_b.get("o"), 0.0),
                "close": safe_float(prev_b.get("c"), 0.0),
            }
            if prev_b
            else None
        )

        entry_date_str = str(r["entry_date"])[:10] if r.get("entry_date") else ""
        last_bar_iso = str(last_b.get("iso") or "")[:10]
        holding = cur_stage == "HOLDING"
        if holding and (not entry_date_str or last_bar_iso<=entry_date_str or not observed(r.get("entry_price"),positive=True)):
            continue
        # Compare an intraday low only with lines already active before this bar.
        earlier_peak=0.0
        high_since=0.0
        if holding:
            earlier_peak=max([0.0]+[safe_float(b.get("h")) for b in bars
                       if entry_date_str<str(b.get("iso") or "")[:10]<last_bar_iso])
            if str(summary.get("peak_day") or "")<last_bar_iso:
                earlier_peak=max(earlier_peak,safe_float(summary.get("held_peak")))
            high_since=max(earlier_peak,bar_dict["high"],safe_float(summary.get("held_peak")))
            summary.update(held_peak=high_since,peak_day=last_bar_iso)

        start=summary.get("watch_started_on") or r.get("added_at")
        wdays = max(int(r.get("watch_days") or 0), _calc_watch_days(start, latest_td))
        auc = auc_map.get(sym) or {}
        th_abv, th_net = theme_map.get(sym, (None, None))
        ref_px = safe_float(summary.get("price"), bar_dict["close"])
        struct_low = safe_float(r.get("strike_low"), min(bar_dict["low"], safe_float(q.get("ma10"), bar_dict["close"]) * 0.985))

        ev = evaluate_v3_pool_state(
            current_stage=cur_stage,
            entry_mode=str(r.get("entry_mode") or "RIGHT_DIP"),
            entry_ref_price=ref_px,
            entry_price=r.get("entry_price"),
            watch_days=wdays,
            bar=bar_dict,
            prev_bar=prev_dict,
            ma5=safe_float(q.get("ma5")),
            ma10=safe_float(q.get("ma10")),
            ma20=safe_float(q.get("ma20")),
            vol_mult=observed(q.get("volMult"),positive=True),
            auc_pct=auc.get("aucPct"),
            auc_vol_ratio=auc.get("aucVolRatio"),
            market_above_ma10=market_ok,
            theme_above_ma10=th_abv,
            theme_mf_net_yi=th_net,
            high_since_entry=high_since,
            struct_low=struct_low,
            can_exit_today=holding,
            prior_high_since_entry=earlier_peak, prior_defense=safe_float(r.get("trailing_stop")) if holding else 0.0,
        )
        summary["v3_gate"] = ev["v3_gate"]
        summary["v3_action_hint"] = ev["action_hint"]
        summary["tp1_hit"] = ev["tp1_hit"]
        summary["hard_stop_price"] = ev["hard_stop_price"]

        db.execute(
            """
            UPDATE user_research_pool
            SET lifecycle_stage = ?, tp1_price = ?, trailing_stop = ?, watch_days = ?,
                exit_reason = ?, ai_summary_json = ?, stage_updated_at = ?
            WHERE pool_id = ? AND user_id = ?
                AND stage_updated_at IS NOT DISTINCT FROM ?
                AND analyzed_at IS NOT DISTINCT FROM ?
            """,
            [
                ev["lifecycle_stage"],
                ev["tp1_price"],
                ev["trailing_stop"],
                wdays,
                ev["exit_reason"] or str(r.get("exit_reason") or ""),
                json.dumps(summary, ensure_ascii=False),
                now,
                str(r["pool_id"]),
                user_id, r["stage_updated_at"], r["analyzed_at"],
            ],
        )
        updated += 1
    return updated


def transition_research_pool_item(
    db: DuckDBClient,
    user_id: str,
    pool_id: str,
    action: str,
    *,
    entry_price: float | None = None,
    entry_mode: str | None = None,
    exit_reason: str = "",
    mount_defense_alert: bool = False,
    role: str = "trader",
    expected: str | None = None,
) -> list[dict[str, Any]]:
    """Apply an explicit user-authorized lifecycle state transition on a research pool item."""
    from app.services.research_pool_service import list_research_pool

    act = action.strip().upper()
    if act == "CONFIRM_ENTRY" and (observed(entry_price, positive=True) or 0)<0.01:
        raise HTTPException(422, "请填写实际入场价")
    with get_user_quota_lock(user_id), db.oltp_transaction() as tx:
        lock_member(tx,user_id)
        row = current(tx,user_id,pool_id,expected)
        _apply(tx,user_id,pool_id,row,act,entry_price,entry_mode,exit_reason,mount_defense_alert,role)
    return list_research_pool(db, user_id)


def _apply(db: DuckDBClient,user_id:str,pool_id:str,row:dict[str,Any],act:str,
           entry_price:float|None,entry_mode:str|None,exit_reason:str,mount_defense_alert:bool,role:str) -> None:
    stage = row.get("lifecycle_stage") or "WATCHING"
    if ((act in ("CONFIRM_ENTRY","ELIMINATE") and stage not in ("WATCHING","TRIGGERED")) or
        (act=="MARK_EXITED" and stage!="HOLDING") or
        (act=="RESET_WATCH" and stage not in ("EXITED","ELIMINATED"))):
        raise HTTPException(409, "观察状态已变化，请核对当前阶段")
    now = datetime.now(UTC).replace(tzinfo=None)
    sym = str(row["symbol"]).upper()
    name = str(row["name"] or sym)
    summary = (
        json.loads(row["ai_summary_json"])
        if isinstance(row.get("ai_summary_json"), str)
        else (row.get("ai_summary_json") or {})
    )
    cur_mode = str(entry_mode or row.get("entry_mode") or "RIGHT_DIP").upper()
    if cur_mode not in ENTRY_MODE_LABELS_CN:
        cur_mode = "RIGHT_DIP"

    if act == "EVALUATE_V3":
        advance_user_research_pool_lifecycle(db, user_id)
    elif act == "SET_ENTRY_MODE":
        ep = safe_float(row.get("entry_price") or summary.get("price"))
        if ep <= 0 or row.get("ai_grade")=="PENDING":
            raise HTTPException(status_code=422, detail="行情不足，请先更新研选池")
        defense = compute_v3_defense_levels(
            entry_price=ep,
            struct_low=safe_float(row.get("strike_low"), ep * 0.96),
            entry_mode=cur_mode,
            ma5=safe_float(summary.get("ma5"), ep),
            ma10=safe_float(summary.get("ma10"), ep),
        )
        db.execute(
            """
            UPDATE user_research_pool
            SET entry_mode = ?, tp1_price = ?, trailing_stop = ?, stage_updated_at = ?
            WHERE pool_id = ? AND user_id = ?
            """,
            [cur_mode, defense["tp1_price"], defense["trailing_stop"], now, pool_id, user_id],
        )
    elif act == "CONFIRM_ENTRY":
        ep = safe_float(entry_price, 0.0)
        if ep <= 0:
            raise HTTPException(status_code=422, detail="请填写实际入场价")
        defense = compute_v3_defense_levels(
            entry_price=ep,
            struct_low=safe_float(row.get("strike_low"), ep * 0.96),
            entry_mode=cur_mode,
            ma5=safe_float(summary.get("ma5"), ep),
            ma10=safe_float(summary.get("ma10"), ep),
        )
        for key in ("held_peak","peak_day","v3_gate","tp1_hit"):
            summary.pop(key,None)
        summary["v3_action_hint"] = defense["defense_note"]
        summary["hard_stop_price"] = defense["hard_stop_price"]
        db.execute(
            """
            UPDATE user_research_pool
            SET lifecycle_stage = 'HOLDING', entry_mode = ?, entry_price = ?, entry_date = ?,
                tp1_price = ?, trailing_stop = ?, exit_reason = '',
                ai_summary_json = ?, stage_updated_at = ?
            WHERE pool_id = ? AND user_id = ?
            """,
            [
                cur_mode,
                round(ep, 2),
                sessions.now_cn().date(),
                defense["tp1_price"],
                defense["trailing_stop"],
                json.dumps(summary, ensure_ascii=False),
                now,
                pool_id,
                user_id,
            ],
        )
        db.execute(
            "UPDATE user_battle_plan_meta SET plan_status = 'EXECUTED', updated_at = ? WHERE user_id = ? AND UPPER(symbol) = ?",
            [now, user_id, sym],
        )
        if mount_defense_alert:
            if not observed(defense["trailing_stop"],positive=True):
                raise HTTPException(422,"没有可用的防守价，请核对入场价")
            if not active_plain_id(db, user_id, role, sym, "STOP_LOSS", defense["trailing_stop"]):
                create_user_monitor_rule(
                    db=db,
                    user_id=user_id,
                    symbol=sym,
                    name=name,
                    rule_type="STOP_LOSS",
                    threshold=defense["trailing_stop"],
                    note=f"分批止盈结构防守线（第一目标 {defense['tp1_price']:.2f}）",
                    role=role, in_transaction=True,
                )
    elif act == "MARK_EXITED":
        reason = exit_reason.strip()[:120] or "手动标记止盈/止损了结"
        db.execute(
            """
            UPDATE user_research_pool
            SET lifecycle_stage = 'EXITED', exit_reason = ?, stage_updated_at = ?
            WHERE pool_id = ? AND user_id = ?
            """,
            [reason, now, pool_id, user_id],
        )
    elif act == "ELIMINATE":
        reason = exit_reason.strip()[:120] or "未满足买点纪律，手动观察淘汰"
        db.execute(
            """
            UPDATE user_research_pool
            SET lifecycle_stage = 'ELIMINATED', exit_reason = ?, stage_updated_at = ?
            WHERE pool_id = ? AND user_id = ?
            """,
            [reason, now, pool_id, user_id],
        )
    elif act == "RESET_WATCH":
        restart(db,user_id,row,summary,cur_mode,now)
    else:
        raise HTTPException(status_code=400, detail="不支持这项观察操作")

    write_audit_log(
        db,
        category="user_action",
        action="research_pool_lifecycle",
        actor_user_id=user_id,
        resource_type="research_pool",
        resource_id=pool_id,
        detail={
            "symbol": sym,
            "op": act,
            "entry_mode": cur_mode,
            "entry_price": entry_price,
            "exit_reason": exit_reason[:120],
        },
    )


__all__ = [
    "ENTRY_MODE_LABELS_CN",
    "LIFECYCLE_LABELS_CN",
    "advance_user_research_pool_lifecycle",
    "transition_research_pool_item",
]
