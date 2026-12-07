import type { ApiUsOptionContractItem } from "@pgc-ai/api-contract";
import { computeDteFromExpiration, defaultExpirationDate, type EditableLabLeg } from "./usLabHelpers";
import { formatOccSymbol } from "./usOptionsHelpers";

export function createBlankLabLeg(
  underlying: string,
  baseSpot: number,
  activeExpiration: string
): EditableLabLeg {
  const step = baseSpot >= 200 ? 5 : 2;
  const strike = Math.max(1, Math.round(baseSpot / step) * step);
  const exp = activeExpiration || defaultExpirationDate();
  return {
    id: `leg-add-${Date.now().toString(36)}`,
    underlying,
    occ_symbol: formatOccSymbol(underlying, exp, "call", strike),
    option_type: "call",
    side: "BUY",
    strike,
    expiration: exp,
    contracts: 1,
    entry_price: 2.5,
    iv: 0.38,
    dte: computeDteFromExpiration(exp),
  };
}

export function createLabLegFromContract(
  found: ApiUsOptionContractItem,
  fallbackUnderlying: string
): EditableLabLeg {
  const entry = found.mid && found.mid > 0 ? found.mid : found.ask || found.last || 1.5;
  const ivRaw = found.iv ?? found.implied_volatility ?? 0.38;
  const iv = ivRaw > 5 ? ivRaw / 100 : ivRaw > 0 ? ivRaw : 0.38;
  const ul = found.underlying || fallbackUnderlying;
  return {
    id: `leg-chain-${Date.now().toString(36)}`,
    underlying: ul,
    occ_symbol: found.occ_symbol,
    option_type: found.option_type,
    side: "BUY",
    strike: found.strike,
    expiration: found.expiration,
    contracts: 1,
    entry_price: Number(entry.toFixed(2)),
    iv: Number(iv.toFixed(4)),
    dte: computeDteFromExpiration(found.expiration),
  };
}

export function patchEditableLabLeg(
  leg: EditableLabLeg,
  patch: Partial<EditableLabLeg>
): EditableLabLeg {
  const next = { ...leg, ...patch };
  next.occ_symbol = formatOccSymbol(next.underlying, next.expiration, next.option_type, next.strike);
  next.dte = computeDteFromExpiration(next.expiration);
  return next;
}
