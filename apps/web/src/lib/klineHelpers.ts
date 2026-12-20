import { cnSession } from "./domesticSession";
import type {
  KlineAdjustMode,
  KlineRange,
  UniversalKlineBar,
  UniversalKlineResponse,
} from "@/types/terminal";

type Period = UniversalKlineResponse["period"];

export function chartQuoteKey(
  owner: string | null,
  symbol: string,
  period: Period,
  range: KlineRange,
  adjust: KlineAdjustMode
) {
  return ["chart-quote", owner, symbol, period, range, period === "intraday" ? "none" : adjust] as const;
}

export function periodWords(period?: Period) {
  const unit = period === "week" ? "周" : period === "month" ? "月" : "日";
  const longer = unit !== "日";
  return {
    unit,
    open: longer ? "本" + unit + "开" : "今开",
    previous: longer ? "上" + unit + "收" : "昨收",
    amount: (longer ? unit : "") + "成交额",
    change: longer ? unit : "",
  };
}

export function quoteChange(quote?: UniversalKlineResponse["quote"] | null) {
  if (!quote || !(quote.price > 0 && quote.prevClose > 0) || !Number.isFinite(quote.pctChg)) return null;
  return quote.pctChg;
}

export function observedAmount(point?: { turnoverKnown?: boolean; turnoverYi: number } | null) {
  if (!point || point.turnoverKnown === false || !Number.isFinite(point.turnoverYi) || point.turnoverYi < 0)
    return undefined;
  return point.turnoverYi;
}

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
      b.h < b.l ||
      b.l <= 0 ||
      b.c <= 0
    ) {
      continue;
    }
    byIso.set(iso, { ...b, iso });
  }
  return Array.from(byIso.values()).sort((a, b) => a.iso.localeCompare(b.iso));
}

/** Poll active sessions and allow five minutes for the final snapshot at each close. */
export function isAshareIntradayWindow(now: Date = new Date()): boolean {
  const { state, minute } = cnSession(now);
  return state === "trading" && ((minute >= 555 && minute <= 695) || (minute >= 780 && minute <= 905));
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

/** Keep candle bodies readable when the chart shares a row with both sidebars. */
export function initialBarWindow(count: number, width: number) {
  const capacity = Math.max(30, Math.min(160, Math.floor((width - 60) / 7.5)));
  const size = Math.min(capacity, Math.max(1, count));
  const gap = Math.max(2, Math.round(size * 0.055));
  return { from: Math.max(0, count - size) - 0.5, to: Math.max(1, count) - 0.5 + gap };
}
