"use client";

import { FolderPlus, Newspaper, Radio, Zap } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/useTerminalStore";
import type { StockContextMenuState, ThemeRadarBoardPayload } from "@/types/terminal";

interface ThemeRadarRightPaneProps {
  board: ThemeRadarBoardPayload | null;
  rightTab: "timeline" | "leaders" | "catalysts";
  onRightTabChange: (tab: "timeline" | "leaders" | "catalysts") => void;
  onSelectTheme: (themeSymbol: string) => void;
  onSelectStock: (symbol: string, jumpToWatch: boolean, queueCtx?: QuickViewQueueContext) => void;
  onOpenContextMenu: (ctx: StockContextMenuState) => void;
  onQuickPool: (symbol: string, name: string) => void;
}

export function ThemeRadarRightPane({
  board,
  rightTab,
  onRightTabChange,
  onSelectTheme,
  onSelectStock,
  onOpenContextMenu,
  onQuickPool,
}: ThemeRadarRightPaneProps) {
  return (
    <aside className="flex w-full shrink-0 flex-col border-t border-hairline bg-rail lg:w-[320px] lg:border-l lg:border-t-0">
      <div className="grid grid-cols-3 border-b border-hairline bg-panel text-[11px]">
        <button
          type="button"
          onClick={() => onRightTabChange("timeline")}
          className={`flex items-center justify-center gap-1 whitespace-nowrap py-2.5 font-semibold transition-colors ${
            rightTab === "timeline"
              ? "border-b-2 border-optic text-optic"
              : "text-ink2 hover:text-ink1"
          }`}
        >
          <Radio className="h-3 w-3" />
          异动时间轴
        </button>
        <button
          type="button"
          onClick={() => onRightTabChange("leaders")}
          className={`flex items-center justify-center gap-1 whitespace-nowrap py-2.5 font-semibold transition-colors ${
            rightTab === "leaders" ? "border-b-2 border-up text-up" : "text-ink2 hover:text-ink1"
          }`}
        >
          <Zap className="h-3 w-3" />
          风口龙头
        </button>
        <button
          type="button"
          onClick={() => onRightTabChange("catalysts")}
          className={`flex items-center justify-center gap-1 whitespace-nowrap py-2.5 font-semibold transition-colors ${
            rightTab === "catalysts"
              ? "border-b-2 border-gold text-gold"
              : "text-ink2 hover:text-ink1"
          }`}
        >
          <Newspaper className="h-3 w-3" />
          催化快讯
        </button>
      </div>

      <div className="max-h-80 flex-1 divide-y divide-hairline overflow-y-auto lg:max-h-none">
        {rightTab === "timeline" ? (
          (board?.timeline ?? []).length === 0 ? (
            <div className="py-12 text-center text-xs text-ink2">暂无盘中分钟级异动记录</div>
          ) : (
            board!.timeline.map((ev) => (
              <button
                key={ev.id}
                type="button"
                onClick={() => onSelectTheme(ev.theme_symbol)}
                className="flex w-full items-start justify-between gap-2 px-3 py-2 text-left text-xs hover:bg-subtle/70"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono-num text-[10px] text-ink2">{ev.time}</span>
                    <span
                      className={`rounded px-1 py-0.5 text-[10px] font-semibold ${
                        ev.kind === "急拉点火"
                          ? "bg-up/15 text-up"
                          : ev.kind === "资金抽血"
                          ? "bg-down/15 text-down"
                          : "bg-gold/15 text-gold"
                      }`}
                    >
                      {ev.kind}
                    </span>
                  </div>
                  <div className="mt-1 truncate font-semibold text-ink1">{ev.theme_name}</div>
                </div>
                <span className={`font-mono-num shrink-0 font-bold ${ev.pct_chg == null ? "text-ink2" : ev.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                  {fmtPct(ev.pct_chg)}
                </span>
              </button>
            ))
          )
        ) : rightTab === "leaders" ? (
          (board?.wind_leaders ?? []).length === 0 ? (
            <div className="py-12 text-center text-xs text-ink2">暂无风口龙头数据</div>
          ) : (
            board!.wind_leaders.map((wl) => (
              <div
                key={wl.symbol}
                onContextMenu={(e) => {
                  e.preventDefault();
                  onOpenContextMenu({ x: e.clientX, y: e.clientY, symbol: wl.symbol, name: wl.name });
                }}
                className="space-y-1 px-3 py-2.5 text-xs hover:bg-subtle/50"
              >
                <div className="flex items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      onSelectStock(wl.symbol, true, {
                        title: "全市场风口龙头",
                        items: board!.wind_leaders.map((x) => ({ symbol: x.symbol, name: x.name })),
                      })
                    }
                    className="font-bold text-ink1 hover:text-optic"
                  >
                    {wl.name}{" "}
                    <span className="font-mono-num text-[10px] font-normal text-ink2">
                      {wl.symbol.split(".")[0]}
                    </span>
                  </button>
                  <span className={`font-mono-num font-bold ${wl.pct_chg == null ? "text-ink2" : wl.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                    {fmtPct(wl.pct_chg)}
                  </span>
                </div>
                <div className="font-mono-num flex items-center justify-between text-[10px] text-ink2">
                  <span>
                    主力净流{" "}
                    <b className={wl.main_net_yi == null ? "text-ink2" : wl.main_net_yi >= 0 ? "text-up" : "text-down"}>
                      {wl.main_net_yi == null ? "—" : (wl.main_net_yi > 0 ? "+" : "") + wl.main_net_yi.toFixed(2) + "亿"}
                    </b>
                  </span>
                  <button
                    type="button"
                    onClick={() => onQuickPool(wl.symbol, wl.name)}
                    className="flex items-center gap-0.5 text-optic hover:underline"
                  >
                    <FolderPlus className="h-3 w-3" />
                    入池分析
                  </button>
                </div>
                {wl.themes && <p className="line-clamp-1 text-[10px] text-ink2/90">{wl.themes}</p>}
              </div>
            ))
          )
        ) : (board?.catalyst_feed ?? []).length === 0 ? (
          <div className="py-12 text-center text-xs text-ink2">暂无当日涨停逻辑与催化快讯</div>
        ) : (
          board!.catalyst_feed!.map((nw) => (
            <div key={nw.news_id} className="space-y-1 px-3 py-2.5 text-xs hover:bg-subtle/50">
              <div className="flex items-center justify-between gap-1 text-[10px]">
                <div className="flex items-center gap-1">
                  <span
                    className={`rounded px-1 py-0.5 font-semibold ${
                      nw.sentiment_tag === "风险提示"
                        ? "bg-purpleWarn/15 text-purpleWarn"
                        : "bg-optic/15 text-optic"
                    }`}
                  >
                    {nw.source}
                  </span>
                  <span className="text-ink2">{nw.sentiment_tag}</span>
                </div>
                <span className="font-mono-num text-ink2">{nw.pub_time}</span>
              </div>
              <div className="font-semibold leading-snug text-ink1">{nw.title}</div>
              {nw.summary && nw.summary !== nw.title && (
                <p className="line-clamp-2 text-[10.5px] leading-relaxed text-ink2">{nw.summary}</p>
              )}
              {(nw.symbols?.length ?? 0) > 0 && (
                <div className="flex flex-wrap gap-1 pt-0.5">
                  {nw.symbols!.slice(0, 3).map((sym) => (
                    <button
                      key={sym}
                      type="button"
                      onClick={() => onSelectStock(sym, true)}
                      className="font-mono-num rounded border border-hairline bg-panel px-1.5 py-0.5 text-[10px] text-optic hover:border-optic"
                    >
                      {sym.split(".")[0]} ➔
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </aside>
  );
}
