"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ArrowRight, Play, Radar } from "lucide-react";
import type { ApiUsFlowEventItem } from "@pgc-ai/api-contract";
import { fmtRatio } from "@/lib/formatters";
import { usApi } from "@/lib/usApi";
import { flowEventToLabDraft, FLOW_TAG_LABELS } from "@/lib/usLabHelpers";
import { fmtUsd } from "@/lib/usOptionsHelpers";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";

export function UsFlowQuickTab({ underlying }: { underlying: string }) {
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const loadUsLabDraft = useTerminalStore((s) => s.loadUsLabDraft);
  const wsFlows = useRealtimeTickStore((s) => s.usFlowEvents);
  const usDelayMeta = useRealtimeTickStore((s) => s.usDelayMeta);
  const [seedFlows, setSeedFlows] = useState<ApiUsFlowEventItem[]>([]);
  const [restDelayMeta, setRestDelayMeta] = useState<{ isDelayed: boolean; delayMinutes: number } | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    usApi
      .flow({ underlying, limit: 15 })
      .then((res) => {
        if (!alive) return;
        setSeedFlows(res.events ?? []);
        setRestDelayMeta({
          isDelayed: Boolean(res.is_delayed),
          delayMinutes: res.delay_minutes ?? 15,
        });
      })
      .catch(() => {})
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [underlying]);

  const merged = useMemo(() => {
    const map = new Map<string, ApiUsFlowEventItem>();
    for (const ev of wsFlows) {
      if (ev.underlying.toUpperCase() === underlying.toUpperCase()) map.set(ev.event_id, ev);
    }
    for (const ev of seedFlows) {
      if (!map.has(ev.event_id)) map.set(ev.event_id, ev);
    }
    return Array.from(map.values()).slice(0, 15);
  }, [wsFlows, seedFlows, underlying]);

  const isDelayed = restDelayMeta?.isDelayed ?? usDelayMeta.isDelayed;
  const delayMins = restDelayMeta?.delayMinutes ?? usDelayMeta.delayMinutes ?? 15;

  return (
    <div className="flex h-full min-h-0 flex-col gap-2.5 overflow-y-auto p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <Radar className="h-3.5 w-3.5 text-up" />
          <span className="font-bold text-ink1">{underlying} 近期异动大单</span>
          <span
            className={`rounded border px-1.5 py-0.5 text-[9.5px] font-medium ${
              isDelayed
                ? "border-gold/45 bg-gold/10 text-gold"
                : "border-optic/45 bg-optic/10 text-optic"
            }`}
          >
            {isDelayed ? `${delayMins}分钟延迟` : "实时"}
          </span>
        </div>
        <Link
          href="/us/flow"
          onClick={() => setActiveView("us_flow")}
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
        <div className="rounded-lg border border-dashed border-hairline py-8 text-center text-[11px] text-ink2">
          暂无 {underlying} 大额异动记录
        </div>
      ) : (
        <div className="space-y-1.5">
          {merged.map((ev) => {
            const bullish = ev.side_sentiment.toUpperCase().includes("BULL");
            return (
              <div key={ev.event_id} className="panel-card space-y-1 px-2.5 py-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                        bullish ? "bg-up/15 text-up" : "bg-down/15 text-down"
                      }`}
                    >
                      {ev.option_type === "call" ? "Call" : "Put"} · {ev.strike}
                    </span>
                    <span className="font-mono-num text-[10.5px] text-ink2">{ev.expiration}</span>
                  </div>
                  <span className="font-mono-num font-bold text-gold">
                    {fmtUsd(ev.notional_usd, 0)}
                  </span>
                </div>
                <div className="font-mono-num flex items-center justify-between gap-2 text-[10px] text-ink2">
                  <span>
                    {ev.size}张 @ {fmtUsd(ev.last_price)} · {FLOW_TAG_LABELS[ev.flow_tag] || ev.flow_tag}
                  </span>
                  <div className="flex items-center gap-2">
                    <span className={ev.vol_gt_oi ? "font-bold text-gold" : ""}>
                      Vol/OI {fmtRatio(ev.vol_oi_ratio, 1)}
                    </span>
                    <button
                      type="button"
                      onClick={() => loadUsLabDraft(flowEventToLabDraft(ev))}
                      className="inline-flex items-center gap-0.5 rounded border border-optic/40 bg-optic/10 px-1.5 py-0.5 text-[9.5px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
                    >
                      <Play className="h-2.5 w-2.5" />
                      沙盘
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
