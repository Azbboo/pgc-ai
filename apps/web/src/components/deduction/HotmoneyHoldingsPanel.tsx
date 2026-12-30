"use client";

import { useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { QueryClientContext, useQuery } from "@tanstack/react-query";
import { PanelHeader } from "@/components/shared/PanelHeader";
import { useRankingTactical } from "@/components/workstation/useRankingTactical";
import { fmtPct } from "@/lib/formatters";
import { reviewApi } from "@/lib/reviewApi";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type {
  HoldingsMode,
  HoldingsScope,
  SeatLeaderboardItem,
  StockHoldingRankItem,
  TraderHoldingRankItem,
} from "@/types/terminal";
import { HotmoneyWorkbar, type HotmoneyNav } from "./HotmoneyWorkbar";
import { fmtYiWan, statusMeta } from "./holdingMetrics";
import { HotmoneyHoldingDetails } from "./HotmoneyHoldingDetails";
import { HoldingsWorkbarPopover } from "./HoldingsWorkbarPopover";
import { createHoldingsController, type HoldingsViewMode } from "./holdingsController";
import { seatLeaderboardQueryKey } from "./lhbHelpers";

export const HOLDINGS_WINRATE_LIMIT = 120;

interface HotmoneyHoldingsPanelProps extends HotmoneyNav {
  onSelectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onAddToPlan: (symbol: string, name: string) => void;
  sopPicks: string[];
  tradeDate?: string;
  historical?: boolean;
  riskReady?: boolean;
  riskReason?: string;
  blockedSymbols?: ReadonlySet<string>;
  desktopPrimarySlot?: ReactNode;
  desktopRightSlot?: ReactNode;
}

function HotmoneyHoldingsInner({
  onSelectStock,
  onAddToPlan,
  sopPicks,
  tradeDate,
  historical = false,
  riskReady = true,
  riskReason = "",
  blockedSymbols,
  desktopPrimarySlot,
  desktopRightSlot,
  winrateItems,
  ...nav
}: HotmoneyHoldingsPanelProps & { winrateItems: SeatLeaderboardItem[] }) {
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const activeDay = tradeDate || rollingDays[dayIdx]?.iso || rollingDays.at(-1)?.iso || "";
  const { onTactical, pendingSymbol } = useRankingTactical(activeDay, historical || !riskReady, "review", "持仓推演");

  const [viewMode, setViewMode] = useState<HoldingsViewMode>("stocks");
  const [days, setDays] = useState<10 | 20 | 30>(20);
  const [scope, setScope] = useState<HoldingsScope>("hotmoney");
  const [mode, setMode] = useState<HoldingsMode>("calibrated");
  const [includeExit, setIncludeExit] = useState(false);
  const [search, setSearch] = useState("");

  const [loading, setLoading] = useState(true);
  const [actualDays, setActualDays] = useState(0);
  const [stockItems, setStockItems] = useState<StockHoldingRankItem[]>([]);
  const [traderItems, setTraderItems] = useState<TraderHoldingRankItem[]>([]);
  const [selectedSymbol, setSelectedSymbol] = useState("");
  const [selectedHolder, setSelectedHolder] = useState("");

  const controllerRef = useRef<ReturnType<typeof createHoldingsController> | null>(null);
  const latestSearchRef = useRef(search);
  latestSearchRef.current = search;

  // Create controller once and dispose (clearing timers + ignoring in-flight responses) on unmount
  useEffect(() => {
    const ctrl = createHoldingsController({
      onLoading: setLoading,
      onStocks: (d, items) => {
        setActualDays(d);
        setStockItems(items);
        setSelectedSymbol((prev) =>
          prev && items.some((x) => x.symbol === prev) ? prev : items[0]?.symbol || ""
        );
      },
      onTraders: (d, items) => {
        setActualDays(d);
        setTraderItems(items);
        setSelectedHolder((prev) =>
          prev && items.some((x) => x.holder_key === prev) ? prev : items[0]?.holder_key || ""
        );
      },
      onError: (vm) => {
        setActualDays(0);
        if (vm === "stocks") setStockItems([]);
        else setTraderItems([]);
      },
    });
    controllerRef.current = ctrl;
    return () => {
      ctrl.dispose();
      controllerRef.current = null;
    };
  }, []);

  // Immediate fetch on initial mount or view/filter change (flushes latest search & cancels pending search timer)
  useEffect(() => {
    controllerRef.current?.fetchNow({
      viewMode,
      days,
      scope,
      mode,
      includeExit,
      search: latestSearchRef.current,
    });
  }, [viewMode, days, scope, mode, includeExit]);

  const handleSearchChange = (next: string) => {
    setSearch(next);
    controllerRef.current?.scheduleSearch({
      viewMode,
      days,
      scope,
      mode,
      includeExit,
      search: next,
    });
  };

  const traderWinrateMap = useMemo(() => {
    const map = new Map<string, SeatLeaderboardItem>();
    for (const item of winrateItems) {
      if (item.display_name) map.set(item.display_name.trim(), item);
      if (item.key) map.set(item.key.trim(), item);
    }
    return map;
  }, [winrateItems]);

  const activeStock = useMemo(
    () => stockItems.find((x) => x.symbol === selectedSymbol) ?? stockItems[0] ?? null,
    [stockItems, selectedSymbol]
  );

  const activeTrader = useMemo(
    () => traderItems.find((x) => x.holder_key === selectedHolder) ?? traderItems[0] ?? null,
    [traderItems, selectedHolder]
  );

  const stocksQueue = useMemo<QuickViewQueueContext>(
    () => ({
      title: `近${days}日游资重仓个股榜`,
      items: stockItems.map((s) => ({
        symbol: s.symbol,
        name: s.stock_name,
        tag: `估算 ${fmtYiWan(s.est_holding_yi)}`,
      })),
    }),
    [stockItems, days]
  );

  const traderPositionsQueue = useMemo<QuickViewQueueContext>(
    () => ({
      title: activeTrader ? `${activeTrader.holder_name} 估算持仓股` : "游资持仓股",
      items: (activeTrader?.positions ?? []).map((p) => ({
        symbol: p.symbol,
        name: p.stock_name,
        tag: `估算 ${fmtYiWan(p.est_holding_yi)}`,
      })),
    }),
    [activeTrader]
  );

  const secondaryActiveCount =
    (mode !== "calibrated" ? 1 : 0) + (scope !== "hotmoney" ? 1 : 0) + (includeExit ? 1 : 0);

  return (
    <div className="flex min-h-0 flex-1 min-w-0 flex-col text-xs">
      <HotmoneyWorkbar
        {...nav}
        primarySlot={desktopPrimarySlot}
        rightSlot={desktopRightSlot}
        popoverLabel="口径/筛选"
        popoverOnDesktop
        activeFilterCount={secondaryActiveCount}
        popoverContent={
          <HoldingsWorkbarPopover
            viewMode={viewMode}
            days={days}
            mode={mode}
            scope={scope}
            includeExit={includeExit}
            search={search}
            onChangeViewMode={setViewMode}
            onChangeDays={setDays}
            onChangeMode={setMode}
            onChangeScope={setScope}
            onChangeIncludeExit={setIncludeExit}
            onChangeSearch={handleSearchChange}
          />
        }
      >
        <div className="flex shrink-0 items-center gap-1">
          {(["stocks", "traders"] as const).map((view) => (
            <button
              key={view}
              type="button"
              aria-pressed={viewMode === view}
              onClick={() => setViewMode(view)}
              className="rounded-subtle px-2 py-1 font-semibold hover:text-ink1 aria-pressed:bg-optic/10 aria-pressed:text-optic"
            >
              {view === "stocks" ? "个股持仓" : "游资组合"}
            </button>
          ))}
        </div>
        <div className="flex shrink-0 items-center rounded-subtle border border-hairline">
          {([10, 20, 30] as const).map((d) => (
            <button
              key={d}
              type="button"
              aria-pressed={days === d}
              onClick={() => setDays(d)}
              className="font-mono-num px-2 py-1 hover:text-ink1 aria-pressed:bg-optic/10 aria-pressed:text-optic"
            >
              {d}日
            </button>
          ))}
        </div>
        <input
          type="search"
          aria-label="搜股票、代码或游资"
          placeholder="搜股票 / 代码 / 游资"
          value={search}
          onChange={(e) => handleSearchChange(e.target.value)}
          className="h-6 w-28 shrink-0 rounded-subtle border border-hairline bg-subtle px-2 text-ink1 focus:border-optic min-[1400px]:w-36"
        />
      </HotmoneyWorkbar>

      <div className="grid min-h-0 flex-1 grid-cols-1 bg-panel lg:grid-cols-12 lg:overflow-hidden">
        <section className="flex max-h-[44dvh] min-h-0 min-w-0 flex-col border-hairline lg:col-span-5 lg:max-h-none lg:border-r">
          <PanelHeader
            title={viewMode === "stocks" ? "个股游资净持仓排名" : "游资活跃持仓市值榜"}
            info="根据龙虎榜公开买卖额及后续收盘价估算。未上榜期间按换手和时间判断是否疑似离场。"
            actions={<span className="font-mono-num text-ink2">实盘龙虎榜样本 {actualDays} 日</span>}
          />

          <div className="min-h-0 flex-1 divide-y divide-hairline overflow-y-auto">
            {loading ? (
              <div className="py-12 text-center text-ink2">正在回算近 {days} 日龙虎榜游资持仓...</div>
            ) : viewMode === "stocks" ? (
              stockItems.length === 0 ? (
                <div className="py-12 text-center text-ink2">暂无符合条件的持仓</div>
              ) : (
                stockItems.map((it, idx) => {
                  const active = activeStock?.symbol === it.symbol;
                  const sm = statusMeta(it.overall_status);
                  return (
                    <button
                      key={it.symbol}
                      type="button"
                      aria-pressed={active}
                      onClick={() => setSelectedSymbol(it.symbol)}
                      className={`block w-full border-l-2 px-3 py-2 text-left transition-colors ${
                        active
                          ? "!border-l-optic bg-optic/10"
                          : "!border-l-transparent hover:bg-subtle"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2">
                          <span className="font-mono-num inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-subtle bg-panel text-[10px] font-bold text-ink1">
                            {idx + 1}
                          </span>
                          <span className="truncate text-[13px] font-bold text-ink1">
                            {it.stock_name}
                          </span>
                          <span className="font-mono-num shrink-0 text-[11px] text-ink2">
                            {it.symbol.split(".")[0]}
                          </span>
                          <span className={`shrink-0 rounded-subtle border px-1 py-0.5 text-[11px] font-bold ${sm.cls}`}>
                            {it.overall_status_label}
                          </span>
                        </div>
                        <span className="font-mono-num shrink-0 text-xs font-extrabold text-up">
                          {fmtYiWan(it.est_holding_yi)}
                        </span>
                      </div>

                      <div className="font-mono-num mt-1.5 flex items-center justify-between gap-2 text-[11px] text-ink2">
                        <span>
                          在场 <b className="text-ink1">{it.holder_count}</b> 路 · 浮盈{" "}
                          <b className={it.weighted_unrealized_pct >= 0 ? "text-up" : "text-down"}>
                            {fmtPct(it.weighted_unrealized_pct)}
                          </b>
                        </span>
                        <span className="truncate font-sans text-[10px] text-ink2">
                          {it.holders
                            .slice(0, 3)
                            .map((h) => h.holder_name)
                            .join("、")}
                        </span>
                      </div>
                    </button>
                  );
                })
              )
            ) : traderItems.length === 0 ? (
              <div className="py-12 text-center text-ink2">当前筛选下暂无在场游资组合</div>
            ) : (
              traderItems.map((tr, idx) => {
                const active = activeTrader?.holder_key === tr.holder_key;
                return (
                  <button
                    key={tr.holder_key}
                    type="button"
                    aria-pressed={active}
                    onClick={() => setSelectedHolder(tr.holder_key)}
                    className={`block w-full border-l-2 px-3 py-2 text-left transition-colors ${
                      active
                        ? "!border-l-gold bg-gold/5"
                        : "!border-l-transparent hover:bg-subtle"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="font-mono-num inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-subtle bg-panel text-[10px] font-bold text-ink1">
                          {idx + 1}
                        </span>
                        <span className="rounded-subtle border border-gold/40 bg-gold/15 px-1 py-0.5 text-[11px] font-bold text-gold">
                          {tr.tier}级
                        </span>
                        <span className="truncate text-[13px] font-bold text-ink1">
                          {tr.holder_name}
                        </span>
                      </div>
                      <span className="font-mono-num shrink-0 text-xs font-extrabold text-up">
                        {fmtYiWan(tr.est_holding_yi)}
                      </span>
                    </div>

                    <div className="font-mono-num mt-1.5 flex items-center justify-between gap-2 text-[11px] text-ink2">
                      <span>
                        持仓 <b className="text-ink1">{tr.stock_count}</b> 股 · 组合盈亏{" "}
                        <b className={tr.weighted_unrealized_pct >= 0 ? "text-up" : "text-down"}>
                          {fmtPct(tr.weighted_unrealized_pct)}
                        </b>
                      </span>
                      <span className="truncate font-sans text-[10px] text-ink2">
                        {tr.positions
                          .slice(0, 3)
                          .map((p) => p.stock_name)
                          .join("、")}
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </section>

        <HotmoneyHoldingDetails
          viewMode={viewMode}
          activeStock={activeStock}
          activeTrader={activeTrader}
          stocksQueue={stocksQueue}
          traderPositionsQueue={traderPositionsQueue}
          traderWinrates={traderWinrateMap}
          riskReady={riskReady}
          riskReason={riskReason}
          blockedSymbols={blockedSymbols}
          onSelectStock={onSelectStock}
          onAddToPlan={onAddToPlan}
          onTactical={riskReady ? onTactical : undefined}
          pendingSymbol={pendingSymbol}
          sopPicks={sopPicks}
        />
      </div>
    </div>
  );
}

function HoldingsWithWinrates(props: HotmoneyHoldingsPanelProps) {
  const winrateQuery = useQuery({
    queryKey: seatLeaderboardQueryKey(30, "trader", true, "win_rate", "", HOLDINGS_WINRATE_LIMIT),
    queryFn: () =>
      reviewApi.seatLeaderboard({
        days: 30,
        groupBy: "trader",
        verifiedOnly: true,
        sortBy: "win_rate",
        limit: HOLDINGS_WINRATE_LIMIT,
      }),
    staleTime: 60_000,
    retry: false,
  });
  return <HotmoneyHoldingsInner {...props} winrateItems={winrateQuery.data?.items ?? []} />;
}

export function HotmoneyHoldingsPanel(props: HotmoneyHoldingsPanelProps) {
  const hasQueryClient = Boolean(useContext(QueryClientContext));
  return hasQueryClient ? (
    <HoldingsWithWinrates {...props} />
  ) : (
    <HotmoneyHoldingsInner {...props} winrateItems={[]} />
  );
}
