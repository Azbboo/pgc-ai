"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Crosshair, LoaderCircle, ShieldCheck } from "lucide-react";
import { useRankingTactical } from "@/components/workstation/useRankingTactical";
import { isReadOnlySession } from "@/lib/authSession";
import { fmtPct } from "@/lib/formatters";
import { validTicker } from "@/lib/routes";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { CapitalCampsSection } from "@/types/review";
import type { DragonTigerSection } from "@/types/terminal";
import { DragonTigerDeepLinkBar, DragonTigerFilterPopover } from "./DragonTigerFilterPopover";
import { DragonTigerInspector } from "./DragonTigerInspector";
import { HotmoneyWorkbar, type HotmoneyNav } from "./HotmoneyWorkbar";
import {
  boardRows,
  buildFlagSets,
  DEFAULT_DOSSIER_WINDOW_DAYS,
  direction,
  fmtWan,
  gradeTone,
  keySeats,
  matchesBoardCategory,
  netYi,
  structureEdge,
  turnover,
  type BoardCategory,
  type BoardFilter,
  type CampFilterKey,
  type LhbFlagKey,
  type SortField,
} from "./lhbHelpers";

interface DragonTigerPanelProps extends HotmoneyNav {
  data?: Partial<DragonTigerSection> | null;
  capitalCamps?: CapitalCampsSection;
  historical: boolean;
  changing?: boolean;
  riskReady?: boolean;
  riskReason?: string;
  blockedSymbols?: ReadonlySet<string>;
  sopPicks: string[];
  initialCamp?: CampFilterKey | null;
  initialFlag?: LhbFlagKey | null;
  initialSymbol?: string | null;
  dossierWindowDays?: number;
  desktopPrimarySlot?: ReactNode;
  desktopRightSlot?: ReactNode;
  onClearUrlFilter?: (keys: Array<"camp" | "flag" | "symbol">) => void;
  onSelectStock: (symbol: string) => void;
  onAddToPlan: (symbol: string, name: string) => void;
}

const initial: BoardFilter = {
  trader: "",
  query: "",
  category: "all",
  sort: "lhb_net_yi",
  ascending: false,
  realMainOnly: false,
  camp: null,
  flag: null,
};
const fields: [SortField, string][] = [["pct_chg", "涨跌幅"], ["lhb_net_yi", "榜净额"], ["turnover_rate", "换手率"]];
const columns =
  "grid min-w-0 flex-1 grid-cols-[minmax(0,1fr)_53px_64px_48px] items-center gap-1 text-right sm:grid-cols-[minmax(0,1fr)_70px_80px_64px]";

function matchSymbol(rowSymbol: string, rowCode: string, target: string): boolean {
  const clean = target.trim().toUpperCase();
  if (!clean) return false;
  return rowSymbol.toUpperCase() === clean || rowCode.toUpperCase() === clean || rowSymbol.toUpperCase().startsWith(clean + ".");
}

export function DragonTigerPanel({
  data,
  capitalCamps,
  historical,
  changing = false,
  riskReady = true,
  riskReason = "",
  blockedSymbols,
  sopPicks,
  initialCamp = null,
  initialFlag = null,
  initialSymbol = null,
  dossierWindowDays = DEFAULT_DOSSIER_WINDOW_DAYS,
  desktopPrimarySlot,
  desktopRightSlot,
  onClearUrlFilter,
  onSelectStock,
  onAddToPlan,
  ...nav
}: DragonTigerPanelProps) {
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);
  const readOnly = isReadOnlySession(useAuthStore((s) => s.authUser), useAuthStore((s) => s.accessToken));
  const listedStocks = useMemo(() => (Array.isArray(data?.listed_stocks) ? data.listed_stocks : []), [data?.listed_stocks]);
  const activeTraders = useMemo(() => (Array.isArray(data?.active_traders) ? data.active_traders : []), [data?.active_traders]);
  const { onTactical, pendingSymbol } = useRankingTactical(data?.data_date ?? "", historical || !riskReady, "review");

  const [filter, setFilter] = useState<BoardFilter>(() => ({
    ...initial,
    camp: initialCamp,
    flag: initialFlag,
  }));
  const [focusSymbol, setFocusSymbol] = useState<string>(initialSymbol ?? "");

  useEffect(() => {
    setFilter((prev) => ({ ...prev, camp: initialCamp, flag: initialFlag }));
  }, [initialCamp, initialFlag]);

  useEffect(() => {
    setFocusSymbol(initialSymbol ?? "");
  }, [initialSymbol]);

  const flagSets = useMemo(() => buildFlagSets(capitalCamps), [capitalCamps]);
  const filteredStocks = useMemo(() => boardRows(data, filter, flagSets), [data, filter, flagSets]);

  const matchedInitial = useMemo(
    () => (focusSymbol ? filteredStocks.find((s) => matchSymbol(s.symbol, s.code, focusSymbol)) : undefined),
    [filteredStocks, focusSymbol]
  );
  const focusMissing = Boolean(focusSymbol && !matchedInitial);

  const [selected, setSelected] = useState<string | undefined>(() => matchedInitial?.symbol ?? filteredStocks[0]?.symbol);
  const rowRefs = useRef<Map<string, HTMLLIElement>>(new Map());

  useEffect(() => {
    if (!matchedInitial) return;
    setSelected(matchedInitial.symbol);
    rowRefs.current.get(matchedInitial.symbol)?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [matchedInitial]);

  const current = focusMissing
    ? undefined
    : filteredStocks.find((s) => s.symbol === selected) ?? filteredStocks[0];
  if (current && current.symbol !== selected) setSelected(current.symbol);

  const dossier = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    dossier.current?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [filter.trader]);

  const categories = useMemo<readonly [BoardCategory, string, number][]>(() => {
    const countOf = (cat: BoardCategory) => listedStocks.filter((st) => matchesBoardCategory(st, cat)).length;
    return [
      ["all", "全部", listedStocks.length],
      ["hotmoney", "高可信游资", countOf("hotmoney")],
      ["inst", "机构合力", countOf("inst")],
      ["quant", "量化/混居", countOf("quant")],
      ["suspect", "疑似假席", countOf("suspect")],
      ["lasa", "散户扎堆", countOf("lasa")],
    ] as const;
  }, [listedStocks]);

  const highConfTradersCount = useMemo(
    () => activeTraders.filter((tr) => tr.auth_grade === "HIGH").length,
    [activeTraders]
  );

  const toggle = (trader: string) => setFilter((prev) => ({ ...prev, trader: prev.trader === trader ? "" : trader }));

  const clearFocusSymbol = () => {
    setFocusSymbol("");
    onClearUrlFilter?.(["symbol"]);
  };

  const resetAllFilters = () => {
    setFilter(initial);
    setFocusSymbol("");
    onClearUrlFilter?.(["camp", "flag", "symbol"]);
  };

  const handleSelectRow = (sym: string, code: string) => {
    setSelected(sym);
    if (focusSymbol && !matchSymbol(sym, code, focusSymbol)) {
      clearFocusSymbol();
    }
  };

  const activeFilterCount =
    (filter.category !== "all" ? 1 : 0) +
    (filter.realMainOnly ? 1 : 0) +
    (filter.query.trim() ? 1 : 0) +
    (filter.camp ? 1 : 0) +
    (filter.flag ? 1 : 0);

  const realMainToggle = (
    <button
      type="button"
      aria-pressed={Boolean(filter.realMainOnly)}
      onClick={() => setFilter((prev) => ({ ...prev, realMainOnly: !prev.realMainOnly }))}
      title="仅看真主力（屏蔽量化·拉萨与疑似蹭席）"
      className={`inline-flex shrink-0 items-center gap-1 rounded-subtle border px-2 py-0.5 text-[11px] font-semibold transition-colors ${
        filter.realMainOnly
          ? "border-optic/60 bg-optic/15 text-optic"
          : "border-hairline bg-subtle text-ink2 hover:text-ink1"
      }`}
    >
      <ShieldCheck className="h-3 w-3" />
      <span>仅看真主力</span>
    </button>
  );

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-app text-xs">
      <HotmoneyWorkbar
        {...nav}
        primarySlot={desktopPrimarySlot}
        popoverLabel="筛选"
        popoverShowBelow="1400"
        activeFilterCount={activeFilterCount}
        rightSlot={desktopRightSlot}
        popoverContent={
          <DragonTigerFilterPopover
            categories={categories}
            filter={filter}
            activeFilterCount={activeFilterCount}
            realMainToggle={realMainToggle}
            onSelectCategory={(category) => setFilter((prev) => ({ ...prev, category }))}
            onChangeQuery={(query) => setFilter((prev) => ({ ...prev, query }))}
            onResetAll={resetAllFilters}
          />
        }
      >
        {categories.map(([category, label, count]) => {
          const secondary = category === "inst" || category === "suspect" || category === "lasa";
          const cls = secondary ? "hidden min-[1400px]:inline-flex" : "hidden xl:inline-flex";
          return (
            <button
              key={category}
              type="button"
              aria-pressed={filter.category === category}
              onClick={() => setFilter((prev) => ({ ...prev, category }))}
              className={`${cls} shrink-0 items-center gap-1 rounded-subtle px-1.5 py-1 hover:text-ink1 aria-pressed:bg-optic/10 aria-pressed:text-optic`}
            >
              {label} <span className="font-mono-num">{count}</span>
            </button>
          );
        })}
        {realMainToggle}
        <input
          type="search"
          value={filter.query}
          placeholder="搜索代码/名称/题材"
          aria-label="搜索代码/名称/题材"
          onChange={(e) => setFilter((prev) => ({ ...prev, query: e.target.value }))}
          className="h-6 w-28 shrink-0 rounded-subtle border border-hairline bg-subtle px-2 text-ink1 focus:border-optic min-[1400px]:w-36"
        />
        <span className="font-mono-num hidden 2xl:inline">
          高可信 {highConfTradersCount}/{activeTraders.length} 路
        </span>
      </HotmoneyWorkbar>

      <div inert={changing || undefined} data-lhb-body="" className="flex min-h-0 min-w-0 flex-1 flex-col">
      {!riskReady && (
        <div role="status" className="border-b border-gold/40 bg-gold/10 px-3 py-1.5 text-[11px] font-medium text-ink1">
          {riskReason || "当日龙虎榜与收盘风险归档暂不可用，已暂停加入计划与战术推演。"}
        </div>
      )}
      <DragonTigerDeepLinkBar
        camp={filter.camp}
        flag={filter.flag}
        focusSymbol={focusSymbol}
        onClearCamp={() => {
          setFilter((prev) => ({ ...prev, camp: null }));
          onClearUrlFilter?.(["camp"]);
        }}
        onClearFlag={() => {
          setFilter((prev) => ({ ...prev, flag: null }));
          onClearUrlFilter?.(["flag"]);
        }}
        onClearSymbol={clearFocusSymbol}
        onResetAll={resetAllFilters}
      />

      <div
        role="group"
        aria-label="活跃游资"
        className="flex h-[32px] shrink-0 items-center gap-2 overflow-x-auto whitespace-nowrap border-b border-hairline bg-rail/60 px-3 text-[11px]"
      >
        <button
          type="button"
          aria-pressed={!filter.trader}
          onClick={() => toggle("")}
          className="shrink-0 text-ink2 hover:text-ink1 aria-pressed:text-optic"
        >
          全部席位
        </button>
        {activeTraders.map((tr) => (
          <div key={tr.name} className="flex shrink-0 items-center gap-1 border-l border-hairline pl-2">
            <button
              type="button"
              aria-pressed={filter.trader === tr.name}
              title={tr.auth_label + " · " + tr.action_tag}
              onClick={() => toggle(tr.name)}
              className="flex items-center gap-1.5 rounded-subtle px-1 py-1 text-ink1 hover:bg-subtle aria-pressed:bg-optic/10 aria-pressed:text-optic"
            >
              <span aria-label={tr.auth_label} className={`size-1.5 rounded-full bg-current ${gradeTone[tr.auth_grade]}`} />
              {tr.name}
              <b className={`font-mono-num ${direction(tr.net_buy_wan)}`}>{fmtWan(tr.net_buy_wan)}</b>
            </button>
            {filter.trader === tr.name && (
              <button
                type="button"
                ref={dossier}
                className="text-optic hover:underline"
                onClick={() => openSeatDossier(tr.name)}
              >
                查{dossierWindowDays}日战绩 ↗
              </button>
            )}
          </div>
        ))}
      </div>

      <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[minmax(0,1.25fr)_minmax(380px,0.95fr)] lg:overflow-hidden">
        <section
          aria-label="上榜个股"
          className="max-h-[44dvh] min-w-0 overflow-y-auto border-hairline bg-panel lg:max-h-none lg:border-r"
        >
          <div className="sticky top-0 z-10 flex h-8 items-center gap-1 border-b border-hairline bg-rail px-2 text-[11px] text-ink2">
            <div className={columns}>
              <span className="truncate text-left">
                上榜 <b className="font-mono-num">{filteredStocks.length}</b> 只
              </span>
              {fields.map(([sort, label]) => (
                <button
                  type="button"
                  key={sort}
                  aria-pressed={filter.sort === sort}
                  className="text-right hover:text-ink1 aria-pressed:text-optic"
                  onClick={() =>
                    setFilter((prev) => ({
                      ...prev,
                      sort,
                      ascending: prev.sort === sort && !prev.ascending,
                    }))
                  }
                >
                  {label}
                  {filter.sort === sort && (filter.ascending ? "↑" : "↓")}
                </button>
              ))}
            </div>
            <span className="w-16 text-right sm:w-24">操作</span>
          </div>
          <ul className="divide-y divide-hairline">
            {filteredStocks.map((st) => {
              const symKey = st.symbol.toUpperCase();
              const isThreeDay = flagSets.threeDayAdd.has(symKey);
              const isResonance = flagSets.resonance.has(symKey);
              const isFocused = Boolean(focusSymbol && matchSymbol(st.symbol, st.code, focusSymbol));
              return (
                <li
                  key={st.symbol}
                  ref={(el) => {
                    if (el) rowRefs.current.set(st.symbol, el);
                    else rowRefs.current.delete(st.symbol);
                  }}
                  data-highlighted-symbol={isFocused ? "true" : undefined}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: st.symbol, name: st.name });
                  }}
                  className={`flex items-center gap-1 border-l-2 pl-1.5 pr-2 ${structureEdge[st.structure_tone]} ${
                    current === st ? "bg-optic/10" : "hover:bg-subtle"
                  } ${isFocused ? "ring-1 ring-inset ring-gold/60" : ""}`}
                >
                  <button
                    type="button"
                    className={`${columns} py-2 text-[11px] text-ink1 sm:text-xs`}
                    aria-pressed={current === st}
                    onClick={() => handleSelectRow(st.symbol, st.code)}
                  >
                    <span className="min-w-0 text-left">
                      <span className="flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
                        <b className="truncate">{st.name}</b>
                        <span className="font-mono-num text-[10px] text-ink2">{st.code}</span>
                        <span className="truncate text-[10px] text-ink2">{st.industry}</span>
                        {isThreeDay && (
                          <span className="rounded-subtle border border-gold/50 bg-gold/15 px-1 text-[10px] font-semibold text-gold">
                            3日连加
                          </span>
                        )}
                        {isResonance && (
                          <span className="rounded-subtle border border-up/50 bg-up/15 px-1 text-[10px] font-semibold text-up">
                            共振锁仓
                          </span>
                        )}
                      </span>
                      <span className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[10px]">
                        <span className="shrink-0 font-medium" title={st.structure_tag}>
                          {st.structure_tag}
                        </span>
                        {keySeats(st).map((tag, i) => (
                          <span
                            key={i}
                            className={`border-l border-hairline pl-1 text-ink2 sm:truncate ${
                              i ? "hidden sm:inline" : ""
                            }`}
                            title={tag}
                          >
                            {tag}
                          </span>
                        ))}
                      </span>
                    </span>
                    <b className={`font-mono-num ${direction(st.pct_chg)}`}>{fmtPct(st.pct_chg)}</b>
                    <b className={`font-mono-num ${direction(st.lhb_net_yi)}`}>{netYi(st.lhb_net_yi)}</b>
                    <span className="font-mono-num text-ink2">{turnover(st.turnover_rate)}</span>
                  </button>
                  <div className="flex w-16 flex-wrap items-center justify-end gap-x-1 text-[11px] text-optic sm:w-24">
                    <button
                      type="button"
                      data-preview-symbol={st.symbol}
                      data-stock-name={st.name}
                      onClick={() => onSelectStock(st.symbol)}
                      className="py-1 hover:underline"
                    >
                      看图
                    </button>
                    {riskReady && !blockedSymbols?.has(symKey) && onTactical && validTicker(st.symbol, "CN_A") && (
                      <button
                        type="button"
                        aria-label="战术推演"
                        title="核对当日不复权价格后推演"
                        disabled={pendingSymbol === st.symbol}
                        onClick={() => onTactical(st.symbol)}
                        className="rounded-subtle p-1 hover:bg-optic/10"
                      >
                        {pendingSymbol === st.symbol ? (
                          <LoaderCircle size={14} className="motion-safe:animate-spin" />
                        ) : (
                          <Crosshair size={14} />
                        )}
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={!riskReady || Boolean(blockedSymbols?.has(symKey))}
                      title={!riskReady ? (riskReason || "风险清单暂不可用") : blockedSymbols?.has(symKey) ? "触发当日硬风控拦截" : undefined}
                      className="py-1 enabled:hover:underline disabled:cursor-not-allowed disabled:text-ink2"
                      onClick={() => ((riskReady && !blockedSymbols?.has(symKey)) || readOnly) && onAddToPlan(st.symbol, st.name)}
                    >
                      {sopPicks.includes(st.symbol) ? "已加" : "+计划"}
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
          {filteredStocks.length === 0 && (
            <div className="py-8 text-center text-ink2">
              {!riskReady ? (riskReason || "当日龙虎榜与风险归档暂不可用") : "暂无符合条件的个股"}
              {riskReady && (
                <button type="button" className="ml-2 font-semibold text-optic hover:underline" onClick={resetAllFilters}>
                  清除筛选
                </button>
              )}
            </div>
          )}
        </section>
        {focusMissing ? (
          <aside
            aria-label="席位验真与买五卖五资金天平"
            className="flex min-h-0 min-w-0 flex-col items-center justify-center gap-2 bg-panel p-6 text-center text-ink2"
          >
            <p className="font-semibold text-ink1">
              当日龙虎榜未检索到目标标的 <span className="font-mono-num text-gold">{focusSymbol}</span>
            </p>
            <p className="text-[11px]">该标的不在当前筛选或当日龙虎榜清单中，可清除定位查看全榜席位。</p>
            <button
              type="button"
              onClick={clearFocusSymbol}
              className="mt-1 rounded-subtle border border-optic/50 bg-optic/10 px-3 py-1 font-semibold text-optic hover:bg-optic/20"
            >
              清除定位查看全榜
            </button>
          </aside>
        ) : current ? (
          <DragonTigerInspector
            key={current.symbol}
            stock={current}
            inPlan={sopPicks.includes(current.symbol)}
            canWrite={riskReady && !blockedSymbols?.has(current.symbol.toUpperCase())}
            blockReason={!riskReady ? riskReason : "触发当日硬风控拦截"}
            onSelectStock={onSelectStock}
            onAddToPlan={onAddToPlan}
            openSeatDossier={openSeatDossier}
          />
        ) : null}
      </div>
      </div>
    </div>
  );
}
