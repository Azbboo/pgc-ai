"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import type { ApiQueueCounts } from "@pgc-ai/api-contract";
import { useAuthStore } from "@/stores/useTerminalStore";
import { adminRequest } from "@/lib/adminApi";
import { stamp } from "./model";
import css from "./style.module.css";

export function waited(seconds: number | null) {
  if (seconds === null || !Number.isFinite(seconds) || seconds < 0) return "—";
  if (seconds < 60) return seconds + " 秒";
  if (seconds < 3600) return Math.floor(seconds / 60) + " 分 " + (seconds % 60) + " 秒";
  return Math.floor(seconds / 3600) + " 小时 " + Math.floor((seconds % 3600) / 60) + " 分";
}

function Load({ q }: { q: ApiQueueCounts }) {
  const causes = Object.entries(q.causes);
  const work = [
    ["已到执行时间", q.ready],
    ["执行中", q.running],
    ["等待当日收盘", q.deferred],
    ["尚未到期", q.scheduled],
    ["成员暂停", q.paused],
    ["待后台收尾", q.stale],
  ] as const;
  const range = Math.max(...work.map(([, n]) => n), 1);
  const deliveries = [
    ["平台模型", q.platform],
    ["个人模型", q.personal],
    ["本地规则", q.rules],
    ["执行失败", q.failed_24h],
    ["条件受阻", q.blocked_24h],
    ["发起重试", q.retries_24h],
    ["退还预留", q.released_24h],
  ] as const;
  return (
    <>
      <section className={css.flow}>
        <div className={css.headline}>
          <div>
            可执行队列<strong>{q.ready}</strong>
            <p>其中优先处理 {q.urgent} 个</p>
          </div>
          <div>
            等待满五分钟<strong data-warn={q.delayed > 0}>{q.delayed}</strong>
            <p>最长等待 {waited(q.oldest_seconds)}</p>
          </div>
          <div>
            预留待退还<strong data-warn={q.refunds > 0}>{q.refunds}</strong>
            <p>仅计已标记退还的任务次数</p>
          </div>
        </div>
        <div className={css.counts}>
          {work.map(([label, n]) => (
            <div key={label}>
              <span>{label}</span>
              <span>
                <i style={{ width: (100 * n) / range + "%" }} />
              </span>
              <b>{n}</b>
            </div>
          ))}
        </div>
      </section>
      <div className={css.twins}>
        <section className={css.summary}>
          <div className={css.row}>
            <b>需要处理的任务</b>
            <span>
              受阻 {q.blocked}　失败 {q.failed}
            </span>
          </div>
          {causes.length ? (
            causes.map(([key, n]) => (
              <div key={key} className={css.reason}>
                {key}
                <b>{n}</b>
              </div>
            ))
          ) : (
            <p>当前没有受阻或失败的有效任务。</p>
          )}
          {q.stale > 0 && (
            <p className="text-gold">另有 {q.stale} 个任务已超时、到期或账号状态变化，等待后台确认结束。</p>
          )}
          <p>成员可在个人研究任务中修改或重试。此处只提供数量与原因，不展示私人内容。</p>
        </section>
        <section className={css.summary}>
          <b>过去 24 小时</b>
          {deliveries.map(([label, n], i) => (
            <div key={label} className={css.reason}>
              {label}
              {i < 3 ? " · 交付报告" : ""}
              <b>{n}</b>
            </div>
          ))}
          <p>按交付或操作次数累计。一次重试可产生多个事件，不计入独立成员人数。</p>
        </section>
      </div>
      <details className={css.summary}>
        <summary>如何查找等待原因</summary>
        <p>
          研究任务需到达执行时间且账号有效才能进入可执行队列。等待当日收盘的任务会在取得有效行情后再核对。尚未到期的定时研究不属于积压。
        </p>
        <p>
          如长时间没有新交付，先核对{" "}
          <Link href="/admin/data" className="text-optic">
            行情质量
          </Link>{" "}
          和
          <Link href="/admin/ai-usage" className="text-optic">
            {" "}
            平台预算
          </Link>
          ，再检查后台任务是否仍在运行。独立质量评测不计入此处。
        </p>
      </details>
    </>
  );
}

export function QueueView() {
  const [live, setLive] = useState(true);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const query = useQuery({
    queryKey: ["admin-research-queue", owner],
    gcTime: 0,
    enabled: !!owner,
    retry: false,
    queryFn: () => adminRequest<ApiQueueCounts>("/admin/research/queue"),
    refetchInterval: live ? 30_000 : false,
  });
  return (
    <div className={css.shell}>
      <div className={css.row}>
        <span className="font-mono-num text-ink2">
          {query.data ? "北京时间 " + stamp(query.data.as_of) : "研究任务"}
        </span>
        <div className={css.tools}>
          <button className="desk-button" aria-pressed={live} onClick={() => setLive(!live)}>
            每 30 秒更新
          </button>
          <button className="desk-button" onClick={() => void query.refetch()} disabled={query.isFetching}>
            <RefreshCw size={13} />
            刷新
          </button>
        </div>
      </div>
      {query.isPending && <p role="status">正在汇总研究任务…</p>}
      {query.isError && (
        <p role="alert" className="text-gold">
          读取失败，请刷新重试。{query.data ? "当前保留上次结果。" : ""}
        </p>
      )}
      {query.data && <Load q={query.data} />}
    </div>
  );
}
