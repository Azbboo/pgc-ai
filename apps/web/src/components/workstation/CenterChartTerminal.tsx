"use client";

import { activePoolItem, poolLevels } from "@/lib/researchPoolLevels";
import { defaultScenario } from "@/lib/riskScenario";

import { chartTick } from "@/lib/domesticQuote";
import { useQuoteClock } from "@/hooks/useQuoteClock";

import dynamic from "next/dynamic";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { ChartCandlestick, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { observedAmount } from "@/lib/klineHelpers";
import { takeDays } from "@/stores/studyViewport";
import { RangeStudy, nextDays } from "./RangeStudy";
import { ChartPriceDialog, type PricePick } from "./ChartPriceDialog";
import { TacticalQfqHint } from "./TacticalCaliperHud";
import { dismissTactical, useTacticalChart } from "./useTacticalChart";
import { useChartQuote } from "./useChartQuote";
import { useTerminalStore, useAuthStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import type { KlineMarkerItem, KlineMarkersPayload, KlinePeriod, UniversalKlineBar } from "@/types/terminal";
import { StockQuoteHeader } from "./StockQuoteHeader";
import { ChartLegend, IndicatorLegend } from "./ChartLegend";
import { ChartToolbar, ChartTools } from "./ChartControls";
import styles from "./ChartDesk.module.css";
import { PriceRulerBar } from "@/components/shared/PriceRulerBar";
import { ChartSkeleton } from "@/components/shared/SkeletonLoader";
import { KlineMarkerCard } from "./KlineMarkerCard";
import { MinuteChart } from "./MinuteChart";
import { ChanPeriodAdjustHint } from "./ChanInteractiveLayer";
import { ProKlineChart } from "./ProKlineChart";
import { StockShareExportPopover } from "./StockShareExportPopover";
import { ChartFactPinBar } from "./CopilotPinTray";
import { computeEffectiveVisibleVpvr } from "./liveChartBars";
import type { RangeMeasureResult } from "./rangeMeasureCalc";

const MultiChartMonitor = dynamic(() => import("./MultiChartMonitor").then((m) => m.MultiChartMonitor), {
  ssr: false,
});
const RiskSandboxCard = dynamic(() => import("./RiskSandboxCard").then((m) => m.RiskSandboxCard), {
  ssr: false,
});

export function CenterChartTerminal({ onAskAgent }: { onAskAgent: (question: string) => void }) {
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const chartLayoutMode = useTerminalStore((s) => s.chartLayoutMode);
  const klinePeriod = useTerminalStore((s) => s.klinePeriod);
  const klineRange = useTerminalStore((s) => s.klineRange);
  const klineAdjustMode = useTerminalStore((s) => s.klineAdjustMode);
  const subIndicator = useTerminalStore((s) => s.subIndicator);
  const showMA = useTerminalStore((s) => s.showMA);
  const showChip = useTerminalStore((s) => s.showChip);
  const showBoll = useTerminalStore((s) => s.showBoll);
  const showTd9 = useTerminalStore((s) => s.showTd9);
  const showKlineMarkers = useTerminalStore((s) => s.showKlineMarkers);
  const showRiskSandbox = useTerminalStore((s) => s.showRiskSandbox);
  const setShowRiskSandbox = useTerminalStore((s) => s.setShowRiskSandbox);
  const pickMode = useTerminalStore((s) => s.pickMode);
  const setPickMode = useTerminalStore((s) => s.setPickMode);
  const customTrigPrice = useTerminalStore((s) => s.customTrigPrice);
  const customStopPrice = useTerminalStore((s) => s.customStopPrice);
  const customTargetPrice = useTerminalStore((s) => s.customTargetPrice);
  const setCustomPrices = useTerminalStore((s) => s.setCustomPrices);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const researchPool = useTerminalStore((s) => s.researchPool);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const aligned = useTerminalStore((s) => s.customPricesSymbol === s.activeSymbol);
  const [legendInset, setLegendInset] = useState(0);
  const [days, setDays] = useState<string[] | null>(null);
  const [measureMode, setMeasureMode] = useState(false);
  const [measureResult, setMeasureResult] = useState<RangeMeasureResult | null>(null);
  const [previewPrice, setPreviewPrice] = useState<PricePick | null>(null);
  const chartHandleRef = useRef<{
    takeScreenshot: () => HTMLCanvasElement | null;
    getVisibleRange: () => { from: number; to: number } | null;
  } | null>(null);
  useEffect(() => {
    setPreviewPrice(null);
    setPickMode(null);
    setMeasureMode(false);
    setMeasureResult(null);
  }, [activeSymbol, klinePeriod, klineRange, owner, hidden, chartLayoutMode, klineAdjustMode, setPickMode]);
  useEffect(() => {
    if (pickMode) setMeasureMode(false);
  }, [pickMode]);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const minute = chartLayoutMode === "single" && klinePeriod === "intraday";
  const effectivePeriod: KlinePeriod = !minute && klinePeriod === "intraday" ? "day" : klinePeriod;
  const { data: kdata, busy, failed, reload } = useChartQuote(activeSymbol, effectivePeriod, klineRange);
  const [multiRefresh, setMultiRefresh] = useState(0);
  const [markerData, setMarkerData] = useState<KlineMarkersPayload | null>(null);
  const [selectedMarker, setSelectedMarker] = useState<KlineMarkerItem | null>(null);

  const currentPoolId = useTerminalStore((s) => s.customPoolId);
  const seed = useTerminalStore((s) => s.tacticalSeed);
  const currentPlan = researchPool.find(
    (row) => row.symbol.toUpperCase() === activeSymbol && activePoolItem(row)
  );
  const planLevels = poolLevels(currentPlan);
  const plotPrices = klineAdjustMode === "none" && !kdata?.adj_applied && kdata?.symbol === activeSymbol;
  useEffect(() => {
    if (!kdata?.bars.length || !plotPrices || hidden) return;
    const st = useTerminalStore.getState();
    const same = st.customPricesSymbol === activeSymbol;
    if (same && seed?.symbol === activeSymbol) return;
    if (same && st.customPricesPinned && !st.customPoolId) return;
    const levels = poolLevels(currentPlan);
    if (same && st.customPoolId && st.customPoolId === currentPlan?.pool_id && levels) {
      if (
        st.customTrigPrice !== levels.trig ||
        st.customStopPrice !== levels.stop ||
        st.customTargetPrice !== levels.target
      )
        setCustomPrices({ ...levels, pinned: st.customPricesPinned });
      return;
    }
    setCustomPrices({ ...defaultScenario(currentPlan, kdata.quote.price), symbol: kdata.symbol });
  }, [kdata, activeSymbol, currentPlan, setCustomPrices, plotPrices, hidden, seed]);

  // Fetch K-Line DNA & Hot-Money Footprint Markers on daily K-line
  useEffect(() => {
    setMarkerData(null);
    setSelectedMarker(null);
    if (!showKlineMarkers || effectivePeriod !== "day" || chartLayoutMode !== "single") {
      return;
    }
    let alive = true;
    api
      .stockKlineMarkers(activeSymbol, klineRange)
      .then((res) => alive && setMarkerData(res))
      .catch(() => alive && setMarkerData(null));
    return () => {
      alive = false;
    };
  }, [activeSymbol, effectivePeriod, klineRange, chartLayoutMode, showKlineMarkers]);

  const symKey = (kdata?.symbol || activeSymbol).toUpperCase();
  const tick = chartTick(
    symKey,
    kdata,
    useRealtimeTickStore((s) => s.liveTicks[symKey]),
    useQuoteClock()
  );
  const readVisibleVpvr = () => {
    if (!showChip || !kdata?.bars.length) return null;
    const vis = chartHandleRef.current?.getVisibleRange() ?? null;
    return computeEffectiveVisibleVpvr(kdata.bars, symKey, tick, vis ? { from: vis.from, to: vis.to } : null, 32);
  };
  const pinned = useTerminalStore((s) => s.customPricesPinned && s.customPricesSymbol === symKey);
  const [hover, setHover] = useState<UniversalKlineBar | null>(null);
  const [ruler, setRuler] = useState(false);
  const [drawn, setDrawn] = useState<Partial<Record<PricePick["mode"], boolean>>>({});
  const single = chartLayoutMode === "single";
  const canStudy =
    single &&
    !minute &&
    effectivePeriod === "day" &&
    !hidden &&
    !failed &&
    !busy &&
    activeSymbol === kdata?.symbol &&
    !!kdata?.bars.length;
  const selected = canStudy && !pickMode ? days : null;
  const activeMeasure = measureMode && !pickMode && !selected;
  const { layer, hint, muted } = useTacticalChart(
    symKey, currentPlan, single && klinePeriod === "day" && !pickMode && !selected, plotPrices, hidden, kdata?.name
  );
  const poolPending = !planLevels && researchPool.some((item) => item.symbol.toUpperCase() === symKey);
  const linked = !!planLevels && currentPoolId === currentPlan?.pool_id && aligned;
  const trial = !pinned && !linked && seed?.symbol !== symKey;
  // Dismiss the old overlays without suppressing new, explicitly marked prices on a muted chart.
  useEffect(() => {
    setDrawn({});
    if (muted) setRuler(false);
  }, [symKey, muted, owner]);
  const canPlot = !hidden && aligned && plotPrices && (!poolPending || pinned || showRiskSandbox);
  const showPrices = canPlot && (showRiskSandbox || (pinned && !layer && !muted) || ruler);
  const showDrawn = canPlot && pinned && !currentPoolId;
  useEffect(() => {
    setDays(!pickMode && chartLayoutMode === "single" ? takeDays(activeSymbol) : null);
  }, [activeSymbol, klineRange, klinePeriod, klineAdjustMode, owner, hidden, chartLayoutMode, pickMode]);
  useEffect(() => {
    if (seed) setDays(null);
  }, [seed]);
  useEffect(() => {
    if (!days) return;
    const cancel = (event: KeyboardEvent) => {
      if (event.key === "Escape") setDays(null);
    };
    document.addEventListener("keydown", cancel);
    return () => document.removeEventListener("keydown", cancel);
  }, [days]);
  const name = kdata?.name;

  useEffect(() => {
    if (name) useTerminalStore.getState().recordRecentStock(symKey, name);
  }, [name, symKey]);

  useEffect(() => {
    setHover(null);
  }, [
    activeSymbol,
    effectivePeriod,
    klineRange,
    klineAdjustMode,
    chartLayoutMode,
    showMA,
    showBoll,
    subIndicator,
  ]);

  const handlePickPrice = (mode: "trig" | "stop", price: number) => {
    setPickMode(null);
    if (!kdata || hidden || price <= 0 || activeSymbol !== kdata.symbol) return;
    if (kdata.adj_applied) {
      pushToast({ title: "请切到不复权图再标记实际价格", tone: "info" });
      return;
    }
    setPreviewPrice({ mode, price, symbol: symKey, name: kdata.name, owner });
  };

  return (
    <section className={styles.desk} aria-label="行情图" data-research-symbols={symKey}>
      {previewPrice && (
        <ChartPriceDialog
          pick={previewPrice}
          close={() => setPreviewPrice(null)}
          onMarked={(mode) => setDrawn((old) => ({ ...old, [mode]: true }))}
        />
      )}
      <StockQuoteHeader
        selecting={!!selected}
        key={symKey}
        symbol={symKey}
        data={kdata}
        onAskAgent={onAskAgent}
      />
      <ChartToolbar
        busy={busy}
        refresh={() => {
          reload.current();
          if (!single) setMultiRefresh((v) => v + 1);
        }}
        adjusted={kdata?.adj_applied}
        trailing={
          <StockShareExportPopover
            symbol={symKey}
            name={kdata?.name || symKey.split(".")[0]}
            industry={kdata?.industry}
            price={tick?.price ?? kdata?.quote.price}
            pctChg={tick?.pct_chg ?? kdata?.quote.pctChg}
            turnoverYi={observedAmount(kdata?.quote)}
            tradeDate={kdata?.latest_trade_date}
            period={klinePeriod}
            periodLabel={klinePeriod === "intraday" ? "分时" : klinePeriod === "week" ? "周K" : klinePeriod === "month" ? "月K" : "日K"}
            adjustLabel={klineAdjustMode === "qfq" && kdata?.adj_applied !== false ? "前复权" : "不复权"}
            getChartCanvas={() => (!minute && single ? chartHandleRef.current?.takeScreenshot() ?? null : null)}
            getVpvrSummary={readVisibleVpvr}
          />
        }
      />
      {single ? (
        <div className="pgc-main-plot relative flex min-h-[240px] flex-1 flex-col bg-[var(--chart-bg)]">
          <ChanPeriodAdjustHint />
          {busy && !kdata ? (
            <div className="h-full p-3">
              <ChartSkeleton heightClass="h-full" label="正在加载行情" />
            </div>
          ) : !kdata || !kdata.bars.length ? (
            <div className="pgc-optic-grid flex h-full flex-col items-center justify-center gap-3 p-4 text-center">
              <ChartCandlestick size={28} className="text-ink2" />
              <h2 className="text-sm font-semibold">{failed ? "暂时无法加载行情" : "暂无可用的 K 线"}</h2>
              <p className="text-xs text-ink2">
                {kdata?.stale_reason === "b_share_unsupported"
                  ? "暂不支持 B 股历史行情"
                  : "请稍后重试，或搜索其他股票。"}
              </p>
              <button
                type="button"
                onClick={() => reload.current()}
                className="desk-button border border-line-strong bg-panel"
              >
                <RefreshCw size={14} />
                重新加载
              </button>
            </div>
          ) : minute ? (
            <MinuteChart key={symKey + kdata.latest_trade_date} data={kdata} />
          ) : (
            <>
              <ChartLegend onMeasure={setLegendInset} data={kdata} hover={hover} showMA={showMA} failed={failed} />
              <div className="relative min-h-0 flex-1" style={{ "--legend-inset": legendInset + "px" } as CSSProperties}>
                <ProKlineChart
                  legendInset={legendInset}
                  symbol={kdata.symbol}
                  period={effectivePeriod}
                  klineRange={klineRange}
                  bars={kdata.bars}
                  intradayBars={kdata.intraday_bars}
                  prevClose={kdata.quote.prevClose}
                  chipBins={kdata.chip_bins}
                  showMA={showMA}
                  showBoll={showBoll}
                  showChip={showChip}
                  showTd9={showTd9}
                  measureMode={activeMeasure}
                  onMeasureModeChange={setMeasureMode}
                  onMeasureChange={setMeasureResult}
                  chartHandleRef={chartHandleRef}
                  subIndicator={subIndicator}
                  trigPrice={showPrices || (showDrawn && drawn.trig) ? customTrigPrice : 0}
                  stopPrice={showPrices || (showDrawn && drawn.stop) ? customStopPrice : 0}
                  targetPrice={customTargetPrice}
                  showRiskSandbox={showRiskSandbox && showPrices}
                  mainChart
                  adjusted={kdata.adj_applied}
                  selection={
                    selected
                      ? {
                          days: selected,
                          add: (iso) => setDays((prev) => (prev ? nextDays(prev, iso) : null)),
                        }
                      : undefined
                  }
                  journalLayer={layer}
                  snapshotPrice={kdata.quote.price}
                  adjustmentHint={hint && (klineAdjustMode === "qfq" || kdata.adj_applied) && (
                    <TacticalQfqHint
                      onDismiss={dismissTactical}
                      onSwitch={() => {
                        if (klineAdjustMode === "none") reload.current();
                        else useTerminalStore.getState().setKlineAdjustMode("none");
                      }}
                    />
                  )}
                  markers={markerData?.markers}
                  showMarkers={showKlineMarkers}
                  onSelectMarker={(m) => setSelectedMarker(m)}
                  pickMode={pickMode}
                  opticTheme={opticTheme}
                  liveTick={tick}
                  readout={
                    <IndicatorLegend bar={hover ?? kdata.bars.at(-1)} volume={subIndicator === "vol"} />
                  }
                  onHoverBar={setHover}
                  onPickPrice={handlePickPrice}
                />
              </div>
              <ChartFactPinBar symbol={symKey} showChip={showChip} getVpvr={readVisibleVpvr} measureResult={measureResult} />
              {effectivePeriod === "day" && showKlineMarkers && (
                <KlineMarkerCard
                  inline
                  payload={markerData}
                  selectedMarker={selectedMarker}
                  onSelectMarker={setSelectedMarker}
                />
              )}
              {showRiskSandbox && !hidden && aligned && plotPrices && (
                <RiskSandboxCard
                  key={kdata.symbol}
                  kdata={kdata}
                  plan={currentPlan}
                  source={linked ? "pool" : trial ? "estimate" : "draft"}
                  onClose={() => setShowRiskSandbox(false)}
                />
              )}
            </>
          )}
        </div>
      ) : (
        <MultiChartMonitor refreshId={multiRefresh} />
      )}
      {single && !minute && (ruler || showRiskSandbox) && !hidden && kdata && !plotPrices && (
        <div className="px-3 py-2 text-xs text-ink2">
          试算价位使用不复权行情。
          <button
            className="desk-button !text-optic"
            onClick={() => useTerminalStore.getState().setKlineAdjustMode("none")}
          >
            切换到不复权
          </button>
        </div>
      )}
      {single &&
        !minute &&
        ruler &&
        !hidden &&
        plotPrices &&
        aligned &&
        kdata &&
        (() => {
          if (poolPending && !pinned && !showRiskSandbox)
            return (
              <p className="px-3 py-2 text-xs text-ink2">当前没有已确认的参考区间，可在沙盘单独试算。</p>
            );
          const peakChip = kdata.chip_bins?.length
            ? kdata.chip_bins.reduce((best, cur) => (cur.weight > best.weight ? cur : best)).price
            : undefined;
          const low = linked ? planLevels.low : customTrigPrice;
          const px = tick?.price ?? kdata.quote.price;
          const label = linked ? "待买预案" : trial ? "假设试算" : "自定义";
          return (
            <div className="bg-panel/80 px-3 py-1.5">
              <PriceRulerBar
                compact
                name={kdata.name}
                price={px}
                priceLabel={label + (tick ? " · 最新" : " · 快照")}
                stopPrice={customStopPrice}
                strikeLow={low}
                strikeHigh={customTrigPrice}
                targetPrice={customTargetPrice}
                ma5={kdata.quote.ma5}
                ma10={kdata.quote.ma10}
                peakChip={peakChip}
              />
            </div>
          );
        })()}

      {selected && kdata && (
        <RangeStudy
          days={selected}
          data={kdata}
          update={setDays}
          close={() => setDays(null)}
          reset={() => setDays([])}
          onAsk={onAskAgent}
        />
      )}
      {!minute && (
        <ChartTools
          selecting={!!selected}
          measuring={activeMeasure}
          tacticalActive={!!layer}
          toggleMeasure={
            single && !!kdata?.bars.length
              ? () => {
                  const next = !activeMeasure;
                  setPickMode(null);
                  setDays(null);
                  setMeasureMode(next);
                }
              : undefined
          }
          toggleSelection={
            canStudy
              ? () => {
                  setPickMode(null);
                  setMeasureMode(false);
                  setDays(days ? null : []);
                }
              : undefined
          }
          ruler={ruler}
          toggleRuler={() => setRuler((v) => !v)}
        />
      )}
    </section>
  );
}
