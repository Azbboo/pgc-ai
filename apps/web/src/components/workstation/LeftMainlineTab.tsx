"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, Compass, ExternalLink, RefreshCw } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import {
  sectorResonanceApi,
  type SectorLevelKey,
  type SectorLifecycleStage,
  type SectorResonanceBoardPayload,
} from "@/lib/sectorResonanceApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

function stageBadgeClass(stage: SectorLifecycleStage): string {
  if (stage === "EMERGING") return "border-gold/45 bg-gold/15 text-gold";
  if (stage === "FERMENTING") return "border-up/45 bg-up/15 text-up";
  if (stage === "CROWDED") return "border-purpleWarn/45 bg-purpleWarn/15 text-purpleWarn";
  return "border-hairline bg-subtle text-ink2";
}

export function LeftMainlineTab() {
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const jumpToThemeSector = useTerminalStore((s) => s.jumpToThemeSector);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);

  const [level, setLevel] = useState<SectorLevelKey>("CONCEPT");
  const [board, setBoard] = useState<SectorResonanceBoardPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [expandedCode, setExpandedCode] = useState<string>("");
  const seqRef = useRef(0);

  const loadBoard = useCallback(() => {
    const seq = ++seqRef.current;
    setLoading(true);
    sectorResonanceApi
      .getBoard({ level, sort_by: "resonance", limit: 20 })
      .then((res) => {
        if (seq !== seqRef.current) return;
        setBoard(res);
        setExpandedCode((prev) => {
          if (prev && res.sectors.some((s) => s.sector_code === prev)) return prev;
          return res.focus_top5[0]?.sector_code || res.sectors[0]?.sector_code || "";
        });
      })
      .catch(() => {})
      .finally(() => {
        if (seq === seqRef.current) setLoading(false);
      });
  }, [level]);

  useEffect(() => {
    loadBoard();
    return () => {
      seqRef.current += 1;
    };
  }, [loadBoard]);

  const rows = board?.sectors ?? [];

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center justify-between gap-1 border-b border-hairline px-2 py-1.5">
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setLevel("CONCEPT")}
            className={`rounded px-1.5 py-0.5 text-[10px] transition-colors ${
              level === "CONCEPT"
                ? "bg-up/15 font-semibold text-up"
                : "text-ink2 hover:bg-subtle hover:text-ink1"
            }`}
          >
            实战题材
          </button>
          <button
            type="button"
            onClick={() => setLevel("INDUSTRY")}
            className={`rounded px-1.5 py-0.5 text-[10px] transition-colors ${
              level === "INDUSTRY"
                ? "bg-optic/15 font-semibold text-optic"
                : "text-ink2 hover:bg-subtle hover:text-ink1"
            }`}
          >
            标准行业
          </button>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setActiveView("theme")}
            title="前往全市场趋势轮动雷达"
            className="flex items-center gap-0.5 rounded px-1 py-0.5 text-[9.5px] text-optic hover:bg-subtle"
          >
            全景
            <ExternalLink className="h-2.5 w-2.5" />
          </button>
          <button
            type="button"
            onClick={loadBoard}
            disabled={loading}
            title="刷新主线共振"
            className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin text-optic" : ""}`} />
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto">
        {loading && rows.length === 0 && (
          <div className="px-3 py-6 text-center text-[11px] text-ink2">正在计算四维板块共振…</div>
        )}
        {!loading && rows.length === 0 && (
          <div className="px-3 py-6 text-center text-[11px] text-ink2">暂无主线共振数据</div>
        )}
        {rows.map((sec) => {
          const expanded = expandedCode === sec.sector_code;
          const leaders = sec.core_leaders ?? [];
          return (
            <div key={sec.sector_code} className="border-b border-hairline/60">
              <button
                type="button"
                onClick={() => setExpandedCode(expanded ? "" : sec.sector_code)}
                className={`w-full px-2.5 py-2 text-left transition-colors ${
                  expanded ? "bg-subtle/75" : "hover:bg-subtle/40"
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <div className="flex min-w-0 items-center gap-1">
                    {expanded ? (
                      <ChevronDown className="h-3 w-3 shrink-0 text-ink2" />
                    ) : (
                      <ChevronRight className="h-3 w-3 shrink-0 text-ink2" />
                    )}
                    <span className="truncate text-[11.5px] font-semibold text-ink1">
                      {sec.sector_name}
                    </span>
                    <span
                      className={`shrink-0 rounded border px-1 py-0.2 text-[9px] font-semibold ${stageBadgeClass(sec.lifecycle_stage)}`}
                    >
                      {sec.lifecycle_label}
                    </span>
                  </div>
                  <span className="font-mono-num shrink-0 text-[11px] font-bold text-optic">
                    {sec.resonance_score.toFixed(0)}分
                  </span>
                </div>

                <div className="font-mono-num mt-1 flex items-center justify-between gap-1 pl-4 text-[10px] text-ink2">
                  <span>
                    红盘 <b className={sec.red_ratio_pct >= 60 ? "text-up" : "text-ink1"}>{sec.red_ratio_pct.toFixed(0)}%</b>
                  </span>
                  <span>
                    5日超额{" "}
                    <b className={sec.rs_5d_pct >= 0 ? "text-up" : "text-down"}>
                      {fmtPct(sec.rs_5d_pct)}
                    </b>
                  </span>
                  <span>
                    量比 <b className="text-gold">{sec.vol_ratio_5d.toFixed(2)}x</b>
                  </span>
                  {sec.zt_cnt > 0 && (
                    <span className="text-up font-semibold">{sec.zt_cnt}涨停</span>
                  )}
                </div>

                {sec.reason_brief && (
                  <div className="mt-0.5 truncate pl-4 text-[9.5px] text-ink2/85">
                    {sec.reason_brief}
                  </div>
                )}
              </button>

              {expanded && leaders.length > 0 && (
                <div className="space-y-0.5 border-t border-hairline/40 bg-panel/60 px-2 py-1.5">
                  <div className="flex items-center justify-between px-1 text-[9.5px] text-ink2">
                    <span className="flex items-center gap-1">
                      <Compass className="h-2.5 w-2.5 text-gold" />
                      板块领涨与核心标（点击联动看盘）
                    </span>
                    <button
                      type="button"
                      onClick={() => jumpToThemeSector(sec.sector_name)}
                      className="text-optic hover:underline"
                    >
                      走势与全部成分 →
                    </button>
                  </div>
                  {leaders.map((stk) => {
                    const isActive = stk.symbol.toUpperCase() === activeSymbol.toUpperCase();
                    return (
                      <div
                        key={stk.symbol}
                        onClick={() => selectStock(stk.symbol, false)}
                        onContextMenu={(e) => {
                          e.preventDefault();
                          openStockContextMenu({
                            x: e.clientX,
                            y: e.clientY,
                            symbol: stk.symbol,
                            name: stk.name,
                          });
                        }}
                        className={`flex cursor-pointer items-center justify-between rounded px-1.5 py-1 text-[10.5px] transition-colors ${
                          isActive ? "bg-optic/15 text-ink1" : "hover:bg-subtle/70"
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-1">
                          <span className="truncate font-medium text-ink1">{stk.name}</span>
                          {stk.boards > 0 && (
                            <span className="font-mono-num shrink-0 rounded bg-up/15 px-1 text-[9px] font-bold text-up">
                              {stk.boards}板
                            </span>
                          )}
                          {stk.industry && (
                            <span className="truncate text-[9px] text-ink2">{stk.industry}</span>
                          )}
                        </div>
                        <div className="font-mono-num flex shrink-0 items-center gap-1.5">
                          <span className="text-[10px] text-ink2">{fmtPrice(stk.price)}</span>
                          <span
                            className={`rounded px-1 py-0.5 text-[10px] font-semibold ${
                              stk.pct_chg > 0
                                ? "bg-up/15 text-up"
                                : stk.pct_chg < 0
                                ? "bg-down/15 text-down"
                                : "bg-subtle text-ink2"
                            }`}
                          >
                            {fmtPct(stk.pct_chg)}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
