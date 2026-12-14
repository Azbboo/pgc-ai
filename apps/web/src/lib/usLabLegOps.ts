import { contractInputs } from "./usContractInputs";
import type { ApiUsOptionContractItem } from "@pgc-ai/api-contract";
import { computeDteFromExpiration, type EditableLabLeg } from "./usLabHelpers";
import { formatOccSymbol } from "./usOptionsHelpers";

export function createBlankLabLeg(
  underlying: string,
  baseSpot: number,
  activeExpiration: string
): EditableLabLeg {
  const step = baseSpot >= 200 ? 5 : 2;
  const strike = baseSpot > 0 ? Math.max(1, Math.round(baseSpot / step) * step) : 0;
  const exp = activeExpiration;
  return {
    id: `leg-add-${Date.now().toString(36)}`,
    underlying,
    occ_symbol: formatOccSymbol(underlying, exp, "call", strike),
    option_type: "call",
    side: "BUY",
    strike,
    expiration: exp,
    contracts: 1,
    assumed: true,
    entry_price: 0,
    iv: 0,
    dte: computeDteFromExpiration(exp),
  };
}

export function createLabLegFromContract(
  found: ApiUsOptionContractItem,
  fallbackUnderlying: string
): EditableLabLeg | null {
  const inputs = contractInputs(found);
  if (!inputs) return null;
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
    ...inputs,
    dte: computeDteFromExpiration(found.expiration),
  };
}

export function patchEditableLabLeg(
  leg: EditableLabLeg,
  patch: Partial<EditableLabLeg>
): EditableLabLeg {
  const next = { ...leg, ...patch };
  const changed = next.option_type !== leg.option_type || next.strike !== leg.strike || next.expiration !== leg.expiration;
  if (changed && !leg.assumed) {
    // A quoted premium and IV belong only to the original contract.
    next.entry_price = 0;
    next.iv = 0;
  }
  if (changed || patch.entry_price != null || patch.iv != null) {
    next.assumed = true;
    next.reference = undefined;
  }
  next.occ_symbol = formatOccSymbol(next.underlying, next.expiration, next.option_type, next.strike);
  next.dte = computeDteFromExpiration(next.expiration);
  return next;
}
