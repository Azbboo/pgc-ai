"use client";

import { easternStamp, flowBlockedReason, flowEvidence } from "./usSession";
import { useUsDay } from "./useUsDay";

import Link from "next/link";
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { flowStatus } from "./flowStatus";
import { useQuoteClock } from "./useQuoteClock";
import { ArrowRight, Play, Radar } from "lucide-react";
import type { ApiUsFlowEventItem } from "@pgc-ai/api-contract";
import { fmtRatio } from "@/lib/formatters";
import { usApi } from "@/lib/usApi";
import { flowEventToLabDraft, FLOW_TAG_LABELS } from "@/lib/usLabHelpers";
import { fmtUsd } from "@/lib/usOptionsHelpers";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";

export function UsFlowQuickTab({ underlying }: { underlying: string }) {
  const today = useUsDay();
  const now = useQuoteClock();
  const loadUsLabDraft = useTerminalStore((s) => s.loadUsLabDraft);
  const wsFlows = useRealtimeTickStore((s) => s.usFlowEvents);
  const flow = useQuery({
    queryKey: ["us", "flow", { underlying, limit: 15 }],
    queryFn: () => usApi.flow({ underlying, limit: 15 }),
  });
  const loading = flow.isFetching;
  const seedFlows = flow.data?.events;

  const merged = useMemo(() => {
    const map = new Map<string, ApiUsFlowEventItem>();
    for (const ev of wsFlows) {
      if (ev.underlying.toUpperCase() === underlying.toUpperCase()) map.set(ev.event_id, ev);
    }
    for (const ev of seedFlows ?? []) {
      if (ev.underlying === underlying && !map.has(ev.event_id)) map.set(ev.event_id, ev);
    }
    return Array.from(map.values())
      .sort((a, b) => Date.parse(b.ts) - Date.parse(a.ts))
      .slice(0, 15);
  }, [wsFlows, seedFlows, underlying]);

  const unavailable = flow.isError || flow.data?.source_mode === "unavailable";
  const status = unavailable && !merged.length ? "异动行情待补" : flowStatus(merged, now);

  return (
    <div className="flex h-full min-h-0 flex-col gap-2.5 overflow-y-auto p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <Radar className="h-3.5 w-3.5 text-up" />
          <span className="font-bold text-ink1">{underlying} 近期异动</span>
          <span className="font-mono-num text-xs text-ink2">{loading ? "读取中…" : status}</span>
        </div>
        <Link
          href={"/us/flow?us=" + encodeURIComponent(underlying)}
          className="inline-flex items-center gap-1 text-[11px] font-semibold text-optic hover:underline"
        >
          全屏异动雷达
          <ArrowRight className="h-3 w-3" />
        </Link>
      </div>

      {loading && merged.length === 0 ? (
        <div className="space-y-1.5">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="pgc-skeleton h-12 w-full" />
          ))}
        </div>
      ) : merged.length === 0 ? (
        <div className="rounded-subtle border border-dashed border-hairline py-8 text-center text-[11px] text-ink2">
          {unavailable ? "暂时无法读取异动行情" : `暂无 ${underlying} 大额异动记录`}
          <button
            type="button"
            onClick={() => void flow.refetch()}
            className="mx-auto mt-3 block rounded-subtle px-3 py-1.5 text-optic hover:bg-subtle"
          >
            重新载入
          </button>
        </div>
      ) : (
        <div className="space-y-1.5">
          {merged.map((ev) => {
            const block = flowBlockedReason(ev, today);
            const tone =
              ev.side_sentiment === "BULLISH"
                ? "bg-up/15 text-up"
                : ev.side_sentiment === "BEARISH"
                  ? "bg-down/15 text-down"
                  : "bg-subtle text-ink1";
            return (
              <div key={ev.event_id} className="space-y-1 rounded-subtle bg-rail px-2.5 py-2">
                <time className="font-mono-num text-[11px] text-ink2">
                  {easternStamp(ev.ts) || "事件时间待核"} 美东
                </time>
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <span className={`rounded-subtle px-1.5 py-0.5 text-[11px] font-bold ${tone}`}>
                      {ev.option_type === "call" ? "Call" : "Put"} · {ev.strike}
                    </span>
                    <span className="font-mono-num text-[11px] text-ink2">{ev.expiration}</span>
                  </div>
                  <span className="font-mono-num font-bold text-gold">{fmtUsd(ev.notional_usd, 0)}</span>
                </div>
                <div className="font-mono-num flex items-center justify-between gap-2 text-[11px] text-ink2">
                  <span>
                    {flowEvidence(ev)} · {ev.size}张 @{" "}
                    {ev.last_price != null && ev.last_price > 0 ? fmtUsd(ev.last_price) : "—"} ·{" "}
                    {FLOW_TAG_LABELS[ev.flow_tag] || "类型待核"}
                  </span>
                  <div className="flex items-center gap-2">
                    <span className={ev.vol_gt_oi ? "font-bold text-gold" : ""}>
                      <span title="成交量与未平仓量之比">
                        量仓比 {ev.vol_oi_ratio == null ? "—" : fmtRatio(ev.vol_oi_ratio, 1)}
                      </span>
                    </span>
                    <button
                      type="button"
                      disabled={!!block}
                      title={block || "载入沙盘"}
                      onClick={() => {
                        if (!block)
                          loadUsLabDraft({
                            ...flowEventToLabDraft(ev),
                            strategyName: `${ev.underlying} · ${flowEvidence(ev)} · 异动推演`,
                          });
                      }}
                      className="inline-flex items-center gap-0.5 rounded-subtle border border-optic/40 bg-optic/10 px-1.5 py-0.5 text-[11px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                    >
                      <Play className="h-2.5 w-2.5" />
                      {block || "沙盘"}
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
