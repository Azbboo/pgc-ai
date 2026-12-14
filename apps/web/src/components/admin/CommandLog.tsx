"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check, CircleAlert, Clock3, Loader2, RefreshCw } from "lucide-react";
import type { ApiCommandHistory, ApiCommandReceipt } from "@pgc-ai/api-contract";
import { useAuthStore } from "@/stores/useTerminalStore";
import { adminRequest } from "@/lib/adminApi";

export const states = {
  queued: "已排队",
  running: "执行中",
  done: "完成",
  failed: "失败",
  skipped: "未更新",
  partial: "部分完成",
  expired: "超时",
} satisfies Record<ApiCommandReceipt["state"], string>;
const strategies = new Set(["strategy_evolution", "rescan_strategy_version"]);
const active = (r: ApiCommandReceipt) => r.state === "queued" || r.state === "running";
const clock = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  hourCycle: "h23",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});
const time = (value: number) => clock.format(new Date(1000 * value));
type Props = {
  strategy?: boolean;
  refresh: number;
  onSettled: () => void;
};

function Row({ r }: { r: ApiCommandReceipt }) {
  const icon = active(r) ? (
    r.state === "queued" ? (
      <Clock3 size={13} />
    ) : (
      <Loader2 size={13} className="animate-spin" />
    )
  ) : r.state === "done" ? (
    <Check size={13} />
  ) : (
    <CircleAlert size={13} />
  );
  const tone = active(r)
    ? "text-optic"
    : r.state === "done"
      ? "text-ink1"
      : r.state === "failed"
        ? "text-up"
        : "text-gold";
  return (
    <details className="group rounded-xl px-2 py-1.5 hover:bg-subtle open:bg-subtle">
      <summary className="grid cursor-pointer list-none grid-cols-[6rem_1fr_auto] items-center gap-x-2 gap-y-1 sm:grid-cols-[6rem_8rem_minmax(0,1fr)_auto]">
        <span className={"flex items-center gap-1.5 " + tone}>
          {icon}
          {states[r.state]}
        </span>
        <span className="text-ink1">{r.label}</span>
        <span className="col-span-3 row-start-2 text-ink2 sm:col-span-1 sm:row-start-auto">{r.note}</span>
        <time className="font-mono-num text-[11px] text-ink2">{time(r.queued_at)}</time>
      </summary>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 pb-1 text-[11px] text-ink2">
        <span>{r.scheduled ? "后台处理" : "直接处理"}</span>
        <span>
          提交 <time className="font-mono-num">{time(r.queued_at)}</time>
        </span>
        {r.started_at && (
          <span>
            开始 <time className="font-mono-num">{time(r.started_at)}</time>
          </span>
        )}
        {r.finished_at && (
          <span>
            结束 <time className="font-mono-num">{time(r.finished_at)}</time>
          </span>
        )}
        {r.published != null && <span>{r.published ? "快照已发布" : "快照未发布"}</span>}
        <span>
          编号 <span className="font-mono-num">{r.command_id.slice(0, 10)}</span>
        </span>
      </div>
    </details>
  );
}

export function CommandLog({ strategy = false, refresh, onSettled }: Props) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const [expanded, setExpanded] = useState(false);
  const waiting = useRef(new Set<string>());
  const include = (r: ApiCommandReceipt) => !strategy || strategies.has(r.action);
  const history = useQuery({
    queryKey: ["manual-jobs", owner, refresh],
    gcTime: 0,
    retry: 1,
    queryFn: ({ signal }) => adminRequest<ApiCommandHistory>("/admin/quality/commands", { signal }),
    refetchInterval: (q) => (q.state.data?.items.some((r) => include(r) && active(r)) ? 3500 : false),
  });
  useEffect(() => {
    if (!history.data) return;
    const relevant = history.data.items.filter((r) => !strategy || strategies.has(r.action));
    const settled = relevant.some((r) => waiting.current.has(r.command_id) && !active(r));
    waiting.current = new Set(relevant.filter(active).map((r) => r.command_id));
    if (settled) onSettled();
  }, [history.data, strategy, onSettled]);
  const rows = history.data?.items.filter(include) ?? [];
  const pending = rows.filter(active);
  const limit = strategy ? 2 : 5;
  const recent = expanded
    ? rows
    : [...pending, ...rows.filter((r) => !active(r)).slice(0, Math.max(0, limit - pending.length))];
  if (strategy && !rows.length && !history.isError) return null;
  return (
    <section className="min-w-0 rounded-2xl bg-panel/75 p-2 text-xs" aria-label="手动任务记录">
      <header className="flex flex-wrap items-center gap-2 px-2 py-1">
        <span className="text-ink2">近 24 小时 · 手动任务</span>
        {!!pending.length && <span className="text-optic">{pending.length} 项未结束</span>}
        <button
          className="desk-button ml-auto"
          onClick={() => void history.refetch()}
          title="刷新任务记录"
          aria-label="刷新任务记录"
        >
          <RefreshCw size={13} className={history.isFetching ? "animate-spin" : ""} />
        </button>
      </header>
      {history.isError && (
        <p role="alert" className="p-2 text-gold">
          未能读取最新状态，请刷新记录后核对。
        </p>
      )}
      {!rows.length && !history.isError && (
        <p className="p-2 text-ink2">{history.isFetching ? "正在读取…" : "暂无手动任务"}</p>
      )}
      <div className="max-h-64 overflow-auto">
        {recent.map((r) => (
          <Row key={r.command_id} r={r} />
        ))}
      </div>
      {rows.length > limit && (
        <button className="desk-button" onClick={() => setExpanded(!expanded)} aria-expanded={expanded}>
          {expanded ? "收起" : "查看全部 " + rows.length + " 条"}
        </button>
      )}
    </section>
  );
}
