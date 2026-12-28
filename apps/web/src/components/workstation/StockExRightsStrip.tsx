"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CalendarClock, ChevronDown, ChevronUp } from "lucide-react";
import {
  fetchStockLiveEnrichment,
  stockEnrichmentQueryKey,
  type StockExRightsItem,
  type StockLiveEnrichmentResponse,
} from "@/lib/liveEnrichmentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

interface Props {
  symbol: string;
  asOfDay?: string | null;
}

function phaseBadge(
  item: StockExRightsItem,
  isHistorical: boolean
): { label: string; cls: string } {
  const days =
    typeof item.days_from_ref === "number" && Number.isFinite(item.days_from_ref)
      ? item.days_from_ref
      : null;
  if (item.phase === "today" || days === 0) {
    return {
      label: isHistorical ? "当日除权" : "今日除权",
      cls: "border-up/50 bg-up/15 text-up",
    };
  }
  if (item.phase === "upcoming" && days !== null && days > 0) {
    return {
      label: isHistorical ? `基准后${days}天除权` : `${days}天后除权`,
      cls: "border-gold/50 bg-gold/15 text-gold",
    };
  }
  return { label: "已除权", cls: "border-hairline bg-subtle text-ink2" };
}

export function StockExRightsStrip({ symbol, asOfDay }: Props) {
  const privacyBlocked = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const accessToken = useAuthStore((s) => (privacyBlocked ? null : s.accessToken));
  const authUser = useAuthStore((s) => (privacyBlocked ? null : s.authUser));
  const owner = authUser?.user_id ?? null;
  const canFetch = Boolean(symbol) && !privacyBlocked && Boolean(accessToken || authUser);

  const [expanded, setExpanded] = useState(false);

  const query = useQuery<StockLiveEnrichmentResponse, Error>({
    queryKey: stockEnrichmentQueryKey(symbol, asOfDay, owner),
    queryFn: ({ signal }) =>
      fetchStockLiveEnrichment(symbol, {
        token: accessToken,
        asOf: asOfDay,
        signal,
      }),
    enabled: canFetch,
    staleTime: 120_000,
    retry: false,
    refetchOnWindowFocus: false,
  });

  if (privacyBlocked || !canFetch) return null;
  const data = query.data?.symbol.toUpperCase() === symbol.toUpperCase() ? query.data : null;
  const section = data?.ex_rights;
  const items = section?.items ?? [];
  if (!section || section.status !== "ok" || items.length === 0) {
    return null;
  }

  const isHistorical = Boolean(data?.is_historical || asOfDay?.trim());
  const refDate = data?.as_of || asOfDay?.trim() || null;
  const latest = items[0];
  const badge = phaseBadge(latest, isHistorical);
  const hasMore = items.length > 1;

  return (
    <div
      data-testid="stock-ex-rights-strip"
      className="mx-3 rounded-subtle border border-hairline/80 bg-subtle/50 px-2.5 py-1.5 text-xs"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <CalendarClock className="h-3.5 w-3.5 shrink-0 text-gold" />
          <span className="shrink-0 font-semibold text-ink1">除权除息</span>
          <span className={`shrink-0 rounded border px-1 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
            {badge.label}
          </span>
          <span className="font-mono-num shrink-0 text-[11px] text-ink2">{latest.ex_date}</span>
          {isHistorical && refDate && (
            <span className="font-mono-num shrink-0 text-[10px] text-gold">基准 {refDate}</span>
          )}
        </div>
        {hasMore && (
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            aria-expanded={expanded}
            className="inline-flex shrink-0 items-center gap-0.5 text-[11px] text-optic hover:underline"
          >
            {expanded ? "收起" : `历史(${items.length})`}
            {expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
          </button>
        )}
      </div>
      <div className="mt-1 truncate text-[11px] text-ink1" title={latest.plan_summary}>
        {latest.plan_summary}
      </div>

      {expanded && hasMore && (
        <div className="mt-1.5 max-h-56 space-y-1 overflow-y-auto border-t border-hairline/70 pt-1.5">
          {items.slice(1).map((item, idx) => {
            const b = phaseBadge(item, isHistorical);
            return (
              <div
                key={`${item.ex_date}-${idx}-${item.plan_summary}`}
                className="flex items-center justify-between gap-2 text-[11px]"
              >
                <span className="font-mono-num shrink-0 text-ink2">{item.ex_date}</span>
                <span className="min-w-0 flex-1 truncate text-ink1" title={item.plan_summary}>
                  {item.plan_summary}
                </span>
                <span className={`shrink-0 rounded border px-1 py-0.5 text-[10px] ${b.cls}`}>
                  {b.label}
                </span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
