"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FileWarning, RefreshCw } from "lucide-react";
import type { ApiClientErrorItem } from "@pgc-ai/api-contract";
import { adminApi } from "@/lib/adminApi";
import { sanitizeErrorRoute } from "@/lib/clientErrorTelemetry";
import { useAuthStore } from "@/stores/useAuthStore";
import { opsText, opsTime } from "./opsDiagnostics";

const labels: Record<ApiClientErrorItem["source"], string> = {
  error_boundary: "页面异常", window_error: "脚本异常", unhandled_rejection: "异步异常",
};

function ErrorRecord({ item }: { item: ApiClientErrorItem }) {
  const stack = opsText(item.stack_summary.trim(), 600);
  return (
    <li className="grid min-w-0 gap-x-3 gap-y-1.5 py-2.5 leading-relaxed [overflow-wrap:anywhere] lg:grid-cols-[minmax(0,1fr)_minmax(9rem,18%)_auto]">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded border border-hairline bg-subtle px-1.5 text-[11px]">{labels[item.source]}</span>
          <span className="min-w-0 font-mono-num text-ink2">{opsText(sanitizeErrorRoute(item.route))}</span>
        </div>
        <p className="mt-1">{opsText(item.message)}</p>
        {stack && (
          <details className="mt-1">
            <summary className="w-fit cursor-pointer text-optic hover:underline">查看异常摘要</summary>
            <pre className="mt-1 whitespace-pre-wrap rounded-md bg-subtle p-2 font-mono-num text-ink2">{stack}</pre>
          </details>
        )}
      </div>
      <div className="flex flex-wrap gap-x-2 text-ink2 lg:block">
        <span className="text-ink1">{opsText(item.username) || "未知用户"}</span>
        <span className="lg:block">{opsText(item.device_label) || "未知设备"}</span>
      </div>
      <time dateTime={item.created_at} className="font-mono-num tabular-nums text-ink2">{opsTime(item.created_at)}</time>
    </li>
  );
}

export function OpsClientErrorsCard() {
  const generation = useAuthStore((s) => s.generation);
  const client = useQueryClient();
  const { data, isError, isFetching, refetch } = useQuery({
    queryKey: ["ops-client-errors", generation], queryFn: () => adminApi.getClientErrors(),
    refetchInterval: 60_000, gcTime: 0,
  });
  function refresh() {
    void refetch();
    void client.invalidateQueries({ queryKey: ["ops-alerts", generation] });
  }
  return (
    <section aria-label="前端异常记录" className="panel-card space-y-2 p-4 text-xs text-ink1">
      <div className="flex flex-wrap items-center gap-2">
        <FileWarning size={16} className="text-optic" />
        <h2 className="text-sm font-bold">前端异常记录</h2>
        {data && <span className="font-mono-num tabular-nums text-ink2">近 24 小时 {data.total_24h} 条</span>}
        <button type="button" className="desk-button ml-auto" aria-label="刷新前端异常记录" disabled={isFetching}
          onClick={refresh}><RefreshCw size={14} />刷新</button>
      </div>
      {isError && <p role="alert" className="text-gold">异常记录更新失败，请刷新重试。</p>}
      {!data && !isError && <p role="status" className="text-ink2">正在读取异常记录…</p>}
      {data && !data.items.length && <p className="border-t border-hairline pt-3 text-ink2">近 24 小时暂无页面异常记录</p>}
      {!!data?.items.length && (
        <ul className="desk-scroll max-h-80 divide-y divide-hairline overflow-y-auto border-t border-hairline">
          {data.items.map((item) => <ErrorRecord key={item.event_id} item={item} />)}
        </ul>
      )}
    </section>
  );
}
