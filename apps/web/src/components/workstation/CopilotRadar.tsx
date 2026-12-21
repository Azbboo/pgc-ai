"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Radar, RefreshCw, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import type { FlashEvent, FlashFilter } from "@/types/terminal";

const KIND_LABELS = {
  IGNITE: { text: "早盘点火", cls: "bg-up/10 text-up" },
  BLEED: { text: "资金抽血", cls: "bg-purpleWarn/10 text-purpleWarn" },
  LAGGARD: { text: "午后跟风", cls: "bg-down/10 text-down" },
  ROTATION: { text: "板块轮动", cls: "bg-subtle text-ink2" },
};

const FILTERS: FlashFilter[] = ["ALL", "IGNITE", "BLEED", "LAGGARD"];

export function CopilotRadar({
  onAnalyze,
  busy,
}: {
  onAnalyze: (event: FlashEvent) => void;
  busy: boolean;
}) {
  const [filter, setFilter] = useState<FlashFilter>("ALL");
  const tradeDate = useTerminalStore((s) => s.rollingDays.at(-1)?.iso);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openMenu = useTerminalStore((s) => s.openStockContextMenu);
  const live = useRealtimeTickStore((s) => s.liveFlashes);

  const query = useQuery({
    queryKey: ["copilot", "radar", tradeDate],
    queryFn: () => api.themeAnomalies(tradeDate!),
    enabled: Boolean(tradeDate),
    staleTime: 30_000,
  });
  const events = new Map<string, FlashEvent>();
  for (const event of [...live, ...(query.data?.flash_events ?? [])]) {
    if (!events.has(event.event_id) && (filter === "ALL" || filter === event.anomaly_kind)) {
      events.set(event.event_id, event);
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col text-xs">
      <div className="border-b border-hairline px-3 py-3">
        <div className="mb-3 flex items-center justify-between text-ink2">
          <span className="font-mono-num">{tradeDate ?? "等待交易日"}</span>
          <button
            type="button"
            onClick={() => void query.refetch()}
            disabled={!tradeDate || query.isFetching}
            className="flex items-center gap-1 rounded-subtle hover:text-optic disabled:opacity-50"
          >
            <RefreshCw size={13} className={query.isFetching ? "motion-safe:animate-spin" : ""} />刷新
          </button>
        </div>
        <div className="flex items-center justify-between gap-1 rounded-card bg-subtle p-1">
          {FILTERS.map((id) => (
            <button
              key={id}
              type="button"
              onClick={() => setFilter(id)}
              aria-pressed={filter === id}
              className={`h-7 flex-auto whitespace-nowrap rounded-subtle transition-colors ${filter === id ? "bg-panel font-semibold text-optic shadow-sm" : "text-ink2 hover:text-ink1"}`}
            >
              {id === "ALL" ? "全部" : KIND_LABELS[id].text}
            </button>
          ))}
        </div>
      </div>

      <div className="min-h-0 flex-1 divide-y divide-hairline overflow-y-auto overscroll-contain">
        {events.size === 0 && (
          <div role="status" className="flex flex-col items-center gap-3 px-4 py-12 text-center text-ink2">
            <Radar size={30} className="text-optic" strokeWidth={1.5} />
            {!tradeDate ? "交易日暂不可用" : query.isPending ? "正在查找盘面异动…" :
              query.isError ? "异动加载失败" : "暂无符合条件的异动"}
          </div>
        )}

        {Array.from(events.values()).map((event) => {
          const badge = KIND_LABELS[event.anomaly_kind] ?? KIND_LABELS.ROTATION;
          const symbol = event.igniter_symbol;
          return (
            <article
              key={event.event_id}
              onContextMenu={(e) => {
                if (!symbol) return;
                e.preventDefault();
                openMenu({ x: e.clientX, y: e.clientY, symbol, name: event.sector_name });
              }}
              className="px-4 py-3.5 transition-colors hover:bg-subtle/50"
            >
              <button
                type="button"
                data-preview-symbol={symbol}
                onClick={() => symbol && selectStock(symbol, false)}
                disabled={!symbol}
                className="w-full rounded-subtle text-left disabled:cursor-default"
              >
                <span className="flex flex-wrap items-center gap-2">
                  <span className="font-mono-num text-ink2">{event.event_time}</span>
                  <span className={`rounded-subtle px-1.5 py-0.5 text-[11px] font-medium ${badge.cls}`}>{badge.text}</span>
                  <strong className="text-[13px] text-ink1">{event.sector_name}</strong>
                  <span className={`font-mono-num ml-auto font-semibold ${event.sector_gain_pct >= 0 ? "text-up" : "text-down"}`}>
                    {fmtPct(event.sector_gain_pct)}
                  </span>
                </span>
                <span className="mt-2 block text-[13px] leading-relaxed text-ink1">{event.headline}</span>
              </button>
              <div className="mt-2 flex items-center justify-between">
                {symbol ? (
                  <button
                    type="button"
                    className="font-mono-num flex items-center gap-1 text-ink2 hover:text-ink1"
                    title="切换到主图查看"
                    data-preview-symbol={symbol}
                    onClick={() => selectStock(symbol, false)}
                  >
                    {symbol}<ArrowUpRight size={12} />
                  </button>
                ) : <span className="text-ink2">板块异动</span>}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => onAnalyze(event)}
                  className="flex items-center gap-1 rounded-subtle px-2 py-1 font-medium text-optic hover:bg-optic/10 disabled:opacity-60"
                >
                  <Sparkles size={13} />哨兵解读
                </button>
              </div>
            </article>
          );
        })}
      </div>
    </div>
  );
}
