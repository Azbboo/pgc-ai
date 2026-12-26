import type { UniversalKlineBar } from "@/types/terminal";

export type TdDirection = "up" | "down";

export interface TdPoint {
  index: number;
  time: string;
  dir: TdDirection;
  count: 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9;
  perfected: boolean;
}

function isPositiveFinite(v: number): boolean {
  return Number.isFinite(v) && v > 0;
}

/**
 * Strictly causal TD Sequential (1–9 Setup) counter.
 * Zero look-ahead: index `i` only inspects `bars[i]` and `bars[i - 4]` (plus `i - 3..i` for 9-perfection).
 */
export function computeTdSequential(bars: readonly UniversalKlineBar[]): TdPoint[] {
  if (!Array.isArray(bars) || bars.length < 5) return [];

  const points: TdPoint[] = [];
  let upCount = 0;
  let downCount = 0;

  for (let i = 4; i < bars.length; i++) {
    const cur = bars[i];
    const ref = bars[i - 4];
    if (!cur || !ref || !isPositiveFinite(cur.c) || !isPositiveFinite(ref.c)) {
      upCount = 0;
      downCount = 0;
      continue;
    }

    if (cur.c > ref.c) {
      upCount += 1;
      downCount = 0;
      const count = upCount as TdPoint["count"];
      let perfected = false;
      if (upCount === 9) {
        const b1 = bars[i - 1];
        const b2 = bars[i - 2];
        const b3 = bars[i - 3];
        if (
          b1 &&
          b2 &&
          b3 &&
          isPositiveFinite(cur.h) &&
          isPositiveFinite(b1.h) &&
          isPositiveFinite(b2.h) &&
          isPositiveFinite(b3.h)
        ) {
          perfected = Math.max(cur.h, b1.h) >= Math.max(b2.h, b3.h);
        }
        upCount = 0;
      }
      points.push({ index: i, time: cur.iso, dir: "up", count, perfected });
    } else if (cur.c < ref.c) {
      downCount += 1;
      upCount = 0;
      const count = downCount as TdPoint["count"];
      let perfected = false;
      if (downCount === 9) {
        const b1 = bars[i - 1];
        const b2 = bars[i - 2];
        const b3 = bars[i - 3];
        if (
          b1 &&
          b2 &&
          b3 &&
          isPositiveFinite(cur.l) &&
          isPositiveFinite(b1.l) &&
          isPositiveFinite(b2.l) &&
          isPositiveFinite(b3.l)
        ) {
          perfected = Math.min(cur.l, b1.l) <= Math.min(b2.l, b3.l);
        }
        downCount = 0;
      }
      points.push({ index: i, time: cur.iso, dir: "down", count, perfected });
    } else {
      upCount = 0;
      downCount = 0;
    }
  }

  return points;
}
