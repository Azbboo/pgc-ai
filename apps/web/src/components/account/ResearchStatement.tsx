"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import type { ApiResearchStatement, ApiStatementEntry, ApiQuotaWindow } from "@pgc-ai/api-contract";
import { ArrowUpRight, RefreshCw } from "lucide-react";
import { request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { fmtDateStr } from "./membershipTime";

const state: Record<ApiResearchStatement["platform"], string> = {
  unavailable: "平台研究服务暂不可用",
  budget: "本期平台预算已满",
  limited: "可用点数已耗尽",
  within: "平台额度可用",
};
const sources: Record<ApiStatementEntry["source"], string> = {
  personal: "个人服务",
  platform: "平台模型",
  rules: "规则核验",
  request: "即时请求",
};
const labels: Record<ApiStatementEntry["status"], string> = {
  held: "已预留",
  pending: "待预留",
  refund: "退回中",
  released: "已释放",
  delivered: "已交付",
  failed: "未交付",
  denied: "已限流",
  unbilled: "未计点",
};

function WindowUsage({ title, value }: { title: string; value: ApiQuotaWindow }) {
  return (
    <div className="min-w-0">
      <p className="flex flex-wrap items-baseline gap-1.5">
        <span className="text-ink2">{title}剩余</span>
        <strong className="font-mono-num text-lg text-ink1">
          {value.limit === null ? "不限" : Math.max(0, value.limit - value.used)}
        </strong>
        {value.limit !== null && <span className="font-mono-num">/ {value.limit} 点</span>}
      </p>
      {value.limit !== null && (
        <p className="text-[11px]">
          {value.reset ? (
            <>
              <span className="font-mono-num">{fmtDateStr(value.reset)}</span> 重置
            </>
          ) : value.limit ? (
            "首次使用后开始计时"
          ) : (
            "当前无额度"
          )}
        </p>
      )}
    </div>
  );
}

function Statement({ owner, token }: { owner: string; token: string }) {
  const hidden = useTerminalStore((s) => s.hideResearch || s.privacyMode || s.hideSymbols);
  const settings = useTerminalStore((s) => s.setSettingsModalOpen);
  const query = useQuery({
    queryKey: ["account", "research-usage", owner],
    queryFn: ({ signal }) => request<ApiResearchStatement>("/account/research-usage", { token, signal }),
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: 30000,
  });
  const data = query.data;
  return (
    <section aria-label="研究额度" className="panel-card space-y-3 p-4 text-xs leading-5 text-ink2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h3 className="text-sm font-bold text-ink1">研究额度</h3>
        {data && !query.isError && (
          <span className={data.platform === "within" ? "text-optic" : "text-gold"}>
            {state[data.platform]}
          </span>
        )}
        <div className="ml-auto flex items-center gap-2">
          <button type="button" className="desk-button" onClick={() => settings(true)}>
            服务设置
          </button>
          <button
            type="button"
            aria-label="刷新研究额度"
            className="desk-button"
            disabled={query.isFetching}
            onClick={() => void query.refetch()}
          >
            <RefreshCw size={14} className={query.isFetching ? "animate-spin" : ""} />
          </button>
        </div>
      </div>
      {query.isError ? (
        <p role="alert">用量加载失败，请刷新重试。</p>
      ) : !data ? (
        <p role="status">正在核对额度…</p>
      ) : (
        <>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(min(190px,100%),1fr))] gap-3 rounded-subtle bg-subtle px-4 py-3">
            <WindowUsage title="本小时" value={data.hour} />
            <WindowUsage title="本日" value={data.day} />
            <div>
              <p>
                任务预留{" "}
                <strong className="font-mono-num text-lg text-optic">{data.open_reservations}</strong> 点
              </p>
              <p className="text-[11px]">交付后结算，取消或失败释放</p>
            </div>
          </div>
          <p>个人服务另行计费，规则核验不消耗模型点数。平台模型暂停时，图表、提醒和个人记录仍可使用。</p>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            {data.prices.slice(0, 3).map((price) => (
              <span key={price.title}>
                {price.title} <b className="font-mono-num text-ink1">{price.points}</b> 点
                {price.available === false ? " · 暂不可用" : ""}
              </span>
            ))}
          </div>
          <details>
            <summary className="cursor-pointer select-none text-optic">即时问答等其他任务的预计消耗</summary>
            <div className="mt-2 grid grid-cols-[repeat(auto-fit,minmax(min(150px,100%),1fr))] gap-x-5 gap-y-2 rounded-subtle bg-subtle px-3 py-2">
              {data.prices.slice(3).map((price) => (
                <p key={price.title} className="flex justify-between">
                  {price.title} <b className="font-mono-num text-ink1">{price.points} 点</b>
                </p>
              ))}
            </div>
          </details>
          {hidden ? (
            <p>已遮挡研究用量明细</p>
          ) : (
            !!data.recent.length && (
              <details>
                <summary className="cursor-pointer select-none text-optic">
                  近 {data.recent.length} 条用量明细
                </summary>
                <ol className="mt-2 max-h-72 space-y-1 overflow-auto overscroll-contain">
                  {data.recent.map((entry, i) => (
                    <li
                      key={entry.when + i}
                      className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-subtle bg-subtle px-3 py-2"
                    >
                      <span className="font-mono-num text-[11px]">{fmtDateStr(entry.when)}</span>
                      {entry.task ? (
                        <Link
                          prefetch={false}
                          className="inline-flex items-center gap-1 font-semibold text-optic hover:underline"
                          href={"/agent?mode=study&job=" + encodeURIComponent(entry.task)}
                        >
                          {entry.title}
                          <ArrowUpRight size={12} />
                        </Link>
                      ) : (
                        <span className="text-ink1">{entry.title}</span>
                      )}
                      <span>
                        {sources[entry.source]} · {labels[entry.status]}
                      </span>
                      <span className="font-mono-num ml-auto">
                        {entry.status === "held" || entry.status === "refund"
                          ? "预留 " + entry.reserved
                          : entry.status === "pending"
                            ? "预计 " + entry.reserved
                            : "实扣 " + entry.charged}{" "}
                        点
                      </span>
                    </li>
                  ))}
                </ol>
              </details>
            )
          )}
        </>
      )}
    </section>
  );
}

export function ResearchStatement() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  if (!owner || !token) return null;
  return <Statement key={owner} owner={owner} token={token} />;
}
