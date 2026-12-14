import type { ApiUsOptionContractItem as Contract } from "@pgc-ai/api-contract";
import type { UsStrategyPresetId } from "./usLabHelpers";
import { formatOccSymbol } from "./usOptionsHelpers";

type Kind = "call" | "put";
type Proposal = {
  kind: Kind;
  side: "BUY" | "SELL";
  strike: number;
  quote: Contract | null;
};

/** Keep the shape of the preset on a sparse chain. Missing wings need explicit inputs. */
export function presetStrikes(
  preset: UsStrategyPresetId,
  symbol: string,
  spot: number,
  expiration: string,
  calls: Contract[],
  puts: Contract[]
): Proposal[] {
  const validSpot = Number.isFinite(spot) && spot > 0;
  const step = spot >= 300 ? 10 : spot >= 100 ? 5 : spot >= 10 ? 2 : 0.5;
  const atm = validSpot ? Math.max(0.5, Math.round(spot / step) * step) : 0;

  function matching(rows: Contract[], kind: Kind) {
    return rows.filter(
      (row) =>
        row.option_type === kind &&
        row.underlying === symbol &&
        row.expiration === expiration &&
        row.strike >= 0.5 &&
        !!row.occ_symbol &&
        row.occ_symbol.replace(/^O:/, "") === formatOccSymbol(symbol, expiration, kind, row.strike).slice(2)
    );
  }
  const available = { call: matching(calls, "call"), put: matching(puts, "put") };
  function pick(
    kind: Kind,
    side: Proposal["side"],
    target: number,
    keep: (strike: number) => boolean
  ): Proposal {
    let best: Contract | null = null;
    if (validSpot) {
      for (const row of available[kind]) {
        if (keep(row.strike) && (!best || Math.abs(row.strike - target) < Math.abs(best.strike - target))) {
          best = row;
        }
      }
    }
    const manual = validSpot && target >= 0.5 && keep(target) ? target : 0;
    return { kind, side, strike: best?.strike ?? manual, quote: best };
  }

  const any = () => true;
  if (preset === "STRADDLE") {
    const putStrikes = new Set(available.put.map((p) => p.strike));
    const both = available.call.some((c) => putStrikes.has(c.strike));
    const first = pick("call", "BUY", atm, both ? (s) => putStrikes.has(s) : any);
    const strike = first.quote?.strike ?? pick("put", "BUY", atm, any).strike;
    return [
      pick("call", "BUY", strike, (s) => s === strike),
      pick("put", "BUY", strike, (s) => s === strike),
    ];
  }
  if (preset === "VERTICAL_SPREAD") {
    const lower = pick("call", "BUY", atm, any);
    return [lower, pick("call", "SELL", lower.strike + 2 * step, (s) => s > lower.strike)];
  }
  if (preset === "STRANGLE" || preset === "IRON_CONDOR") {
    const side = preset === "STRANGLE" ? "BUY" : "SELL";
    const call = pick("call", side, atm + 2 * step, (s) => s > spot);
    const put = pick("put", side, Math.max(0.5, atm - 2 * step), (s) => s < spot);
    if (preset === "STRANGLE") return [call, put];
    return [
      pick("put", "BUY", Math.max(0.5, put.strike - 2 * step), (s) => s < put.strike),
      put,
      call,
      pick("call", "BUY", call.strike + 2 * step, (s) => s > call.strike),
    ];
  }
  return [pick("call", "BUY", atm, any)];
}
