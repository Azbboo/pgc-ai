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

from app.domains.admin.settings_store import KEY_AGENT_POLICY, get_setting
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

DEFAULT_AI_WATCHLIST_GROUP = "AI精选"
DEFAULT_AI_SOURCE_TAG = "AI精选自动"


def get_or_create_trading_profile(db: DuckDBClient, user_id: str) -> dict[str, Any]:
    uid = (user_id or "").strip()
    default_profile = {
        "user_id": uid,
        "capital_tier": "MID",
        "primary_style": "emotion_cycle",
        "preferred_style": "short_mainline",
        "max_single_pos_pct": 25.0,
        "max_drawdown_alert_pct": 10.0,
        "enable_intraday_sentinel": True,
        "enable_auction_check": True,
        "auto_sync_enabled": True,
        "sync_watchlist": True,
        "sync_research_pool": True,
        "sync_review_plan": True,
        "watchlist_retention_days": 3,
        "last_synced_run_id": "",
        "last_synced_trade_date": None,
    }
    if not uid:
        return default_profile

    row = db.fetchone_dict("SELECT * FROM user_trading_profiles WHERE user_id = ?", [uid])
    if row:
        return {
            **default_profile,
            **{k: v for k, v in row.items() if v is not None},
            "last_synced_trade_date": str(row["last_synced_trade_date"]) if row.get("last_synced_trade_date") else None,
        }

    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT OR IGNORE INTO user_trading_profiles (
            user_id, capital_tier, primary_style, preferred_style,
            max_single_pos_pct, max_drawdown_alert_pct,
            enable_intraday_sentinel, enable_auction_check,
            auto_sync_enabled, sync_watchlist, sync_research_pool, sync_review_plan,
            watchlist_retention_days, last_synced_run_id, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [uid, "MID", "emotion_cycle", "short_mainline", 25.0, 10.0, True, True, True, True, True, True, 3, "", now],
    )
    return default_profile


def update_trading_profile(db: DuckDBClient, user_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    cur = get_or_create_trading_profile(db, user_id)
    allowed = {
        "capital_tier",
        "primary_style",
        "preferred_style",
        "max_single_pos_pct",
        "max_drawdown_alert_pct",
        "enable_intraday_sentinel",
        "enable_auction_check",
        "auto_sync_enabled",
        "sync_watchlist",
        "sync_research_pool",
        "sync_review_plan",
        "watchlist_retention_days",
    }
    for k, v in updates.items():
        if k in allowed and v is not None:
            cur[k] = v

    now = datetime.now(UTC).replace(tzinfo=None)
    last_td = date.fromisoformat(str(cur["last_synced_trade_date"])[:10]) if cur.get("last_synced_trade_date") else None
    db.execute(
        """
        INSERT OR REPLACE INTO user_trading_profiles (
            user_id, capital_tier, primary_style, preferred_style,
            max_single_pos_pct, max_drawdown_alert_pct,
            enable_intraday_sentinel, enable_auction_check,
            auto_sync_enabled, sync_watchlist, sync_research_pool, sync_review_plan,
            watchlist_retention_days, last_synced_run_id, last_synced_trade_date, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            user_id,
            str(cur["capital_tier"]),
            str(cur["primary_style"]),
            str(cur["preferred_style"]),
            float(cur["max_single_pos_pct"]),
            float(cur["max_drawdown_alert_pct"]),
            bool(cur["enable_intraday_sentinel"]),
            bool(cur["enable_auction_check"]),
            bool(cur["auto_sync_enabled"]),
            bool(cur["sync_watchlist"]),
            bool(cur["sync_research_pool"]),
            bool(cur["sync_review_plan"]),
            max(1, min(7, int(cur["watchlist_retention_days"]))),
            str(cur.get("last_synced_run_id") or ""),
            last_td,
            now,
        ],
    )
    return get_or_create_trading_profile(db, user_id)


def _is_shared_demo_account(db: DuckDBClient, user_id: str) -> bool:
    if not user_id.strip():
        return True
    row = db.fetchone_dict("SELECT username FROM users WHERE user_id = ?", [user_id])
    if not row:
        return False
    return str(row.get("username") or "").strip().lower() in ("demo", "guest", "anonymous")


def _cleanup_expired_auto_items(
    db: DuckDBClient,
    user_id: str,
    current_trade_date: date,
    retention_days: int = 3,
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

    # 2. Rolling cleanup of auto-added「AI精选」watchlist entries older than retention_days (approx calendar buffer)
    cutoff_date = current_trade_date - timedelta(days=max(1, int(retention_days)) + 1)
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
    if not uid or _is_shared_demo_account(db, uid):
        return {"skipped": True, "reason": "unauthenticated_or_demo"}

    profile = get_or_create_trading_profile(db, uid)
    if not profile.get("auto_sync_enabled", True):
        return {"skipped": True, "reason": "user_paused"}

    policy = get_setting(db, KEY_AGENT_POLICY, {}) or {}
    daily_cap = max(1, min(10, int(max_daily_override or policy.get("max_daily_auto_picks") or 5)))

    try:
        td_obj = date.fromisoformat(str(trade_date)[:10])
    except ValueError:
        td_obj = datetime.now(UTC).date()

    cleanup_stats = _cleanup_expired_auto_items(
        db,
        uid,
        td_obj,
        retention_days=int(profile.get("watchlist_retention_days") or 3),
    )

    picks = db.fetchall_dicts(
        """
        SELECT * FROM intel_agent_picks
        WHERE run_id = ? AND grade = 'S' AND auto_sync_eligible = TRUE
        ORDER BY composite_score DESC
        LIMIT ?
        """,
        [run_id, daily_cap],
    )

    now = datetime.now(UTC).replace(tzinfo=None)
    wl_added = 0
    rp_added = 0
    rev_added = 0

    for p in picks:
        sym = str(p["symbol"]).upper()
        name = str(p.get("name") or sym)
        pick_id = str(p["pick_id"])
        strike_low = safe_float(p.get("strike_low"), 0.0)
        strike_high = safe_float(p.get("strike_high"), 0.0)
        stop_price = safe_float(p.get("stop_price"), 0.0)
        target_price = safe_float(p.get("target_price"), 0.0)
        rr_ratio = safe_float(p.get("rr_ratio"), 2.0)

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
        if profile.get("sync_watchlist", True) and "WATCHLIST" not in dismissed_mods:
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
            elif str(existing_wl.get("origin_type") or "MANUAL") == "AGENT_AUTO" and str(existing_wl.get("group_name") or "") == DEFAULT_AI_WATCHLIST_GROUP:
                # Refresh retention date if still auto-owned
                db.execute(
                    """
                    UPDATE user_watchlists SET added_trade_date = ?, agent_pick_id = ?
                    WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' AND UPPER(symbol) = ?
                    """,
                    [td_obj, pick_id, uid, sym],
                )
            _upsert_sync_log(db, uid, td_obj, run_id, pick_id, sym, "WATCHLIST", "ACTIVE", now)

        # 2. Research Pool「AI待审」— quota-exempt & anti-clobber on existing manual entries
        if profile.get("sync_research_pool", True) and "RESEARCH_POOL" not in dismissed_mods:
            existing_meta = db.fetchone_dict(
                "SELECT plan_status, origin_type FROM user_battle_plan_meta WHERE user_id = ? AND UPPER(symbol) = ?",
                [uid, sym],
            )
            if existing_meta is None or str(existing_meta.get("origin_type") or "MANUAL") == "AGENT_AUTO":
                existing_rp = db.fetchone_dict(
                    "SELECT pool_id FROM user_research_pool WHERE user_id = ? AND UPPER(symbol) = ?",
                    [uid, sym],
                )
                pool_id = str(existing_rp["pool_id"]) if existing_rp else f"rp_{uuid.uuid4().hex[:12]}"
                ai_summary = {
                    "why_watch": str(p.get("conviction_summary") or ""),
                    "bull_points": json.loads(p.get("bull_points_json") or "[]"),
                    "risk_counterpoints": json.loads(p.get("risk_counterpoints_json") or "[]"),
                    "atlas_track_key": str(p.get("atlas_track_key") or ""),
                    "agent_pick_id": pick_id,
                    "agent_run_id": run_id,
                }
                db.execute(
                    """
                    INSERT OR REPLACE INTO user_research_pool (
                        pool_id, user_id, symbol, name, source_tag, ai_grade, pattern_label,
                        ai_summary_json, strike_low, strike_high, stop_price, target_price,
                        rr_ratio, added_at, analyzed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        pool_id,
                        uid,
                        sym,
                        name,
                        DEFAULT_AI_SOURCE_TAG,
                        "S",
                        f"情报研判·{p.get('style_mode', 'short_mainline')}",
                        json.dumps(ai_summary, ensure_ascii=False),
                        strike_low,
                        strike_high,
                        stop_price,
                        target_price,
                        rr_ratio,
                        now,
                        now,
                    ],
                )
                next_status = (
                    str(existing_meta["plan_status"])
                    if existing_meta and str(existing_meta.get("plan_status")) in ("READY", "EXECUTED")
                    else "AI_PENDING"
                )
                db.execute(
                    """
                    INSERT OR REPLACE INTO user_battle_plan_meta (
                        user_id, symbol, plan_status, planned_pct, source_strategy,
                        added_trade_date, alerts_mounted, origin_type, agent_run_id, agent_pick_id, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, FALSE, 'AGENT_AUTO', ?, ?, ?)
                    """,
                    [uid, sym, next_status, 15, DEFAULT_AI_SOURCE_TAG, td_obj, run_id, pick_id, now],
                )
                rp_added += 1
                _upsert_sync_log(db, uid, td_obj, run_id, pick_id, sym, "RESEARCH_POOL", "ACTIVE", now)

        # 3. Review Plan「明日AI备选」— recorded via sync log without clobbering locked `user_risk_book` slots
        if profile.get("sync_review_plan", True) and "REVIEW_PLAN" not in dismissed_mods:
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
        [f"syn_{uuid.uuid4().hex[:12]}", user_id, trade_date, run_id, pick_id, symbol.upper(), target_module, status, now, now],
    )


def lazy_sync_user_if_stale(db: DuckDBClient, user_id: str) -> dict[str, Any]:
    """On-demand idempotent catch-up sync when an authenticated user opens terminal views."""
    uid = (user_id or "").strip()
    if not uid or _is_shared_demo_account(db, uid):
        return {"skipped": True}

    latest_run = db.fetchone_dict(
        """
        SELECT run_id, trade_date FROM agent_runs
        WHERE owner_user_id = '' AND status = 'COMPLETED'
          AND run_kind IN ('SCHEDULED_POSTMARKET', 'SCHEDULED_PREMARKET')
        ORDER BY trade_date DESC, finished_at DESC
        LIMIT 1
        """
    )
    if not latest_run:
        return {"skipped": True, "reason": "no_scheduled_run"}

    profile = get_or_create_trading_profile(db, uid)
    if not profile.get("auto_sync_enabled", True):
        return {"skipped": True, "reason": "user_paused"}
    if str(profile.get("last_synced_run_id") or "") == str(latest_run["run_id"]):
        return {"skipped": True, "reason": "already_synced"}

    return sync_s_grade_picks_for_user(
        db,
        user_id=uid,
        run_id=str(latest_run["run_id"]),
        trade_date=str(latest_run["trade_date"]),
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
        SELECT user_id, username FROM users
        WHERE COALESCE(status, 'active') = 'active'
          AND LOWER(COALESCE(username, '')) NOT IN ('demo', 'guest', 'anonymous')
          AND (last_active_at IS NULL OR last_active_at >= ?)
        LIMIT 200
        """,
        [cutoff],
    )
    synced = 0
    for u in users:
        res = sync_s_grade_picks_for_user(
            db,
            user_id=str(u["user_id"]),
            run_id=run_id,
            trade_date=trade_date,
        )
        if not res.get("skipped"):
            synced += 1
    return {"active_users_checked": len(users), "users_synced": synced}
