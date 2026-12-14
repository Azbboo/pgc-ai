import { payoff } from "@/lib/riskScenario";
import type { IChartApi, ISeriesApi } from "lightweight-charts";
import type { ThemePalette } from "@/lib/themeColors";

interface OverlayOptions {
  showRiskSandbox: boolean;
  suppressCanvasRiskBand?: boolean;
  trigPrice: number;
  stopPrice: number;
  targetPrice: number;
  showChip: boolean;
  chipBins: Array<{ price: number; weight: number }>;
}

export function paintChartOverlay(
  canvas: HTMLCanvasElement | null,
  candle: ISeriesApi<"Candlestick"> | null,
  host: HTMLDivElement | null,
  chart: IChartApi | null,
  indicator: ISeriesApi<"Histogram"> | null,
  volume: boolean,
  pal: ThemePalette,
  options: OverlayOptions
) {
  if (!canvas || !candle || !host || !chart) return;

  const dpr = window.devicePixelRatio || 1;
  const mono = getComputedStyle(host).getPropertyValue("--font-mono");
  const w = host.clientWidth;
  const h = host.clientHeight;
  if (w <= 0 || h <= 0) return;

  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const { showRiskSandbox, trigPrice, stopPrice, targetPrice = 0, showChip, chipBins } = options;
  const axis = chart.priceScale("right").width();
  const plotW = Math.max(60, w - axis);
  const chartHeight = h - chart.timeScale().height();
  const maxY = Math.round(chartHeight * 0.73);

  // The histogram has its own scale. Do not extend the stock price labels through it.
  if (indicator && axis > 0 && chartHeight > 0) {
    ctx.fillStyle = pal.chartBg;
    ctx.fillRect(plotW + 1, maxY, axis - 1, chartHeight - maxY);
    ctx.font = `11px ${mono || '"JetBrains Mono"'}, monospace`;
    ctx.fillStyle = pal.axisText;
    ctx.textAlign = "left";
    const step = chartHeight > 360 ? 38 : 32;
    for (let y = maxY + 14; y < chartHeight - 6; y += step) {
      const val = indicator.coordinateToPrice(y);
      if (val === null || !Number.isFinite(val) || (volume && val < 0)) continue;
      const label = volume ? `${val.toFixed(val >= 100 ? 0 : 1)}亿` : val.toFixed(2);
      ctx.fillText(label, plotW + 8, y + 4, axis - 11);
    }
  }

  const stats = showRiskSandbox && !options.suppressCanvasRiskBand && payoff({ trig: trigPrice, stop: stopPrice, target: targetPrice });
  if (stats) {
    const yEntry = candle.priceToCoordinate(trigPrice);
    const yStop = candle.priceToCoordinate(stopPrice);
    const yTarget = candle.priceToCoordinate(targetPrice);
    const bandLeft = Math.max(12, Math.round(plotW * 0.56));
    const bandW = Math.max(80, plotW - bandLeft - 4);

    if (yEntry !== null && yTarget !== null) {
      const topY = Math.max(8, Math.min(yEntry, yTarget));
      const botY = Math.min(maxY, Math.max(yEntry, yTarget));
      if (botY > topY + 2) {
        ctx.fillStyle = pal.upRgba(0.14);
        ctx.fillRect(bandLeft, topY, bandW, botY - topY);
        ctx.strokeStyle = pal.upRgba(0.55);
        ctx.lineWidth = 1;
        ctx.strokeRect(bandLeft, topY, bandW, botY - topY);
        const upPct = stats.gainPct;
        ctx.fillStyle = pal.up;
        ctx.font = `600 10.5px ${mono}, monospace`;
        ctx.textAlign = "right";
        ctx.fillText(`盈利区 +${upPct.toFixed(1)}%`, bandLeft + bandW - 6, Math.max(topY + 13, 18));
      }
    }

    if (yEntry !== null && yStop !== null) {
      const topY = Math.max(8, Math.min(yEntry, yStop));
      const botY = Math.min(maxY, Math.max(yEntry, yStop));
      if (botY > topY + 2) {
        ctx.fillStyle = pal.downRgba(0.16);
        ctx.fillRect(bandLeft, topY, bandW, botY - topY);
        ctx.strokeStyle = pal.downRgba(0.55);
        ctx.lineWidth = 1;
        ctx.strokeRect(bandLeft, topY, bandW, botY - topY);
        const dnPct = -stats.lossPct;
        ctx.fillStyle = pal.down;
        ctx.font = `600 10.5px ${mono}, monospace`;
        ctx.textAlign = "right";
        ctx.fillText(`止损区 ${dnPct.toFixed(1)}%`, bandLeft + bandW - 6, Math.min(botY - 5, maxY - 4));
      }
    }

    if (yEntry !== null && yEntry >= 12 && yEntry <= maxY) {
      const rr = stats.ratio;
      const rrBadge = `盈亏比 ${rr.toFixed(2)}:1`;
      ctx.font = `700 10.5px ${mono}, monospace`;
      const tw = ctx.measureText(rrBadge).width + 12;
      ctx.fillStyle = rr >= 2.2 ? pal.goldRgba(0.92) : pal.opticRgba(0.9);
      ctx.beginPath();
      ctx.roundRect(bandLeft + 6, yEntry - 9, tw, 18, 4);
      ctx.fill();
      ctx.fillStyle = "#0b0f17";
      ctx.textAlign = "left";
      ctx.fillText(rrBadge, bandLeft + 12, yEntry + 3.5);
    }
    ctx.textAlign = "left";
  }

  if (!showChip || !chipBins.length) return;

  const maxBarW = Math.min(130, plotW * 0.24);
  const peak = Math.max(...chipBins.map((b) => b.weight), 0.01);

  for (const bin of chipBins) {
    const y = candle.priceToCoordinate(bin.price);
    if (y === null || y < 12 || y > h * 0.72) continue;
    const bw = Math.max(4, (bin.weight / peak) * maxBarW);
    const isPeak = bin.weight >= peak * 0.82;
    ctx.fillStyle = isPeak ? pal.goldRgba(0.48) : pal.opticRgba(0.24);
    ctx.fillRect(plotW - bw, y - 4, bw, 8);
  }
  ctx.fillStyle = pal.gold;
  ctx.font = `600 10px ${mono}, monospace`;
  ctx.fillText("筹码分布峰", plotW - 64, 18);
}
