import type { UniversalKlineBar, UniversalKlineResponse } from "@/types/terminal";

/** Filter invalid/non-positive OHLC bars, deduplicate by ISO date, and sort strictly ascending. */
export function sanitizeAshareBars(bars: UniversalKlineBar[]): UniversalKlineBar[] {
  if (!Array.isArray(bars) || bars.length === 0) return [];
  const byIso = new Map<string, UniversalKlineBar>();
  for (const b of bars) {
    if (!b || !b.iso) continue;
    const iso = String(b.iso).slice(0, 10);
    if (iso.length !== 10) continue;
    if (
      !Number.isFinite(b.o) ||
      !Number.isFinite(b.h) ||
      !Number.isFinite(b.l) ||
      !Number.isFinite(b.c) ||
      b.o <= 0 ||
      b.h <= 0 ||
      b.l <= 0 ||
      b.c <= 0
    ) {
      continue;
    }
    byIso.set(iso, { ...b, iso });
  }
  return Array.from(byIso.values()).sort((a, b) => a.iso.localeCompare(b.iso));
}

/** Check whether the current wall clock falls inside CN A-share trading hours (09:15~15:05 CST Mon-Fri). */
export function isAshareIntradayWindow(now: Date = new Date()): boolean {
  try {
    const fmt = new Intl.DateTimeFormat("en-US", {
      timeZone: "Asia/Shanghai",
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
    const parts = Object.fromEntries(fmt.formatToParts(now).map((p) => [p.type, p.value]));
    if (parts.weekday === "Sat" || parts.weekday === "Sun") return false;
    const hh = Number(parts.hour);
    const mm = Number(parts.minute);
    if (!Number.isFinite(hh) || !Number.isFinite(mm)) return false;
    const total = hh * 60 + mm;
    return total >= 9 * 60 + 15 && total <= 15 * 60 + 5;
  } catch {
    return false;
  }
}

/** Extract HH:MM from an Eastern Time timestamp string such as "2026-12-07 09:35:00". */
export function extractEtClockHHMM(etTimeStr?: string | null): string {
  const raw = (etTimeStr || "").trim();
  if (!raw) return "";
  const m = raw.match(/\b(\d{2}:\d{2})/);
  return m ? m[1] : "";
}

export interface KlineStatusBadge {
  text: string;
  tone: "live" | "closed" | "warn" | "muted";
}

/** Format user-friendly Chinese status badge for K-line toolbar (zero tech/vendor jargon). */
export function formatKlineStatusBadge(
  kdata: UniversalKlineResponse | null,
  bgRefreshFailed = false
): KlineStatusBadge {
  if (!kdata || kdata.data_origin === "unavailable" || kdata.bars.length === 0) {
    return { text: "暂无行情", tone: "warn" };
  }
  if (bgRefreshFailed) {
    return { text: "更新失败", tone: "warn" };
  }
  const mmdd = (kdata.latest_trade_date || kdata.bars[kdata.bars.length - 1]?.iso || "").slice(5, 10);
  const hhmm = extractEtClockHHMM(kdata.fetched_at);
  if (kdata.data_origin === "cached") {
    return { text: mmdd ? `缓存快照 · ${mmdd}` : "缓存快照", tone: "warn" };
  }
  if (kdata.data_origin === "offline") {
    return { text: mmdd ? `离线行情 · ${mmdd}` : "离线行情", tone: "muted" };
  }
  if (kdata.is_closed_final) {
    return { text: mmdd ? `已收盘 · ${mmdd}` : "已收盘", tone: "closed" };
  }
  return { text: hhmm ? `盘中快照 · ${hhmm}` : "盘中快照", tone: "live" };
}
