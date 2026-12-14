"""Portable member data. Only fields on this allowlist may cross the export boundary."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from typing import Any, Literal, Self

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.audit.logger import write_audit_log
from app.storage.duckdb_client import DuckDBClient

Area = Literal["watch", "research", "trades", "alerts", "workspace"]
TITLES = {
    "watch": "自选与观察",
    "research": "研究笔记与核验",
    "trades": "计划与交易",
    "alerts": "提醒与反馈",
    "workspace": "布局与偏好",
}
# The view names, physical tables, columns and sorting keys are application constants.
CATALOG: dict[str, list[tuple[str, str, str, str]]] = {
    "watch": [
        (
            "自选",
            "user_watchlists",
            "market,asset_class,symbol,group_name,sort_order,origin_type,created_at",
            "market,sort_order,symbol",
        ),
        (
            "观察池",
            "user_research_pool",
            "pool_id,symbol,name,source_tag,pattern_label,strike_low,strike_high,stop_price,target_price,lifecycle_stage,entry_mode,entry_price,entry_date,exit_reason",
            "pool_id",
        ),
        (
            "关注对象",
            "user_intel_follows",
            "target_type,target_key,target_name,note,last_seen_at,created_at",
            "created_at,follow_id",
        ),
    ],
    "research": [
        ("个人研究服务授权", "user_research_access", "revision,enabled,service_type,recorded_at", "revision"),
        (
            "跨市场判断与财报计划",
            "user_market_studies",
            "study_id,revision,us_symbol,cn_symbol,action,payload,recorded_at",
            "study_id,revision",
        ),
        (
            "持续投研任务",
            "user_research_jobs",
            "job_id,revision,status,spec,finished,spent,authorized_cost,scheduled_at,expires_at,created_at,updated_at",
            "job_id",
        ),
        (
            "投研操作",
            "user_research_actions",
            "job_id,revision,action,status,issue,payload,recorded_at",
            "job_id,revision",
        ),
        (
            "投研报告",
            "user_research_reports",
            "job_id,revision,cost,provider,captured_at,recorded_at,payload",
            "job_id,revision",
        ),
        (
            "投研用量",
            "user_research_billing",
            "job_id,provider,status,reserved,settled,issue,created_at,updated_at",
            "created_at,job_id",
        ),
        (
            "个人资料库",
            "user_research_materials",
            "material_id,revision,title,kind,symbol,archived,payload,recorded_at",
            "material_id,revision",
        ),
        (
            "个人研究方法",
            "user_method_versions",
            "method_id,revision,title,material_id,material_revision,active,payload,recorded_at",
            "method_id,revision",
        ),
        (
            "个人记忆",
            "user_research_memories",
            "memory_id,revision,category,symbol,content,evidence_kind,confirmed_at,enabled,recorded_at",
            "recorded_at,memory_id",
        ),
        (
            "论点版本",
            "user_thesis_versions",
            "note_id,revision,state,reason,payload,recorded_at",
            "note_id,revision",
        ),
        (
            "选股实验",
            "user_strategy_experiments",
            "experiment_id,revision,label,archived,specification,result,recorded_at",
            "experiment_id,revision",
        ),
        (
            "板块复核",
            "user_sector_reviews",
            "trade_date,level,sector_code,revision,outcome,reason,note,snapshot,recorded_at",
            "trade_date,level,sector_code,revision",
        ),
        (
            "研究档案",
            "user_research_notes",
            "note_id,symbol,title,horizon,thesis,counter_evidence,evidence,deadline,created_at,tracking,track_date,track_status,track_evidence,check_history,check_read_count,checked_at,share_title,share_summary,shared_at,direct_title,direct_summary,direct_at",
            "created_at,note_id",
        ),
        (
            "个人剪报",
            "intel_clips",
            "clip_id,trade_date,source_platform,author_name,title,raw_text,ai_summary,overall_stance,created_at",
            "created_at,clip_id",
        ),
        (
            "发现判断",
            "user_discovery_decisions",
            "event_id,revision,choice,comment_text,snapshot,recorded_at",
            "recorded_at,event_id",
        ),
        (
            "个人对话",
            "agent_messages",
            "market,symbol,agent_role,role,content,created_at",
            "created_at,msg_id",
        ),
        (
            "研究任务",
            "agent_runs",
            "market,trade_date,run_kind,symbol,query_text,status,brief_title,brief_summary,started_at,finished_at",
            "started_at,run_id",
        ),
        (
            "决策核验",
            "agent_decision_ledger",
            "market,trade_date,symbol,name,action_verdict,emotion_stage,ref_price,stop_price,audit_status,t1_open_pct,t1_close_pct,t1_high_pct,t3_close_pct,verdict_outcome,audit_note,audited_at",
            "trade_date,decision_id",
        ),
        (
            "个人经验",
            "agent_episodic_memories",
            "market,trade_date,title,lesson_type,lesson_text,is_active,created_at",
            "created_at,memory_id",
        ),
    ],
    "trades": [
        (
            "预案流程与提醒核对",
            "user_plan_measures",
            "plan_id,revision,generation,scenario,discovered_at,confirmed_at,tracked_at,recorded_at,conclusive,observed,alert_field,alert_result",
            "recorded_at,plan_id,revision",
        ),
        (
            "计划版本",
            "user_plan_versions",
            "plan_id,revision,symbol,action,payload,recorded_at",
            "plan_id,revision",
        ),
        ("账户与汇率", "user_capital_events", "revision,payload,recorded_at", "revision"),
        ("美股流水", "user_us_journal", "book_id,seq,payload,recorded_at", "book_id,seq"),
        ("交易流水", "user_trade_journal", "account,seq,payload,recorded_at", "account,seq"),
        (
            "观察计划",
            "user_battle_plan_meta",
            "symbol,plan_status,planned_pct,source_strategy,added_trade_date,alerts_mounted",
            "symbol",
        ),
        (
            "原有仓位与日志",
            "user_risk_book",
            "sop_regime,sop_theme,sop_picks_json,slots_json,trade_logs_json,updated_at",
            "updated_at",
        ),
        (
            "期权策略",
            "us_option_strategies",
            "strategy_id,underlying,strategy_name,strategy_type,legs_json,notes,created_at,updated_at",
            "created_at,strategy_id",
        ),
        (
            "期权记录",
            "us_option_positions",
            "position_id,strategy_group_id,underlying,contract_symbol,option_type,strike,expiration,side,contracts,entry_price,close_price,status,opened_at,closed_at,entry_note,review_note",
            "opened_at,position_id",
        ),
    ],
    "alerts": [
        (
            "盯盘条件",
            "monitor_rules",
            "market,symbol,name,rule_type,threshold,note,enabled,last_triggered_at,created_at",
            "created_at,rule_id",
        ),
        (
            "通知回执",
            "user_alert_history",
            "market,event_id,symbol,priority,payload,first_at,last_at,hits,read_at,snooze_until,feedback",
            "first_at,event_id",
        ),
        (
            "提醒处理记录",
            "user_alert_actions",
            "market,event_id,symbol,action,observed_at,hits,payload,snooze_until,recorded_at",
            "recorded_at,action_id",
        ),
        ("提醒偏好", "user_alert_preferences", "market,revision,payload,recorded_at", "market,revision"),
    ],
    "workspace": [
        ("参谋授权记录", "user_advisor_profile_versions", "revision,payload,recorded_at", "revision"),
        ("研究偏好", "user_research_preferences", "revision,payload,recorded_at", "revision"),
        (
            "选股偏好",
            "user_screen_preferences",
            "revision,enabled,exclusions,recorded_at",
            "revision",
        ),
        (
            "看盘布局",
            "user_workspace_profiles",
            "market,profile_id,revision,payload,recorded_at",
            "market,profile_id,revision",
        ),
        (
            "交易偏好",
            "user_trading_profiles",
            "capital_tier,primary_style,preferred_style,max_single_pos_pct,max_drawdown_alert_pct,enable_intraday_sentinel,enable_auction_check,auto_sync_enabled,sync_watchlist,sync_research_pool,sync_review_plan,watchlist_retention_days,updated_at",
            "updated_at",
        ),
    ],
}


class ExportSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    areas: list[Area] = Field(min_length=1, max_length=5)
    confirmed: bool

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len(set(self.areas)) != len(self.areas):
            raise ValueError("请勿重复选择")
        return self


def _portable(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _portable(v)
            for k, v in value.items()
            if not any(
                t in k.casefold()
                for t in ("hash", "token", "secret", "password", "api_key", "receipt", "user_id")
            )
        }
    if isinstance(value, list):
        return [_portable(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _expand(row: dict) -> dict:
    for k, value in row.items():
        if (
            k
            in {
                "payload",
                "spec",
                "snapshot",
                "check_history",
                "track_evidence",
                "evidence",
                "specification",
                "result",
                "exclusions",
            }
            or k.endswith("_json")
        ) and isinstance(value, str):
            try:
                row[k] = json.loads(value)
            except (TypeError, ValueError):
                pass
    return _portable(row)


def _where(table: str) -> str:
    if table == "agent_runs":
        return " WHERE owner_user_id=?"
    if table == "agent_episodic_memories":
        return " WHERE user_id=? AND scope<>'PLATFORM'"
    return " WHERE user_id=?"


def inventory(db: DuckDBClient, owner: str) -> list[dict]:
    return [
        {
            "key": area,
            "label": TITLES[area],
            "items": [
                {
                    "name": name,
                    "count": db.fetch_scalar("SELECT COUNT(*) FROM " + table + _where(table), [owner]),
                }
                for name, table, _, _ in views
            ],
        }
        for area, views in CATALOG.items()
    ]


def export_owned(db: DuckDBClient, owner: str, selection: ExportSelection) -> dict:
    if not selection.confirmed:
        raise HTTPException(400, "请确认本次导出的内容和保存位置")
    contents = {}
    count = 0
    for area in selection.areas:
        data = {}
        for name, table, cols, order in CATALOG[area]:
            sql = "SELECT " + cols + " FROM " + table + _where(table) + " ORDER BY " + order
            rows = db.fetchall_dicts(sql, [owner])
            data[name] = [_expand(r) for r in rows]
            count += len(rows)
        contents[TITLES[area]] = data
    write_audit_log(
        db,
        category="user_action",
        action="workspace_export",
        actor_user_id=owner,
        resource_type="personal_archive",
        resource_id="export",
        detail={"areas": selection.areas, "count": count},
    )
    return {"version": 1, "generated_at": datetime.now(UTC).isoformat(), "count": count, "data": contents}
