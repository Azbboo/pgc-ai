"""Explain the exact change an administrator is approving, using only persisted evidence."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.domains.strategy import tracking
from app.domains.strategy.activation import without_post_close
from app.domains.strategy.repository import _parse_json
from app.domains.strategy.version_params import version_params
from app.engines.strategy_arena import is_retired_strategy
from app.engines.strategy_arena.evolution import MIN_OOS_VERIFIED_SAMPLES, MIN_TOTAL_VERIFIED_SAMPLES
from app.engines.strategy_arena.guides import format_active_params_thresholds
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

Action = Literal["adopt", "shadow", "dismiss", "rollback", "retire"]
Row = dict[str, Any]


class RetiredStrategyError(ValueError):
    """The requested action is unavailable for a retired strategy or version."""


class ReviewChanged(ValueError):
    pass


class RuleDifference(BaseModel):
    label: str
    before: str
    after: str


class StrategyImpact(BaseModel):
    action: Action
    strategy_name: str
    current_version: str
    target_version: str
    instruction: str
    eligible: bool
    reason: str
    changes: list[RuleDifference]
    evidence: dict[str, str]
    effect: str
    review_key: str


def _object(value: Any) -> Row:
    data = _parse_json(value, {})
    return data if isinstance(data, dict) else {}


def samples(value: Row) -> int:
    return max(0, int(safe_float(value.get("verified_picks"))))


def _diff(sid: str, before: Row, after: Row, proposal: Row | None) -> list[RuleDifference]:
    def labels(data: Row) -> dict[str, str]:
        try:
            return {r["label"]: r["value"] for r in format_active_params_thresholds(sid, data)}
        except (KeyError, ValueError, TypeError, OverflowError):
            return {}

    original = labels(before)
    proposed = labels(after)
    changes = [
        RuleDifference(label=label, before=original.get(label, "未启用"), after=proposed.get(label, "未启用"))
        for label in sorted(original.keys() | proposed.keys())
        if original.get(label) != proposed.get(label)
    ]
    if not changes and proposal:
        saved = without_post_close(_parse_json(proposal.get("diff_items_json"), []))
        if isinstance(saved, list):
            changes = [
                RuleDifference(label=str(r["field"]), before=str(r["old"]), after=str(r["new"]))
                for r in saved
                if isinstance(r, dict) and all(k in r for k in ("field", "old", "new"))
            ]
    return changes


def validated(proposal: Row) -> bool:
    gate = _object(_object(proposal.get("attribution_json")).get("validation_gate"))
    metrics = _object(proposal.get("proposed_metrics_json"))
    baseline = _object(proposal.get("baseline_metrics_json"))
    # A count alone provides no measured result. Legacy partial rows may be tracked, not adopted.
    for side in (metrics, baseline):
        for section in (side, _object(side.get("oos_metrics")), _object(side.get("is_metrics"))):
            if samples(section) == 0:
                return False
            if not all(
                math.isfinite(safe_float(section.get(k), math.nan))
                for k in ("win_rate", "avg_close_pct", "big_noodle_rate", "portfolio_return_pct")
            ):
                return False
    return (
        gate.get("passed") is True
        and samples(metrics) >= MIN_TOTAL_VERIFIED_SAMPLES
        and (samples(_object(metrics.get("oos_metrics"))) >= MIN_OOS_VERIFIED_SAMPLES)
    )


def _proposal(action: Action, row: Row, current: Row, facts: dict[str, str]) -> str:
    if row["status"] != "PROPOSED":
        return "提案已处理，请重新读取"
    if action == "dismiss":
        return ""
    if row["base_version_id"] != current["version_id"]:
        return "提案所依据的版本已变化，请重新验证"
    metrics = _object(row.get("proposed_metrics_json"))
    outer = _object(metrics.get("oos_metrics"))
    gate = validated(row)
    facts.update(
        {
            "形成日期": str(row["trade_date"])[:10],
            "历史验证": f"{samples(metrics)} 笔 · 至少 {MIN_TOTAL_VERIFIED_SAMPLES} 笔",
            "独立验证": f"{samples(outer)} 笔 · 至少 {MIN_OOS_VERIFIED_SAMPLES} 笔",
            "样本内外检验": "通过" if gate else "尚未通过",
        }
    )
    if action == "adopt" and not gate:
        return "样本或对照结果不完整，可先加入跟测"
    return ""


def _version(action: Action, row: Row, current: Row, history: list[Row], facts: dict[str, str]) -> str:
    if action == "retire":
        return "" if row["status"] == "SHADOW" else "只有跟测中的版本可以停用"
    if row["status"] == "ACTIVE":
        return "此版本正在使用，无需回滚"
    if row["status"] == "SHADOW":
        evidence = tracking.shadow_verdict(history, row, current)
        facts.update(
            {
                "同版本跟测": evidence["verdict_label"],
                "有效样本": f"{evidence['forward_days']} 个可比日 · {evidence['forward_picks']} 笔",
                "转正条件": "至少 5 个可比日、20 笔，日均领先至少 0.2 个百分点，单日落后不超过 3 个百分点",
            }
        )
        excess = evidence.get("excess_avg_close_pct")
        if excess is not None:
            facts["日均差异"] = f"{excess:+.3f} 个百分点"
        if row["parent_version_id"] != current["version_id"]:
            return "当前版本已变化，需要针对新的基础版本重新跟测"
        if evidence["verdict"] != "READY_TO_PROMOTE":
            return "未达到同版本收盘跟测要求"
        return ""
    if row["status"] != "ARCHIVED" or (not row.get("promoted_at") and "@shadow-" in row["version_id"]):
        return "从未启用的跟测版本不能回滚"
    return ""


def preview(db: DuckDBClient, ref: str, action: Action, *, locked: Row | None = None) -> StrategyImpact:
    is_proposal = action in ("adopt", "shadow", "dismiss")
    sql = (
        "SELECT * FROM strategy_evolution_proposals WHERE proposal_id=?"
        if is_proposal
        else "SELECT * FROM strategy_versions WHERE version_id=?"
    )
    row = locked or db.fetchone_dict(sql, [ref])
    if not row:
        raise ValueError("找不到该提案或策略版本")
    sid = row["strategy_id"]
    if action in ("adopt", "shadow", "rollback") and (is_retired_strategy(sid) or row["status"] == "RETIRED"):
        raise RetiredStrategyError("该策略或版本已退役，不能启用")
    active = db.fetchall_dicts(
        "SELECT * FROM strategy_versions WHERE strategy_id=? AND status='ACTIVE'", [sid]
    )
    if len(active) != 1:
        raise ValueError("未能确定唯一的生效版本，请核对策略记录")
    current = active[0]
    history = tracking.observations(db, datetime.now(tracking.CN).date().isoformat())
    monitoring = tracking.report(history, sid, current["version_id"])
    facts = {
        "当前版本留档": f"{monitoring['samples']} 笔可验证 · {monitoring['waiting']} 笔待观察 · {monitoring['missing']} 笔缺数据",
        "当前排序": monitoring["guard"]["reason"],
    }
    if monitoring["through"]:
        facts["留档截止"] = monitoring["through"]
    before = version_params(current)
    after = _object(row.get("proposed_params_json")) if is_proposal else version_params(row)
    reason = (
        _proposal(action, row, current, facts)
        if is_proposal
        else _version(action, row, current, history, facts)
    )
    instructions = {
        "adopt": "采纳并生效",
        "shadow": "加入跟测",
        "dismiss": "忽略提案",
        "retire": "停止跟测",
        "rollback": "跟测转正" if row["status"] == "SHADOW" else "回滚版本",
    }
    effects = {
        "shadow": "新增平行跟测，后续收盘记录单独留档。当前选股规则保持生效。",
        "dismiss": "本次提案归档。当前选股规则和已有跟测继续生效。",
        "retire": "停止收集该版本的新信号，保留以前的跟测记录。当前选股规则保持生效。",
    }
    effect = effects.get(
        action, "将切换所有成员后续选股与排序使用的版本。既有收盘留档、私人计划和成交记录保持原样。"
    )
    changes = _diff(sid, without_post_close(before), without_post_close(after), row if is_proposal else None)
    # The same proposal identifier can get fresh evidence during the nightly verification.
    signature = [
        ref,
        action,
        row["status"],
        row.get("created_at"),
        row.get("base_version_id"),
        row.get("parent_version_id"),
        row.get("title"),
        row.get("diagnosis_text"),
        row.get("baseline_metrics_json"),
        row.get("proposed_metrics_json"),
        row.get("attribution_json"),
        current["version_id"],
        current.get("promoted_at"),
        before,
        after,
        facts,
        reason,
    ]
    review_key = hashlib.sha256(json.dumps(signature, default=str, sort_keys=True).encode()).hexdigest()
    return StrategyImpact(
        action=action,
        strategy_name=row["strategy_name"],
        current_version=current["version_tag"],
        target_version=row["proposed_version_tag" if is_proposal else "version_tag"],
        instruction=instructions[action],
        eligible=not reason,
        reason=reason,
        changes=changes,
        evidence=facts,
        effect=effect,
        review_key=review_key,
    )


def verify(
    db: DuckDBClient, ref: str, action: Action, expected: str | None, *, locked: Row | None = None
) -> None:
    if not expected:
        return
    impact = preview(db, ref, action, locked=locked)
    if impact.review_key != expected:
        raise ReviewChanged("策略、提案或验证依据已变化，请重新预览")
    if not impact.eligible:
        raise ValueError(impact.reason)
