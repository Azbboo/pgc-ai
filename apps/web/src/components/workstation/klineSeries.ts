import { ColorType, CrosshairMode, createChart, LineStyle, type Time } from "lightweight-charts";
import { followChartType } from "@/lib/chartType";
import { observedAmount } from "@/lib/klineHelpers";
import type { getThemeColors } from "@/lib/themeColors";
import type { LiveTick, SubIndicator, UniversalKlineBar } from "@/types/terminal";

/** The candle series and all visible-price checks must see the same dated live tail. */
export function withLiveCandle(bars: UniversalKlineBar[], symbol: string, tick?: LiveTick) {
  const last = bars.at(-1);
  if (!last || !tick?.synced_at || tick.trade_date !== last.iso ||
      (symbol && tick.symbol && tick.symbol.toUpperCase() !== symbol) ||
      !Number.isFinite(tick.price) || tick.price <= 0 || tick.price === last.c) return bars;
  const c = tick.price;
  return [...bars.slice(0, -1), { ...last, h: Math.max(last.h, c), l: Math.min(last.l, c), c }];
}

export function pricePoint(time: Time, value: number) {
  return Number.isFinite(value) && value > 0 ? { time, value } : { time };
}

export function amountPoint(bar: UniversalKlineBar, pal: ReturnType<typeof getThemeColors>) {
  const time = bar.iso as Time;
  const value = observedAmount(bar);
  if (value === undefined) return { time };
  const expanded = bar.vMult != null && bar.vMult >= 1.5 && bar.vMult <= 3;
  const color = expanded ? pal.goldRgba(0.85) : bar.c >= bar.o ? pal.upRgba(0.7) : pal.downRgba(0.7);
  return { time, value, color };
}

export function createKlineSeries(
  host: HTMLElement,
  pal: ReturnType<typeof getThemeColors>,
  cleanBars: UniversalKlineBar[],
  showMA: boolean,
  showBoll: boolean,
  subIndicator: SubIndicator
) {
  const width = Math.max(160, host.clientWidth);
  const height = Math.max(112, host.clientHeight || 420);
  const chart = createChart(host, {
    width,
    height,
    layout: {
      background: { type: ColorType.Solid, color: pal.chartBg },
      textColor: pal.axisText,
    },
    grid: {
      vertLines: { color: pal.grid },
      horzLines: { color: pal.grid },
    },
    crosshair: {
      mode: CrosshairMode.Normal,
      vertLine: { color: pal.crosshair, labelBackgroundColor: pal.subtleBg },
      horzLine: { color: pal.crosshair, labelBackgroundColor: pal.subtleBg },
    },
    localization: { locale: "zh-CN", dateFormat: "yyyy-MM-dd" },
    rightPriceScale: { entireTextOnly: true, borderColor: pal.frameStroke },
    timeScale: { borderColor: pal.frameStroke },
  });
  const stopType = followChartType(chart, host);

  const candle = chart.addCandlestickSeries({
    upColor: pal.up,
    downColor: pal.down,
    borderUpColor: pal.up,
    borderDownColor: pal.down,
    wickUpColor: pal.up,
    wickDownColor: pal.down,
  });
  candle.priceScale().applyOptions({ scaleMargins: { top: 0.07, bottom: 0.31 } });
  candle.setData(cleanBars.map((b) => ({ time: b.iso as Time, open: b.o, high: b.h, low: b.l, close: b.c })));
  let averages = null;
  let bands = null;

  if (showMA) {
    const ma5 = chart.addLineSeries({ color: pal.optic, lineWidth: 1, lastValueVisible: false, priceLineVisible: false });
    const ma10 = chart.addLineSeries({ color: pal.gold, lineWidth: 1, lastValueVisible: false, priceLineVisible: false });
    const ma20 = chart.addLineSeries({ color: pal.purple, lineWidth: 1, lastValueVisible: false, priceLineVisible: false });
    const ma60 = chart.addLineSeries({
      color: pal.axisText,
      lineWidth: 1,
      lineStyle: LineStyle.Dotted,
      lastValueVisible: false,
      priceLineVisible: false,
    });
    ma5.setData(cleanBars.map((b) => pricePoint(b.iso as Time, b.ma5)));
    ma10.setData(cleanBars.map((b) => pricePoint(b.iso as Time, b.ma10)));
    ma20.setData(cleanBars.map((b) => pricePoint(b.iso as Time, b.ma20)));
    ma60.setData(cleanBars.map((b) => pricePoint(b.iso as Time, b.ma60)));
    averages = { ma5, ma10, ma20, ma60 };
  }

  if (showBoll) {
    const bU = chart.addLineSeries({
      color: pal.purpleRgba(0.7),
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      lastValueVisible: false,
      priceLineVisible: false,
    });
    const bL = chart.addLineSeries({
      color: pal.purpleRgba(0.7),
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      lastValueVisible: false,
      priceLineVisible: false,
    });
    bU.setData(cleanBars.map((b) => pricePoint(b.iso as Time, b.bollU)));
    bL.setData(cleanBars.map((b) => pricePoint(b.iso as Time, b.bollL)));
    bands = { bU, bL };
  }

  const main = { chart, stopType, candle, averages, bands };
  if (subIndicator === "vol") {
    const volSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "sub",
      lastValueVisible: false,
      priceLineVisible: false,
    });
    chart.priceScale("sub").applyOptions({ scaleMargins: { top: 0.8, bottom: 0.01 } });
    volSeries.setData(cleanBars.map((bar) => amountPoint(bar, pal)));
    return { ...main, volume: volSeries, hist: null, dif: null, dea: null };
  } else {
    const hist = chart.addHistogramSeries({ priceScaleId: "sub", lastValueVisible: false, priceLineVisible: false });
    const dif = chart.addLineSeries({
      priceScaleId: "sub",
      color: pal.optic,
      lineWidth: 1,
      lastValueVisible: false,
      priceLineVisible: false,
    });
    const dea = chart.addLineSeries({
      priceScaleId: "sub",
      color: pal.gold,
      lineWidth: 1,
      lastValueVisible: false,
      priceLineVisible: false,
    });
    chart.priceScale("sub").applyOptions({ scaleMargins: { top: 0.8, bottom: 0.02 } });
    hist.setData(
      cleanBars.map((b) => ({
        time: b.iso as Time,
        value: b.macd,
        color: b.macd >= 0 ? pal.upRgba(0.75) : pal.downRgba(0.75),
      }))
    );
    dif.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.dif })));
    dea.setData(cleanBars.map((b) => ({ time: b.iso as Time, value: b.dea })));
    return { ...main, volume: null, hist, dif, dea };
  }
}

export function sameBarHistory(prev: UniversalKlineBar[], cleanBars: UniversalKlineBar[]) {
  return prev
    .slice(0, -1)
    .every(
      (bar, i) =>
        bar.iso === cleanBars[i].iso &&
        bar.c === cleanBars[i].c &&
        bar.o === cleanBars[i].o &&
        bar.l === cleanBars[i].l &&
        bar.h === cleanBars[i].h &&
        observedAmount(bar) === observedAmount(cleanBars[i]) &&
        bar.vMult === cleanBars[i].vMult &&
        bar.ma5 === cleanBars[i].ma5 &&
        bar.ma10 === cleanBars[i].ma10 &&
        bar.ma20 === cleanBars[i].ma20 &&
        bar.ma60 === cleanBars[i].ma60 &&
        bar.bollU === cleanBars[i].bollU &&
        bar.bollL === cleanBars[i].bollL &&
        bar.macd === cleanBars[i].macd &&
        bar.dif === cleanBars[i].dif &&
        bar.dea === cleanBars[i].dea
    );
}
