import type { EmotionStageKey, PositionSlot, RecentStockEntry, RollingDayPulse } from "@/types/terminal";

export const EMPTY_SLOTS: PositionSlot[] = Array.from({ length: 5 }, (_, idx) => ({
  slot_idx: idx,
  symbol: "",
  name: "",
  theme: "",
  trig: 0,
  stop: 0,
  target: 0,
  planned_pct: 0,
  note: "",
  status: "EMPTY",
  track_signal: "EMPTY",
}));

export const DEFAULT_QUAD_SYMBOLS = ["600410.SH", "300502.SZ", "688256.SH", "002261.SZ"];

export function deriveMoodFromDay(day?: RollingDayPulse): EmotionStageKey {
  if (!day) return "start";
  if (day.temp >= 78) return "climax";
  if (day.temp >= 64) return "ferment";
  if (day.temp >= 50) return "start";
  if (day.temp >= 38) return "diverge";
  if (day.temp >= 24) return "ebb";
  return "ice";
}

export function upsertRecent(
  prev: RecentStockEntry[],
  symbol: string,
  name?: string
): RecentStockEntry[] {
  const clean = symbol.trim().toUpperCase();
  if (!clean) return prev;
  const existing = prev.find((x) => x.symbol === clean);
  const resolvedName = name || existing?.name;
  const filtered = prev.filter((x) => x.symbol !== clean);
  return [{ symbol: clean, name: resolvedName }, ...filtered].slice(0, 8);
}
