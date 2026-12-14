"use client";

import { useEffect, useRef } from "react";
import { Award, LineChart, Shuffle, TrendingDown, TrendingUp } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { DrillPackPayload } from "@/types/terminal";
import {
  paintDrillEquityCanvas,
  type DrillEquityPoint,
  type DrillRankCard,
  type DrillTradeRecord,
} from "./klineDrillUtils";

interface KlineDrillSidebarProps {
  finished: boolean;
  pack: DrillPackPayload | null;
  rankCard: DrillRankCard | null;
  totalRetPct: number;
  totalEquity: number;
  equityCurve: DrillEquityPoint[];
  perfStats: { maxDd: number; sellsCount: number; winRate: number | null };
  posRatioPct: number;
  totalShares: number;
  sharesSellable: number;
  sharesBoughtToday: number;
  avgCost: number;
  holdingPnlPct: number;
  trades: DrillTradeRecord[];
  onNextRandom: () => void;
  onOpenWatch: (symbol: string) => void;
}

export function KlineDrillSidebar({
  finished,
  pack,
  rankCard,
  totalRetPct,
  totalEquity,
  equityCurve,
  perfStats,
  posRatioPct,
  totalShares,
  sharesSellable,
  sharesBoughtToday,
  avgCost,
  holdingPnlPct,
  trades,
  onNextRandom,
  onOpenWatch,
}: KlineDrillSidebarProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const equityCanvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    if (!equityCanvasRef.current) return;
    paintDrillEquityCanvas(equityCanvasRef.current, equityCurve, totalRetPct, opticTheme, colorScheme);
  }, [equityCurve, totalRetPct, opticTheme, colorScheme]);

  return (
    <aside className="flex min-h-0 flex-col overflow-y-auto bg-rail p-3.5 text-xs lg:col-span-4 xl:col-span-3">
      {finished && pack && rankCard && (
        <div className="panel-card pgc-pop-in mb-3 border-gold/50 p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1 font-bold text-gold">
              <Award className="h-4 w-4" />
              本局复盘揭晓
            </span>
            <span className={`rounded border px-2 py-0.5 text-[11px] font-extrabold ${rankCard.tone}`}>
              {rankCard.rank} · {rankCard.title}
            </span>
          </div>
          <div className="mt-2 rounded-lg bg-subtle/70 p-2">
            <div className="flex items-center justify-between font-bold text-ink1">
              <span>
                {pack.name} <span className="font-mono-num text-[11px] text-ink2">{pack.code}</span>
              </span>
              <span className="text-[10.5px] text-optic">{pack.industry}</span>
            </div>
            <div className="font-mono-num mt-1 text-[10px] text-ink2">
              真实区间：{pack.date_span}（期间 {pack.zt_in_drill} 次涨停）
            </div>
          </div>
          <p className="mt-2 text-[11px] leading-relaxed text-ink1">{rankCard.comment}</p>
          <div className="mt-2.5 grid grid-cols-2 gap-1.5">
            <button
              type="button"
              onClick={onNextRandom}
              className="flex items-center justify-center gap-1 rounded-md bg-purpleWarn py-1.5 text-[11px] font-bold text-[var(--control-ink)] hover:opacity-90"
            >
              <Shuffle className="h-3 w-3" />
              再来一局盲盒
            </button>
            <button
              type="button"
              onClick={() => onOpenWatch(pack.symbol)}
              className="flex items-center justify-center gap-1 rounded-md border border-optic/50 bg-optic/15 py-1.5 text-[11px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
            >
              <LineChart className="h-3 w-3" />
              去实盘看全图
            </button>
          </div>
        </div>
      )}

      <div className="grid grid-cols-2 gap-2">
        <div className="panel-card p-2.5">
          <div className="text-[10px] text-ink2">模拟总收益率</div>
          <div
            className={`font-mono-num mt-0.5 text-lg font-extrabold ${
              totalRetPct >= 0 ? "text-up" : "text-down"
            }`}
          >
            {fmtPct(totalRetPct)}
          </div>
          <div className="font-mono-num text-[10px] text-ink2">
            总资产 ¥{Math.round(totalEquity).toLocaleString()}
          </div>
        </div>

        <div className="panel-card p-2.5">
          <div className="text-[10px] text-ink2">同期死拿对比</div>
          <div
            className={`font-mono-num mt-0.5 text-lg font-extrabold ${
              (equityCurve[equityCurve.length - 1]?.bhPct ?? 0) >= 0 ? "text-up" : "text-down"
            }`}
          >
            {fmtPct(equityCurve[equityCurve.length - 1]?.bhPct ?? 0)}
          </div>
          <div className="font-mono-num text-[10px] text-ink2">
            最大回撤 -{perfStats.maxDd.toFixed(1)}%
          </div>
        </div>
      </div>

      <div className="panel-card mt-2.5 space-y-1.5 p-2.5 text-[11px]">
        <div className="flex items-center justify-between">
          <span className="text-ink2">当前仓位 / 持仓</span>
          <span className="font-mono-num font-bold text-ink1">
            {posRatioPct.toFixed(0)}% · {totalShares.toLocaleString()}股
          </span>
        </div>
        <div className="flex items-center justify-between">
          <span className="text-ink2">T+1 可卖 / 今买锁定</span>
          <span className="font-mono-num text-[10.5px]">
            <b className="text-optic">{sharesSellable}</b> /{" "}
            <b className="text-gold">{sharesBoughtToday}</b>
          </span>
        </div>
        <div className="flex items-center justify-between">
          <span className="text-ink2">持仓成本 / 浮盈</span>
          <span
            className={`font-mono-num font-bold ${holdingPnlPct >= 0 ? "text-up" : "text-down"}`}
          >
            {totalShares > 0 ? `${fmtPrice(avgCost)} (${fmtPct(holdingPnlPct)})` : "空仓等待"}
          </span>
        </div>
      </div>

      <div className="panel-card mt-2.5 p-2.5">
        <div className="mb-1 flex items-center justify-between text-[10.5px]">
          <span className="font-bold text-ink1">净值曲线 vs 死拿收益</span>
          <span className="flex items-center gap-2 text-[9.5px] text-ink2">
            <span className="text-up">━ 我</span>
            <span className="text-optic">┄ 死拿</span>
          </span>
        </div>
        <canvas ref={equityCanvasRef} className="h-[104px] w-full" />
      </div>

      <div className="mt-3 flex min-h-0 flex-1 flex-col">
        <div className="mb-1.5 flex items-center justify-between text-[11px] font-bold text-ink1">
          <span>本局交割流水</span>
          <span className="font-mono-num text-[10px] font-normal text-ink2">
            {perfStats.winRate !== null
              ? `胜率 ${perfStats.winRate.toFixed(0)}% (${perfStats.sellsCount}笔)`
              : `${trades.length} 笔操作`}
          </span>
        </div>
        <div className="panel-card min-h-[90px] flex-1 space-y-1 overflow-y-auto p-2">
          {trades.length === 0 ? (
            <div className="py-6 text-center text-[10.5px] text-ink2">
              按 <span className="pgc-kbd">空格</span> 推进日期，看准形态果断买阴低吸或打板！
            </div>
          ) : (
            [...trades].reverse().map((t, i) => (
              <div
                key={`${t.idx}-${t.side}-${i}`}
                className="font-mono-num flex items-center justify-between rounded bg-subtle/60 px-2 py-1 text-[10.5px]"
              >
                <div className="flex items-center gap-1.5">
                  <span className="text-ink2">{t.dayLabel}</span>
                  <span
                    className={`inline-flex items-center gap-0.5 rounded px-1 font-sans text-[9.5px] font-bold ${
                      t.side === "BUY" ? "bg-up/15 text-up" : "bg-down/15 text-down"
                    }`}
                  >
                    {t.side === "BUY" ? (
                      <TrendingUp className="h-2.5 w-2.5" />
                    ) : (
                      <TrendingDown className="h-2.5 w-2.5" />
                    )}
                    {t.side === "BUY" ? "买" : "卖"}
                  </span>
                  <span className="text-ink1">{fmtPrice(t.price)}</span>
                </div>
                <span
                  className={
                    t.pnlPct !== undefined
                      ? t.pnlPct >= 0
                        ? "font-bold text-up"
                        : "font-bold text-down"
                      : "text-ink2"
                  }
                >
                  {t.pnlPct !== undefined ? fmtPct(t.pnlPct) : `${t.shares / 100}手`}
                </span>
              </div>
            ))
          )}
        </div>
      </div>
    </aside>
  );
}
