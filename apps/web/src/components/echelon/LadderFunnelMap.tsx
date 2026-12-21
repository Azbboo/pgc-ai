"use client";

import { AlertTriangle, Layers3, TrendingUp } from "lucide-react";
import { safeDiv } from "@/lib/formatters";
import type { EchelonResponse } from "@/types/terminal";
import { LadderStockTile, type LadderActions } from "./LadderStockTile";

type Stocks = EchelonResponse["ladder_tiers"][number]["stocks"];

function ladderRows(tiers: EchelonResponse["ladder_tiers"]) {
  const byBoard = new Map<number, Stocks>();
  for (const { stocks } of tiers) {
    for (const stock of stocks) {
      const board = stock.board_count;
      if (!Number.isSafeInteger(board) || board < 0) continue;
      const group = byBoard.get(board) ?? [];
      group.push(stock);
      byBoard.set(board, group);
    }
  }
  const maxBoard = Math.max(0, ...byBoard.keys());
  const rows = Array.from({ length: maxBoard }, (_, i) => {
    const board = maxBoard - i;
    const stocks = byBoard.get(board) ?? [];
    const lower = board > 1 ? byBoard.get(board - 1)?.length : 0;
    return {
      board, stocks,
      label: board === maxBoard && board >= 3 ? `${board}板 · 空间总龙` : `${board}连板`,
      rate: lower ? Math.min(100, Math.round(safeDiv(stocks.length, lower) * 100)) : null,
    };
  });
  return { maxBoard, rows, trend: byBoard.get(0) ?? [] };
}

function BrokenBoardRail({ data, onSelectStock, onContextMenuStock }: LadderActions & { data: EchelonResponse }) {
  const broken = data.evo_matrix.filter((row) => {
    const latest = row.days.at(-1)?.status;
    return latest === "BROKEN" || latest === "ELIMINATED";
  });
  return (
    <aside className="border-t border-hairline bg-rail/50 xl:col-span-3 xl:border-l xl:border-t-0">
      <header className="flex h-8 items-center justify-between border-b border-hairline px-3">
        <b className="text-down">高标断板 / 淘汰分流</b>
        <span className="font-mono-num text-[11px] text-ink2">{broken.length} 只</span>
      </header>
      <div className="divide-y divide-hairline">
        {!broken.length && <p className="px-3 py-6 text-center text-[11px] text-ink2">当日暂无高标断板记录</p>}
        {broken.map(({ symbol, name, days, theme_name, drv_label }) => {
          const previous = days.at(-2)?.board_count;
          return (
            <button
              key={symbol}
              type="button"
              data-preview-symbol={symbol}
              data-stock-name={name}
              onClick={() => onSelectStock(symbol)}
              onContextMenu={(e) => onContextMenuStock(e, symbol, name)}
              className="flex w-full items-center justify-between gap-2 border-l-2 border-l-down px-3 py-1.5 text-left hover:bg-subtle"
            >
              <span className="min-w-0">
                <b className="block truncate text-ink1">{name}</b>
                <span className="block truncate text-[10px] text-ink2">{theme_name} · {drv_label}</span>
              </span>
              <span className="font-mono-num flex shrink-0 flex-col items-end gap-0.5 text-[10px] text-ink2">
                <span className="rounded-subtle bg-down/10 px-1.5 py-0.5 text-down">
                  {days.at(-1)?.status === "BROKEN" ? "炸板/断板" : "高标淘汰"}
                </span>
                {!!previous && <span>昨 {previous}板</span>}
              </span>
            </button>
          );
        })}
      </div>
    </aside>
  );
}

export function LadderFunnelMap({ data, ...actions }: LadderActions & { data: EchelonResponse }) {
  const { maxBoard, rows, trend } = ladderRows(data.ladder_tiers);
  const gaps = rows.filter((row) => !row.stocks.length);
  const tiles = (stocks: Stocks) => (
    <div className="grid min-w-0 flex-1 grid-cols-1 gap-1.5 sm:grid-cols-2 lg:grid-cols-[repeat(auto-fill,minmax(235px,1fr))]">
      {stocks.map((stock) => <LadderStockTile key={stock.symbol} stock={stock} {...actions} />)}
    </div>
  );
  return (
    <section className="overflow-hidden rounded-card border border-hairline bg-panel text-xs">
      <header className="flex min-h-[34px] flex-wrap items-center gap-x-3 gap-y-1 border-b border-hairline bg-rail/60 px-3 py-1.5">
        <h2 className="flex items-center gap-1.5 font-semibold text-ink1">
          <Layers3 size={14} className="text-optic" />连板晋级漏斗
        </h2>
        <span className="font-mono-num text-[11px] text-ink2">最高 {maxBoard} 板</span>
        {gaps.length > 0 && (
          <span className="flex items-center gap-1 rounded-subtle border border-down/40 bg-down/10 px-1.5 py-0.5 text-[10px] text-down">
            <AlertTriangle size={11} />梯队断层
            <span className="font-mono-num">{gaps.map(({ board }) => board + "板").join("、")}</span>
          </span>
        )}
        <div className="flex flex-wrap items-center gap-x-3 text-[10px] text-ink2 sm:ml-auto">
          <span><span className="text-up">●</span> 硬科技/真主线</span>
          <span><span className="text-gold">●</span> 身位先手</span>
          <span><span className="text-purpleWarn">●</span> 玄学/情绪警示</span>
        </div>
      </header>
      <div className="grid grid-cols-1 xl:grid-cols-12">
        <div className="min-w-0 divide-y divide-hairline xl:col-span-9">
          {!rows.length && <p className="py-8 text-center text-ink2">当日暂无连板梯队晋级数据</p>}
          {rows.map(({ board, label, stocks, rate }) => {
            const gap = !stocks.length;
            const edge = gap ? "border-l-down bg-down/[0.04]" : board >= 3 ? "border-l-up" : "border-l-gold";
            return (
              <div
                key={board}
                data-tier={board}
                className={`flex min-h-12 flex-col gap-2 border-l-2 px-2.5 py-1.5 md:flex-row md:items-center ${edge}`}
              >
                <div className="font-mono-num flex shrink-0 flex-wrap items-center justify-between gap-1.5 md:w-44 md:flex-col md:items-stretch md:border-r md:border-hairline md:pr-3">
                  <div className="flex items-baseline justify-between gap-2">
                    <b className={gap ? "text-down" : "text-ink1"}>{label}</b>
                    <span className="text-[11px] text-ink2">{stocks.length} 只</span>
                  </div>
                  {!gap && (
                    <div
                      className="flex min-w-28 items-center gap-2"
                      title="当日该层与下一层家数之比，最高按 100% 展示"
                    >
                      <div className="h-[3px] flex-1 bg-subtle">
                        <div className={board >= 3 ? "h-full bg-up" : "h-full bg-gold"} style={{ width: (rate ?? 0) + "%" }} />
                      </div>
                      <span className="text-[10px] text-ink2">晋级比 {rate == null ? "—" : rate + "%"}</span>
                    </div>
                  )}
                </div>
                {gap ? (
                  <span className="flex items-center gap-1.5 text-[11px] text-down">
                    <AlertTriangle size={13} />该层断档，留意低位晋级与趋势股承接
                  </span>
                ) : tiles(stocks)}
              </div>
            );
          })}
          {trend.length > 0 && (
            <div className="flex flex-col gap-2 border-l-2 border-t border-hairline border-l-optic bg-optic/[0.03] px-2.5 py-1.5 md:flex-row md:items-center">
              <span className="flex shrink-0 items-center gap-1.5 font-semibold text-optic md:w-44">
                <TrendingUp size={14} />平行趋势容量中军
              </span>
              {tiles(trend)}
            </div>
          )}
        </div>
        <BrokenBoardRail data={data} {...actions} />
      </div>
    </section>
  );
}
