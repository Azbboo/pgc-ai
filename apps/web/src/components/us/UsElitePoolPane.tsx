"use client";

import { composing } from "@/lib/composition";
import { useLayoutEffect, useMemo } from "react";
import { useSheetField } from "@/hooks/useSheetField";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { Check, ChevronRight, ListFilter, Search, X } from "lucide-react";
import type { ApiUsGexStructureResponse, ApiUsUniverseSymbolItem } from "@pgc-ai/api-contract";
import { fmtPct } from "@/lib/formatters";
import { fmtGex, fmtUsd } from "@/lib/usOptionsHelpers";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";
import { useQuoteClock } from "./useQuoteClock";
import { latestQuote, marketStatus } from "./usMarketState";

interface UsElitePoolPaneProps {
  universe: ApiUsUniverseSymbolItem[];
  loading: boolean;
  activeStructure: ApiUsGexStructureResponse | null;
  activeSpot: number | null;
  activePctChg: number | null;
  onRetry: () => void;
  onSelected: () => void;
}

const FILTERS = [
  { id: "ALL", label: "全部" },
  { id: "ETF", label: "ETF" },
  { id: "EQUITY", label: "正股" },
] as const;

export function UsElitePoolPane({
  universe,
  loading,
  activeStructure,
  activeSpot,
  activePctChg,
  onRetry,
  onSelected,
}: UsElitePoolPaneProps) {
  const usSelectedSymbol = useTerminalStore((s) => s.usSelectedSymbol);
  const setUsSelectedSymbol = useTerminalStore((s) => s.setUsSelectedSymbol);
  const now = useQuoteClock();
  const usTicks = useRealtimeTickStore((s) => s.usTicks);
  const usTickFlash = useRealtimeTickStore((s) => s.usTickFlash);
  const scope = useTerminalStore((s) => "us/" + s.activeView + "/core");
  const [searchQ, setSearchQ] = useSheetField(scope + "/search", "");
  const [filterKind, setFilterKind] = useSheetField<(typeof FILTERS)[number]["id"]>(scope + "/filter", "ALL");

  const visibleItems = useMemo(() => {
    const q = searchQ.trim().toLowerCase();
    return universe.filter(
      (u) =>
        u.enabled !== false &&
        (filterKind === "ALL" || u.asset_class === filterKind) &&
        (!q || [u.symbol, u.name_cn, u.sector].some((field) => field?.toLowerCase().includes(q)))
    );
  }, [universe, filterKind, searchQ]);

  const place = [scope, filterKind, searchQ].join("/");
  const chosen = visibleItems.some((row) => row.symbol === usSelectedSymbol);
  const { element: list, restored } = useScrollPlace(visibleItems.length ? place : "", usSelectedSymbol);
  useLayoutEffect(() => {
    const host = list.current;
    if (!host || !chosen || restored.current) return;
    const focus = () => {
      if (!host.clientHeight) return;
      const row = host.querySelector<HTMLElement>('[aria-pressed="true"]');
      if (!row) return;
      const y = row.getBoundingClientRect().top - host.getBoundingClientRect().top;
      if (y < 0 || y + row.offsetHeight > host.clientHeight)
        host.scrollTop += y - (host.clientHeight - row.offsetHeight) / 2;
    };
    focus();
    const observer = new ResizeObserver(focus);
    observer.observe(host);
    return () => observer.disconnect();
  }, [list, restored, chosen, place, usSelectedSymbol]);

  const select = (symbol: string) => {
    setUsSelectedSymbol(symbol);
    onSelected();
  };
  const filtered = searchQ !== "" || filterKind !== "ALL";
  const clear = () => {
    setFilterKind("ALL");
    setSearchQ("");
  };

  return (
    <aside className="flex h-full min-h-0 flex-col overflow-hidden rounded-subtle border border-hairline bg-panel text-xs">
      <div className="mb-2 flex h-9 shrink-0 items-center gap-2 border-b border-hairline bg-rail/60 px-3">
        <ListFilter size={16} className="text-optic" />
        <h2 className="text-sm font-semibold">核心标的</h2>
        {filtered && !chosen && universe.some((x) => x.symbol === usSelectedSymbol && x.enabled !== false) ? (
          <button type="button" className="ml-auto text-optic" onClick={clear}>
            定位 {usSelectedSymbol}
          </button>
        ) : (
          <span className="font-mono-num ml-auto text-ink2">{visibleItems.length} 只</span>
        )}
      </div>
      <div className="shrink-0 space-y-1.5 px-2 pb-1.5">
        <div className="flex h-9 items-center gap-2 rounded-subtle border border-hairline bg-subtle/70 px-2.5 text-ink2 transition-[border-color,box-shadow] focus-within:border-optic focus-within:ring-2 focus-within:ring-optic/15">
          <Search size={15} className="shrink-0" />
          <input
            maxLength={80}
            value={searchQ}
            onChange={(e) => setSearchQ(e.target.value)}
            onKeyDown={(e) => {
              if (composing(e.nativeEvent)) return;
              if (e.key === "Enter" && visibleItems[0]) select(visibleItems[0].symbol);
              if (e.key === "Escape") setSearchQ("");
            }}
            aria-label="搜索核心标的"
            placeholder="代码、名称或板块"
            className="min-w-0 flex-1 bg-transparent text-ink1 outline-none placeholder:text-ink2"
          />
          {searchQ && (
            <button type="button" onClick={() => setSearchQ("")} aria-label="清空搜索">
              <X size={15} />
            </button>
          )}
        </div>
        <div role="group" aria-label="标的类型" className="flex gap-1">
          {FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => setFilterKind(f.id)}
              aria-pressed={filterKind === f.id}
              className="h-7 flex-1 rounded-subtle font-medium text-ink2 transition-colors hover:bg-subtle aria-pressed:bg-optic/15 aria-pressed:text-optic"
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      <div
        ref={list}
        data-preview-list="核心标的"
        className="min-h-0 flex-1 divide-y divide-hairline overflow-y-auto border-t border-hairline"
      >
        {loading && visibleItems.length === 0 ? (
          <div className="space-y-1.5 p-2">
            {Array.from({ length: 8 }).map((_, idx) => (
              <div key={idx} className="pgc-skeleton h-11 w-full" />
            ))}
          </div>
        ) : visibleItems.length === 0 ? (
          <div className="p-6 text-center text-ink2">
            {filtered ? "没有符合条件的标的" : "暂时无法读取标的列表"}
            <button
              type="button"
              className="mx-auto mt-2 block p-2 text-optic"
              onClick={filtered ? clear : onRetry}
            >
              {filtered ? "清空筛选" : "重新加载"}
            </button>
          </div>
        ) : (
          visibleItems.map((item) => {
            const sym = item.symbol.toUpperCase();
            const isSelected = sym === usSelectedSymbol.toUpperCase();
            const tick = latestQuote(sym, undefined, usTicks[sym], now).price;
            const flash = usTickFlash[sym];
            const price = isSelected ? activeSpot : tick?.price;
            const pct = isSelected ? activePctChg : tick?.pct_chg;
            return (
              <button
                key={sym}
                data-us-preview={sym}
                data-stock-access="core"
                data-stock-name={item.name_cn}
                type="button"
                aria-pressed={isSelected}
                onClick={() => select(sym)}
                className={`group relative flex w-full items-center justify-between gap-2 px-3 py-2 text-left transition-colors hover:bg-subtle aria-pressed:bg-optic/10 ${flash ? (flash.dir === "up" ? "tick-flash-up" : "tick-flash-down") : ""}`}
              >
                {isSelected && <span className="absolute inset-y-2 left-0 w-0.5 bg-optic" />}
                <span className="min-w-0">
                  <span className="flex items-center gap-2">
                    <b className="font-mono-num text-sm group-aria-pressed:text-optic">{sym}</b>
                    {item.asset_class === "ETF" && <span className="text-[11px] text-ink2">ETF</span>}
                  </span>
                  <span className="mt-0.5 block truncate text-ink2" title={item.name_cn}>
                    {item.name_cn}
                    {item.sector && !item.name_cn?.includes(item.sector) ? ` · ${item.sector}` : ""}
                  </span>
                </span>
                {price != null ? (
                  <span className="font-mono-num shrink-0 text-right">
                    <span className="block text-[13px] font-semibold">{fmtUsd(price)}</span>
                    {!isSelected && tick && (
                      <span className="mr-1 text-[10px] text-ink2">{marketStatus(tick)}</span>
                    )}
                    <span
                      className={pct == null || pct === 0 ? "text-ink2" : pct > 0 ? "text-up" : "text-down"}
                    >
                      {fmtPct(pct)}
                    </span>
                  </span>
                ) : isSelected ? (
                  <Check size={16} className="shrink-0 text-optic" />
                ) : (
                  <ChevronRight size={15} className="shrink-0 text-ink2/50 group-hover:text-ink1" />
                )}
              </button>
            );
          })
        )}
      </div>

      {activeStructure?.has_gex && (
        <div className="shrink-0 space-y-1.5 border-t border-hairline bg-rail px-4 py-3 text-ink2">
          <div className="flex items-center justify-between">
            <span>
              {usSelectedSymbol} 净 <OptionTermTooltip term="GEX" />
            </span>
            <span
              className={`font-mono-num font-bold ${(activeStructure.total_net_gex ?? 0) >= 0 ? "text-up" : "text-down"}`}
            >
              {fmtGex(activeStructure.total_net_gex)}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <OptionTermTooltip term="Max Pain" />
            <span className="font-mono-num font-semibold text-gold">
              {activeStructure.max_pain ? fmtUsd(activeStructure.max_pain) : "--"}
            </span>
          </div>
        </div>
      )}
    </aside>
  );
}
