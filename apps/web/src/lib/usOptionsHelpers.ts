import type { ApiUsBarItem, ApiUsOptionContractItem } from "@pgc-ai/api-contract";
import type { UTCTimestamp } from "lightweight-charts";
import { safeNum } from "./formatters";

export type MoneynessKind = "ITM" | "ATM" | "OTM";

export function fmtUsd(val: unknown, digits = 2): string {
  const n = safeNum(val, NaN);
  if (!Number.isFinite(n)) return "--";
  return `$${n.toFixed(digits)}`;
}

export function fmtSignedUsd(val: unknown, digits = 2): string {
  const n = safeNum(val, NaN);
  if (!Number.isFinite(n)) return "--";
  const sign = n > 0 ? "+" : n < 0 ? "-" : "";
  return `${sign}$${Math.abs(n).toFixed(digits)}`;
}

const OCC_REGEX = /^(?:O:)?([A-Z.]{1,6})(\d{6})([CP])(\d{8})$/;
const OCC_TICKER_REGEX = /^[A-Z]{1,6}(?:\.[A-Z]{1,2})?$/;

export function isValidCalendarDate(year: number, month: number, day: number): boolean {
  if (!Number.isInteger(year) || !Number.isInteger(month) || !Number.isInteger(day)) {
    return false;
  }
  if (month < 1 || month > 12 || day < 1 || day > 31) return false;
  const dt = new Date(Date.UTC(year, month - 1, day));
  return dt.getUTCFullYear() === year && dt.getUTCMonth() === month - 1 && dt.getUTCDate() === day;
}

export function normalizeOccUnderlying(underlying: string): string {
  return underlying.trim().toUpperCase().replace(/-/g, ".");
}

export function isValidOccUnderlying(underlying: string): boolean {
  const ul = normalizeOccUnderlying(underlying);
  return ul.length >= 1 && ul.length <= 6 && OCC_TICKER_REGEX.test(ul);
}

export interface ParsedOccSymbol {
  underlying: string;
  expiration: string;
  optionType: "call" | "put";
  strike: number;
}

/**
 * Formats an OCC option contract code matching backend `_OCC_RE`:
 * `O:{UNDERLYING}{YYMMDD}{C|P}{STRIKE*1000 padded to 8}`.
 * Returns `""` if the underlying ticker or calendar date is invalid.
 */
export function formatOccSymbol(
  underlying: string,
  expiration: string,
  optionType: "call" | "put" | string,
  strike: number
): string {
  const ul = normalizeOccUnderlying(underlying);
  if (!isValidOccUnderlying(ul)) return "";
  const cleanExp = expiration.trim().slice(0, 10);
  const expMatch = cleanExp.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!expMatch) return "";
  const year = Number(expMatch[1]);
  const month = Number(expMatch[2]);
  const day = Number(expMatch[3]);
  if (!isValidCalendarDate(year, month, day)) return "";
  const yymmdd = `${expMatch[1].slice(2)}${expMatch[2]}${expMatch[3]}`;
  const cp = String(optionType).trim().toLowerCase().startsWith("p") ? "P" : "C";
  if (!["call", "put", "c", "p"].includes(String(optionType).trim().toLowerCase())) return "";
  const strikeInt = Math.round(strike * 1000);
  if (
    !Number.isFinite(strike) ||
    strikeInt < 1 ||
    strikeInt > 99999999 ||
    Math.abs(strikeInt / 1000 - strike) > 1e-9
  )
    return "";
  const strikePad = String(strikeInt).padStart(8, "0");
  return `O:${ul}${yymmdd}${cp}${strikePad}`;
}

/**
 * Parses an OCC symbol into `{ underlying, expiration, optionType, strike }`, or null if invalid.
 */
export function parseOccSymbol(occ: string): ParsedOccSymbol | null {
  const m = occ.trim().toUpperCase().match(OCC_REGEX);
  if (!m) return null;
  const [, underlying, yymmdd, cp, strikeStr] = m;
  const yy = Number(yymmdd.slice(0, 2));
  const mm = Number(yymmdd.slice(2, 4));
  const dd = Number(yymmdd.slice(4, 6));
  const year = 2000 + yy;
  if (!isValidCalendarDate(year, mm, dd)) return null;
  const expiration = `${year}-${String(mm).padStart(2, "0")}-${String(dd).padStart(2, "0")}`;
  const strike = Number(strikeStr) / 1000;
  if (!Number.isFinite(strike) || strike <= 0) return null;
  return {
    underlying,
    expiration,
    optionType: cp === "P" ? "put" : "call",
    strike,
  };
}

export function fmtIvPct(val: unknown): string {
  const n = safeNum(val, NaN);
  if (!Number.isFinite(n)) return "--";
  const pct = n > 0 && n <= 5 ? n * 100 : n;
  return `${pct.toFixed(1)}%`;
}

export function fmtGreek(val: unknown, digits = 3): string {
  const n = safeNum(val, NaN);
  if (!Number.isFinite(n)) return "--";
  return n.toFixed(digits);
}

export function fmtIntCount(val: unknown): string {
  const n = safeNum(val, NaN);
  if (!Number.isFinite(n)) return "--";
  const rounded = Math.round(n);
  if (Math.abs(rounded) >= 10000) return `${(rounded / 1000).toFixed(1)}k`;
  return String(rounded);
}

export function fmtGex(val: unknown): string {
  const n = safeNum(val, NaN);
  if (!Number.isFinite(n)) return "--";
  const abs = Math.abs(n);
  if (abs >= 1e9) return `${(n / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
  if (abs >= 1e3) return `${(n / 1e3).toFixed(1)}K`;
  return n.toFixed(0);
}

export function classifyMoneyness(strike: number, spot: number, optionType: "call" | "put"): MoneynessKind {
  const k = safeNum(strike, 0);
  const s = safeNum(spot, 0);
  if (k <= 0 || s <= 0) return "OTM";
  const relDiff = Math.abs(k - s) / s;
  if (relDiff <= 0.008) return "ATM";
  if (optionType === "call") return k < s ? "ITM" : "OTM";
  return k > s ? "ITM" : "OTM";
}

export interface PairedChainRow {
  strike: number;
  call: ApiUsOptionContractItem | null;
  put: ApiUsOptionContractItem | null;
  isAtm: boolean;
}

export function pairChainRows(
  calls: ApiUsOptionContractItem[],
  puts: ApiUsOptionContractItem[],
  spotPrice: number
): PairedChainRow[] {
  const strikeMap = new Map<
    number,
    { call: ApiUsOptionContractItem | null; put: ApiUsOptionContractItem | null }
  >();

  for (const c of calls) {
    if (!Number.isFinite(c.strike) || c.strike <= 0) continue;
    const prev = strikeMap.get(c.strike) ?? { call: null, put: null };
    prev.call = c;
    strikeMap.set(c.strike, prev);
  }
  for (const p of puts) {
    if (!Number.isFinite(p.strike) || p.strike <= 0) continue;
    const prev = strikeMap.get(p.strike) ?? { call: null, put: null };
    prev.put = p;
    strikeMap.set(p.strike, prev);
  }

  const strikes = Array.from(strikeMap.keys()).sort((a, b) => a - b);
  if (strikes.length === 0) return [];

  const spot = safeNum(spotPrice, 0);
  let atmStrike = strikes[0];
  if (spot > 0) {
    let minDiff = Infinity;
    for (const s of strikes) {
      const d = Math.abs(s - spot);
      if (d < minDiff) {
        minDiff = d;
        atmStrike = s;
      }
    }
  }

  return strikes.map((strike) => {
    const pair = strikeMap.get(strike)!;
    return {
      strike,
      call: pair.call,
      put: pair.put,
      isAtm: spot > 0 && strike === atmStrike,
    };
  });
}

export interface NormalizedChartBar {
  time: string | UTCTimestamp;
  sortKey: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

const NY_WALL_CLOCK_FORMATTER = new Intl.DateTimeFormat("en-CA", {
  timeZone: "America/New_York",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});

function toNyWallClockUtcMs(utcMs: number): number {
  const parts = NY_WALL_CLOCK_FORMATTER.formatToParts(new Date(utcMs));
  const map: Record<string, string> = {};
  for (const p of parts) {
    map[p.type] = p.value;
  }
  const y = Number(map.year);
  const m = Number(map.month);
  const d = Number(map.day);
  const hh = Number(map.hour === "24" ? "0" : map.hour);
  const mm = Number(map.minute);
  const ss = Number(map.second);
  if (![y, m, d, hh, mm, ss].every((n) => Number.isFinite(n))) {
    return utcMs;
  }
  return Date.UTC(y, m - 1, d, hh, mm, ss);
}

function parseUsTimestampMs(rawTs: string, period: "day" | "intraday" | "week" = "day"): number {
  if (/^\d{4}-\d{2}-\d{2}$/.test(rawTs)) {
    const ms = Date.parse(`${rawTs}T00:00:00Z`);
    if (!Number.isFinite(ms)) return NaN;
    return new Date(ms).toISOString().slice(0, 10) === rawTs ? ms : NaN;
  }
  const iso = rawTs.includes("T") ? rawTs : rawTs.replace(" ", "T");
  if (/([zZ]|[+-]\d{2}:?\d{2})$/.test(iso)) {
    const parsed = Date.parse(iso);
    if (!Number.isFinite(parsed)) return NaN;
    return period === "intraday" ? toNyWallClockUtcMs(parsed) : parsed;
  }
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(iso)) {
    return Date.parse(`${iso}:00Z`);
  }
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$/.test(iso)) {
    return Date.parse(`${iso}Z`);
  }
  return Date.parse(iso);
}

/**
 * Converts UsBarItem[] timestamps into valid lightweight-charts Time values:
 * - "YYYY-MM-DD" (or non-intraday bars) normalize to business-day strings
 * - Intraday timestamps convert to Unix epoch seconds (UTCTimestamp)
 * Filters invalid/non-positive OHLC, deduplicates, and sorts strictly ascending using ms sortKey.
 */
export function normalizeUsBarsForChart(
  bars: ApiUsBarItem[],
  period: "day" | "intraday" | "week"
): NormalizedChartBar[] {
  const dedup = new Map<string, NormalizedChartBar>();

  for (const b of bars) {
    const open = safeNum(b.open, NaN);
    const high = safeNum(b.high, NaN);
    const low = safeNum(b.low, NaN);
    const close = safeNum(b.close, NaN);
    if (
      !Number.isFinite(open) ||
      !Number.isFinite(high) ||
      !Number.isFinite(low) ||
      !Number.isFinite(close) ||
      open <= 0 ||
      high <= 0 ||
      low <= 0 ||
      close <= 0 ||
      low > Math.min(open, close) ||
      high < Math.max(open, close)
    ) {
      continue;
    }

    const rawTs = (b.timestamp || "").trim();
    if (!rawTs) continue;

    const ms = parseUsTimestampMs(rawTs, period);
    if (!Number.isFinite(ms)) continue;

    if (period !== "intraday") {
      const dayStr = /^\d{4}-\d{2}-\d{2}$/.test(rawTs) ? rawTs : new Date(ms).toISOString().slice(0, 10);
      const dayMs = Date.parse(`${dayStr}T00:00:00Z`);
      if (!Number.isFinite(dayMs)) continue;
      dedup.set(dayStr, {
        time: dayStr,
        sortKey: dayMs,
        open,
        high,
        low,
        close,
        volume: Math.max(0, safeNum(b.volume, 0)),
      });
      continue;
    }

    const sec = Math.floor(ms / 1000) as UTCTimestamp;
    dedup.set(String(sec), {
      time: sec,
      sortKey: ms,
      open,
      high,
      low,
      close,
      volume: Math.max(0, safeNum(b.volume, 0)),
    });
  }

  return Array.from(dedup.values()).sort((a, b) => a.sortKey - b.sortKey);
}
