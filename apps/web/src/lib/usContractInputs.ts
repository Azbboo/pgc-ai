import type { ApiUsFlowEventItem, ApiUsOptionContractItem } from "@pgc-ai/api-contract";

type PriceFields = Partial<Pick<ApiUsOptionContractItem, "mid" | "ask" | "last" | "iv" | "implied_volatility">>;

function positive(value: number | null | undefined): value is number {
  return value != null && Number.isFinite(value) && value > 0;
}

/** Use only published inputs. Invalid values cannot silently turn into a priced leg. */
export function contractInputs(contract: PriceFields) {
  const premium = [contract.mid, contract.ask, contract.last].find(positive);
  const raw = [contract.iv, contract.implied_volatility].find(positive);
  const iv = raw && raw > 5 ? raw / 100 : raw;
  if (!premium || premium < 0.005 || !iv || iv < 0.01 || iv > 5) return null;
  return { entry_price: Number(premium.toFixed(2)), iv: Number(iv.toFixed(4)) };
}

export function flowInputs(event: ApiUsFlowEventItem) {
  // An unrelated bid or ask cannot stand in for the event's documented reference price.
  return contractInputs({ mid: event.last_price, iv: event.iv });
}
