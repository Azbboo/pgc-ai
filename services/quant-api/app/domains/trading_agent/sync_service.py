"""S-Grade Silent Auto-Sync Engine, Rolling Hygiene & User Trading Profile Store (ADR-004 + ADR-005).

Hard governance invariants:
1. Daily cap of 3~5 S-grade picks (configurable via platform_settings `intel_agent_policy`).
2. Exempt from user's manual research-pool monthly quota & watchlist asset cap (`origin_type='AGENT_AUTO'`).
3. Anti-clobber #1: NEVER overwrite a user's existing manual watchlist group name.
4. Anti-clobber #2: NEVER overwrite an existing manual/READY/EXECUTED research pool entry.
5. Anti-clobber #3: NEVER overwrite locked user slots in `user_risk_book`.
6. Rolling lifecycle: stale unconfirmed `AI_PENDING` research-pool items archive to `AI_ARCHIVED` on next day;
   `「AI精选」` auto-added watchlist rows expire after `watchlist_retention_days` (default 3 trading days).
7. Multi-tenant strict isolation: NEVER writes to anonymous sessions or shared demo accounts.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import HTTPException

from app.domains.admin.settings_store import KEY_AGENT_POLICY, get_setting
from app.domains.market import sessions
from app.domains.market.pulse_fields import observed
from app.domains.trading_agent.pick_ranking import best_picks
from app.domains.trading_agent.profile_service import get_trading_profile, lock_member
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

DEFAULT_AI_WATCHLIST_GROUP = "AI精选"
DEFAULT_AI_SOURCE_TAG = "AI精选自动"


def _cleanup_expired_auto_items(
    db: DuckDBClient,
    user_id: str,
    current_trade_date: date,
    retention_days: int = 3,
    *,
    watchlist: bool = True,
    research_pool: bool = True,
) -> dict[str, int]:
    """Archive stale unconfirmed AI_PENDING research pool entries & roll old AI watchlist entries."""
    now = datetime.now(UTC).replace(tzinfo=None)
    # 1. Next-day auto-archive stale unconfirmed AI_PENDING items (NEVER touch CONFIRMED/READY/EXECUTED)
    stale_rp = db.fetchall_dicts(
        """
        SELECT symbol FROM user_battle_plan_meta
        WHERE user_id = ? AND origin_type = 'AGENT_AUTO' AND plan_status = 'AI_PENDING'
          AND added_trade_date IS NOT NULL AND added_trade_date < ?
        """,
        [user_id, current_trade_date],
    )
    if not research_pool:
        stale_rp = []
    if stale_rp:
        db.execute(
            """
            UPDATE user_battle_plan_meta
            SET plan_status = 'AI_ARCHIVED', updated_at = ?
            WHERE user_id = ? AND origin_type = 'AGENT_AUTO' AND plan_status = 'AI_PENDING'
              AND added_trade_date IS NOT NULL AND added_trade_date < ?
            """,
            [now, user_id, current_trade_date],
        )
        db.execute(
            """
            UPDATE user_agent_sync_log
            SET status = 'ARCHIVED', updated_at = ?
            WHERE user_id = ? AND target_module = 'RESEARCH_POOL' AND status = 'ACTIVE'
              AND trade_date < ?
            """,
            [now, user_id, current_trade_date],
        )

    if not watchlist:
        return {"archived_research_pool": len(stale_rp), "expired_watchlist": 0}
    # Keep the chosen number of exchange sessions, including the current session.
    boundary = current_trade_date.isoformat()
    for _ in range(max(0, retention_days - 1)):
        previous = sessions.prior_session(boundary)
        if not previous:
            return {"archived_research_pool": len(stale_rp), "expired_watchlist": 0}
        boundary = previous
    cutoff_date = date.fromisoformat(boundary)
    stale_wl = db.fetchall_dicts(
        """
        SELECT symbol FROM user_watchlists
        WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'
          AND origin_type = 'AGENT_AUTO' AND group_name = ?
          AND added_trade_date IS NOT NULL AND added_trade_date < ?
        """,
        [user_id, DEFAULT_AI_WATCHLIST_GROUP, cutoff_date],
    )
    if stale_wl:
        db.execute(
            """
            DELETE FROM user_watchlists
            WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'
              AND origin_type = 'AGENT_AUTO' AND group_name = ?
              AND added_trade_date IS NOT NULL AND added_trade_date < ?
            """,
            [user_id, DEFAULT_AI_WATCHLIST_GROUP, cutoff_date],
        )
        db.execute(
            """
            UPDATE user_agent_sync_log
            SET status = 'ARCHIVED', updated_at = ?
            WHERE user_id = ? AND target_module = 'WATCHLIST' AND status = 'ACTIVE'
              AND trade_date < ?
            """,
            [now, user_id, cutoff_date],
        )

    return {"archived_research_pool": len(stale_rp), "expired_watchlist": len(stale_wl)}


def sync_s_grade_picks_for_user(
    db: DuckDBClient,
    *,
    user_id: str,
    run_id: str,
    trade_date: str,
    max_daily_override: int | None = None,
) -> dict[str, Any]:
    """Idempotently auto-sync today's S-grade picks to one authenticated user with anti-clobber guards."""
    uid = (user_id or "").strip()
    try:
        day = date.fromisoformat(trade_date)
    except ValueError:
        return {"skipped": True, "reason": "invalid_day"}
    if day > sessions.closed_through(sessions.now_cn()) or not sessions.session_day(day):
        return {"skipped": True, "reason": "unclosed_day"}
    with db.oltp_transaction() as tx:
        try:
            lock_member(tx, uid)
        except HTTPException:
            return {"skipped": True, "reason": "inactive_or_demo"}
        profile = get_trading_profile(tx, uid)
        if not profile.get("auto_sync_enabled") or not profile.get("authorized_at"):
            return {"skipped": True, "reason": "user_paused"}
        if (profile.get("last_synced_trade_date") or "") >= trade_date:
            return {"skipped": True, "reason": "already_synced"}
        granted = datetime.fromisoformat(profile["authorized_at"]).replace(tzinfo=None)
        run = tx.fetchone_dict(
            """SELECT run_id FROM agent_runs WHERE run_id=? AND trade_date=? AND market='CN_A'
               AND owner_user_id='' AND status='COMPLETED' AND run_kind='SCHEDULED_POSTMARKET'
               AND finished_at>=? AND finished_at<=?""",
            [run_id, day, granted, datetime.now(UTC).replace(tzinfo=None)],
        )
        if not run:
            return {"skipped": True, "reason": "not_authorized_run"}
        policy = get_setting(tx, KEY_AGENT_POLICY, {}) or {}
        limit = int(policy.get("max_daily_auto_picks", 5))
        if max_daily_override is not None:
            limit = min(max_daily_override, limit)
        return _sync(tx, uid, profile, run_id, day, max(0, min(10, limit)))


def _sync(db: DuckDBClient, uid: str, profile: dict, run_id: str, td_obj: date, daily_cap: int) -> dict:
    cleanup_stats = _cleanup_expired_auto_items(
        db,
        uid,
        td_obj,
        retention_days=int(profile.get("watchlist_retention_days") or 3),
        watchlist=bool(profile.get("sync_watchlist")),
        research_pool=bool(profile.get("sync_research_pool")),
    )

    picks = db.fetchall_dicts(
        """
        SELECT * FROM intel_agent_picks
        WHERE run_id = ? AND trade_date = ? AND market='CN_A' AND grade = 'S' AND auto_sync_eligible = TRUE
        ORDER BY composite_score DESC, pick_id ASC
        """,
        [run_id, td_obj],
    )

    now = datetime.now(UTC).replace(tzinfo=None)
    wl_added = 0
    rp_added = 0
    rev_added = 0

    for p in best_picks(picks)[:daily_cap]:
        sym = str(p["symbol"]).upper()
        pick_id = str(p["pick_id"])

        # Check dismissed flags so we never push back a symbol the user explicitly dismissed today
        dismissed_rows = db.fetchall_dicts(
            """
            SELECT target_module FROM user_agent_sync_log
            WHERE user_id = ? AND trade_date = ? AND UPPER(symbol) = ? AND status = 'DISMISSED'
            """,
            [uid, td_obj, sym],
        )
        dismissed_mods = {str(r["target_module"]) for r in dismissed_rows}

        # 1. Watchlist「AI精选」— ANTI-CLOBBER: never overwrite user's existing manual group!
        if profile.get("sync_watchlist") and "WATCHLIST" not in dismissed_mods:
            existing_wl = db.fetchone_dict(
                "SELECT group_name, origin_type FROM user_watchlists WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' AND UPPER(symbol) = ?",
                [uid, sym],
            )
            if existing_wl is None:
                db.execute(
                    """
                    INSERT OR IGNORE INTO user_watchlists (
                        user_id, market, asset_class, symbol, group_name, sort_order,
                        origin_type, agent_pick_id, added_trade_date, created_at
                    ) VALUES (?, 'CN_A', 'EQUITY', ?, ?, 0, 'AGENT_AUTO', ?, ?, ?)
                    """,
                    [uid, sym, DEFAULT_AI_WATCHLIST_GROUP, pick_id, td_obj, now],
                )
                wl_added += 1
            elif (
                str(existing_wl.get("origin_type") or "MANUAL") == "AGENT_AUTO"
                and str(existing_wl.get("group_name") or "") == DEFAULT_AI_WATCHLIST_GROUP
            ):
                # Refresh retention date if still auto-owned
                db.execute(
                    """
                    UPDATE user_watchlists SET added_trade_date = ?, agent_pick_id = ?
                    WHERE user_id = ? AND market='CN_A' AND UPPER(symbol) = ?
                      AND origin_type='AGENT_AUTO' AND group_name=?
                    """,
                    [td_obj, pick_id, uid, sym, DEFAULT_AI_WATCHLIST_GROUP],
                )
            if not existing_wl or existing_wl.get("origin_type") == "AGENT_AUTO":
                _upsert_sync_log(db, uid, td_obj, run_id, pick_id, sym, "WATCHLIST", "ACTIVE", now)

        # 2. Research Pool「AI待审」— quota-exempt & anti-clobber on existing manual entries
        if profile.get("sync_research_pool") and "RESEARCH_POOL" not in dismissed_mods:
            if _pending(db, uid, p, td_obj, now):
                rp_added += 1
                _upsert_sync_log(db, uid, td_obj, run_id, pick_id, sym, "RESEARCH_POOL", "ACTIVE", now)

        # 3. Review Plan「明日AI备选」— recorded via sync log without clobbering locked `user_risk_book` slots
        if profile.get("sync_review_plan") and "REVIEW_PLAN" not in dismissed_mods:
            _upsert_sync_log(db, uid, td_obj, run_id, pick_id, sym, "REVIEW_PLAN", "ACTIVE", now)
            rev_added += 1

    db.execute(
        """
        UPDATE user_trading_profiles
        SET last_synced_run_id = ?, last_synced_trade_date = ?, updated_at = ?
        WHERE user_id = ?
        """,
        [run_id, td_obj, now, uid],
    )

    return {
        "skipped": False,
        "run_id": run_id,
        "trade_date": td_obj.isoformat(),
        "s_picks_seen": len(picks),
        "watchlist_added": wl_added,
        "research_pool_synced": rp_added,
        "review_picks_synced": rev_added,
        **cleanup_stats,
    }


def _upsert_sync_log(
    db: DuckDBClient,
    user_id: str,
    trade_date: date,
    run_id: str,
    pick_id: str,
    symbol: str,
    target_module: str,
    status: str,
    now: datetime,
) -> None:
    existing = db.fetchone_dict(
        """
        SELECT sync_id, status FROM user_agent_sync_log
        WHERE user_id = ? AND trade_date = ? AND UPPER(symbol) = ? AND target_module = ?
        """,
        [user_id, trade_date, symbol.upper(), target_module],
    )
    if existing:
        if str(existing.get("status")) in ("DISMISSED", "CONFIRMED"):
            return
        db.execute(
            "UPDATE user_agent_sync_log SET run_id = ?, pick_id = ?, status = ?, updated_at = ? WHERE sync_id = ?",
            [run_id, pick_id, status, now, existing["sync_id"]],
        )
        return
    db.execute(
        """
        INSERT INTO user_agent_sync_log (
            sync_id, user_id, trade_date, run_id, pick_id, symbol, target_module, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            f"syn_{uuid.uuid4().hex[:12]}",
            user_id,
            trade_date,
            run_id,
            pick_id,
            symbol.upper(),
            target_module,
            status,
            now,
            now,
        ],
    )


def sync_active_users_after_postmarket(
    db: DuckDBClient,
    *,
    run_id: str,
    trade_date: str,
    active_days: int = 14,
) -> dict[str, Any]:
    """Batch-sync recently active authenticated users after 17:30 postmarket run."""
    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=active_days)
    users = db.fetchall_dicts(
        """
        SELECT u.user_id FROM users u
        JOIN user_trading_profiles p ON p.user_id=u.user_id
        WHERE u.status='active' AND p.auto_sync_enabled AND (u.last_active_at IS NULL OR u.last_active_at >= ?)
          AND EXISTS (SELECT 1 FROM user_advisor_profile_versions v WHERE v.user_id=u.user_id)
          AND (p.last_synced_trade_date IS NULL OR p.last_synced_trade_date < ?)
        ORDER BY u.user_id
        """,
        [cutoff, trade_date],
    )
    synced = failed = 0
    for u in users:
        # Each member has an independent transaction. A failed member remains
        # eligible for retry, without stopping delivery to the rest of the batch.
        try:
            res = sync_s_grade_picks_for_user(
                db,
                user_id=str(u["user_id"]),
                run_id=run_id,
                trade_date=trade_date,
            )
        except Exception:
            failed += 1
            continue
        if not res.get("skipped"):
            synced += 1
    return {"active_users_checked": len(users), "users_synced": synced, "users_failed": failed}


def _pending(db: DuckDBClient, uid: str, pick: dict, day: date, now: datetime) -> bool:
    """Populate the review queue only. A member's active plans and their terms stay unchanged."""
    sym = str(pick["symbol"]).upper()
    lock = " FOR UPDATE" if hasattr(db, "oltp") else ""
    meta = db.fetchone_dict(
        "SELECT plan_status,origin_type FROM user_battle_plan_meta WHERE user_id=? AND symbol=?" + lock,
        [uid, sym],
    )
    if meta and (
        meta["origin_type"] != "AGENT_AUTO" or meta["plan_status"] not in ("AI_ARCHIVED", "AI_PENDING")
    ):
        return False
    previous = db.fetchall_dicts(
        """SELECT pool_id,source_tag,lifecycle_stage,entry_price FROM user_research_pool
           WHERE user_id=? AND UPPER(symbol)=?"""
        + lock,
        [uid, sym],
    )
    if previous and (
        not meta
        or len(previous) > 1
        or previous[0]["source_tag"] != DEFAULT_AI_SOURCE_TAG
        or previous[0]["entry_price"] is not None
        or previous[0]["lifecycle_stage"] != "WATCHING"
    ):
        return False

    def points(field: str) -> list[str]:
        try:
            value = json.loads(pick.get(field) or "[]")
        except (ValueError, TypeError):
            return []
        return [x[:500] for x in value[:10] if isinstance(x, str)] if isinstance(value, list) else []

    try:
        raw = json.loads(pick.get("quant_facts_json") or "{}")
    except (ValueError, TypeError):
        raw = {}
    facts = raw if isinstance(raw, dict) else {}
    summary = {
        "trade_date": day.isoformat(),
        "price": observed(facts.get("price"), positive=True),
        "pct_chg": observed(facts.get("pct_chg")),
        "industry": str(pick.get("industry") or ""),
        "grade_label": "重点",
        "score": observed(pick.get("composite_score")),
        "sector_zt_count": observed(facts.get("sec_zt")),
        "key_points": [],
        "action_rule": "核对入选依据和防守条件，保存观察后可单独设置提醒。",
        **{key: observed(facts.get(key), positive=True) for key in ("ma5", "ma10", "peak_chip", "vol_mult")},
        "why_watch": str(pick.get("conviction_summary") or ""),
        "bull_points": points("bull_points_json"),
        "risk_counterpoints": points("risk_counterpoints_json"),
        "atlas_track_key": str(pick.get("atlas_track_key") or ""),
        "agent_pick_id": pick["pick_id"],
        "agent_run_id": pick["run_id"],
    }
    levels = [safe_float(pick.get(k), 0) for k in ("strike_low", "strike_high", "stop_price", "target_price")]
    low, high, stop, target = levels
    if not (0 < stop < low <= high < target):
        return False
    average = (low + high) / 2
    ratio = round((target - average) / (average - stop), 2)
    pool_id = previous[0]["pool_id"] if previous else f"rp_{uuid.uuid4().hex[:12]}"
    db.execute(
        """INSERT OR REPLACE INTO user_research_pool (
             pool_id,user_id,symbol,name,source_tag,ai_grade,pattern_label,ai_summary_json,
             strike_low,strike_high,stop_price,target_price,rr_ratio,added_at,analyzed_at
           ) VALUES (?,?,?,?,?,'S','待核对的候选股',?,?,?,?,?,?,?,?)""",
        [
            pool_id,
            uid,
            sym,
            pick.get("name") or sym,
            DEFAULT_AI_SOURCE_TAG,
            json.dumps(summary, ensure_ascii=False),
            *levels,
            ratio,
            now,
            now,
        ],
    )
    db.execute(
        """INSERT OR REPLACE INTO user_battle_plan_meta (
             user_id,symbol,plan_status,planned_pct,source_strategy,added_trade_date,alerts_mounted,
             origin_type,agent_run_id,agent_pick_id,updated_at
           ) VALUES (?,?,'AI_PENDING',0,?,?,FALSE,'AGENT_AUTO',?,?,?)""",
        [uid, sym, DEFAULT_AI_SOURCE_TAG, day, pick["run_id"], pick["pick_id"], now],
    )
    return True
