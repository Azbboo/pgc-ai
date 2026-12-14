import type { EditableLabLeg, UsStrategyPresetId } from "@/lib/usLabHelpers";

export interface LabPlace {
  underlying: string;
  strategyName: string;
  preset: UsStrategyPresetId;
  expiration: string;
  spotShiftPct: number;
  ivShiftPct: number;
  dteOffset: number;
  edited: EditableLabLeg[] | null;
}

/** Re-read the chain for presets. Keep edited legs for modeling only, never as refreshed quotes. */
export function returnToLab(saved: LabPlace | null, underlying: string, incoming: boolean): LabPlace | null {
  if (
    !saved ||
    incoming ||
    saved.underlying !== underlying ||
    saved.edited?.some((leg) => leg.underlying !== underlying)
  )
    return null;
  return { ...saved, edited: saved.edited?.map((leg) => ({ ...leg, assumed: true })) ?? null };
}
