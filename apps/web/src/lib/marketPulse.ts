import { deriveMoodFromDay } from "@/stores/slices/helpers";
import type { RollingDayPulse } from "@/types/core";

type Field = { [K in keyof RollingDayPulse]-?: RollingDayPulse[K] extends number ? K : never }[keyof RollingDayPulse];

/** A missing observation has a numeric placeholder for older clients. A genuine zero is valid. */
export function pulseValue(day: RollingDayPulse | undefined, field: Field) {
  if (!day || day.missingFields?.includes(field) || !Number.isFinite(day[field])) return undefined;
  return day[field];
}

const moodLabels = {
  climax: "高潮", ferment: "发酵", start: "启动", diverge: "分歧", ebb: "退潮", ice: "冰点", unknown: "待确认",
};

export function shortRegime(regime: string, day: RollingDayPulse) {
  if (regime && regime.length <= 4) return regime;
  // A published stage takes precedence over a temperature-based estimate.
  const headline = regime.split("·", 1)[0].trim();
  const stage = Object.values(moodLabels).find((label) => headline.includes(label));
  if (stage) return stage;
  return pulseValue(day, "temp") == null ? headline.slice(0, 4) || moodLabels.unknown : moodLabels[deriveMoodFromDay(day)];
}
