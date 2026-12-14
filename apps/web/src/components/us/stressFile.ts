import type { ApiStressRequest } from "@pgc-ai/api-contract";
import { validateComparison } from "./stressPlan";

export const stressStamp = "PGC Stress v1\n";

function invalid(): never {
  throw new Error("请核对复算文件");
}
function row(v: unknown, keys: string) {
  if (!v || typeof v !== "object" || Array.isArray(v)) return invalid();
  const allowed = keys.split(" ");
  if (Object.keys(v).some((k) => !allowed.includes(k))) return invalid();
  return v as Record<string, unknown>;
}
function number(x: unknown) {
  if (typeof x !== "number" || !Number.isFinite(x)) return invalid();
  return x;
}
function label(x: unknown, max: number) {
  if (typeof x !== "string" || x.length > max || !x.trim()) return invalid();
  return x.trim();
}

/** Never treat a local file as proof of a live quote. Only model inputs can leave the browser. */
export function readStressFile(text: string): ApiStressRequest {
  if (!text.startsWith(stressStamp) || text.length > 96000) return invalid();
  const src = row(
    JSON.parse(text.slice(stressStamp.length)),
    "version underlying valuation_date spot snapshot_id source_label fee_per_contract slippage_per_share rate_pct candidates shocks"
  );
  if (src.version !== "v1" || !Array.isArray(src.candidates) || !Array.isArray(src.shocks)) return invalid();
  const underlying = label(src.underlying, 6);
  if (!/^[A-Z.]{1,6}$/.test(underlying)) return invalid();
  const request: ApiStressRequest = {
    version: "v1",
    underlying,
    valuation_date: label(src.valuation_date, 10),
    spot: number(src.spot),
    snapshot_id: "",
    source_label: "文件复算 · 输入假设",
    fee_per_contract: number(src.fee_per_contract),
    slippage_per_share: number(src.slippage_per_share),
    rate_pct: number(src.rate_pct),
    candidates: src.candidates.map((raw) => {
      const c = row(raw, "name legs");
      if (!Array.isArray(c.legs)) return invalid();
      return {
        name: label(c.name, 80),
        legs: c.legs.map((rawLeg) => {
          const l = row(rawLeg, "occ_symbol side contracts entry_price iv basis");
          if (l.side !== "BUY" && l.side !== "SELL") return invalid();
          return {
            occ_symbol: label(l.occ_symbol, 32),
            side: l.side,
            contracts: number(l.contracts),
            entry_price: number(l.entry_price),
            iv: number(l.iv),
            basis: "assumed" as const,
          };
        }),
      };
    }),
    shocks: src.shocks.map((raw) => {
      const c = row(raw, "name move_pct iv_points days");
      return {
        name: label(c.name, 32),
        move_pct: number(c.move_pct),
        iv_points: number(c.iv_points),
        days: number(c.days),
      };
    }),
  };
  if (validateComparison(request)) return invalid();
  return request;
}
