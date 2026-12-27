import { payoff } from "@/lib/riskScenario";
import type { IChartApi, ISeriesApi, Logical, Time } from "lightweight-charts";
import type { ThemePalette } from "@/lib/themeColors";
import type { UniversalKlineBar } from "@/types/terminal";
import { computeVisibleVpvr } from "./vpvrCalc";
import type { TdPoint } from "./tdSequential";

export interface MeasureVisual {
  startIndex: number;
  endIndex: number;
  startIso: string;
  endIso: string;
  deltaPct: number | null;
}

export interface OverlayOptions {
  showRiskSandbox: boolean;
  suppressCanvasRiskBand?: boolean;
  trigPrice: number;
  stopPrice: number;
  targetPrice: number;
  showChip: boolean;
  chipBins: Array<{ price: number; weight: number }>;
  bars?: readonly UniversalKlineBar[];
  currentPrice?: number | null;
  showTd9?: boolean;
  tdPoints?: readonly TdPoint[];
  measure?: MeasureVisual | null;
  legendInset?: number;
}

function locateBarX(chart: IChartApi, index: number, iso: string): number | null {
  const ts = chart.timeScale();
  const byLogical = ts.logicalToCoordinate?.(index as Logical);
  if (byLogical !== null && byLogical !== undefined && Number.isFinite(byLogical)) return byLogical;
  const byTime = ts.timeToCoordinate?.(iso as Time);
  return byTime !== null && byTime !== undefined && Number.isFinite(byTime) ? byTime : null;
}

function roundedPill(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  if (typeof ctx.roundRect === "function") ctx.roundRect(x, y, w, h, r);
  else ctx.rect(x, y, w, h);
}

function resolveNativeAxisPrice(
  candle: ISeriesApi<"Candlestick">, bars: readonly UniversalKlineBar[], vis: { from: number; to: number } | null
): number | null {
  const live = (candle as ISeriesApi<"Candlestick"> & { lastValueData?: (g: boolean) => { noData?: boolean; price?: number } }).lastValueData?.(false);
  if (live && !live.noData && typeof live.price === "number" && Number.isFinite(live.price)) return live.price;
  if (!bars.length) return null;
  if (vis && Number.isFinite(vis.from) && Number.isFinite(vis.to)) {
    const right = Math.ceil(Math.max(vis.from, vis.to));
    return right < 0 ? null : Number.isFinite(bars[Math.min(bars.length - 1, right)]?.c) ? bars[Math.min(bars.length - 1, right)].c : null;
  }
  const tail = bars[bars.length - 1];
  return tail && Number.isFinite(tail.c) ? tail.c : null;
}

function clearVpvrDataset(host: HTMLDivElement) {
  if (!host.dataset) return;
  for (const k of ["vpvrPoc", "vpvrProfit", "vpvrAvgCost", "vpvrWeightMode", "vpvrRange", "vpvrRefPrice", "vpvrWindowMode", "vpvrPocTagX", "vpvrPocTagY", "vpvrPocTagH", "vpvrLastPriceY", "vpvrNativeAxisPrice", "vpvrPlotW"] as const) delete host.dataset[k];
}

function withClip(ctx: CanvasRenderingContext2D, plotW: number, maxY: number, fn: () => void) {
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 0, plotW, maxY);
  ctx.clip();
  fn();
  ctx.restore();
}

function paintRangeMeasure(
  ctx: CanvasRenderingContext2D, chart: IChartApi, candle: ISeriesApi<"Candlestick">,
  pal: ThemePalette, plotW: number, maxY: number, measure: MeasureVisual, bars?: readonly UniversalKlineBar[]
) {
  const x1 = locateBarX(chart, measure.startIndex, measure.startIso);
  const x2 = locateBarX(chart, measure.endIndex, measure.endIso);
  if (x1 === null || x2 === null) return;
  const isUp = measure.deltaPct === null ? null : measure.deltaPct >= 0;
  const fill = isUp === null ? pal.opticRgba(0.11) : isUp ? pal.upRgba(0.11) : pal.downRgba(0.11);
  const stroke = isUp === null ? pal.optic : isUp ? pal.up : pal.down;

  withClip(ctx, plotW, maxY, () => {
    const [left, right] = [Math.max(0, Math.min(x1, x2)), Math.min(plotW, Math.max(x1, x2))];
    if (right > left + 0.5) { ctx.fillStyle = fill; ctx.fillRect(left, 0, right - left, maxY); }
    ctx.strokeStyle = stroke; ctx.lineWidth = 1.25; ctx.setLineDash([4, 3]);
    for (const x of [x1, x2]) {
      if (x < 0 || x > plotW) continue;
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, maxY); ctx.stroke();
    }
    ctx.setLineDash([]);
    if (!bars) return;
    for (const [x, bar] of [[x1, bars[measure.startIndex]], [x2, bars[measure.endIndex]]] as const) {
      if (!bar || x < 0 || x > plotW) continue;
      const y = candle.priceToCoordinate(bar.c);
      if (y === null || y < 4 || y > maxY - 4) continue;
      ctx.fillStyle = stroke; ctx.beginPath(); ctx.arc(x, y, 3.5, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = pal.chartBg; ctx.lineWidth = 1.5; ctx.stroke();
    }
  });
}

function paintVpvr(
  ctx: CanvasRenderingContext2D, chart: IChartApi, candle: ISeriesApi<"Candlestick">,
  host: HTMLDivElement, pal: ThemePalette, mono: string, plotW: number, axisW: number, maxY: number, options: OverlayOptions
) {
  const { bars, chipBins, legendInset, suppressCanvasRiskBand } = options;
  if (!bars?.length) {
    if (!chipBins.length) return;
    const maxBarW = Math.min(130, plotW * 0.24);
    const peak = Math.max(...chipBins.map((b) => b.weight), 0.01);
    for (const bin of chipBins) {
      const y = candle.priceToCoordinate(bin.price);
      if (y === null || y < 12 || y > maxY - 4) continue;
      const bw = Math.max(4, (bin.weight / peak) * maxBarW);
      ctx.fillStyle = bin.weight >= peak * 0.82 ? pal.goldRgba(0.48) : pal.opticRgba(0.24);
      ctx.fillRect(plotW - bw, y - 4, bw, 8);
    }
    return;
  }

  const vis = chart.timeScale().getVisibleLogicalRange?.() ?? null;
  const vpvr = computeVisibleVpvr(bars, vis ? { from: vis.from, to: vis.to } : null, null, 32);
  if (!vpvr) return clearVpvrDataset(host);
  if (host.dataset) {
    Object.assign(host.dataset, {
      vpvrPoc: vpvr.pocPrice.toFixed(2), vpvrProfit: vpvr.profitRatioPct.toFixed(1),
      vpvrAvgCost: vpvr.avgCost.toFixed(2), vpvrWeightMode: vpvr.weightMode,
      vpvrRange: `${vpvr.fromIndex}-${vpvr.toIndex}`, vpvrRefPrice: vpvr.referencePrice.toFixed(2),
      vpvrWindowMode: vpvr.isHistoricalWindow ? "historical" : "live", vpvrPlotW: String(Math.round(plotW)),
    });
  }

  const yPoc = candle.priceToCoordinate(vpvr.pocPrice);
  withClip(ctx, plotW, maxY, () => {
    const [yVah, yVal] = [candle.priceToCoordinate(vpvr.vahPrice), candle.priceToCoordinate(vpvr.valPrice)];
    if (yVah !== null && yVal !== null) {
      const [vaTop, vaBot] = [Math.max(4, Math.min(yVah, yVal)), Math.min(maxY - 2, Math.max(yVah, yVal))];
      if (vaBot > vaTop + 1) { ctx.fillStyle = pal.goldRgba(pal.isLight ? 0.055 : 0.045); ctx.fillRect(0, vaTop, plotW, vaBot - vaTop); }
    }
    const maxBarW = Math.min(136, Math.max(48, Math.round(plotW * 0.24)));
    const peakW = Math.max(...vpvr.bins.map((b) => b.weight), 1e-9);
    for (const bin of vpvr.bins) {
      if (bin.weight <= 0) continue;
      const [yHigh, yLow, yMid] = [candle.priceToCoordinate(bin.high), candle.priceToCoordinate(bin.low), candle.priceToCoordinate(bin.mid)];
      if (yMid === null && (yHigh === null || yLow === null)) continue;
      const flat = vpvr.bins.length === 1 || yHigh === null || yLow === null || Math.abs(yLow - yHigh) < 1;
      const top = flat ? (yMid ?? yHigh ?? yLow ?? 0) - 4 : Math.min(yHigh!, yLow!);
      const barH = flat ? 8 : Math.max(2, Math.abs(yLow! - yHigh!) - 1);
      if (top + barH < 4 || top > maxY - 2) continue;
      const bw = Math.max(3, (bin.weight / peakW) * maxBarW);
      const isProfit = bin.mid <= vpvr.referencePrice;
      ctx.fillStyle = isProfit
        ? pal.isLight ? `rgba(217, 70, 56, ${bin.inValueArea ? 0.38 : 0.21})` : `rgba(245, 110, 72, ${bin.inValueArea ? 0.42 : 0.23})`
        : bin.inValueArea
          ? pal.isLight ? "rgba(59, 106, 168, 0.36)" : "rgba(96, 165, 250, 0.36)"
          : pal.isLight ? "rgba(71, 85, 105, 0.20)" : "rgba(148, 163, 184, 0.21)";
      ctx.fillRect(plotW - bw, top, bw, barH);
      if (bin.isPoc) { ctx.fillStyle = pal.gold; ctx.fillRect(plotW - 2.5, top, 2.5, barH); }
    }
    if (yPoc !== null && yPoc >= 8 && yPoc <= maxY - 4) {
      ctx.strokeStyle = pal.gold; ctx.lineWidth = 1.2; ctx.setLineDash([5, 3]);
      ctx.beginPath(); ctx.moveTo(0, yPoc); ctx.lineTo(plotW, yPoc); ctx.stroke(); ctx.setLineDash([]);
    }
    const summary = `${vpvr.isHistoricalWindow ? "区间获利" : "获利盘"} ${vpvr.profitRatioPct.toFixed(1)}% · 均成本 ¥${vpvr.avgCost.toFixed(2)}${vpvr.weightMode === "equal" ? " · 等权" : ""}`;
    ctx.font = `600 11px ${mono}, monospace`;
    const pillW = Math.min(plotW - 12, Math.ceil(ctx.measureText(summary).width) + 20);
    const pillX = Math.max(6, plotW - pillW - 8);
    const pillY = suppressCanvasRiskBand ? Math.max(28, maxY - 25) : plotW < 520 ? Math.max(24, (legendInset ?? 24) + 2) : 8;
    ctx.fillStyle = pal.pillBg; ctx.strokeStyle = pal.pillStroke; ctx.lineWidth = 1;
    roundedPill(ctx, pillX, pillY, pillW, 20, 5); ctx.fill(); ctx.stroke();
    ctx.fillStyle = pal.gold; ctx.beginPath(); ctx.arc(pillX + 8, pillY + 10, 2.5, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = pal.ink1; ctx.textAlign = "left";
    ctx.fillText(summary, pillX + 14, pillY + 14, pillW - 18);
  });

  // Render POC price label strictly inside the right price-axis gutter with 0px overlap on native last-price label.
  if (yPoc !== null && yPoc >= 8 && yPoc <= maxY - 4 && axisW >= 24) {
    const [tagX, tagW, tagH, minY] = [plotW + 2, Math.max(22, axisW - 4), 17, 2];
    const maxTagY = Math.max(minY, maxY - tagH - 2);
    let tagY = Math.max(minY, Math.min(maxTagY, Math.round(yPoc - tagH / 2)));
    const nativePrice = resolveNativeAxisPrice(candle, bars, vis ? { from: vis.from, to: vis.to } : null);
    const lastPriceY = nativePrice !== null ? candle.priceToCoordinate(nativePrice) : null;
    if (lastPriceY !== null && Number.isFinite(lastPriceY)) {
      const [gTop, gBot] = [Math.floor(lastPriceY - 13), Math.ceil(lastPriceY + 13)];
      if (tagY < gBot && tagY + tagH > gTop) {
        const [aboveY, belowY] = [gTop - tagH, gBot];
        if (aboveY >= minY && belowY <= maxTagY) tagY = yPoc <= lastPriceY ? aboveY : belowY;
        else if (aboveY >= minY) tagY = aboveY;
        else if (belowY <= maxTagY) tagY = belowY;
      }
    }
    const [full, compact] = [`POC ${vpvr.pocPrice.toFixed(2)}`, `¥${vpvr.pocPrice.toFixed(2)}`];
    ctx.save();
    if (Math.abs(tagY + tagH / 2 - yPoc) > 1.5) {
      ctx.strokeStyle = pal.gold; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(plotW, yPoc); ctx.lineTo(plotW + 1, yPoc);
      ctx.lineTo(plotW + 1, tagY + tagH / 2); ctx.lineTo(tagX, tagY + tagH / 2); ctx.stroke();
    }
    ctx.font = `700 10px ${mono}, monospace`;
    const label = ctx.measureText(full).width <= tagW - 6 ? full : compact;
    ctx.fillStyle = pal.isLight ? "rgba(180, 83, 9, 0.96)" : "rgba(245, 158, 11, 0.94)";
    roundedPill(ctx, tagX, tagY, tagW, tagH, 3); ctx.fill();
    ctx.fillStyle = pal.isLight ? "#ffffff" : "#0b0f17"; ctx.textAlign = "center";
    ctx.fillText(label, tagX + tagW / 2, tagY + 12, tagW - 4);
    ctx.restore();
    if (host.dataset) {
      Object.assign(host.dataset, {
        vpvrPocTagX: String(Math.round(tagX)), vpvrPocTagY: String(Math.round(tagY)), vpvrPocTagH: String(tagH),
        vpvrNativeAxisPrice: nativePrice !== null ? nativePrice.toFixed(2) : "",
        vpvrLastPriceY: lastPriceY !== null && Number.isFinite(lastPriceY) ? String(Math.round(lastPriceY)) : "",
      });
    }
  }
}

function paintTdSequential(
  ctx: CanvasRenderingContext2D, chart: IChartApi, candle: ISeriesApi<"Candlestick">,
  host: HTMLDivElement, pal: ThemePalette, mono: string, plotW: number, maxY: number,
  bars: readonly UniversalKlineBar[], tdPoints: readonly TdPoint[]
) {
  const vis = chart.timeScale().getVisibleLogicalRange?.();
  const minIdx = vis ? Math.floor(vis.from) - 1 : 0;
  const maxIdx = vis ? Math.ceil(vis.to) + 1 : bars.length - 1;
  const barSpacing = chart.timeScale().options?.().barSpacing ?? 8;

  withClip(ctx, plotW, maxY, () => {
    let drawn = 0;
    ctx.font = `700 10px ${mono}, monospace`;
    ctx.textAlign = "center";
    for (const pt of tdPoints) {
      if (pt.index < minIdx || pt.index > maxIdx || (barSpacing < 4.5 && pt.count < 8)) continue;
      const bar = bars[pt.index];
      if (!bar) continue;
      const x = locateBarX(chart, pt.index, pt.time);
      if (x === null || x < 10 || x > plotW - 10) continue;
      const isUp = pt.dir === "up";
      const anchorY = candle.priceToCoordinate(isUp ? bar.h : bar.l);
      if (anchorY === null) continue;
      if (pt.count === 9) {
        const label = isUp ? "高9" : "低9";
        const pillW = Math.ceil(ctx.measureText(label).width) + 8;
        const pillX = Math.max(2, Math.min(plotW - pillW - 2, x - pillW / 2));
        const pillY = Math.max(4, Math.min(maxY - 20, isUp ? anchorY - 22 : anchorY + 6));
        ctx.fillStyle = isUp ? pal.up : pal.down;
        roundedPill(ctx, pillX, pillY, pillW, 16, 4);
        ctx.fill();
        if (pt.perfected) {
          ctx.strokeStyle = isUp ? pal.gold : pal.optic;
          ctx.lineWidth = 1.25;
          ctx.stroke();
        }
        ctx.fillStyle = "#ffffff";
        ctx.fillText(label, pillX + pillW / 2, pillY + 11.5);
      } else {
        const textY = Math.max(12, Math.min(maxY - (isUp ? 6 : 4), isUp ? anchorY - 6 : anchorY + 13));
        ctx.lineWidth = 2.5;
        ctx.strokeStyle = pal.chartBg;
        ctx.strokeText(String(pt.count), x, textY);
        ctx.fillStyle = isUp ? pal.up : pal.down;
        ctx.fillText(String(pt.count), x, textY);
      }
      drawn += 1;
    }
    if (host.dataset) host.dataset.td9Visible = String(drawn);
    ctx.textAlign = "left";
  });
}

export function paintChartOverlay(
  canvas: HTMLCanvasElement | null, candle: ISeriesApi<"Candlestick"> | null,
  host: HTMLDivElement | null, chart: IChartApi | null, indicator: ISeriesApi<"Histogram"> | null,
  volume: boolean, pal: ThemePalette, options: OverlayOptions
) {
  if (!canvas || !candle || !host || !chart) return;
  const dpr = window.devicePixelRatio || 1;
  const mono = getComputedStyle(host).getPropertyValue("--font-mono") || '"JetBrains Mono"';
  const [w, h] = [host.clientWidth, host.clientHeight];
  if (w <= 0 || h <= 0) return;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const { showRiskSandbox, trigPrice, stopPrice, targetPrice = 0, showChip, showTd9, tdPoints, bars, measure } = options;
  const axis = chart.priceScale("right").width();
  const plotW = Math.max(60, w - axis);
  const chartHeight = h - chart.timeScale().height();
  const maxY = Math.round(chartHeight * 0.73);

  if (indicator && axis > 0 && chartHeight > 0) {
    ctx.fillStyle = pal.chartBg;
    ctx.fillRect(plotW + 1, maxY, axis - 1, chartHeight - maxY);
    ctx.font = `11px ${mono}, monospace`;
    ctx.fillStyle = pal.axisText;
    ctx.textAlign = "left";
    for (let y = maxY + 14; y < chartHeight - 6; y += chartHeight > 360 ? 38 : 32) {
      const val = indicator.coordinateToPrice(y);
      if (val === null || !Number.isFinite(val) || (volume && val < 0)) continue;
      ctx.fillText(volume ? `${val.toFixed(val >= 100 ? 0 : 1)}亿` : val.toFixed(2), plotW + 8, y + 4, axis - 11);
    }
  }

  const stats = showRiskSandbox && !options.suppressCanvasRiskBand && payoff({ trig: trigPrice, stop: stopPrice, target: targetPrice });
  if (stats) {
    const [yEntry, yStop, yTarget] = [trigPrice, stopPrice, targetPrice].map((p) => candle.priceToCoordinate(p));
    const bandLeft = Math.max(12, Math.round(plotW * 0.56));
    const bandW = Math.max(80, plotW - bandLeft - 4);
    for (const [edge, fill, stroke, color, text, isTop] of [
      [yTarget, pal.upRgba(0.14), pal.upRgba(0.55), pal.up, `盈利区 +${stats.gainPct.toFixed(1)}%`, true],
      [yStop, pal.downRgba(0.16), pal.downRgba(0.55), pal.down, `止损区 ${(-stats.lossPct).toFixed(1)}%`, false],
    ] as const) {
      if (yEntry === null || edge === null) continue;
      const topY = Math.max(8, Math.min(yEntry, edge));
      const botY = Math.min(maxY, Math.max(yEntry, edge));
      if (botY <= topY + 2) continue;
      ctx.fillStyle = fill; ctx.fillRect(bandLeft, topY, bandW, botY - topY);
      ctx.strokeStyle = stroke; ctx.lineWidth = 1; ctx.strokeRect(bandLeft, topY, bandW, botY - topY);
      ctx.fillStyle = color; ctx.font = `600 11px ${mono}, monospace`; ctx.textAlign = "right";
      ctx.fillText(text, bandLeft + bandW - 6, isTop ? Math.max(topY + 13, 18) : Math.min(botY - 5, maxY - 4));
    }
    if (yEntry !== null && yEntry >= 12 && yEntry <= maxY) {
      const rrBadge = `盈亏比 ${stats.ratio.toFixed(2)}:1`;
      ctx.font = `700 11px ${mono}, monospace`;
      ctx.fillStyle = stats.ratio >= 2.2 ? pal.goldRgba(0.92) : pal.opticRgba(0.9);
      roundedPill(ctx, bandLeft + 6, yEntry - 9, ctx.measureText(rrBadge).width + 12, 18, 4);
      ctx.fill();
      ctx.fillStyle = "#0b0f17"; ctx.textAlign = "left";
      ctx.fillText(rrBadge, bandLeft + 12, yEntry + 3.5);
    }
    ctx.textAlign = "left";
  }

  if (measure) paintRangeMeasure(ctx, chart, candle, pal, plotW, maxY, measure, bars);
  if (showChip) paintVpvr(ctx, chart, candle, host, pal, mono, plotW, axis, maxY, options);
  else clearVpvrDataset(host);
  if (showTd9 && bars?.length && tdPoints?.length) paintTdSequential(ctx, chart, candle, host, pal, mono, plotW, maxY, bars, tdPoints);
  else if (host.dataset) delete host.dataset.td9Visible;
}
