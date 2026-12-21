"use client";

import { chartTick } from "@/lib/domesticQuote";
import { useQuoteClock } from "@/hooks/useQuoteClock";

import { useEffect, useRef, useState } from "react";
import { Compass, Crown, Maximize2, Star } from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useChartQuote } from "./useChartQuote";
import { formatKlineStatusBadge, periodWords, quoteChange } from "@/lib/klineHelpers";
import { useTerminalStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import type { KlinePeriod, KlineRange, UniversalKlineResponse } from "@/types/terminal";
import { DualCompareOverlay } from "./DualCompareOverlay";
import { ProKlineChart } from "./ProKlineChart";

import { ChartSymbolPicker } from "./ChartSymbolPicker";
import { distinctStocks, otherStock } from "@/stores/compareSymbols";

function MultiChartTile({
  symbol,
  slotLabel,
  period,
  range,
  isActive,
  onFocus,
  onReplace,
  onExpandSingle,
  refreshId,
  onDataLoaded,
}: {
  symbol: string;
  slotLabel: string;
  period: KlinePeriod;
  range: KlineRange;
  isActive: boolean;
  onFocus: () => void;
  onReplace: (newSym: string) => void;
  onExpandSingle: () => void;
  refreshId: number;
  onDataLoaded?: (data: UniversalKlineResponse | null) => void;
}) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const showBoll = useTerminalStore((s) => s.showBoll);
  const showMA = useTerminalStore((s) => s.showMA);
  const subIndicator = useTerminalStore((s) => s.subIndicator);
  const liveTick = useRealtimeTickStore((s) => s.liveTicks[symbol]);
  const pulse = useRealtimeTickStore((s) => s.tickFlash[symbol]);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);

  const effectivePeriod = period === "intraday" ? "day" : period;
  const {
    data: kdata,
    busy: loading,
    failed: loadError,
    reload,
  } = useChartQuote(symbol, effectivePeriod, range);
  const previousRefresh = useRef(refreshId);
  useEffect(() => {
    if (previousRefresh.current !== refreshId) reload.current();
    previousRefresh.current = refreshId;
  }, [refreshId, reload]);
  useEffect(() => {
    onDataLoaded?.(kdata);
  }, [onDataLoaded, kdata]);

  const sym = (kdata?.symbol || symbol).toUpperCase();
  const statusBadge = kdata ? formatKlineStatusBadge(kdata, loadError) : null;
  const tick = chartTick(sym, kdata, liveTick, useQuoteClock());
  const flash = tick ? pulse : undefined;
  const livePrice = tick?.price ?? (kdata?.quote.price || null);
  const livePct = livePrice ? (tick ? tick.pct_chg : quoteChange(kdata?.quote)) : null;

  return (
    <div
      data-compare-symbol={symbol}
      onClick={onFocus}
      aria-label={slotLabel + " " + (kdata?.name || symbol)}
      role="group"
      onContextMenu={(e) => {
        e.preventDefault();
        openStockContextMenu({
          x: e.clientX,
          y: e.clientY,
          symbol: sym,
          name: kdata?.name,
        });
      }}
      className={`chart-tile flex min-h-0 flex-col overflow-hidden rounded-xl bg-panel transition-shadow ${
        isActive
          ? "shadow-[inset_0_0_0_1px_rgb(var(--control-rgb)/.50)]"
          : "hover:shadow-[inset_0_0_0_1px_var(--line)]"
      }`}
    >
      <div className="flex shrink-0 items-center justify-between gap-1.5 px-2.5 py-1.5">
        <div className="flex min-w-0 items-center gap-1.5">
          <span
            className={`shrink-0 rounded px-1 py-0.5 text-[11px] font-bold ${
              isActive ? "bg-optic/20 text-optic" : "bg-subtle text-ink2"
            }`}
          >
            {slotLabel}
          </span>
          <span className="truncate text-xs font-bold text-ink1">{kdata?.name || sym.split(".")[0]}</span>
          <span className="font-mono-num hidden text-[10px] text-ink2 sm:inline">
            {kdata?.code || sym.split(".")[0]}
          </span>
          {statusBadge && (
            <span
              className={`hidden rounded border px-1 py-0.5 text-[11px] font-medium xl:inline ${
                statusBadge.tone === "live"
                  ? "border-optic/40 bg-optic/10 text-optic"
                  : statusBadge.tone === "warn"
                    ? "border-gold/45 bg-gold/10 text-gold"
                    : statusBadge.tone === "closed"
                      ? "border-hairline bg-subtle text-ink1"
                      : "border-hairline bg-subtle text-ink2"
              }`}
            >
              {statusBadge.text}
            </span>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <span
            key={flash ? `${sym}-${flash.seq}` : sym}
            className={`font-mono-num rounded px-1 py-0.5 text-xs font-bold ${
              livePct ? (livePct > 0 ? "text-up" : "text-down") : "text-ink2"
            } ${flash ? (flash.dir === "up" ? "tick-flash-up" : "tick-flash-down") : ""}`}
          >
            {fmtPrice(livePrice)} {periodWords(kdata?.period).change}
            {fmtPct(livePct)}
          </span>

          <ChartSymbolPicker label={slotLabel} onPick={onReplace} />

          <button
            type="button"
            title="放大至单图精看"
            aria-label={"单图查看" + (kdata?.name || sym)}
            onClick={(e) => {
              e.stopPropagation();
              onExpandSingle();
            }}
            className="rounded p-1 text-ink2 hover:bg-subtle hover:text-optic"
          >
            <Maximize2 className="h-3 w-3" />
          </button>
        </div>
      </div>

      {/* Synchronized Chart Body */}
      <div className="relative min-h-[142px] flex-1">
        {loading && !kdata ? (
          <div className="flex h-full items-center justify-center text-[11px] text-ink2">加载 {sym}...</div>
        ) : !kdata && loadError ? (
          <div className="flex h-full items-center justify-center p-4 text-center text-[11px] text-up">
            <button type="button" className="desk-button" onClick={() => reload.current()}>
              {sym} 暂无行情，点击重试
            </button>
          </div>
        ) : kdata && kdata.bars.length === 0 ? (
          <div className="flex h-full items-center justify-center p-4 text-center text-[11px] text-ink2">
            暂无 {kdata.name || sym} K线数据
          </div>
        ) : kdata ? (
          <ProKlineChart
            symbol={kdata.symbol}
            period={effectivePeriod}
            klineRange={range}
            bars={kdata.bars}
            intradayBars={kdata.intraday_bars}
            prevClose={kdata.quote.prevClose}
            chipBins={kdata.chip_bins}
            showMA={showMA}
            showBoll={showBoll}
            showChip={false}
            subIndicator={subIndicator}
            trigPrice={0}
            stopPrice={0}
            pickMode={null}
            opticTheme={opticTheme}
            liveTick={tick}
            compact
            adjusted={kdata.adj_applied}
            onPickPrice={() => {}}
          />
        ) : null}
      </div>
    </div>
  );
}

/**
 * Multi-Chart Dragon Monitor (双图强弱对比 / 四宫格盯龙台):
 * - Dual Mode: Stock A vs Stock B side-by-side + normalized intraday relative-strength spread curve
 * - Quad Mode: 2x2 synchronized dragon monitor with 1-click presets (主线前4龙 / 明日计划 / 自选前4)
 */
export function MultiChartMonitor({ refreshId }: { refreshId: number }) {
  const chartLayoutMode = useTerminalStore((s) => s.chartLayoutMode);
  const expandChart = useTerminalStore((s) => s.openFullWatch);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const compareSymbol = useTerminalStore((s) => s.compareSymbol);
  const setCompareSymbol = useTerminalStore((s) => s.setCompareSymbol);
  const quadSymbols = useTerminalStore((s) => s.quadSymbols);
  const setQuadSymbols = useTerminalStore((s) => s.setQuadSymbols);
  const setQuadSlot = useTerminalStore((s) => s.setQuadSlot);
  const klinePeriod = useTerminalStore((s) => s.klinePeriod);
  const klineRange = useTerminalStore((s) => s.klineRange);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const secondarySym = otherStock(activeSymbol, [compareSymbol, ...quadSymbols]);
  const primaryTick = useRealtimeTickStore((s) => s.liveTicks[activeSymbol]);
  const secondaryTick = useRealtimeTickStore((s) => s.liveTicks[secondarySym]);
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [dualPrimaryData, setDualPrimaryData] = useState<UniversalKlineResponse | null>(null);
  const [dualSecondaryData, setDualSecondaryData] = useState<UniversalKlineResponse | null>(null);
  const [loadingPreset, setLoadingPreset] = useState(false);

  const hidden = useTerminalStore((s) => s.hideResearch || s.privacyMode);
  const sheet = useTerminalStore((s) => s.sheetId);
  const loadSequence = useRef(0);
  useEffect(() => {
    setLoadingPreset(false);
    return () => {
      loadSequence.current += 1;
    };
  }, [chartLayoutMode, sheet, quadSymbols, activeSymbol]);

  function fill(symbols: string[], label: string) {
    const picks = distinctStocks(symbols).slice(0, 4);
    if (!picks.length) return pushToast({ title: label + "暂无股票，已保留原图", tone: "info" });
    setQuadSymbols(picks);
    pushToast({
      title: label + " · 已载入 " + picks.length + " 只" + (picks.length < 4 ? "，其余保留原股" : ""),
      tone: "success",
    });
  }

  const applyMainlinePreset = async () => {
    const request = ++loadSequence.current;
    setLoadingPreset(true);
    try {
      const radar = await api.limitRadar();
      if (request !== loadSequence.current) return;
      const dated = radar.find((r) => r.tradeDate)?.tradeDate;
      const stocks = dated ? radar.filter((r) => r.tradeDate === dated) : radar;
      fill(
        stocks.map((r) => r.symbol),
        (dated ? dated.slice(5) + " " : "") + "强势榜"
      );
    } catch {
      if (request === loadSequence.current) pushToast({ title: "暂时无法读取强势榜", tone: "warn" });
    } finally {
      if (request === loadSequence.current) setLoadingPreset(false);
    }
  };

  if (chartLayoutMode === "dual") {
    const primarySym = activeSymbol.toUpperCase();
    const period = klinePeriod === "intraday" ? "day" : klinePeriod;
    const valid = (data: UniversalKlineResponse | null, symbol: string) =>
      data?.symbol === symbol && data.period === period && (!data.range || data.range === klineRange)
        ? data
        : null;
    return (
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-app">
        <DualCompareOverlay
          primary={valid(dualPrimaryData, primarySym)}
          secondary={valid(dualSecondaryData, secondarySym)}
          primaryTick={primaryTick}
          secondaryTick={secondaryTick}
          opticTheme={opticTheme}
          swap={() => selectStock(secondarySym, false)}
        />

        {/* Side-by-Side Synchronized Charts */}
        <div className="chart-grid min-h-0 flex-1 gap-2 p-2">
          <MultiChartTile
            symbol={primarySym}
            slotLabel="主图"
            period={klinePeriod}
            refreshId={refreshId}
            range={klineRange}
            isActive
            onFocus={() => {}}
            onReplace={(sym) => selectStock(sym, false)}
            onExpandSingle={() => expandChart(activeSymbol)}
            onDataLoaded={setDualPrimaryData}
          />
          <MultiChartTile
            symbol={secondarySym}
            slotLabel="对比"
            period={klinePeriod}
            refreshId={refreshId}
            range={klineRange}
            isActive={false}
            onFocus={() => {}}
            onReplace={(sym) => setCompareSymbol(sym)}
            onExpandSingle={() => {
              expandChart(secondarySym);
            }}
            onDataLoaded={setDualSecondaryData}
          />
        </div>
      </div>
    );
  }

  // Quad Mode (四宫格盯龙台)
  const slots = [0, 1, 2, 3].map((i) => quadSymbols[i] || activeSymbol);
  const slotLabels = ["一", "二", "三", "四"];
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-app">
      <div
        className="flex shrink-0 items-center gap-1 overflow-x-auto px-2 pt-1"
        role="group"
        aria-label="批量换股"
      >
        <button
          type="button"
          disabled={loadingPreset}
          onClick={applyMainlinePreset}
          className="desk-button"
          title="按强势榜当前顺序载入，最多四只"
        >
          <Crown size={13} className="text-gold" />
          {loadingPreset ? "载入中…" : "强势榜前四"}
        </button>
        {!hidden && (
          <>
            <button type="button" onClick={() => fill(sopPicks, "明日计划")} className="desk-button">
              <Compass size={13} className="text-optic" />
              明日计划
            </button>
            <button
              type="button"
              onClick={() =>
                fill(
                  watchlistItems.map((s) => s.symbol),
                  "自选"
                )
              }
              className="desk-button"
            >
              <Star size={13} className="text-optic" />
              自选前四
            </button>
          </>
        )}
      </div>
      {/* 2x2 Synchronized Grid */}
      <div className="chart-grid min-h-0 flex-1 gap-2 p-2">
        {slots.map((sym, idx) => (
          <MultiChartTile
            key={`quad-${idx}`}
            symbol={sym}
            slotLabel={slotLabels[idx]}
            period={klinePeriod}
            refreshId={refreshId}
            range={klineRange}
            isActive={sym.toUpperCase() === activeSymbol.toUpperCase()}
            onFocus={() => selectStock(sym, false)}
            onReplace={(nextSym) => setQuadSlot(idx, nextSym)}
            onExpandSingle={() => {
              expandChart(sym);
            }}
          />
        ))}
      </div>
    </div>
  );
}
