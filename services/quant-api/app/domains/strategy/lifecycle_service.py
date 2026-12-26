"""Strategy evolution proposal lifecycle: list, adopt, shadow, dismiss & version rollback."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from app.config import Settings, get_settings
from app.domains.strategy import activation, impact, tracking
from app.domains.strategy.change_locks import lock_manual_change
from app.domains.strategy.compact_rows import release_os_memory
from app.domains.strategy.repository import (
    _parse_json,
    _persist_version_picks_and_outcomes,
    clear_bundle_cache,
    list_strategy_versions,
    load_market_history_bundle,
)
from app.domains.strategy.verification_service import (
    _ensure_arena_bootstrapped,
    compute_shadow_forward_eval,
)
from app.domains.strategy.version_params import version_exit
from app.engines.strategy_arena import RETIRED_STRATEGY_IDS, get_strategy_track, is_retired_strategy
from app.engines.strategy_arena.evolution import (
    RESCAN_DAYS,
    track_eval_days,
    track_history_days,
    track_skip_tables,
    verification_window,
)
from app.engines.strategy_arena.exit_simulator import inherit_exit_rules
from app.infra.redis_client import get_redis_runtime
from app.infra.worker_commands import dispatch
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def get_strategy_evolution_payload(db: DuckDBClient) -> dict[str, Any]:
    """Return Agent daily summary brief, pending/resolved proposals with A/B metrics, shadow race & version tree."""
    dates = _ensure_arena_bootstrapped(db)
    latest_td = dates[-1] if dates else ""

    prop_rows = db.fetchall_dicts(
        f"""
        SELECT proposal_id, CAST(trade_date AS VARCHAR) AS trade_date, strategy_id, strategy_name,
               base_version_id, proposed_version_tag, title, diagnosis_text,
               diff_items_json, proposed_params_json, baseline_metrics_json,
               proposed_metrics_json, attribution_json, status, shadow_version_id,
               engine_mode, created_at, resolved_at
        FROM strategy_evolution_proposals
        WHERE status NOT IN ('PROPOSED', 'SHADOW')
           OR strategy_id NOT IN ({','.join('?' for _ in RETIRED_STRATEGY_IDS)})
        ORDER BY CASE status WHEN 'PROPOSED' THEN 1 WHEN 'SHADOW' THEN 2 WHEN 'ADOPTED' THEN 3 ELSE 4 END,
                 created_at DESC
        LIMIT 30
        """, sorted(RETIRED_STRATEGY_IDS),
    )
    proposals = []
    for r in prop_rows:
        sid = str(r["strategy_id"])
        track = get_strategy_track(sid)
        proposals.append(
            {
                "proposal_id": str(r["proposal_id"]),
                "trade_date": str(r["trade_date"])[:10],
                "strategy_id": sid,
                "strategy_name": str(r["strategy_name"]),
                "strategy_track": track,
                "eval_horizon": "T10_T20" if track == "TREND_ROTATION" else "T1_T3",
                "base_version_id": str(r["base_version_id"]),
                "proposed_version_tag": str(r["proposed_version_tag"]),
                "title": str(r["title"]),
                "diagnosis_text": str(r["diagnosis_text"]),
                "diff_items": _parse_json(r.get("diff_items_json"), []),
                "proposed_params": _parse_json(r.get("proposed_params_json"), {}),
                "baseline_metrics": _parse_json(r.get("baseline_metrics_json"), {}),
                "proposed_metrics": _parse_json(r.get("proposed_metrics_json"), {}),
                "attribution": _parse_json(r.get("attribution_json"), {}),
                "status": str(r["status"]),
                "shadow_version_id": str(r.get("shadow_version_id") or ""),
                "engine_mode": str(r.get("engine_mode") or "量化归因引擎"),
                "created_at": str(r.get("created_at") or ""),
            }
        )

    versions = list_strategy_versions(db)
    # Before the operational cutover old ACTIVE rows must already be read-only in the lab.
    for v in versions:
        if is_retired_strategy(v["strategy_id"]) and v["status"] in ("ACTIVE", "SHADOW"):
            v["status"] = "RETIRED"
    active_versions = [v for v in versions if v["status"] == "ACTIVE"]
    shadow_versions = [v for v in versions if v["status"] == "SHADOW"]

    if shadow_versions:
        sessions = tracking.observations(db, latest_td)
        active_by_sid = {v["strategy_id"]: v for v in active_versions}
        for version in shadow_versions:
            current = active_by_sid.get(version["strategy_id"], {})
            version["summary"] = {
                **version["summary"], "shadow_forward": tracking.shadow_verdict(sessions, version, current),
            }

    # Build top-level Agent executive reflection summary
    ranked_active = sorted(
        [v for v in active_versions if (v.get("summary") or {}).get("verified_picks")],
        key=lambda v: safe_float((v.get("summary") or {}).get("portfolio_return_pct"), -999.0),
        reverse=True,
    )
    best_v = ranked_active[0] if ranked_active else None
    worst_v = ranked_active[-1] if len(ranked_active) >= 2 else None
    pending_cnt = sum(1 for p in proposals if p["status"] == "PROPOSED")

    if best_v:
        bs = best_v.get("summary") or {}
        ws = (worst_v or {}).get("summary") or {}
        overall_brief = (
            f"截至 {latest_td}（回溯 {len(dates)} 个交易日），{len(active_versions)} 套选股策略中「{best_v['strategy_name']}({best_v['version_tag']})」领跑，"
            f"100万纪律模拟仓收益 {safe_float(bs.get('portfolio_return_pct')):+.2f}%（次日胜率 {safe_float(bs.get('win_rate')):.1f}%，大面率 {safe_float(bs.get('big_noodle_rate')):.1f}%）。"
            + (
                f" 相对偏弱的是「{worst_v['strategy_name']}」（模拟收益 {safe_float(ws.get('portfolio_return_pct')):+.2f}%，大面率 {safe_float(ws.get('big_noodle_rate')):.1f}%），"
                if worst_v
                else ""
            )
            + f"有 {pending_cnt} 项调整建议待审。可先比较样本内外结果，再决定是否加入跟测。"
        )
    else:
        overall_brief = f"当前 {len(active_versions)} 套选股策略中暂无已验真的历史样本，待完成历史验真后展示战绩。"

    return activation.without_post_close({
        "latest_trade_date": latest_td,
        "history_days": len(dates),
        "overall_brief": overall_brief,
        "pending_count": pending_cnt,
        "proposals": proposals,
        "shadow_versions": shadow_versions,
        "version_tree": versions,
    })


def get_proposal_snapshot(db: DuckDBClient, proposal_id: str) -> dict[str, Any]:
    row = db.fetchone_dict(
        "SELECT proposal_id, strategy_id, strategy_name, proposed_version_tag, status, shadow_version_id, CAST(resolved_at AS VARCHAR) AS resolved_at "
        "FROM strategy_evolution_proposals WHERE proposal_id = ?",
        [proposal_id],
    )
    return dict(row) if row else {}


def get_version_snapshot(db: DuckDBClient, version_id: str) -> dict[str, Any]:
    row = db.fetchone_dict(
        "SELECT version_id, strategy_id, strategy_name, version_tag, status, CAST(promoted_at AS VARCHAR) AS promoted_at "
        "FROM strategy_versions WHERE version_id = ?",
        [version_id],
    )
    return dict(row) if row else {}


def _rescan_or_enqueue_version(
    db: DuckDBClient,
    version_id: str,
    *,
    force_rescan: bool,
    settings: Settings | None = None,
) -> bool:
    """Persist DuckDB picks synchronously if writable, or enqueue worker rescan in read-only mode.

    Returns `True` when deferred to `quant-worker`.
    """
    if getattr(db, "read_only", False):
        cfg = settings or get_settings()
        dispatch(get_redis_runtime(cfg),
            "rescan_strategy_version",
            {"version_id": version_id, "force_rescan": force_rescan},
        )
        return True
    versions = list_strategy_versions(db)
    ver_obj = next((v for v in versions if v["version_id"] == version_id), None)
    if not ver_obj:
        raise ValueError("暂无可复核的行情或版本")
    if ver_obj["status"] == "RETIRED" or is_retired_strategy(ver_obj["strategy_id"]):
        raise ValueError("退役策略不可重扫")
    track = get_strategy_track(ver_obj["strategy_id"])
    try:
        bundle = verification_window(
            load_market_history_bundle(
                db,
                max_days=track_history_days(track, RESCAN_DAYS),
                use_cache=False,
                eval_days=track_eval_days(track, RESCAN_DAYS),
                skip_tables=track_skip_tables(track),
            ),
            ver_obj["strategy_id"],
            RESCAN_DAYS,
        )
        if not bundle.dates:
            raise ValueError("暂无可复核的行情或版本")
        if ver_obj and bundle.dates:
            res = _persist_version_picks_and_outcomes(db, bundle, ver_obj, force_rescan=force_rescan)
            if ver_obj["status"] == "SHADOW":
                act_obj = next(
                    (v for v in versions if v["strategy_id"] == ver_obj["strategy_id"] and v["status"] == "ACTIVE"),
                    None,
                )
                act_picks = (
                    _persist_version_picks_and_outcomes(db, bundle, act_obj, force_rescan=False)["picks"]
                    if act_obj
                    else []
                )
                fwd = compute_shadow_forward_eval(
                    bundle, ver_obj, res["picks"], act_picks, active_version_tag=version_exit(act_obj or {}),
                )
                compact = {k: v for k, v in res["metrics"].items() if k != "equity_curve"}
                compact["shadow_forward"] = fwd
                activation.store_metrics(db, version_id, compact)
    finally:
        clear_bundle_cache()
        release_os_memory()
    return False


def _after_change(db: DuckDBClient,result:dict[str,Any],*,force:bool,settings:Settings|None) -> dict[str,Any]:
    """The transaction committed already. A rescan failure is not a failed promotion."""
    if not result.get("version_id"):
        return result
    try:
        queued=_rescan_or_enqueue_version(db,result["version_id"],force_rescan=force,settings=settings)
    except Exception:
        result.update(queued_rescan=False,rescan_state="failed")
        result["message"] += "。历史复核未完成，请在策略管理重新验证"
    else:
        result.update(queued_rescan=queued,rescan_state="queued" if queued else "done")
        if queued:
            result["message"]+="。历史复核已排队"
    return result


def act_on_proposal(
    db: DuckDBClient,
    proposal_id: str,
    action: str,
    *,
    review_key: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Handle user decision on an Agent proposal: adopt (promote active) | shadow (spawn shadow test) | dismiss."""
    with db.oltp_transaction() as tx:
        lock_manual_change(tx, proposal_id, proposal=True)
        result = _resolve(tx, proposal_id, action, review_key)
    return _after_change(db,result,force=True,settings=settings)


def _resolve(db: DuckDBClient, proposal_id: str, action: str, review_key: str | None) -> dict[str, Any]:
    row = db.execute_returning_one(
        "UPDATE strategy_evolution_proposals SET status = 'REVIEWING' WHERE status = 'PROPOSED' "
        "AND proposal_id = ? RETURNING *",
        [proposal_id],
    )
    if not row:
        raise ValueError("提案不存在或已处理，请刷新后核对")

    sid = str(row["strategy_id"])
    sname = str(row["strategy_name"])
    base_vid = str(row["base_version_id"])
    if action != "dismiss":
        if is_retired_strategy(sid):
            raise impact.RetiredStrategyError("该策略已退役，不能采纳或加入跟测")
        current = db.execute_returning_one(
            """UPDATE strategy_versions SET status='ACTIVE'
               WHERE strategy_id=? AND version_id=? AND status='ACTIVE' RETURNING version_id,version_tag,params_json""",
            [sid, base_vid],
        )
        if not current:
            raise ValueError("策略基础版本已变化，请重新验证")
    impact.verify(db, proposal_id, action, review_key, locked={**row, "status": "PROPOSED"})
    if action == "adopt" and not impact.validated(row):
        raise ValueError("尚无通过样本内外检验的记录，可先加入影子跟测")
    new_tag = str(row["proposed_version_tag"])
    new_params = _parse_json(row.get("proposed_params_json"), {})
    if action in ("adopt", "shadow"):
        # Reuse the locked parent even for a proposal saved before inheritance was explicit.
        new_params = activation.without_post_close(inherit_exit_rules(sid, version_exit(current), new_params))
    title = str(row["title"])
    now = datetime.now(UTC).replace(tzinfo=None)

    if action == "adopt":
        if not activation.archive_active(db, now, version_id=base_vid):
            raise ValueError("策略基础版本已变化，请重新验证")
        track = get_strategy_track(sid)
        new_vid = f"{sid}@{new_tag}-{uuid.uuid4().hex[:4]}"
        db.execute(
            """
            INSERT INTO strategy_versions
            (version_id, strategy_id, strategy_name, version_tag, parent_version_id,
             status, params_json, summary_json, change_note, created_at, promoted_at, strategy_track)
            VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?, ?, ?, ?)
            """,
            [
                new_vid,
                sid,
                sname,
                new_tag,
                base_vid,
                json.dumps(new_params, ensure_ascii=False),
                activation.initial_summary(_parse_json(row.get("proposed_metrics_json"), {}), now),
                f"采纳进化提案：{title}",
                now,
                now,
                track,
            ],
        )
        db.execute(
            "UPDATE strategy_evolution_proposals SET status = 'ADOPTED', resolved_at = ? WHERE proposal_id = ?",
            [now, proposal_id],
        )
        return {
            "ok": True,
            "action": "adopt",
            "version_id": new_vid,
            "message": f"「{sname}」已升级至 {new_tag} 并生效",
        }

    if action == "shadow":
        shadow_tag = f"{new_tag}-影"
        shadow_vid = f"{sid}@shadow-{uuid.uuid4().hex[:6]}"
        init_summary = activation.without_post_close(_parse_json(row.get("proposed_metrics_json"), {}))
        if isinstance(init_summary, dict):
            init_summary = {
                **init_summary,
                "shadow_forward": {
                    "started_at": now.date().isoformat(),
                    "forward_days": 0,
                    "target_days": 5,
                    "forward_picks": 0,
                    "verdict": "COLLECTING",
                    "verdict_label": "前瞻观察中（0/5日 · 0笔）",
                },
            }
        track = get_strategy_track(sid)
        db.execute(
            """
            INSERT INTO strategy_versions
            (version_id, strategy_id, strategy_name, version_tag, parent_version_id,
             status, params_json, summary_json, change_note, created_at, promoted_at, strategy_track)
            VALUES (?, ?, ?, ?, ?, 'SHADOW', ?, ?, ?, ?, NULL, ?)
            """,
            [
                shadow_vid,
                sid,
                sname,
                shadow_tag,
                base_vid,
                json.dumps(new_params, ensure_ascii=False),
                json.dumps(init_summary, ensure_ascii=False),
                f"影子赛马跟测：{title}",
                now,
                track,
            ],
        )
        db.execute(
            "UPDATE strategy_evolution_proposals SET status = 'SHADOW', shadow_version_id = ?, resolved_at = ? WHERE proposal_id = ?",
            [shadow_vid, now, proposal_id],
        )
        return {
            "ok": True,
            "action": "shadow",
            "version_id": shadow_vid,
            "message": f"「{sname}」已加入影子赛马池持续跟测（至少 5 个可比日、20 笔留档后评估）",
        }

    if action == "dismiss":
        db.execute(
            "UPDATE strategy_evolution_proposals SET status = 'DISMISSED', resolved_at = ? WHERE proposal_id = ?",
            [now, proposal_id],
        )
        return {"ok": True, "action": "dismiss", "message": "已忽略该优化建议"}

    raise ValueError("不支持的操作类型")


def rollback_strategy_version(
    db: DuckDBClient,
    version_id: str,
    *,
    settings: Settings | None = None,
    review_key: str | None = None,
) -> dict[str, Any]:
    """Promote only verified shadows, or restore a previously active strategy."""
    with db.oltp_transaction() as tx:
        lock_manual_change(tx, version_id)
        target = tx.fetchone_dict("SELECT * FROM strategy_versions WHERE version_id=?", [version_id])
        if not target:
            raise ValueError("未找到目标策略版本")
        sid, sname, vtag = target["strategy_id"], target["strategy_name"], target["version_tag"]
        if target["status"] == "RETIRED" or is_retired_strategy(sid):
            raise impact.RetiredStrategyError("该策略或版本已退役，不能回滚启用")
        now = datetime.now(UTC).replace(tzinfo=None)
        if review_key:
            tx.execute("UPDATE strategy_versions SET status=status WHERE strategy_id=? AND status='ACTIVE'", [sid])
            impact.verify(tx, version_id, "rollback", review_key)
        # A retry after a successful activation must never archive the live version again.
        if target["status"] == "ACTIVE":
            return {
                "ok": True, "unchanged": True, "version_id": version_id,
                "queued_rescan": False, "message": f"「{sname}」{vtag} 已在使用，未更改版本",
            }
        current = activation.archive_active(tx, now, strategy_id=sid)
        if not current:
            raise ValueError("当前版本已变化，请刷新后核对")
        previous_status = target["status"]
        target = activation.locked_version(tx, version_id)
        if not target or target["status"] != previous_status:
            raise ValueError("目标版本已变化，请重新核对")
        if target["status"] == "SHADOW":
            history = tracking.observations(tx, datetime.now(tracking.CN).date().isoformat())
            if (current["version_id"] != target["parent_version_id"]
                    or tracking.shadow_verdict(history, target, current)["verdict"] != "READY_TO_PROMOTE"):
                raise ValueError("影子版本尚未通过同一基础版本的收盘跟测")
            tx.execute(
                """UPDATE strategy_evolution_proposals SET status='ADOPTED', resolved_at=?
                   WHERE shadow_version_id=? AND status='SHADOW'""", [now, version_id],
            )
        elif target["status"] != "ARCHIVED" or (not target.get("promoted_at") and "@shadow-" in version_id):
            raise ValueError("未启用过的影子版本不能通过回滚启用")
        siblings = tx.fetchall_dicts(
            """SELECT version_id, created_at, promoted_at, summary_json FROM strategy_versions
               WHERE strategy_id=? AND version_id<>? AND status IN ('ACTIVE', 'ARCHIVED')""",
            [sid, version_id],
        )
        summary = activation.activated_summary(target, current, now, siblings=siblings)
        if not tx.execute_returning_one(
            """UPDATE strategy_versions SET status='ACTIVE', promoted_at=?, summary_json=?, params_json=?
               WHERE version_id=? AND status=? RETURNING version_id""",
            [now, summary, activation.clean_params_json(target), version_id, target["status"]],
        ):
            raise ValueError("目标版本已变化，请重新核对")
    return _after_change(db,{
        "ok":True,
        "version_id":version_id,
        "message":f"「{sname}」已切换至版本 {vtag}",
    },force=False,settings=settings)


def retire_strategy_version(
    db: DuckDBClient,
    version_id: str,
    *,
    review_key: str | None = None,
) -> dict[str, Any]:
    """Retire and archive a SHADOW strategy version cleanly without affecting ACTIVE."""
    with db.oltp_transaction() as tx:
        lock_manual_change(tx, version_id)
        impact.verify(tx, version_id, "retire", review_key)
        return _retire(tx, version_id)


def _retire(db: DuckDBClient, version_id: str) -> dict[str, Any]:
    target = db.fetchone_dict("SELECT * FROM strategy_versions WHERE version_id = ?", [version_id])
    if not target:
        raise ValueError("未找到目标策略版本")
    if str(target.get("status") or "") != "SHADOW":
        raise ValueError("仅支持淘汰处于影子跟测中的版本")

    sname = str(target["strategy_name"])
    vtag = str(target["version_tag"])
    now = datetime.now(UTC).replace(tzinfo=None)
    summary = activation.without_post_close(activation.summary_object(target.get("summary_json")))
    summary["retired_at"] = now.isoformat() + "Z"
    summary["retired_from"] = "SHADOW"
    if not db.execute_returning_one(
        """UPDATE strategy_versions SET status='ARCHIVED', summary_json=?, params_json=?
           WHERE version_id=? AND status='SHADOW' RETURNING version_id""",
        [json.dumps(summary, ensure_ascii=False), activation.clean_params_json(target), version_id],
    ):
        raise ValueError("目标版本已变化，请重新核对")
    db.execute(
        "UPDATE strategy_evolution_proposals SET status = 'DISMISSED', resolved_at = ? WHERE shadow_version_id = ? AND status = 'SHADOW'",
        [now, version_id],
    )
    return {
        "ok": True,
        "version_id": version_id,
        "message": f"「{sname}」影子版本 {vtag} 已淘汰归档",
    }


