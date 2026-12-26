"""PGC-AI v7.0 Strategy Arena Persistence, Multi-Horizon Verification, Self-Evolving Agent & 15:25 Scheduler Service."""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.domains.strategy import activation, outcome_store
from app.domains.strategy.compact_rows import release_os_memory
from app.domains.strategy.history_loader import _load_market_history_bundle_unlocked
from app.domains.strategy.score_inputs import daily_batches, score_history
from app.domains.strategy.version_params import version_exit, version_params
from app.engines.strategy_arena import (
    AUCTION_STRATEGY_IDS,
    LIVE_STRATEGY_CATALOG,
    get_strategy_track,
    resolve_canonical_entry_price,
)
from app.engines.strategy_arena.evolution import SCAN_HISTORY_DAYS
from app.engines.strategy_arena.exit_risk import risk_inputs
from app.engines.strategy_arena.outcomes import entry_day, execution_mode
from app.engines.strategy_arena.registry import ranked_scan
from app.engines.strategy_arena.upgrades import LEGACY_V2_PARAMS
from app.engines.strategy_arena_engine import (
    BUILTIN_UPGRADES,
    MarketHistoryBundle,
    compute_pick_outcome,
    evaluate_strategy_on_date,
    simulate_dual_track_metrics,
)
from app.services.market_data_service import ensure_starter_directory
from app.services.screener_service import ensure_offline_screener_baseline
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

logger = logging.getLogger("pgc_ai.strategy_evolution")

_evo_lock = threading.Lock()
_bundle_load_lock = threading.Lock()
_last_bundle_cache: tuple[float, tuple[Any, ...], MarketHistoryBundle] | None = None


def clear_bundle_cache() -> None:
    """Clear the cached MarketHistoryBundle across repository & verification services."""
    global _last_bundle_cache
    with _bundle_load_lock:
        _last_bundle_cache = None


def _parse_json(raw: Any, default: Any) -> Any:
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except Exception:
        return default


def ensure_default_strategy_versions(db: DuckDBClient) -> list[dict[str, Any]]:
    """Seed and promote a built-in version at most once, preserving manual rollbacks."""
    if getattr(db, "read_only", False):
        return list_strategy_versions(db)

    from app.infra.oltp_store import PostgresOLTPStore

    with db.oltp_transaction() as tx:
        # A row lock alone cannot cover a new strategy or an activation inserting a new row.
        store = getattr(tx, "oltp", tx)
        if isinstance(store, PostgresOLTPStore):
            store.execute("LOCK TABLE strategy_versions IN SHARE ROW EXCLUSIVE MODE")
        _seed_strategy_versions(tx)
    return list_strategy_versions(db)


def _seed_strategy_versions(db: DuckDBClient) -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    v1_ts = now - timedelta(seconds=1)
    existing_rows = db.fetchall_dicts(
        "SELECT version_id, strategy_id, status FROM strategy_versions"
    )
    by_sid: dict[str, list[dict[str, str]]] = {}
    existing_vids: set[str] = set()
    for r in existing_rows:
        vid = str(r["version_id"])
        sid = str(r["strategy_id"])
        existing_vids.add(vid)
        by_sid.setdefault(sid, []).append({"version_id": vid, "status": str(r["status"])})

    insert_rows: list[tuple[Any, ...]] = []
    archive_vids: list[str] = []

    for spec in LIVE_STRATEGY_CATALOG:
        sid = spec["strategy_id"]
        track = get_strategy_track(sid)
        upgrade = BUILTIN_UPGRADES.get(sid)
        v1_vid = f"{sid}@v1.0"

        if sid in LEGACY_V2_PARAMS and f"{sid}@v2.0" not in existing_vids:
            insert_rows.append((
                f"{sid}@v2.0", sid, spec["name"], "v2.0", v1_vid, "ARCHIVED",
                json.dumps(LEGACY_V2_PARAMS[sid], ensure_ascii=False), "{}", "保留旧版选股条件", v1_ts, None, track,
            ))
        if sid not in by_sid:
            if upgrade:
                v2_tag = str(upgrade["version_tag"])
                v2_vid = f"{sid}@{v2_tag}"
                insert_rows.append(
                    (
                        v1_vid,
                        sid,
                        spec["name"],
                        "v1.0",
                        "",
                        "ARCHIVED",
                        json.dumps(upgrade["legacy_v1_params"], ensure_ascii=False),
                        activation.initial_summary({}, v1_ts, now),
                        "初始标准实盘规则版本",
                        v1_ts,
                        v1_ts,
                        track,
                    )
                )
                insert_rows.append(
                    (
                        v2_vid,
                        sid,
                        spec["name"],
                        v2_tag,
                        f"{sid}@v2.0" if sid in LEGACY_V2_PARAMS else v1_vid,
                        "ACTIVE",
                        json.dumps(spec["default_params"], ensure_ascii=False),
                        activation.initial_summary({}, now),
                        str(upgrade["change_note"]),
                        now,
                        now,
                        track,
                    )
                )
            else:
                insert_rows.append(
                    (
                        v1_vid,
                        sid,
                        spec["name"],
                        "v1.0",
                        "",
                        "ACTIVE",
                        json.dumps(spec["default_params"], ensure_ascii=False),
                        activation.initial_summary({}, now),
                        "初始标准实盘规则版本",
                        now,
                        now,
                        track,
                    )
                )
        elif upgrade:
            v2_tag = str(upgrade["version_tag"])
            v2_vid = f"{sid}@{v2_tag}"
            if v2_vid not in existing_vids:
                active_vids = {v["version_id"] for v in by_sid[sid] if v["status"] == "ACTIVE"}
                prefixes = upgrade.get("replaces_active_prefixes")
                replaceable = all(
                    vid.removeprefix(f"{sid}@").startswith(prefixes) if prefixes else vid == v1_vid
                    for vid in active_vids
                )
                promote_v2 = not active_vids or replaceable
                if promote_v2:
                    archive_vids.extend(active_vids)
                insert_rows.append(
                    (
                        v2_vid,
                        sid,
                        spec["name"],
                        v2_tag,
                        min(active_vids) if promote_v2 and active_vids else v1_vid,
                        "ACTIVE" if promote_v2 else "ARCHIVED",
                        json.dumps(spec["default_params"], ensure_ascii=False),
                        activation.initial_summary({}, now) if promote_v2 else "{}",
                        str(upgrade["change_note"]),
                        now,
                        now if promote_v2 else None,
                        track,
                    )
                )

    if insert_rows:
        for vid in archive_vids:
            archived = activation.archive_active(db, now, version_id=vid)
            if not archived:
                # The old version no longer owns the active slot. Re-evaluate it on the next seed.
                insert_rows = [row for row in insert_rows if row[1] != vid.partition("@")[0]]

        db.executemany(
            """
            INSERT OR IGNORE INTO strategy_versions
            (version_id, strategy_id, strategy_name, version_tag, parent_version_id,
             status, params_json, summary_json, change_note, created_at, promoted_at, strategy_track)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            insert_rows,
        )


def list_strategy_versions(db: DuckDBClient, status_filter: str | None = None) -> list[dict[str, Any]]:
    where = "WHERE status = ?" if status_filter else ""
    params = [status_filter] if status_filter else None
    rows = db.fetchall_dicts(
        f"""
        SELECT version_id, strategy_id, strategy_name, version_tag, parent_version_id,
               status, params_json, summary_json, change_note, created_at, promoted_at
        FROM strategy_versions
        {where}
        ORDER BY strategy_id ASC, created_at DESC
        """,
        params,
    )
    out = []
    for r in rows:
        summary = _parse_json(r.get("summary_json"), {})
        if isinstance(summary, dict):
            summary = {k: v for k, v in summary.items() if k != activation.POST_CLOSE}
        out.append(
            {
                "version_id": str(r["version_id"]),
                "strategy_id": str(r["strategy_id"]),
                "strategy_name": str(r["strategy_name"]),
                "strategy_track": get_strategy_track(str(r["strategy_id"])),
                "version_tag": str(r["version_tag"]),
                "parent_version_id": str(r.get("parent_version_id") or ""),
                "status": str(r["status"]),
                "params": version_params(r),
                "summary": summary,
                "change_note": str(r.get("change_note") or ""),
                "created_at": str(r.get("created_at") or ""),
                "promoted_at": str(r.get("promoted_at") or ""),
            }
        )
    return out


def load_market_history_bundle(
    db: DuckDBClient, max_days: int = SCAN_HISTORY_DAYS, use_cache: bool = True, *, initialize: bool = True,
    as_of: str | None = None, eval_days: int | None = None,
    skip_tables: frozenset[str] | set[str] | tuple[str, ...] | None = None,
) -> MarketHistoryBundle:
    """Load up to `max_days` trading days of quotes, limit-pools, market pulse, LHB & hot ranks into RAM.

    Protected by a process-wide single-flight lock (`_bundle_load_lock`) so concurrent requests
    never build duplicate ~1GB bundles simultaneously, and frees stale cached bundles before rebuilding.
    """
    global _last_bundle_cache
    skip_set = frozenset(skip_tables) if skip_tables else frozenset()
    with _bundle_load_lock:
        if initialize and not getattr(db, "read_only", False):
            ensure_starter_directory(db)
            ensure_offline_screener_baseline(db)

        snap_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM screener_daily_snapshot") or 0)
        lim_sig = db.fetchone_dict(
            "SELECT COUNT(*) AS cnt, "
            "COALESCE(SUM(CASE WHEN is_break THEN 1 ELSE 0 END), 0) AS brk_cnt, "
            "COALESCE(SUM(fd_amount_yi), 0.0) AS fd_sum "
            "FROM limit_pool_history"
        ) or {}
        val_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM daily_valuation") or 0)
        adj_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM stock_adj_factors") or 0)
        cache_sig = (
            id(db), getattr(getattr(db, "olap", db), "snapshot_version", None),
            int(max_days), as_of, eval_days, tuple(sorted(skip_set)),
            snap_cnt,
            int(lim_sig.get("cnt") or 0),
            int(lim_sig.get("brk_cnt") or 0),
            round(safe_float(lim_sig.get("fd_sum"), 0.0), 2),
            val_cnt,
            adj_cnt,
        )
        now = time.time()
        if use_cache and _last_bundle_cache is not None:
            ts, cached_sig, cached_bundle = _last_bundle_cache
            if cached_sig == cache_sig and (now - ts) < 90.0:
                return cached_bundle

        # Release stale cached bundle BEFORE building a new one so peak RSS never doubles
        if _last_bundle_cache is not None:
            _last_bundle_cache = None
            release_os_memory()

        bundle = _load_market_history_bundle_unlocked(
            db, max_days=max_days, as_of=as_of, eval_days=eval_days, skip_tables=skip_set,
        )
        if use_cache:
            _last_bundle_cache = (now, cache_sig, bundle)
        return bundle


def prepare_scans(db, bundle, versions, force):
    active = {v["strategy_id"]: v for v in versions if v["status"] == "ACTIVE"}
    if len(active) < 2:
        return {}
    return daily_batches(db, bundle, active, force=force, limit=12, evaluate=evaluate_strategy_on_date)


def _persist_version_picks_and_outcomes(
    db: DuckDBClient,
    bundle: MarketHistoryBundle,
    version: dict[str, Any],
    *,
    force_rescan: bool = False,
    per_day_limit: int = 12,
) -> dict[str, Any]:
    """Backfill missing daily picks and refresh forward T+1/T+3/T+5 outcomes for a single strategy version."""
    if getattr(db, "read_only", False):
        return {"picks_written": 0, "outcomes_written": 0, "skipped": True}
    vid = version["version_id"]
    sid = version["strategy_id"]
    params = version["params"]
    exit_tag = version_exit(version)

    window = bundle.evaluation_dates
    if not window:
        return {"picks": [], "metrics": {}}
    bounds = [vid, window[0], window[-1]]
    previous = {} if force_rescan else outcome_store.previous_outcomes(db, bounds)
    latest_td = window[-1]
    existing_dates: set[str] = set()
    if not force_rescan:
        existing_dates = {
            str(r["td"])[:10]
            for r in db.fetchall_dicts(
                """SELECT DISTINCT trade_date AS td FROM strategy_daily_picks
                   WHERE version_id = ? AND trade_date BETWEEN ? AND ?""",
                bounds,
            )
        }
    target_dates = [d for d in window if d not in existing_dates or d == latest_td]

    pick_batch = []
    scans = version.get("_scans")
    first = bundle.date_to_idx[window[0]]
    history = {}
    if scans is None:
        history = score_history(db, bundle.dates[max(0, first - 25):], {sid: version})
    for td in target_dates:
        if scans is not None:
            picks = scans.pop(td)
        else:
            picks = ranked_scan(bundle, td, {sid: version}, history, evaluate=evaluate_strategy_on_date)[sid][:per_day_limit]
        d_obj = date.fromisoformat(td)
        for p in picks:
            pick_batch.append(
                (
                    d_obj,
                    vid,
                    sid,
                    p["symbol"],
                    p["name"],
                    p["industry"],
                    int(p.get("rank_idx") or 1),
                    safe_float(p["score"]),
                    p["grade"],
                    safe_float(p["price"]),
                    safe_float(p["pct_chg"]),
                    safe_float(p["amount_yi"]),
                    p["emotion_stage"],
                    int(p["emotion_temp"]) if p.get("emotion_temp") is not None else None,
                    p.get("sector_zt_count"),
                    json.dumps({**p["factors"], **{k: p[k] for k in ("insufficient_history", "tail_hard_block",
                                "risk_industry", "risk_themes", "entry_mode", "atr_14_pct", "struct_low") if k in p}},
                               ensure_ascii=False),
                    p["reason_brief"],
                )
            )
    if scans is None and version.get("status") == "ACTIVE":
        for day, sample in history.items():
            bundle.score_history.setdefault(day, {}).update(sample)
    pick_batch = outcome_store.refresh_latest(db, bounds, force_rescan, previous, pick_batch)
    if pick_batch:
        db.executemany(
            """
            INSERT OR REPLACE INTO strategy_daily_picks
            (trade_date, version_id, strategy_id, symbol, name, industry, rank_idx,
             score, grade, entry_close, pct_chg, amount_yi, emotion_stage, emotion_temp,
             sector_zt_count, factors_json, reason_brief)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            pick_batch,
        )

    # Warmup and earlier sessions must not enter the sample or be rewritten.
    saved_picks = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS trade_date, symbol, name, industry, rank_idx,
               score, grade, entry_close, pct_chg, amount_yi, emotion_stage, emotion_temp,
               sector_zt_count, factors_json, reason_brief
        FROM strategy_daily_picks
        WHERE version_id = ? AND trade_date BETWEEN ? AND ?
        ORDER BY trade_date ASC, rank_idx ASC
        """,
        bounds,
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    outcome_batch = []
    entry_fix_batch = []
    combined_for_sim: list[dict[str, Any]] = []
    for sp in saved_picks:
        td = str(sp["trade_date"])[:10]
        sym = str(sp["symbol"])
        stored_entry = safe_float(sp["entry_close"])
        f_obj = _parse_json(sp.get("factors_json"), {})
        if not isinstance(f_obj, dict):
            f_obj = {}
        entry_mode = f_obj.get("entry_mode") or params.get("entry_mode") or (
            "AUCTION_OPEN" if sid in AUCTION_STRATEGY_IDS else ""
        )
        entry_mode = execution_mode(td, entry_mode, f_obj)
        entry_c = resolve_canonical_entry_price(
            bundle, sym, td, stored_entry, strategy_id=sid, entry_mode=entry_mode
        )
        sp["entry_mode"] = entry_mode
        sp["factors"] = risk_inputs(f_obj) | {k: f_obj[k] for k in (
            "insufficient_history", "tail_hard_block", "risk_industry", "risk_themes", "published_through",
        ) if k in f_obj}
        sp["insufficient_history"] = bool(f_obj.get("insufficient_history"))
        out = compute_pick_outcome(
            bundle, sym, td, entry_c, strategy_id=sid, entry_mode=entry_mode, version_tag=exit_tag,
            factors=f_obj,
        )
        old = previous.get((td, sym))
        retained = outcome_store.preserve_execution(old, f_obj, out)
        if retained is not None:
            outcome_store.queue_outcome(outcome_batch, (date.fromisoformat(td), vid, sid, sym), old, retained, now)
            visible = outcome_store.visible_execution(retained, out, bundle.dates[-1], entry_day(bundle, td, entry_mode), f_obj)
            combined_for_sim.append({**sp, **visible})
            continue
        opening = entry_mode in {"NEXT_OPEN", "AUCTION_OPEN"}
        if opening:
            buy = entry_day(bundle, td, entry_mode)
            entry_c = safe_float(out.get("canonical_entry_price"))
            close = bundle.bars_by_sym.get(sym, {}).get(buy, {}).get("close") if entry_c else None
            f_obj.update(entry_price=entry_c or None, close_price=close, t0_o2c_pct=out.get("t0_o2c_pct"))
        sp["entry_close"] = round(entry_c, 4 if opening else 2)
        f_obj["exit_trade_date"] = out.get("exit_trade_date")
        factors = json.dumps(f_obj, ensure_ascii=False)
        if sp["entry_close"] != stored_entry or factors != sp.get("factors_json"):
            sp["factors_json"] = factors
            entry_fix_batch.append((sp["entry_close"], factors, date.fromisoformat(td), vid, sym))
        outcome_store.queue_outcome(outcome_batch, (date.fromisoformat(td), vid, sid, sym), old, out, now)
        combined_for_sim.append({**sp, **out, "split_trail_ret_pct": out.get("split_trail_ret_pct"),
                                 "exit_reason": out.get("exit_reason", "")})

    if entry_fix_batch:
        db.executemany(
            "UPDATE strategy_daily_picks SET entry_close = ?, factors_json = ? WHERE trade_date = ? AND version_id = ? AND symbol = ?",
            entry_fix_batch,
        )
    if outcome_batch:
        db.executemany(
            """
            INSERT OR REPLACE INTO strategy_pick_outcomes
            (trade_date, version_id, strategy_id, symbol, next_trade_date,
             next_open_pct, next_high_pct, next_close_pct, t3_max_pct, t3_close_pct,
             t5_max_pct, t5_close_pct, t10_max_pct, t10_close_pct, t20_max_pct, t20_close_pct,
             max_dd_20d_pct, split_trail_ret_pct, exit_reason, is_big_noodle, outcome_status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            outcome_batch,
        )

    metrics = simulate_dual_track_metrics(
        bundle,
        combined_for_sim,
        max_daily_picks=int(params.get("max_daily_picks", 3)),
        strategy_id=sid, version_tag=exit_tag,
    )
    metrics.update(start_date=window[0], end_date=window[-1], history_days=len(window))
    compact_summary = {k: v for k, v in metrics.items() if k != "equity_curve"}
    activation.store_metrics(db, vid, compact_summary)
    return {"picks": combined_for_sim, "metrics": metrics}


