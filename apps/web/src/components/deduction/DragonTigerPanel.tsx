"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Crosshair, LoaderCircle } from "lucide-react";
import { useRankingTactical } from "@/components/workstation/useRankingTactical";
import { fmtPct } from "@/lib/formatters";
import { validTicker } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { DragonTigerSection } from "@/types/terminal";
import { DragonTigerInspector } from "./DragonTigerInspector";
import { HotmoneyWorkbar, type HotmoneyNav } from "./HotmoneyWorkbar";
import {
  boardRows, direction, fmtWan, gradeTone, keySeats, netYi, structureEdge, turnover,
  type BoardFilter, type SortField,
} from "./lhbHelpers";

interface DragonTigerPanelProps extends HotmoneyNav {
  data: DragonTigerSection;
  historical: boolean;
  sopPicks: string[];
  onSelectStock: (symbol: string) => void;
  onAddToPlan: (symbol: string, name: string) => void;
}

const initial: BoardFilter = { trader: "", query: "", category: "all", sort: "lhb_net_yi", ascending: false };
const fields: [SortField, string][] = [["pct_chg", "涨跌幅"], ["lhb_net_yi", "榜净额"], ["turnover_rate", "换手率"]];
const columns = "grid min-w-0 flex-1 grid-cols-[minmax(0,1fr)_53px_64px_48px] items-center gap-1 text-right sm:grid-cols-[minmax(0,1fr)_70px_80px_64px]";

export function DragonTigerPanel({
  data, historical, sopPicks, onSelectStock, onAddToPlan, ...nav
}: DragonTigerPanelProps) {
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);
  const { onTactical, pendingSymbol } = useRankingTactical(data.data_date, historical, "review");
  const [filter, setFilter] = useState(initial);
  const filteredStocks = useMemo(() => boardRows(data, filter), [data, filter]);
  const [selected, setSelected] = useState(filteredStocks[0]?.symbol);
  const current = filteredStocks.find((s) => s.symbol === selected) ?? filteredStocks[0];
  if (current && current.symbol !== selected) setSelected(current.symbol);
  const dossier = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    dossier.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [filter.trader]);
  const stats = data.summary_stats;
  const categories = [
    ["all", "全部", data.listed_stocks.length], ["hotmoney", "高可信游资", stats.hotmoney_buy_stocks],
    ["inst", "机构合力", stats.inst_buy_stocks], ["suspect", "疑似假席", stats.suspect_warn_stocks],
    ["lasa", "散户扎堆", stats.lasa_warn_stocks],
  ] as const;
  const toggle = (trader: string) => setFilter({ ...filter, trader: filter.trader === trader ? "" : trader });

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-app text-xs">
      <HotmoneyWorkbar {...nav}>
        {categories.map(([category, label, count]) => (
          <button key={category} aria-pressed={filter.category === category}
            onClick={() => setFilter({ ...filter, category })}
            className="shrink-0 rounded-[4px] px-2 py-1 hover:text-ink1 aria-pressed:bg-optic/10 aria-pressed:text-optic">
            {label} <span className="font-mono-num">{count}</span>
          </button>
        ))}
        <input type="search" value={filter.query} placeholder="搜索代码/名称/题材" aria-label="搜索代码/名称/题材"
          onChange={(e) => setFilter({ ...filter, query: e.target.value })}
          className="h-6 w-40 shrink-0 rounded-[4px] border border-hairline bg-subtle px-2 text-ink1 focus:border-optic" />
        <span className="font-mono-num hidden xl:inline">高可信 {stats.high_conf_traders_count}/{stats.active_traders_count} 路</span>
      </HotmoneyWorkbar>
      <div role="group" aria-label="活跃游资" className="flex h-[34px] shrink-0 items-center gap-2 overflow-x-auto whitespace-nowrap border-b border-hairline bg-rail/60 px-3 text-[11px]">
        <button aria-pressed={!filter.trader} onClick={() => toggle("")}
          className="shrink-0 text-ink2 hover:text-ink1 aria-pressed:text-optic">全部席位</button>
        {data.active_traders.map((tr) => (
          <div key={tr.name} className="flex shrink-0 items-center gap-1 border-l border-hairline pl-2">
            <button aria-pressed={filter.trader === tr.name} title={tr.auth_label + " · " + tr.action_tag}
              onClick={() => toggle(tr.name)}
              className="flex items-center gap-1.5 rounded-[4px] px-1 py-1 text-ink1 hover:bg-subtle aria-pressed:bg-optic/10 aria-pressed:text-optic">
              <span aria-label={tr.auth_label} className={`size-1.5 rounded-full bg-current ${gradeTone[tr.auth_grade]}`} />
              {tr.name}
              <b className={`font-mono-num ${direction(tr.net_buy_wan)}`}>{fmtWan(tr.net_buy_wan)}</b>
            </button>
            {filter.trader === tr.name && (
              <button ref={dossier} className="text-optic hover:underline" onClick={() => openSeatDossier(tr.name)}>查12日战绩 ↗</button>
            )}
          </div>
        ))}
      </div>
      <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[minmax(0,1.25fr)_minmax(380px,0.95fr)] lg:overflow-hidden">
        <section aria-label="上榜个股" className="max-h-[42dvh] min-w-0 overflow-y-auto border-hairline bg-panel lg:max-h-none lg:border-r">
          <div className="sticky top-0 z-10 flex h-8 items-center gap-1 border-b border-hairline bg-rail px-2 text-[11px] text-ink2">
            <div className={columns}>
              <span className="truncate text-left">上榜 <b className="font-mono-num">{filteredStocks.length}</b> 只</span>
              {fields.map(([sort, label]) => (
                <button key={sort} aria-pressed={filter.sort === sort}
                  className="text-right hover:text-ink1 aria-pressed:text-optic"
                  onClick={() => setFilter({ ...filter, sort, ascending: filter.sort === sort && !filter.ascending })}>
                  {label}{filter.sort === sort && (filter.ascending ? "↑" : "↓")}
                </button>
              ))}
            </div>
            <span className="w-16 text-right sm:w-24">操作</span>
          </div>
          <ul className="divide-y divide-hairline">
            {filteredStocks.map((st) => (
              <li key={st.symbol} data-selected={current === st || pendingSymbol === st.symbol} onContextMenu={(e) => {
                e.preventDefault();
                openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: st.symbol, name: st.name });
              }} className={`pgc-quiet-row flex items-center gap-1 border-l-2 pl-1.5 pr-2 ${structureEdge[st.structure_tone]} ${current === st ? "bg-optic/10" : "hover:bg-subtle"}`}>
                <button className={`${columns} py-2 text-[11px] text-ink1 sm:text-xs`}
                  aria-pressed={current === st} onClick={() => setSelected(st.symbol)}>
                  <span className="min-w-0 text-left">
                    <span className="flex flex-wrap items-baseline gap-x-1.5">
                      <b className="truncate">{st.name}</b>
                      <span className="font-mono-num text-[10px] text-ink2">{st.code}</span>
                      <span className="truncate text-[10px] text-ink2">{st.industry}</span>
                    </span>
                    <span className="mt-0.5 flex items-center gap-1 text-[10px]">
                      <span className="max-w-full shrink-0 truncate font-medium" title={st.structure_tag}>{st.structure_tag}</span>
                      {keySeats(st).map((tag, i) => (
                        <span key={i} className={`truncate border-l border-hairline pl-1 text-ink2 ${i ? "hidden sm:block" : ""}`} title={tag}>{tag}</span>
                      ))}
                    </span>
                  </span>
                  <b className={`font-mono-num ${direction(st.pct_chg)}`}>{fmtPct(st.pct_chg)}</b>
                  <b className={`font-mono-num ${direction(st.lhb_net_yi)}`}>{netYi(st.lhb_net_yi)}</b>
                  <span className="font-mono-num text-ink2">{turnover(st.turnover_rate)}</span>
                </button>
                <div className="pgc-quiet-actions flex w-16 flex-wrap items-center justify-end gap-x-1 text-[11px] text-optic sm:w-24">
                  <button data-preview-symbol={st.symbol} data-stock-name={st.name} onClick={() => onSelectStock(st.symbol)}
                    className="py-1 hover:underline">看图</button>
                  {onTactical && validTicker(st.symbol, "CN_A") && (
                    <button aria-label="战术推演" title="核对当日不复权价格后推演" disabled={pendingSymbol === st.symbol}
                      onClick={() => onTactical(st.symbol)} className="rounded-[4px] p-1 hover:bg-optic/10">
                      {pendingSymbol === st.symbol ? <LoaderCircle size={14} className="motion-safe:animate-spin" /> : <Crosshair size={14} />}
                    </button>
                  )}
                  <button className="py-1 hover:underline" onClick={() => onAddToPlan(st.symbol, st.name)}>
                    {sopPicks.includes(st.symbol) ? "已加" : "+计划"}
                  </button>
                </div>
              </li>
            ))}
          </ul>
          {!current && (
            <div className="py-8 text-center text-ink2">暂无符合条件的个股
              <button className="ml-2 text-optic" onClick={() => setFilter(initial)}>清除筛选</button>
            </div>
          )}
        </section>
        {current && (
          <DragonTigerInspector key={current.symbol} stock={current} inPlan={sopPicks.includes(current.symbol)}
            onSelectStock={onSelectStock} onAddToPlan={onAddToPlan} openSeatDossier={openSeatDossier} />
        )}
      </div>
    </div>
  );
}
