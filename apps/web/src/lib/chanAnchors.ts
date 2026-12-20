import type { ChanChartAnchorItem, ChanMeta, ChanOverlayResponse } from "./chanApi";
import type { UniversalKlineBar } from "@/types/terminal";
import type { ChanFocusTarget } from "@/stores/chanOverlayStore";

type Key = Pick<ChanChartAnchorItem, "kind" | "start_date" | "end_date" | "signal_id">;

// A saved answer describes a historical price basis. Only the current series can
// supply coordinates, even when both requests say they asked for adjusted prices.
function currentAnchor(data: ChanOverlayResponse, key: Key): ChanChartAnchorItem | undefined {
  const { kind, start_date, end_date, signal_id } = key;
  const dated = (item: { start_date: string; end_date: string }) =>
    item.start_date === start_date && item.end_date === end_date;
  const direct = data.anchors?.find(a => a.kind === kind &&
    (kind === "signal" && signal_id ? a.signal_id === signal_id : dated(a)));
  if (direct) return direct;
  if (kind === "signal") {
    const signal = data.signals.find(s => signal_id ? s.signal_id === signal_id :
      s.anchor_date === start_date && start_date === end_date);
    if (signal) return { kind, start_date: signal.anchor_date, end_date: signal.anchor_date,
      signal_id: signal.signal_id, label_cn: signal.label_cn + " " + signal.anchor_date.slice(5),
      price_low: signal.price, price_high: signal.price };
  } else if (kind === "pivot") {
    const pivot = data.pivots.find(dated);
    if (pivot) return { ...key, price_low: pivot.zd, price_high: pivot.zg,
      label_cn: "中枢 " + pivot.zd.toFixed(2) + "–" + pivot.zg.toFixed(2) };
  } else {
    const stroke = data.strokes.find(dated);
    if (stroke) return { ...key, price_low: stroke.low, price_high: stroke.high,
      label_cn: (stroke.direction === "up" ? "上升笔" : "下降笔") + (stroke.is_confirmed ? "" : "延伸中") };
  }
}

export function chartLinks(data: ChanOverlayResponse, meta: ChanMeta, anchors?: ChanChartAnchorItem[]) {
  const changed = meta.symbol !== data.symbol || meta.period !== data.period || meta.adjustMode !== data.adjust_mode ||
    (meta.adjApplied != null && meta.adjApplied !== data.adj_applied);
  const resolved = anchors?.map(a => currentAnchor(data, a));
  if (changed || anchors?.some((a, i) => {
    const item = resolved?.[i];
    return !item || item.price_low !== a.price_low || item.price_high !== a.price_high ||
      item.start_date !== a.start_date || item.end_date !== a.end_date;
  })) return { links: data.anchors, changed: true };
  return { links: resolved?.length ? resolved.filter((a): a is ChanChartAnchorItem => !!a) : data.anchors, changed: false };
}

export function resolveChanFocus(data: ChanOverlayResponse, target?: ChanFocusTarget | null) {
  if (!target || target.symbol !== data.symbol || target.period !== data.period || target.adjust !== data.adjust_mode) return;
  const item = currentAnchor(data, { kind: target.kind, start_date: target.startDate,
    end_date: target.endDate, signal_id: target.signalId });
  if (!item || !(item.price_low > 0 && item.price_high >= item.price_low)) return;
  return { ...target, adjApplied: data.adj_applied, priceLow: item.price_low, priceHigh: item.price_high,
    startDate: item.start_date, endDate: item.end_date, labelCn: item.label_cn, signalId: item.signal_id };
}

type Candle = Pick<UniversalKlineBar, "iso" | "h" | "l" | "c">;

// The backend uses zlib.adler32 over the same sorted dates and integer cents.
export function visiblePriceDigest(bars: Candle[]) {
  let a = 1, b = 0;
  for (const { iso, h, l, c } of bars) {
    const line = `${iso}:${Math.round(h * 100)}:${Math.round(l * 100)}:${Math.round(c * 100)};`;
    for (let i = 0; i < line.length; i++) {
      a = (a + line.charCodeAt(i)) % 65521;
      b = (b + a) % 65521;
    }
  }
  return (b * 65536 + a).toString(16).padStart(8, "0");
}

export function matchesChanPrices(data: ChanOverlayResponse, bars: Candle[]) {
  const last = bars.at(-1);
  if (!last) return !data.latest_bar_close && !data.strokes.length && !data.signals.length;
  const near = (a: number, b: number) => Math.abs(a - b) <= .005 + Number.EPSILON * Math.max(a, b);
  const { latest_bar_high: high, latest_bar_low: low, latest_bar_close: close, visible_price_digest: digest } = data;
  // Older responses omit all four snapshot fields. Still verify every drawable coordinate.
  if (high !== undefined || low !== undefined || close !== undefined || digest !== undefined) {
    if (high == null || low == null || close == null || !near(high, last.h) ||
        !near(low, last.l) || !near(close, last.c) || (digest != null && digest !== visiblePriceDigest(bars))) return false;
  }
  const byDate = new Map(bars.map(b => [b.iso, b]));
  function endpoint(date: string, price: number) {
    const bar = byDate.get(date);
    return !bar || near(price, bar.h) || near(price, bar.l);
  }
  for (const s of data.strokes ?? []) {
    if (!endpoint(s.start_date, s.start_price) || !endpoint(s.end_date, s.end_price)) return false;
  }
  for (const s of data.signals ?? []) {
    const bar = byDate.get(s.anchor_date);
    if (bar && !(s.price >= bar.l - .005 && s.price <= bar.h + .005)) return false;
  }
  return true;
}
