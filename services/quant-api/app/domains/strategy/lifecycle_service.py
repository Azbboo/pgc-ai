"""Strategy evolution proposal lifecycle: list, adopt, shadow, dismiss & version rollback."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from app.config import Settings, get_settings
from app.domains.strategy.repository import (
    _parse_json,
    _persist_version_picks_and_outcomes,
    list_strategy_versions,
    load_market_history_bundle,
)
from app.domains.strategy.verification_service import (
    _ensure_arena_ready,
    compute_shadow_forward_eval,
)
from app.engines.strategy_arena import get_strategy_track
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def get_strategy_evolution_payload(db: DuckDBClient) -> dict[str, Any]:
    """Return Agent daily summary brief, pending/resolved proposals with A/B metrics, shadow race & version tree."""
    bundle = _ensure_arena_ready(db)
    latest_td = bundle.dates[-1] if bundle.dates else ""

    prop_rows = db.fetchall_dicts(
        """
        SELECT proposal_id, CAST(trade_date AS VARCHAR) AS trade_date, strategy_id, strategy_name,
               base_version_id, proposed_version_tag, title, diagnosis_text,
               diff_items_json, proposed_params_json, baseline_metrics_json,
               proposed_metrics_json, attribution_json, status, shadow_version_id,
               engine_mode, created_at, resolved_at
        FROM strategy_evolution_proposals
        ORDER BY CASE status WHEN 'PROPOSED' THEN 1 WHEN 'SHADOW' THEN 2 WHEN 'ADOPTED' THEN 3 ELSE 4 END,
                 created_at DESC
        LIMIT 30
        """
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
    active_versions = [v for v in versions if v["status"] == "ACTIVE"]
    shadow_versions = [v for v in versions if v["status"] == "SHADOW"]

    # Build top-level Agent executive reflection summary
    ranked_active = sorted(
        active_versions,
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
            f"截至 {latest_td}（回溯 {len(bundle.dates)} 个交易日），{len(active_versions)} 套选股策略中「{best_v['strategy_name']}({best_v['version_tag']})」领跑，"
            f"100万纪律模拟仓收益 {safe_float(bs.get('portfolio_return_pct')):+.2f}%（次日胜率 {safe_float(bs.get('win_rate')):.1f}%，大面率 {safe_float(bs.get('big_noodle_rate')):.1f}%）。"
            + (
                f" 相对偏弱的是「{worst_v['strategy_name']}」（模拟收益 {safe_float(ws.get('portfolio_return_pct')):+.2f}%，大面率 {safe_float(ws.get('big_noodle_rate')):.1f}%），"
                if worst_v
                else ""
            )
            + f"选股进化助手已完成吃肉/吃面归因并生成 {pending_cnt} 项经历史 A/B 实测的升级提案，支持一键升级或先放进影子池跟测。"
        )
    else:
        overall_brief = "暂未积累足够历史行情，请先点击「立即验真进化」生成全市场策略验真账本。"

    return {
        "latest_trade_date": latest_td,
        "history_days": len(bundle.dates),
        "overall_brief": overall_brief,
        "pending_count": pending_cnt,
        "proposals": proposals,
        "shadow_versions": shadow_versions,
        "version_tree": versions,
    }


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
        get_redis_runtime(cfg).enqueue_worker_command(
            "rescan_strategy_version",
            {"version_id": version_id, "force_rescan": force_rescan},
        )
        return True
    bundle = load_market_history_bundle(db)
    versions = list_strategy_versions(db)
    ver_obj = next((v for v in versions if v["version_id"] == version_id), None)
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
            fwd = compute_shadow_forward_eval(bundle, ver_obj, res["picks"], act_picks)
            compact = {k: v for k, v in res["metrics"].items() if k != "equity_curve"}
            compact["shadow_forward"] = fwd
            db.execute(
                "UPDATE strategy_versions SET summary_json = ? WHERE version_id = ?",
                [json.dumps(compact, ensure_ascii=False), version_id],
            )
    return False


def act_on_proposal(
    db: DuckDBClient,
    proposal_id: str,
    action: str,
    *,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Handle user decision on an Agent proposal: adopt (promote active) | shadow (spawn shadow test) | dismiss."""
    row = db.fetchone_dict(
        "SELECT * FROM strategy_evolution_proposals WHERE proposal_id = ?",
        [proposal_id],
    )
    if not row:
        raise ValueError("未找到该进化提案")

    sid = str(row["strategy_id"])
    sname = str(row["strategy_name"])
    base_vid = str(row["base_version_id"])
    new_tag = str(row["proposed_version_tag"])
    new_params = _parse_json(row.get("proposed_params_json"), {})
    title = str(row["title"])
    now = datetime.now(UTC).replace(tzinfo=None)

    if action == "adopt":
        db.execute(
            "UPDATE strategy_versions SET status = 'ARCHIVED' WHERE strategy_id = ? AND status = 'ACTIVE'",
            [sid],
        )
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
                json.dumps(_parse_json(row.get("proposed_metrics_json"), {}), ensure_ascii=False),
                f"采纳进化提案：{title}",
                now,
                now,
                track,
            ],
        )
        queued = _rescan_or_enqueue_version(db, new_vid, force_rescan=True, settings=settings)
        db.execute(
            "UPDATE strategy_evolution_proposals SET status = 'ADOPTED', resolved_at = ? WHERE proposal_id = ?",
            [now, proposal_id],
        )
        return {
            "ok": True,
            "action": "adopt",
            "version_id": new_vid,
            "queued_rescan": queued,
            "message": f"「{sname}」已升级至 {new_tag} 并生效"
            + ("（已通知后台重算历史净值）" if queued else ""),
        }

    if action == "shadow":
        shadow_tag = f"{new_tag}-影"
        shadow_vid = f"{sid}@shadow-{uuid.uuid4().hex[:6]}"
        init_summary = _parse_json(row.get("proposed_metrics_json"), {})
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
        queued = _rescan_or_enqueue_version(db, shadow_vid, force_rescan=True, settings=settings)
        db.execute(
            "UPDATE strategy_evolution_proposals SET status = 'SHADOW', shadow_version_id = ?, resolved_at = ? WHERE proposal_id = ?",
            [shadow_vid, now, proposal_id],
        )
        return {
            "ok": True,
            "action": "shadow",
            "version_id": shadow_vid,
            "queued_rescan": queued,
            "message": f"「{sname}」已加入影子赛马池持续跟测（满 5 日产出转正/淘汰结论）",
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
) -> dict[str, Any]:
    """Promote any archived or shadow version to become the active strategy version."""
    target = db.fetchone_dict("SELECT * FROM strategy_versions WHERE version_id = ?", [version_id])
    if not target:
        raise ValueError("未找到目标策略版本")

    sid = str(target["strategy_id"])
    sname = str(target["strategy_name"])
    vtag = str(target["version_tag"])
    now = datetime.now(UTC).replace(tzinfo=None)

    db.execute(
        "UPDATE strategy_versions SET status = 'ARCHIVED' WHERE strategy_id = ? AND status = 'ACTIVE'",
        [sid],
    )
    db.execute(
        "UPDATE strategy_versions SET status = 'ACTIVE', promoted_at = ? WHERE version_id = ?",
        [now, version_id],
    )
    queued = _rescan_or_enqueue_version(db, version_id, force_rescan=False, settings=settings)
    return {
        "ok": True,
        "version_id": version_id,
        "queued_rescan": queued,
        "message": f"「{sname}」已切换/回滚至版本 {vtag}",
    }


def retire_strategy_version(
    db: DuckDBClient,
    version_id: str,
) -> dict[str, Any]:
    """Retire and archive a SHADOW strategy version cleanly without affecting ACTIVE."""
    target = db.fetchone_dict("SELECT * FROM strategy_versions WHERE version_id = ?", [version_id])
    if not target:
        raise ValueError("未找到目标策略版本")
    if str(target.get("status") or "") != "SHADOW":
        raise ValueError("仅支持淘汰处于影子跟测中的版本")

    sname = str(target["strategy_name"])
    vtag = str(target["version_tag"])
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        "UPDATE strategy_versions SET status = 'ARCHIVED' WHERE version_id = ?",
        [version_id],
    )
    db.execute(
        "UPDATE strategy_evolution_proposals SET status = 'DISMISSED', resolved_at = ? WHERE shadow_version_id = ? AND status = 'SHADOW'",
        [now, version_id],
    )
    return {
        "ok": True,
        "version_id": version_id,
        "message": f"「{sname}」影子版本 {vtag} 已淘汰归档",
    }


