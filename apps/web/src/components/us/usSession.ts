import type {
  ApiUsExpirationItem,
  ApiUsFlowEventItem,
  ApiUsOptionChainResponse,
  ApiUsOptionContractItem,
} from "@pgc-ai/api-contract";
import { isValidCalendarDate, normalizeOccUnderlying, parseOccSymbol } from "@/lib/usOptionsHelpers";
import { flowInputs } from "@/lib/usContractInputs";
import { usLedgerDate } from "./usReview";

const easternClock = new Intl.DateTimeFormat("en-GB", {
  timeZone: "America/New_York",
  hourCycle: "h23",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

export function usToday() {
  return usLedgerDate(new Date().toISOString());
}

/** Market timestamps must identify their zone. Never treat browser time as Eastern. */
export function easternStamp(raw?: string | null) {
  if (!raw || !/(?:Z|[+-]\d\d:?\d\d)$/i.test(raw)) return "";
  const instant = new Date(raw);
  if (!Number.isFinite(instant.getTime())) return "";
  return `${usLedgerDate(raw)} ${easternClock.format(instant)}`;
}

/** Count calendar days in New York, with no assumed intraday settlement cutoff. */
export function daysToExpiry(date: string, today: string) {
  if (!/^20\d\d-\d\d-\d\d$/.test(date)) return null;
  const [y, m, d] = date.split("-").map(Number);
  if (!isValidCalendarDate(y, m, d)) return null;
  const days = (Date.UTC(y, m - 1, d) - Date.parse(today)) / 86400000;
  return Number.isInteger(days) ? days : null;
}

export function expiryText(date: string, today: string) {
  const days = daysToExpiry(date, today);
  return days == null ? "日期无效" : days < 0 ? "已到期" : days === 0 ? "今日到期" : `剩 ${days} 天`;
}

export function availableDates(list: ApiUsExpirationItem[] | undefined, today: string) {
  return (list ?? []).flatMap((item) => {
    const days = daysToExpiry(item.expiration, today);
    if (days == null || days < 0) return [];
    return [{ ...item, dte: days, is_0dte: days === 0 }];
  });
}

type Identity = Pick<
  ApiUsOptionContractItem,
  "occ_symbol" | "underlying" | "option_type" | "strike" | "expiration"
>;
export function matchesContract(item: Identity, symbol: string, date: string) {
  const occ = parseOccSymbol(item.occ_symbol);
  return (
    !!occ &&
    item.underlying === symbol &&
    occ.underlying === normalizeOccUnderlying(symbol) &&
    item.expiration === date &&
    occ.expiration === date &&
    item.option_type === occ.optionType &&
    item.strike === occ.strike
  );
}

export function matchingChain(chain: ApiUsOptionChainResponse | undefined, symbol: string, date?: string) {
  if (
    !date ||
    !chain ||
    chain.source_mode === "unavailable" ||
    chain.underlying !== symbol ||
    chain.expiration !== date
  )
    return null;
  const valid = (row: ApiUsOptionContractItem) => matchesContract(row, symbol, date);
  const calls = chain.calls?.filter((row) => row.option_type === "call" && valid(row)) ?? [];
  const puts = chain.puts?.filter((row) => row.option_type === "put" && valid(row)) ?? [];
  return { ...chain, calls, puts, contracts: [...calls, ...puts] };
}

export function flowEvidence(event: ApiUsFlowEventItem) {
  if (event.observations === "unknown") return "来源待核";
  if (
    event.observations === "snapshot" ||
    event.aggressor === "SNAPSHOT_DELTA" ||
    event.flow_tag === "SNAPSHOT_SPIKE"
  )
    return "快照估算";
  if (["BUY_ASK", "SELL_BID", "MID"].includes(event.aggressor)) return "逐笔汇总";
  return "来源待核";
}

export function flowBlockedReason(event: ApiUsFlowEventItem, today: string) {
  const days = daysToExpiry(event.expiration, today);
  if (days == null) return "到期日无效";
  if (days < 0) return "已到期";
  if (flowEvidence(event) === "来源待核") return "来源待核";
  if (
    !matchesContract(
      { ...event, occ_symbol: event.occ_symbol || event.option_symbol },
      event.underlying,
      event.expiration
    )
  )
    return "合约待核";
  return flowInputs(event) ? null : "缺报价";
}
