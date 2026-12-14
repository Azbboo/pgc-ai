import type { ApiUsOptionChainResponse } from "@pgc-ai/api-contract";
import { buildPresetLegs, type EditableLabLeg, type UsStrategyPresetId } from "@/lib/usLabHelpers";
import { marketStatus } from "./usMarketState";
import { daysToExpiry, easternStamp } from "./usSession";

type Origin = {
  snapshot_id?: string;
  source_mode?: string;
  trade_date?: string;
  as_of?: string;
  delay_minutes?: number;
  is_delayed?: boolean;
};

/** Freeze the basis used to price this leg. A later poll can have the same price but a different origin. */
export function labReference(origin?: Origin | null): EditableLabLeg["reference"] {
  if (
    !origin?.snapshot_id?.trim() ||
    !["advanced_live", "starter_delayed", "historical", "snapshot"].includes(origin.source_mode || "")
  ) {
    return undefined;
  }
  const day = origin.trade_date || origin.as_of || "";
  const stamp = easternStamp(origin.as_of);
  const time = stamp || (daysToExpiry(day, day) === 0 ? day : "");
  if (!time || (!stamp && !["historical", "snapshot"].includes(origin.source_mode ?? ""))) return undefined;
  const status = marketStatus(origin);
  return { id: origin.snapshot_id, label: (status === "实时行情" ? "当时报价" : status) + " · 美东 " + time };
}

export function labPreset(
  preset: UsStrategyPresetId,
  symbol: string,
  spot: number,
  expiry: string,
  chain: ApiUsOptionChainResponse | null
) {
  const reference = labReference(chain);
  return buildPresetLegs(preset, symbol, spot, expiry, chain?.calls, chain?.puts).map((leg) =>
    !leg.assumed && reference ? { ...leg, reference } : { ...leg, assumed: true }
  );
}

export function legBasis(leg: EditableLabLeg) {
  return (!leg.assumed && leg.reference?.label) || "假设参数";
}
