"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { ChartSkeleton } from "@/components/shared/SkeletonLoader";
import { ChartLegend, IndicatorLegend } from "@/components/workstation/ChartLegend";
import { historicalMarkers } from "@/components/workstation/historicalQuote";
import { KlineMarkerCard } from "@/components/workstation/KlineMarkerCard";
import { ProKlineChart } from "@/components/workstation/ProKlineChart";
import { useChartQuote } from "@/components/workstation/useChartQuote";
import { api } from "@/lib/api";
import { fmtPrice } from "@/lib/formatters";
import { activePoolItem, poolLevels } from "@/lib/researchPoolLevels";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { KlineMarkerItem, KlinePeriod, KlineRange, LiveTick, UniversalKlineBar } from "@/types/terminal";
import styles from "./StockPreview.module.css";

export type PreviewPeriod = Exclude<KlinePeriod, "intraday">;
const periods = [
  ["day", "日线"],
  ["week", "周线"],
  ["month", "月线"],
] as const;
const ranges = [
  ["6m", "半年"],
  ["1y", "一年"],
  ["3y", "三年"],
  ["all", "全部"],
] as const;

type Props = ReturnType<typeof useChartQuote> & {
  symbol: string;
  tick?: LiveTick;
  asOfDay?: string;
  period: PreviewPeriod;
  range: KlineRange;
  setPeriod: (p: PreviewPeriod) => void;
  setRange: (r: KlineRange) => void;
  defaults: ReturnType<typeof previewDefaults>;
};

export function previewDefaults() {
  const { showChip, showMA, showBoll, showKlineMarkers, subIndicator } = useTerminalStore.getState();
  return {
    averages: showMA,
    boll: showBoll,
    chip: showChip,
    events: showKlineMarkers,
    volume: subIndicator === "vol",
  };
}
type Layer = keyof ReturnType<typeof previewDefaults>;

export function PreviewChart({
  symbol,
  tick,
  asOfDay,
  period,
  range,
  setPeriod,
  setRange,
  busy,
  failed,
  reload,
  data,
  defaults,
}: Props) {
  const [layers, setLayers] = useState(defaults);
  const [point, setPoint] = useState<{ series: string; bar: UniversalKlineBar } | null>(null);
  const [event, setEvent] = useState<{ series: string; marker: KlineMarkerItem } | null>(null);
  const theme = useTerminalStore((s) => s.opticTheme);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideResearch);
  const custom = useTerminalStore(
    (s) => s.customPricesPinned && !s.customPoolId && s.customPricesSymbol === symbol
  );
  const entry = useTerminalStore((s) => s.customTrigPrice);
  const exit = useTerminalStore((s) => s.customStopPrice);
  const pool = useTerminalStore((s) => s.researchPool.find((p) => p.symbol === symbol && activePoolItem(p)));
  const basis = useTerminalStore((s) => (asOfDay ? "none" : s.klineAdjustMode));
  const series = [symbol, period, range, basis, asOfDay ?? ""].join("/");
  useEffect(() => {
    setPoint(null);
    setEvent(null);
  }, [series]);
  const hover =
    point?.series === series ? (data?.bars.find((row) => row.iso === point.bar.iso) ?? null) : null;
  const showEvents = layers.events && period === "day";
  const events = useQuery({
    queryKey: ["preview-events", symbol, range, asOfDay ?? "live"],
    queryFn: () => api.stockKlineMarkers(symbol, range),
    enabled: showEvents && !!data?.bars.length,
    retry: false,
    staleTime: asOfDay ? Infinity : 60_000,
    refetchOnWindowFocus: false,
  });
  const rawPayload = showEvents && events.data?.symbol.toUpperCase() === symbol ? events.data : null;
  const payload =
    rawPayload && asOfDay
      ? data?.bars?.length
        ? historicalMarkers(rawPayload, asOfDay, data.bars)
        : null
      : rawPayload;
  const measured = poolLevels(pool);
  const prices = !asOfDay && !hidden && !!data && !data.adj_applied && basis === "none" && (custom || measured);
  const buy = !prices ? 0 : custom ? entry : (measured?.trig ?? 0);
  const stop = !prices ? 0 : custom ? exit : (measured?.stop ?? 0);
  const toggle = (key: Layer, label: string) => (
    <button
      type="button"
      aria-pressed={layers[key]}
      onClick={() => {
        setLayers((v) => ({ ...v, [key]: !v[key] }));
        if (key === "events") setEvent(null);
      }}
    >
      {label}
    </button>
  );

  return (
    <section className={styles.chart} aria-label="个股图表">
      <div className={styles.controls}>
        <div className={styles.strip} role="group" aria-label="快览周期">
          {periods.map(([id, label]) => (
            <button type="button" key={id} aria-pressed={id === period} onClick={() => setPeriod(id)}>
              {label}
            </button>
          ))}
        </div>
        <div className={styles.rangeSelect}>
          <PrecisionSelect<KlineRange>
            aria-label="快览区间"
            size="md"
            value={range}
            onChange={setRange}
            options={ranges}
          />
        </div>
        <div className={`${styles.strip} ${styles.rangeStrip}`} role="group" aria-label="快览区间">
          {ranges.map(([id, label]) => (
            <button type="button" key={id} aria-pressed={id === range} onClick={() => setRange(id)}>
              {label}
            </button>
          ))}
        </div>
        <button
          type="button"
          className="desk-button ml-auto"
          aria-label="刷新快览行情"
          title="刷新快览行情"
          disabled={busy}
          onClick={() => reload.current()}
        >
          <RefreshCw className={busy ? "animate-spin" : ""} size={14} />
        </button>
      </div>
      <div className={styles.layers} role="group" aria-label="快览图层">
        {toggle("averages", "均线")}
        {toggle("boll", "布林带")}
        {toggle("chip", "筹码")}
        {period === "day" && toggle("events", "游资足迹")}
        <span />
        {toggle("volume", "成交额")}
        <button
          type="button"
          aria-pressed={!layers.volume}
          onClick={() => setLayers((v) => ({ ...v, volume: false }))}
        >
          动能
        </button>
        {data && <small>{data.adj_applied ? "前复权" : "不复权"}</small>}
      </div>
      {data && <ChartLegend data={data} hover={hover} showMA={layers.averages} failed={failed} />}
      <div className="relative min-h-0 flex-1">
        {!data?.bars.length ? (
          busy ? (
            <ChartSkeleton heightClass="h-full" />
          ) : (
            <div
              className="flex h-full flex-col items-center justify-center gap-2 text-xs text-ink2"
              role="status"
            >
              {failed ? "暂时无法取得行情" : "这个区间还没有行情"}
              <button className="desk-button" type="button" onClick={() => reload.current()}>
                重新加载
              </button>
            </div>
          )
        ) : (
          <ProKlineChart
            key={series}
            symbol={symbol}
            period={period}
            bars={data.bars}
            prevClose={data.quote.prevClose}
            chipBins={data.chip_bins}
            intradayBars={data.intraday_bars}
            showMA={layers.averages}
            showBoll={layers.boll}
            showChip={layers.chip}
            subIndicator={layers.volume ? "vol" : "macd"}
            trigPrice={buy}
            stopPrice={stop}
            markers={payload?.markers}
            showMarkers={showEvents}
            onSelectMarker={(marker) => setEvent({ series, marker })}
            pickMode={null}
            onPickPrice={() => {}}
            opticTheme={theme}
            liveTick={tick}
            onHoverBar={(bar) => setPoint(bar ? { series, bar } : null)}
            readout={<IndicatorLegend bar={hover ?? data.bars.at(-1)} volume={layers.volume} />}
          />
        )}
      </div>
      {showEvents && payload && (
        <KlineMarkerCard
          inline
          asOfDay={asOfDay}
          payload={payload}
          selectedMarker={event?.series === series ? event.marker : null}
          onSelectMarker={(marker) => setEvent(marker ? { series, marker } : null)}
        />
      )}
      {showEvents && events.isError && <p className="px-4 py-1 text-xs text-ink2">暂未取得游资足迹</p>}
      {prices && (buy > 0 || stop > 0) && (
        <div className={styles.levels}>
          {custom ? "个人标记" : "研究池参考"}
          {buy > 0 && (
            <span>
              低吸 <b className="font-mono-num text-gold">{fmtPrice(buy)}</b>
            </span>
          )}
          {stop > 0 && (
            <span>
              止损 <b className="font-mono-num text-down">{fmtPrice(stop)}</b>
            </span>
          )}
        </div>
      )}
    </section>
  );
}
