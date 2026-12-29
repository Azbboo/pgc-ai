"use client";

import { Compass, Plus, ShieldAlert } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { PlayScriptData } from "@/types/terminal";

export function ReviewScript({ tradeDate, playScript, onAdd, riskReady = true, riskReason = "" }: {
  tradeDate: string;
  playScript: PlayScriptData;
  riskReady?: boolean;
  riskReason?: string;
  onAdd: (symbol: string, name: string) => void;
}) {
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const selectStock = useTerminalStore((s) => s.selectStock);
  return (
    <div className="space-y-2 border-t border-hairline pt-2">
      <div className="flex items-center justify-between gap-2 border-b border-hairline pb-1.5">
        <span className="font-bold text-gold">{playScript.headline}</span>
        <span className="font-mono-num shrink-0 text-[10px] text-ink2">{tradeDate}</span>
      </div>

      <p className="text-[11px] leading-relaxed text-ink1">{playScript.market_read}</p>

      <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
        <div className="border-l-2 border-up/50 bg-up/5 p-2">
          <div className="text-[11px] font-bold text-up">先手 / 持仓应对</div>
          <p className="mt-0.5 text-[11px] leading-relaxed text-ink1">{playScript.first_hand_plan}</p>
        </div>
        <div className="border-l-2 border-optic/50 bg-optic/5 p-2">
          <div className="text-[11px] font-bold text-optic">后手 / 空仓打法</div>
          <p className="mt-0.5 text-[11px] leading-relaxed text-ink1">{playScript.second_hand_plan}</p>
        </div>
        <div className="border-l-2 border-down/50 bg-down/5 p-2">
          <div className="flex items-center gap-1 text-[11px] font-bold text-down">
            <ShieldAlert className="h-3 w-3" />
            明日避坑红线
          </div>
          <p className="mt-0.5 text-[11px] leading-relaxed text-ink2">{playScript.avoid_list_note}</p>
        </div>
      </div>

      {playScript.anchors.length > 0 && (
        <div className="border-t border-hairline pt-2">
          <div className="mb-1.5 flex items-center gap-1 text-[11px] font-bold text-ink1">
            <Compass className="h-3 w-3 text-gold" />
            明早 09:25 情绪风向标（看盘锚定 · 不作追高买点）
          </div>
          <div className="space-y-1.5">
            {playScript.anchors.map((anc) => {
              const inPlan = sopPicks.includes(anc.symbol.toUpperCase());
              return (
                <div key={anc.symbol} className="border-t border-hairline py-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <span className="shrink-0 rounded bg-gold/15 px-1 py-0.5 text-[11px] font-bold text-gold">
                        {anc.role}
                      </span>
                      <button
                        type="button"
                        data-preview-symbol={anc.symbol}
                        data-stock-name={anc.name}
                        onClick={() => selectStock(anc.symbol, true)}
                        className="truncate font-bold text-ink1 hover:text-optic"
                      >
                        {anc.name}
                      </button>
                      <span className="font-mono-num text-[10px] text-ink2">{anc.code}</span>
                      {anc.boards > 0 && (
                        <span className="font-mono-num rounded bg-up/15 px-1 text-[11px] font-bold text-up">
                          {anc.boards}板
                        </span>
                      )}
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <span
                        className={`font-mono-num text-[11px] font-bold ${
                          anc.pct_chg > 0 ? "text-up" : anc.pct_chg < 0 ? "text-down" : "text-ink2"
                        }`}
                      >
                        {fmtPct(anc.pct_chg)}
                      </span>
                      <button
                        type="button"
                        disabled={!riskReady}
                        title={!riskReady ? (riskReason || "当日风险清单暂未就绪") : undefined}
                        onClick={() => riskReady && onAdd(anc.symbol, anc.name)}
                        className={`flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11px] font-semibold disabled:cursor-not-allowed disabled:opacity-45 ${
                          inPlan
                            ? "bg-gold/15 text-gold"
                            : "bg-optic/15 text-optic enabled:hover:bg-optic enabled:hover:text-[var(--control-ink)]"
                        }`}
                      >
                        <Plus className="h-2.5 w-2.5" />
                        {inPlan ? "已加" : "关注"}
                      </button>
                    </div>
                  </div>
                  <p className="mt-1 text-[11px] leading-snug text-ink2">{anc.watch_point}</p>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
