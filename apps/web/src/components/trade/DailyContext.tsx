"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, RefreshCw } from "lucide-react";
import type { ApiDailyRecap, ApiMarketClose, ApiRecapFact } from "@pgc-ai/api-contract";
import { useAuthStore } from "@/stores/useAuthStore";
import { request } from "@/lib/httpClient";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { thesisLabels, tradeTime, type Account } from "./journal";
import type { dailyStats } from "./dailyModel";

type Stats = ReturnType<typeof dailyStats>;
const times = (at: string) => tradeTime(new Date(at)).slice(11, 16);

function closeLine(close: ApiMarketClose) {
  if (close.state !== "closed")
    return {
      pending: "尚未收盘核对",
      rest: "休市",
      calendar: "交易日历暂缺",
      missing: "缺少当日收盘记录",
    }[close.state];
  return (
    [
      close.pct != null ? "上证 " + fmtPct(close.pct) : "",
      close.turnover != null ? "成交 " + fmtPrice(close.turnover, 0) + " 亿" : "",
      close.up != null ? close.up + " 家涨停" : "",
      close.down != null ? close.down + " 家跌停" : "",
    ]
      .filter(Boolean)
      .join(" · ") || "收盘数据不完整"
  );
}

function Group({ label, facts, total }: { label: string; facts: ApiRecapFact[]; total: number }) {
  if (!facts.length) return null;
  return (
    <section className="space-y-1.5">
      <strong className="text-ink1">
        {label} · <b className="font-mono-num">{total}</b>
      </strong>
      {total > facts.length && (
        <span>
          　列出{label === "提醒" ? "优先级较高的" : "最新的"} {facts.length} 项
        </span>
      )}
      {facts.map((f, i) => (
        <article key={i} className="break-words rounded-xl bg-panel px-3 py-2">
          <div className="flex flex-wrap items-center gap-x-2">
            <time dateTime={f.at}>{times(f.at)}</time>
            <span className="text-ink1">{f.label}</span>
            <span className="font-mono-num">{f.symbol.split(".")[0]}</span>
            {f.version != null && <span className="ml-auto">第 {f.version} 版</span>}
            {f.read != null && <span className="ml-auto">{f.read ? "已读" : "未读"}</span>}
          </div>
          <p>{f.text}</p>
        </article>
      ))}
    </section>
  );
}

export function DailyContext({
  day,
  account,
  changes,
}: {
  day: string;
  account: Account;
  changes: Stats["changes"];
}) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const query = useQuery({
    queryKey: ["user", owner, "recap", account, day],
    queryFn: ({ signal }) =>
      request<ApiDailyRecap>("/user/trades/recap?day=" + day + "&account=" + account, { token, signal }),
    enabled: !!owner && !!token,
    gcTime: 0,
    staleTime: 10_000,
    retry: false,
  });
  const data = query.data;
  if (query.isError)
    return (
      <button className="desk-button !text-gold" onClick={() => void query.refetch()}>
        依据暂未取到，可继续复盘。点此重试
      </button>
    );
  if (!data) return <p role="status">正在核对当天记录…</p>;
  return (
    <div className="space-y-1 text-ink2">
      <div className="flex items-center gap-1">
        <span className="min-w-0 flex-1 font-mono-num">{closeLine(data.close)}</span>
        <button
          className="desk-button"
          aria-label="刷新当日依据"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          <RefreshCw size={13} className={query.isFetching ? "animate-spin" : ""} />
        </button>
      </div>
      <details className="group">
        <summary className="flex min-h-8 cursor-pointer list-none flex-wrap items-center gap-x-2">
          <span className="inline-flex items-center gap-1 text-optic">
            当日依据 <ChevronDown size={13} className="transition-transform group-open:rotate-180" />
          </span>
          {account === "actual" ? (
            <>
              <span>预案 {data.plans_total}</span>
              <span>研究 {data.notes_total}</span>
              <span>
                提醒已读 {data.alerts_read}/{data.alerts_total}
              </span>
            </>
          ) : (
            <span>模拟组合</span>
          )}
          {!!changes.length && <span>判断复核 {changes.length}</span>}
        </summary>
        <div className="space-y-3 pt-1">
          <p>
            收盘数据按所选日期核对，时间均为北京时间。
            {account === "actual"
              ? "预案、研究和提醒按本人全部 A 股组合归集，已读状态截至本次查询。"
              : "模拟复盘不带入真实组合或个人提醒。"}
          </p>
          {changes.length > 0 && (
            <Group
              total={changes.length}
              label="本组合复核"
              facts={changes.slice(0, 8).map((r) => ({ ...r, label: r.name, text: thesisLabels[r.thesis] }))}
            />
          )}
          {data.close.state === "closed" && (
            <div className="flex flex-wrap gap-2">
              <Link className="desk-button !text-optic" href={"/review?day=" + day}>
                核对当日市场
              </Link>
              <Link className="desk-button !text-optic" href={"/review?tab=signals&day=" + day}>
                查看信号复盘
              </Link>
            </div>
          )}
          <Group label="预案" total={data.plans_total} facts={data.plans} />
          <Group label="研究" total={data.notes_total} facts={data.notes} />
          <Group label="提醒" total={data.alerts_total} facts={data.alerts} />
          <Group label="当天处理" total={data.responses_total} facts={data.responses} />
        </div>
      </details>
    </div>
  );
}
