"""Bounded, observable manual work. Receipts never include arguments or raw errors."""

from __future__ import annotations

import json
import time
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError

from app.infra.redis_keys import WORKER_COMMAND_QUEUE_KEY as QUEUE
from app.infra.redis_keys import WORKER_COMMANDS_CHANNEL

RECENT = "pgc:ops:recent"
PREFIX = "pgc:ops:job:"
KEEP = 86400
LIMIT = 64
MAX_WAIT = 3600
ACTIONS = {
    "sync_directory": "同步股票目录",
    "screener_refresh": "更新选股行情",
    "full_sync": "更新近 20 日行情",
    "intel_refresh": "更新市场情报",
    "strategy_evolution": "验证策略",
    "rescan_strategy_version": "复核版本",
    "kol_sync": "更新公开观点",
    "kol_backfill": "跟踪公开观点",
    "lhb_seat_backfill": "补齐席位记录",
    "auction_run": "核对竞价",
    "auction_backfill": "回查竞价",
    "backfill_120d": "补齐历史行情",
    "backfill_250d": "补齐年度行情",
}
Status = Literal["queued", "running", "done", "partial", "skipped", "failed", "expired"]
Data = dict[str, Any]


class CommandUnavailable(RuntimeError):
    """Messages must always be safe to show to a platform operator."""


class CommandReceipt(BaseModel):
    command_id: str = Field(pattern="^[a-f0-9]{32}$")
    action: str
    label: str
    state: Status
    queued_at: float
    started_at: float | None = None
    finished_at: float | None = None
    note: str
    scheduled: bool = True
    published: bool | None = None


class CommandHistory(BaseModel):
    shared: bool
    items: list[CommandReceipt]


def dispatch(runtime: Any, action: str, payload: Data | None = None) -> Data:
    """An API process cannot send a message to another process through its own memory."""
    result = runtime.enqueue_worker_command(action, {**(payload or {}), "_require_shared": True})
    if not result:
        raise CommandUnavailable("任务未提交，后台暂不可用")
    return result


def _receipt(cmd: Data, state: Status, note: str, *, published: bool | None = None) -> CommandReceipt:
    now = time.time()
    return CommandReceipt(
        command_id=cmd["command_id"],
        action=cmd["action"],
        label=ACTIONS[cmd["action"]],
        state=state,
        queued_at=cmd["queued_at"],
        started_at=cmd.get("started_at"),
        finished_at=now if state not in ("queued", "running") else None,
        note=note,
        scheduled=cmd.get("scheduled", True),
        published=published,
    )


# One atomic decision for capacity, delivery and observation. A full queue never evicts older work.
_ENQUEUE = """
if redis.call('LLEN', KEYS[1]) >= tonumber(ARGV[1]) then return 0 end
redis.call('SET',KEYS[2],ARGV[2],'EX',ARGV[3])
redis.call('LPUSH',KEYS[3],KEYS[2])
redis.call('LTRIM',KEYS[3],0,127)
redis.call('EXPIRE',KEYS[3],ARGV[3])
redis.call('RPUSH',KEYS[1],ARGV[4])
redis.call('EXPIRE',KEYS[1],ARGV[5])
return 1
"""


class WorkerCommandsMixin:
    def enqueue_worker_command(self, action: str, payload: Data | None = None) -> Data:
        if action not in ACTIONS:
            raise CommandUnavailable("此操作暂不支持后台执行")
        args = dict(payload or {})
        shared = args.pop("_require_shared", False)
        if self._sync_client is None and (shared or self.redis_url):
            raise CommandUnavailable("未连接共享任务队列，未提交。请检查后台同步服务")
        msg = {**args, "command_id": uuid4().hex, "action": action, "queued_at": time.time()}
        raw = json.dumps(msg, ensure_ascii=False, allow_nan=False)
        record = _receipt(msg, "queued", "已提交，等候后台接收")
        key = PREFIX + record.command_id
        if self._sync_client is not None:
            try:
                accepted = self._sync_client.eval(
                    _ENQUEUE, 3, QUEUE, key, RECENT, LIMIT, record.model_dump_json(), KEEP, raw, MAX_WAIT
                )
            except Exception:
                raise CommandUnavailable("暂时无法确认提交结果，请先在任务记录核对") from None
            if accepted != 1:
                raise CommandUnavailable("任务已排满，请稍后再提交")
        else:
            with self._mem_lock:
                expires, items = self._mem_lists.get(QUEUE, (0, []))
                if expires < time.time():
                    items = []
                if len(items) >= LIMIT:
                    raise CommandUnavailable("任务已排满，请稍后再提交")
                self._mem_lists[QUEUE] = (time.time() + MAX_WAIT, [*items, raw])
                self._save_receipt(record, append=True)
        self.publish_event(msg, channel=WORKER_COMMANDS_CHANNEL)
        return msg

    def pop_worker_command(self, timeout_seconds: float = 1.0) -> Data | None:
        if self._sync_client is not None:
            try:
                if timeout_seconds > 0:
                    pair = self._sync_client.blpop([QUEUE], timeout=max(1, int(timeout_seconds)))
                    raw = pair[1] if pair else None
                else:
                    raw = self._sync_client.lpop(QUEUE)
            except Exception:
                return None
        else:
            with self._mem_lock:
                expires, items = self._mem_lists.get(QUEUE, (0, []))
                if expires < time.time() or not items:
                    return None
                raw = items.pop(0)
        if not raw:
            return None
        try:
            msg = json.loads(raw)
            if not isinstance(msg, dict) or msg.get("action") not in ACTIONS:
                return None
            if msg.get("queued_at") and time.time() - float(msg["queued_at"]) > MAX_WAIT:
                self.record_command(msg, "expired", "排队超过一小时，未执行")
                return None
            return msg
        except (ValueError, TypeError):
            return None

    def _save_receipt(self, record: CommandReceipt, *, append: bool) -> None:
        key = PREFIX + record.command_id
        if self._sync_client is not None:
            pipe = self._sync_client.pipeline()
            pipe.setex(key, KEEP, record.model_dump_json())
            if append:
                pipe.lpush(RECENT, key)
                pipe.ltrim(RECENT, 0, 127)
                pipe.expire(RECENT, KEEP)
            pipe.execute()
        elif not self.redis_url:
            with self._mem_lock:
                self._mem_cache[key] = (time.time() + KEEP, record.model_dump_json())
                if append:
                    _, previous = self._mem_lists.get(RECENT, (0, []))
                    for old in previous[127:]:
                        self._mem_cache.pop(old, None)
                    self._mem_lists[RECENT] = (time.time() + KEEP, [key, *previous[:127]])

    def record_command(
        self, cmd: Data, state: Status, note: str, *, published: bool | None = None, append: bool = False
    ) -> bool:
        """An unavailable receipt store must not lead to re-executing a completed mutation."""
        if not cmd.get("command_id"):
            return False
        if state == "running":
            cmd["started_at"] = time.time()
        try:
            self._save_receipt(_receipt(cmd, state, note, published=published), append=append)
        except Exception:
            return False
        return True

    def command_history(self) -> CommandHistory:
        now = time.time()
        if self._sync_client is not None:
            try:
                keys = self._sync_client.lrange(RECENT, 0, 127)
                rows = self._sync_client.mget(keys) if keys else []
            except Exception:
                raise CommandUnavailable("任务记录暂不可用，请稍后重试") from None
        elif self.redis_url:
            raise CommandUnavailable("任务记录暂不可用，请稍后重试")
        else:
            with self._mem_lock:
                _, keys = self._mem_lists.get(RECENT, (0, []))
                rows = [self._mem_cache.get(key, (0, None))[1] for key in keys]
        items = []
        for raw in rows:
            if not raw:
                continue
            try:
                item = CommandReceipt.model_validate_json(raw)
            except ValidationError:
                continue
            if item.action not in ACTIONS or item.queued_at < now - KEEP:
                continue
            if item.state == "queued" and now - item.queued_at > MAX_WAIT:
                item.state = "expired"
                item.note = "排队超过一小时，未收到执行回执。请核对数据后再提交"
            if item.state == "running" and item.started_at and now - item.started_at > MAX_WAIT:
                item.note = "执行超过一小时，尚无结束回执，请检查后台服务"
            items.append(item)
        return CommandHistory(shared=self._sync_client is not None, items=items)
