import { describe, expect, it } from "vitest";
import { swipeStep } from "../useSymbolSwipe";

describe("报价区横滑切股", () => {
  it("requires a deliberate single horizontal movement", () => {
    expect(swipeStep(-80, 20, 360)).toBe(1);
    expect(swipeStep(60, -10, 420)).toBe(-1);
    for (const [dx, dy, elapsed] of [[28, 3, 90], [55, 55, 90], [2, 180, 211], [100, 3, 1360]]) {
      expect(swipeStep(dx, dy, elapsed)).toBe(0);
    }
  });
});
