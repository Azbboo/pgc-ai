"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { api } from "@/lib/api";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";

const warning = "盘中行情数据暂未更新，请勿按过期价格做交易决策；点击重新检测";

export function FeedFreshnessIndicator({ discoveryDay }: { discoveryDay?: string | null }) {
  const marketMode = useTerminalStore((s) => s.marketMode);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const streamMode = useRealtimeTickStore((s) => s.streamMode);
  const setStreamMode = useRealtimeTickStore((s) => s.setStreamMode);
  const wsConnected = useRealtimeTickStore((s) => s.wsConnected);
  const sessionLabel = useRealtimeTickStore((s) => s.sessionLabel);
  const enabled = marketMode === "CN_A" && !discoveryDay;
  const healthQuery = useQuery({
    queryKey: ["system-health"],
    queryFn: () => api.health(),
    refetchInterval: 60_000,
    staleTime: 30_000,
    enabled,
    retry: false,
  });
  if (!enabled) return null;
  const freshness = healthQuery.isError ? null : healthQuery.data?.intraday_freshness;
  if (freshness?.is_trading_session === true && freshness.status === "stale") {
    const seconds = freshness.stale_seconds;
    const label = seconds != null && Number.isFinite(seconds) && seconds >= 60
      ? `行情停更 ${Math.floor(seconds / 60)}分` : "行情暂未更新";
    return (
      <button
        type="button"
        title={warning}
        aria-label={warning}
        className="font-mono-num flex h-[30px] shrink-0 items-center gap-1 whitespace-nowrap rounded-md border border-gold/45 bg-gold/10 px-1.5 text-xs font-semibold text-gold hover:bg-gold/15 sm:px-2"
        onClick={() => {
          void healthQuery.refetch();
          pushToast({ title: "行情连接复检中", description: "如持续停更请勿参考当前延迟报价", tone: "info" });
        }}
      >
        <AlertTriangle size={13} strokeWidth={1.75} aria-hidden />
        <span className="hidden sm:inline">{label}</span>
        <span className="sm:hidden">停更</span>
      </button>
    );
  }
  return (
    <button
      type="button"
      onClick={() => setStreamMode(streamMode === "LIVE" ? "REVIEW" : "LIVE")}
      title="切换行情推送与静默浏览"
      className="hidden h-[30px] shrink-0 items-center gap-2 whitespace-nowrap rounded-md px-1.5 text-xs text-ink2 transition-colors hover:bg-subtle hover:text-ink1 md:flex"
    >
      <span className={`h-1.5 w-1.5 rounded-full ${streamMode === "LIVE" && wsConnected ? "bg-statusSuccess" : "bg-ink2/60"}`} />
      {streamMode === "LIVE" ? sessionLabel : "静默模式"}
    </button>
  );
}
