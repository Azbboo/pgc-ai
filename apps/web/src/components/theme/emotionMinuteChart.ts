import type { EmotionMinutePoint } from "@/lib/liveEnrichmentApi";

export const TRADING_SLOTS_TOTAL = 240;

/** Map A-share trading clock (`09:30–11:30`, `13:00–15:00`) to a continuous 0..240 minute slot. */
export function parseTradingMinuteSlot(rawTime: string): number | null {
  const m = String(rawTime || "").trim().match(/^(\d{2}):(\d{2})(?::(\d{2}))?$/);
  if (!m) return null;
  const hh = Number(m[1]);
  const mm = Number(m[2]);
  const ss = Number(m[3] ?? "0");
  if (!Number.isInteger(hh) || !Number.isInteger(mm) || !Number.isInteger(ss)) return null;
  if (hh < 0 || hh > 23 || mm < 0 || mm > 59 || ss < 0 || ss > 59) return null;
  const mins = hh * 60 + mm;
  const amStart = 9 * 60 + 30;
  const amEnd = 11 * 60 + 30;
  const pmStart = 13 * 60;
  const pmEnd = 15 * 60;
  if (mins >= amStart && mins <= amEnd) {
    if (mins === amEnd && ss > 0) return null;
    return mins - amStart;
  }
  if (mins >= pmStart && mins <= pmEnd) {
    if (mins === pmEnd && ss > 0) return null;
    return 120 + (mins - pmStart);
  }
  return null;
}

export interface SegmentedSeries {
  paths: string[];
  dots: Array<{ x: number; y: number }>;
}

/**
 * Build minute-aligned SVG segments that break across missing trading minutes or null values.
 * Single/isolated observations emit dots ONLY and never draw synthetic full-width lines.
 */
export function buildTradingMinuteSeries(
  points: EmotionMinutePoint[],
  getValue: (p: EmotionMinutePoint) => number | null | undefined,
  minVal: number,
  maxVal: number,
  width: number,
  height: number,
  padX: number,
  padY: number
): SegmentedSeries {
  const span = Math.max(1e-6, maxVal - minVal);
  const innerW = width - padX * 2;
  const innerH = height - padY * 2;

  const segments: Array<Array<{ x: number; y: number }>> = [];
  let current: Array<{ x: number; y: number }> = [];
  let prevSlot: number | null = null;

  for (const pt of points) {
    const slot = parseTradingMinuteSlot(pt.time);
    const val = getValue(pt);
    if (slot === null || typeof val !== "number" || !Number.isFinite(val)) {
      if (current.length > 0) {
        segments.push(current);
        current = [];
      }
      prevSlot = null;
      continue;
    }
    const x = padX + (slot / TRADING_SLOTS_TOTAL) * innerW;
    const clamped = Math.min(maxVal, Math.max(minVal, val));
    const y = padY + innerH * (1 - (clamped - minVal) / span);
    if (prevSlot !== null && slot - prevSlot > 1) {
      if (current.length > 0) {
        segments.push(current);
        current = [];
      }
    }
    current.push({ x, y });
    prevSlot = slot;
  }
  if (current.length > 0) segments.push(current);

  const paths: string[] = [];
  const dots: Array<{ x: number; y: number }> = [];
  for (const seg of segments) {
    if (seg.length === 1) {
      dots.push(seg[0]);
    } else if (seg.length >= 2) {
      const d = seg
        .map((pt, i) => `${i === 0 ? "M" : "L"}${pt.x.toFixed(1)},${pt.y.toFixed(1)}`)
        .join(" ");
      paths.push(d);
    }
  }
  return { paths, dots };
}
