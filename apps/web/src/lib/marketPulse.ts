import type { RollingDayPulse } from "@/types/core";

type Field = { [K in keyof RollingDayPulse]-?: RollingDayPulse[K] extends number ? K : never }[keyof RollingDayPulse];

/** A missing observation has a numeric placeholder for older clients. A genuine zero is valid. */
export function pulseValue(day: RollingDayPulse | undefined, field: Field) {
  if (!day || day.missingFields?.includes(field) || !Number.isFinite(day[field])) return undefined;
  return day[field];
}
