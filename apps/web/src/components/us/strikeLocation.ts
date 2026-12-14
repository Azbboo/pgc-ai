import type { ApiUsGexStrikeItem } from "@pgc-ai/api-contract";
import { nearMoney, type ChainLayout } from "@/lib/usChainLayout";

export type StrikeLocation = {
  located: number | null;
  locate: (strike: number | null) => void;
};

export function profileRows(rows: ApiUsGexStrikeItem[], spot: number, height: number) {
  if (!(Number.isFinite(spot) && spot > 0)) return [];
  const count = Math.min(14, Math.max(1, Math.floor((height - 44) / 16)));
  return rows.filter(r => Number.isFinite(r.strike) && r.strike > 0)
    .sort((a, b) => Math.abs(a.strike - spot) - Math.abs(b.strike - spot) || a.strike - b.strike)
    .slice(0, count)
    .sort((a, b) => b.strike - a.strike);
}

// A pinned level is independent of a contract selection and saved display preferences.
// If outside the user's filter, reveal the entire intervening range, never a discontinuous ladder.
export function locateInChain<T extends { isAtm: boolean; strike: number }>(
  rows: T[], range: ChainLayout["usChainRange"], located: number | null,
) {
  const visible = nearMoney(rows, range);
  const extended = located != null && !visible.some(r => r.strike === located)
    && rows.some(r => r.strike === located);
  return { rows: extended ? rows : visible, extended };
}
