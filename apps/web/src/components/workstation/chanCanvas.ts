import { resolveChanFocus } from "@/lib/chanAnchors";
import type { ChanOverlayResponse, ChanSignalItem } from "@/lib/chanApi";
import type { ThemePalette } from "@/lib/themeColors";
import type { ChanFocusTarget, ChanLayers } from "@/stores/chanOverlayStore";

export type ChanHit = { x: number; y: number; width: number; signal: ChanSignalItem };
export type ChanPlot = {
  data: ChanOverlayResponse;
  layers: ChanLayers;
  pal: ThemePalette;
  plotW: number;
  maxY: number;
  legendInset?: number;
  readoutBounds?: { right: number; bottom: number };
  chartHeight: number;
  x: (date: string, sourceIndex?: number) => number;
  y: (price: number) => number;
  macd?: boolean;
  mini?: boolean;
  active?: string;
  focus?: ChanFocusTarget;
  pulse?: number;
};

// The chart has one logical slot per valid candle, not per raw observation.
export function chanBarLocator(bars: { iso: string }[], strokes: ChanOverlayResponse["strokes"]) {
  const dates = new Map(bars.map((b, i) => [b.iso, i]));
  let offset: number | undefined;
  for (const stroke of strokes) {
    const end = dates.get(stroke.end_date);
    if (end != null) {
      offset = (stroke.valid_end_index ?? stroke.end_idx) - end;
      break;
    }
  }
  return (date: string, sourceIndex?: number) => {
    const index = dates.get(date);
    if (index != null) return index;
    if (bars.length && date >= bars[0].iso) return bars.length;
    const valid = strokes.find(s => s.start_date === date)?.valid_start_index ?? sourceIndex;
    return valid != null && offset != null ? valid - offset : -1;
  };
}

export function prepareCanvas(canvas: HTMLCanvasElement, width: number, height: number) {
  const ratio = window.devicePixelRatio || 1;
  const w = Math.round(width * ratio);
  const h = Math.round(height * ratio);
  if (canvas.width !== w) canvas.width = w;
  if (canvas.height !== h) canvas.height = h;
  const ctx = canvas.getContext("2d");
  ctx?.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx?.clearRect(0, 0, width, height);
  return ctx;
}

const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(v, b));

export function paintChanOverlay(ctx: CanvasRenderingContext2D, plot: ChanPlot): ChanHit[] {
  const { data, layers, pal, plotW, maxY, chartHeight, x, y, mini, active } = plot;
  const focus = resolveChanFocus(data, plot.focus);
  const hits: ChanHit[] = [];
  if (!(plotW > 1 && chartHeight >= maxY && maxY > 1)) return hits;
  const boxes: number[][] = [];
  const inset = mini ? 1 : Math.min(plot.legendInset ?? 1, maxY / 4);
  const valid = (...values: number[]) => values.every(Number.isFinite);
  function clip(top: number, h: number) {
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, top, plotW, h);
    ctx.clip();
    ctx.font = (mini ? "10" : "11") + 'px "JetBrains Mono", monospace';
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
  }
  function line(a: number, b: number, c: number, d: number, color: string, width = 1, dash: number[] = []) {
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.setLineDash(dash);
    ctx.beginPath();
    ctx.moveTo(a, b);
    ctx.lineTo(c, d);
    ctx.stroke();
    ctx.setLineDash([]);
  }
  function place(right: number, cy: number, w: number, height: number, limit = maxY, minTop = inset) {
    if (limit - minTop < height + 1 || w + 2 > plotW) return null;
    const left = clamp(right - w, 1, plotW - w - 1);
    for (const offset of [0, height + 2, -height - 2, 2 * height + 4, -2 * height - 4]) {
      const top = clamp(cy - height / 2 + offset, minTop, limit - height - 1);
      if (boxes.some(([a, b, c, d]) => a < left + w && c > left && b < top + height && d > top)) continue;
      boxes.push([left, top, left + w, top + height]);
      return { left, top };
    }
    return null;
  }
  function tag(text: string, right: number, cy: number, color: string, sub = false) {
    const w = Math.ceil(ctx.measureText(text).width) + 12;
    if (sub) {
      const floor = Math.min(200, Math.round(plotW * .45));
      const legend = plot.readoutBounds;
      const fits = legend && legend.right + w + 8 < plotW;
      right = Math.max(right, w + Math.max(floor, fits ? legend.right + 6 : 0));
      if (legend && !fits) cy = Math.max(cy, legend.bottom + 11);
    }
    const pos = sub ? place(right, cy, w, 17, chartHeight, maxY + 2) : place(right, cy, w, 17);
    if (!pos) return;
    ctx.fillStyle = pal.panelBg;
    ctx.fillRect(pos.left, pos.top, w, 17);
    ctx.fillStyle = color;
    ctx.fillRect(pos.left, pos.top, 2, 17);
    ctx.fillStyle = pal.ink1;
    ctx.fillText(text, pos.left + 6, pos.top + 8.5);
  }

  clip(0, maxY);
  const labels: Array<() => void> = [];
  if (layers.pivots) for (const p of data.pivots) {
    const left = Math.max(-1, x(p.start_date, p.valid_start_index ?? p.start_index));
    const right = x(p.end_date, p.valid_end_index ?? p.end_index);
    const top = y(p.zg), bottom = y(p.zd);
    if (!valid(left, right, top, bottom) || right <= 0 || left >= plotW || bottom < 0 || top > maxY) continue;
    const w = right - left, h = bottom - top;
    const accent = p.is_extending ? pal.gold : pal.optic;
    const border = p.is_extending ? pal.goldRgba(.68) : pal.opticRgba(.55);
    ctx.fillStyle = p.is_extending ? pal.goldRgba(.08) : pal.opticRgba(.09);
    ctx.fillRect(left, top, w, h);
    line(left, top, right, top, border);
    line(left, bottom, right, bottom, border);
    line(left, top, left, bottom, border);
    line(right, top, right, bottom, border, 1, p.is_extending ? [4, 3] : []);
    if (!mini && Math.min(right, plotW) - left > 32) labels.push(() => {
      const edge = Math.min(plotW - 4, w < 105 ? right + 101 : right - 3);
      if (h < 39) tag(`中枢 ${p.zd.toFixed(2)}–${p.zg.toFixed(2)}`, edge, top - 10, accent);
      else {
        if (top >= 0) tag("中枢上沿 " + p.zg.toFixed(2), edge, top + 10, accent);
        if (bottom <= maxY) tag("中枢下沿 " + p.zd.toFixed(2), edge, bottom - 10, accent);
      }
    });
  }
  if (layers.strokes) for (const s of data.strokes) {
    const a = x(s.start_date, s.valid_start_index ?? s.start_idx), b = y(s.start_price);
    const c = x(s.end_date, s.valid_end_index ?? s.end_idx), d = y(s.end_price);
    if (!valid(a,b,c,d) || c < 0 || a > plotW) continue;
    const color = (s.direction === "up" ? pal.upRgba : pal.downRgba)(.9);
    line(a, b, c, d, color, mini ? 1.15 : 1.75, s.is_confirmed ? [] : [5, 4]);
    if (!mini && !s.is_confirmed && s === data.strokes.at(-1) && c <= plotW && d >= 0 && d <= maxY) {
      const above = d - 24 > inset && (s.direction === "up" || d + 24 > maxY);
      tag("延伸中", c + 48, d + (above ? -14 : 14), color);
    }
  }
  if (layers.fractals) for (const f of data.fractals) {
    const a = x(f.anchor_date), dir = f.kind === "top" ? -1 : 1;
    const b = y(f.price) + dir * 6;
    if (!valid(a, b) || a < 0 || a > plotW) continue;
    ctx.beginPath();
    ctx.moveTo(a, b);
    ctx.lineTo(a - 3, b + dir * 5);
    ctx.lineTo(a + 3, b + dir * 5);
    ctx.closePath();
    ctx.fillStyle = pal.opticRgba(f.is_confirmed ? .75 : .4);
    ctx.fill();
  }
  if (layers.signals) for (const s of data.signals) {
    const a = x(s.anchor_date), b = y(s.price);
    if (!valid(a,b) || a < 0 || a > plotW || b < 0 || b > maxY) continue;
    const buy = s.side === "buy", w = s.label_cn.length * (mini ? 10 : 12) + 14;
    const pos = place(a + w/2, b + (buy ? 1 : -1) * (mini ? 12 : 22), w, mini ? 16 : 22);
    if (!pos) continue;
    const center = pos.top + (mini ? 8 : 11);
    line(a, b, pos.left + w/2, center, buy ? pal.up : pal.down);
    hits.push({ x: pos.left + w/2, y: center, width: w, signal: s });
    if (mini) {
      ctx.fillStyle = pal.panelBg;
      ctx.fillRect(pos.left, pos.top, w, 16);
      ctx.strokeStyle = buy ? pal.up : pal.down;
      ctx.strokeRect(pos.left, pos.top, w, 16);
      ctx.fillStyle = pal.ink1;
      ctx.fillText(s.label_cn, pos.left + 7, center);
    }
  }
  for (const draw of labels.reverse()) draw();
  if (focus) {
    const a = x(focus.startDate), c = x(focus.endDate);
    const top = y(focus.priceHigh), bottom = y(focus.priceLow);
    if (valid(a, c, top, bottom)) {
      ctx.fillStyle = pal.goldRgba(.09 + .1 * (plot.pulse ?? .5));
      ctx.strokeStyle = pal.gold;
      ctx.lineWidth = 1.5;
      ctx.fillRect(a-16, top-12, c-a+32, bottom-top+24);
      ctx.strokeRect(a-16, top-12, c-a+32, bottom-top+24);
    }
  }
  ctx.restore();
  if (layers.signals && plot.macd && chartHeight > maxY + 20) {
    clip(maxY, chartHeight - maxY);
    const legend = plot.readoutBounds;
    if (legend) boxes.push([0, maxY, legend.right + 4, legend.bottom + 2]);
    const captions: Array<() => void> = [];
    for (const pair of data.divergence_pairs) {
      const a = x(pair.start_date), b = x(pair.first_end_date);
      const c = x(pair.second_start_date), d = x(pair.end_date);
      if (!valid(a,b,c,d) || d < 0 || a > plotW) continue;
      const lit = active === pair.signal_id || focus?.signalId === pair.signal_id;
      const tint = pair.kind === "bullish" ? pal.downRgba : pal.upRgba;
      const top = Math.min(chartHeight - 3, Math.max(maxY + 22, (legend?.bottom ?? maxY) + 10));
      for (const [start, end] of [[a,b], [c,d]]) {
        if (end < 0 || start > plotW) continue;
        ctx.fillStyle = tint(lit ? .2 : .07);
        ctx.strokeStyle = tint(lit ? .9 : .44);
        ctx.lineWidth = lit ? 1.6 : 1;
        ctx.fillRect(start, top, end-start, chartHeight-top-2);
        ctx.strokeRect(start, top, end-start, chartHeight-top-2);
      }
      const first = Math.max(0, (a+b)/2), last = Math.min(plotW, (c+d)/2);
      line(first, top, first, top-7, tint(.7));
      line(first, top-7, last, top-7, tint(.7));
      line(last, top-7, last, top, tint(.7));
      const draw = () => tag(`柱面积 -${pair.area_shrink_pct}%`, last + 40, maxY + 11, lit ? pal.gold : tint(.95), true);
      if (lit) captions.unshift(draw);
      else captions.push(draw);
    }
    // Paint labels after all bands and connectors so later pairs cannot cover them.
    for (const draw of captions) draw();
    ctx.restore();
  }
  return hits;
}
