"use client";

import { useMemo, useState } from "react";
import { Layers, Search } from "lucide-react";
import type { ApiUsGexStructureResponse, ApiUsUniverseSymbolItem } from "@pgc-ai/api-contract";
import { fmtPct } from "@/lib/formatters";
import { fmtGex, fmtUsd } from "@/lib/usOptionsHelpers";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";

interface UsElitePoolPaneProps {
  universe: ApiUsUniverseSymbolItem[];
  loading: boolean;
  activeStructure: ApiUsGexStructureResponse | null;
  activeSpot: number | null;
  activePctChg: number | null;
}

export function UsElitePoolPane({
  universe,
  loading,
  activeStructure,
  activeSpot,
  activePctChg,
}: UsElitePoolPaneProps) {
  const usSelectedSymbol = useTerminalStore((s) => s.usSelectedSymbol);
  const setUsSelectedSymbol = useTerminalStore((s) => s.setUsSelectedSymbol);
  const usTicks = useRealtimeTickStore((s) => s.usTicks);
  const usTickFlash = useRealtimeTickStore((s) => s.usTickFlash);

  const [searchQ, setSearchQ] = useState("");
  const [filterKind, setFilterKind] = useState<"ALL" | "ETF" | "EQUITY">("ALL");

  const visibleItems = useMemo(() => {
    const q = searchQ.trim().toLowerCase();
    return universe
      .filter((u) => u.enabled !== false)
      .filter((u) => (filterKind === "ALL" ? true : u.asset_class === filterKind))
      .filter(
        (u) =>
          !q ||
          u.symbol.toLowerCase().includes(q) ||
          u.name_cn.toLowerCase().includes(q) ||
          (u.sector || "").toLowerCase().includes(q)
      );
  }, [universe, filterKind, searchQ]);

  return (
    <aside className="flex h-full min-h-0 flex-col border-r border-hairline bg-rail">
      <div className="shrink-0 border-b border-hairline px-3 py-2">
        <div className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-1.5 text-xs font-bold text-ink1">
            <Layers className="h-3.5 w-3.5 text-optic" />
            美股核心精锐池
          </span>
          <span className="font-mono-num text-[10.5px] text-ink2">{visibleItems.length} 标的</span>
        </div>

        <div className="mt-2 flex items-center gap-1.5 rounded-md border border-hairline bg-subtle/80 px-2 py-1">
          <Search className="h-3 w-3 shrink-0 text-ink2" />
          <input
            value={searchQ}
            onChange={(e) => setSearchQ(e.target.value)}
            placeholder="筛选代码 / 中文名 / 板块..."
            className="w-full bg-transparent text-[11px] text-ink1 outline-none placeholder:text-ink2/60"
          />
        </div>

        <div className="mt-1.5 flex items-center gap-1 text-[10.5px]">
          {(
            [
              { id: "ALL", label: "全部" },
              { id: "ETF", label: "指数ETF" },
              { id: "EQUITY", label: "核心正股" },
            ] as const
          ).map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => setFilterKind(f.id)}
              className={`rounded px-2 py-0.5 font-medium transition-colors ${
                filterKind === f.id
                  ? "bg-optic/15 font-semibold text-optic"
                  : "text-ink2 hover:bg-subtle hover:text-ink1"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      <div className="min-h-0 flex-1 space-y-1 overflow-y-auto p-2">
        {loading && visibleItems.length === 0 ? (
          <div className="space-y-1.5 p-1">
            {Array.from({ length: 8 }).map((_, idx) => (
              <div key={idx} className="pgc-skeleton h-11 w-full" />
            ))}
          </div>
        ) : visibleItems.length === 0 ? (
          <div className="py-8 text-center text-[11px] text-ink2">暂无匹配的核心美股标的</div>
        ) : (
          visibleItems.map((item) => {
            const sym = item.symbol.toUpperCase();
            const isSelected = sym === usSelectedSymbol.toUpperCase();
            const tick = usTicks[sym];
            const flash = usTickFlash[sym];
            const displayPrice = tick?.price ?? (isSelected ? activeSpot : null);
            const displayPct = tick?.pct_chg ?? (isSelected ? activePctChg : null);
            const isUp = (displayPct ?? 0) >= 0;

            return (
              <button
                key={sym}
                type="button"
                onClick={() => setUsSelectedSymbol(sym)}
                className={`flex w-full items-center justify-between gap-2 rounded-lg border px-2.5 py-2 text-left transition-all ${
                  isSelected
                    ? "border-optic/60 bg-optic/12 shadow-sm"
                    : "border-transparent bg-panel/60 hover:border-hairline hover:bg-subtle/75"
                } ${flash ? (flash.dir === "up" ? "tick-flash-up" : "tick-flash-down") : ""}`}
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono-num text-xs font-bold text-ink1">{sym}</span>
                    <span
                      className={`rounded px-1 py-0.2 text-[9px] font-semibold ${
                        item.asset_class === "ETF"
                          ? "bg-gold/15 text-gold"
                          : "bg-subtle text-ink2"
                      }`}
                    >
                      {item.asset_class === "ETF" ? "ETF" : "正股"}
                    </span>
                  </div>
                  <div className="mt-0.5 truncate text-[10.5px] text-ink2">
                    {item.name_cn}
                    {item.sector ? ` · ${item.sector}` : ""}
                  </div>
                </div>

                <div className="shrink-0 text-right">
                  <div className="font-mono-num text-xs font-semibold text-ink1">
                    {displayPrice !== null ? fmtUsd(displayPrice) : "--"}
                  </div>
                  <div
                    className={`font-mono-num text-[10.5px] font-semibold ${
                      displayPct === null
                        ? "text-ink2"
                        : isUp
                        ? "text-up"
                        : "text-down"
                    }`}
                  >
                    {displayPct !== null ? fmtPct(displayPct) : "点击看链"}
                  </div>
                </div>
              </button>
            );
          })
        )}
      </div>

      {/* Compact Active Underlying GEX Summary Footer */}
      {activeStructure && (
        <div className="shrink-0 border-t border-hairline bg-panel/80 px-3 py-2 text-[10.5px]">
          <div className="flex items-center justify-between text-ink2">
            <span className="flex items-center gap-1">
              <span>{usSelectedSymbol}</span>
              <span>净</span>
              <OptionTermTooltip term="GEX" />
            </span>
            <span
              className={`font-mono-num font-bold ${
                (activeStructure.total_net_gex ?? 0) >= 0 ? "text-up" : "text-down"
              }`}
            >
              {fmtGex(activeStructure.total_net_gex)}
            </span>
          </div>
          <div className="mt-1 flex items-center justify-between text-ink2">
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
