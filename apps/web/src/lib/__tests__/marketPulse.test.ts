import { describe, expect, it } from "vitest";
import type { RollingDayPulse } from "@/types/core";
import { pulseValue } from "../marketPulse";

describe("market observations", () => {
  it("preserves an observed zero, omits missing data, and reads older complete records", () => {
    const record = { shPct: 0, cyPct: 0, kcPct: Number.NaN, missingFields: ["cyPct"] } as RollingDayPulse;
    expect(pulseValue(record, "shPct")).toBe(0);
    expect(pulseValue(record, "cyPct")).toBeUndefined();
    expect(pulseValue(record, "kcPct")).toBeUndefined();
    expect(pulseValue(undefined, "zt")).toBeUndefined();
    expect(pulseValue({ ...record, missingFields: undefined, shClose: 3633 }, "shClose")).toEqual(3633);
  });
});
