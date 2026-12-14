"""Project manual work results to bounded, operator-readable state and counters."""

from __future__ import annotations

import time
from typing import Any
from uuid import uuid4

from app.infra.worker_commands import Status
from app.utils.math_safe import safe_float

Row = dict[str, Any]


def _number(row: Row, key: str) -> int:
    return max(0, int(safe_float(row.get(key))))


def classify(action: str, result: Row | None) -> tuple[Status, str]:
    if not result:
        return "failed", "没有收到可核对的结果"
    state = result.get("status")
    source = result.get("source")
    reason = result.get("reason")
    if result.get("queued"):
        return "queued", "已排队，等待后台执行"
    if (
        source == "starter"
        or reason in ("offline", "meoz_key_missing", "no_meoz_key")
        or result.get("mode") == "unavailable"
    ):
        return "skipped", "行情源未配置，保留现有记录"
    if source in ("cache", "fallback", "read_only_olap") or reason in (
        "already_archived",
        "cached_ttl",
        "read_only_olap",
    ):
        return "skipped", "本次沿用已有记录，没有更新"
    if result.get("skipped"):
        return "skipped", "本次未执行，保留现有记录"
    if state in ("failed", "error") or result.get("ok") is False or result.get("error"):
        return "failed", "暂无可验证的行情" if reason == "no_market_data" else "未能完成，请核对数据检查结果"
    if state == "partial" or result.get("warnings") or result.get("warning"):
        return "partial", "部分内容未能更新，请核对数据覆盖"
    if result.get("synced") is False:
        return "skipped", "未取得新数据，保留现有记录"
    if action == "sync_directory":
        count = _number(result, "synced")
        return ("done", f"同步 {count} 只股票") if count else ("skipped", "未收到新的股票目录")
    if action in ("screener_refresh", "backfill_120d", "backfill_250d"):
        window = result.get("window") or result
        if not window.get("synced"):
            return "skipped", "未取得新的选股行情"
        days = _number(window, "daily_days_fetched")
        if not days:
            return "skipped", "已核对本地行情，没有新增交易日"
        return "done", f"更新 {days} 个交易日的行情"
    if action == "intel_refresh":
        current = result.get("intraday") or result
        hot, news = _number(current, "hot_count"), _number(current, "news_count")
        boards = _number(result, "lhb_count")
        if not (boards + hot + news + _number(result, "seat_count") + _number(result, "anomaly_count")):
            return "skipped", "未取得新的情报记录"
        summary = f"人气 {hot} 条 · 快讯 {news} 条"
        if "intraday" in result:
            summary += f" · 龙虎榜 {boards} 条"
        return "done", summary
    if action == "full_sync":
        count = _number(result, "synced_quotes")
        pulse = _number(result, "synced_pulse_days")
        if count or pulse:
            return "done", f"行情 {count} 条 · 情绪 {pulse} 天"
        return "skipped", "未取得新的行情"
    if action == "strategy_evolution":
        n = _number(result, "strategies_verified")
        if not n:
            return "skipped", "未取得可验证的策略"
        text = f"验证 {n} 套 · {_number(result, 'history_days')} 天 · 新建议 {_number(result, 'proposals_generated')} 项"
        if result.get("local_only"):
            text += " · 行情未更新，使用本地记录"
        if result.get("model_skipped"):
            text += " · 未取得模型复核"
        return ("partial" if result.get("local_only") or result.get("model_skipped") else "done"), text
    if action == "rescan_strategy_version":
        return "done", f"复核 {_number(result, 'picks_count')} 条信号"
    if action == "kol_sync":
        return (
            "done",
            f"读取 {_number(result, 'fetched_posts')} 篇 · 保存 {_number(result, 'saved_reviews')} 篇",
        )
    if action == "lhb_seat_backfill":
        return "done", f"补齐 {_number(result, 'fetched_days')} 天 · {_number(result, 'saved_seats')} 条席位"
    return "done", "已执行"


def finish_manual(runtime: Any, action: str, result: Row, started: float) -> None:
    """Also record direct, single-machine runs so the two deployment modes have one UI."""
    state, note = classify(action, result)
    result["outcome"] = state
    result["outcome_note"] = note
    if state == "queued":
        queued = result.get("command")
        if isinstance(queued, dict):
            result["command_id"] = queued.get("command_id")
        return
    stamp = time.time() - max(0, time.perf_counter() - started)
    cmd = {
        "command_id": uuid4().hex,
        "action": action,
        "queued_at": stamp,
        "started_at": stamp,
        "scheduled": False,
    }
    if runtime.record_command(cmd, state, note, append=True):
        result["command_id"] = cmd["command_id"]
