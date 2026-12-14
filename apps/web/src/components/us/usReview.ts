import type { ApiUsPositionItem } from "@pgc-ai/api-contract";

const easternDay = new Intl.DateTimeFormat("en-CA", {
  timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit",
});

/** The ledger persists UTC timestamps without a zone suffix. */
export function usLedgerDate(raw?: string | null) {
  if (!raw) return "";
  const stamp = raw.trim().replace(" ", "T");
  const time = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(stamp) ? stamp : stamp + "Z");
  return Number.isFinite(time.getTime()) ? easternDay.format(time) : "";
}

export function summarizeUsLedger(positions: ApiUsPositionItem[]) {
  const closed = positions.filter((row) => row.status === "CLOSED");
  const measured = closed.flatMap((row) =>
    row.realized_pnl != null && Number.isFinite(row.realized_pnl) ? [row.realized_pnl] : []
  );
  const wins = measured.filter((n) => n > 0).length;
  return {
    held: positions.length - closed.length,
    closed: closed.length,
    measured: measured.length,
    wins,
    realized: measured.length ? measured.reduce((total, pnl) => total + pnl, 0) : undefined,
    winPct: measured.length ? 100 * wins / measured.length : undefined,
  };
}
