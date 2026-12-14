import { it, expect } from "vitest";
import { labelThreshold, readTarget } from "../ruleInput";
import { allowsInterruption, localTime } from "@/components/alerts/memberAlerts";

it("优先计划只在同市场且未遮挡时打断", () => {
  const p = { market: "US", priority: 2, interrupt: true };
  expect(allowsInterruption(p, false, "US")).toBe(true);
  expect(allowsInterruption({ ...p, is_delayed: true }, false, "US")).toBe(false);
  expect(allowsInterruption(p, true, "US")).toBe(false);
  expect(allowsInterruption({ ...p, priority: 4 }, false, "US")).toBe(false);
  expect(allowsInterruption(p, false, "CN_A")).toBe(false);
  expect(allowsInterruption({ priority: 1, interrupt: true }, false, "US")).toBe(false);
  expect(localTime("2026-12-01T11:25:00-05:00")).toContain("00:25");
});
it("隐含波动率用百分数录入，校验合约标的及到期日", () => {
  const iv = (value: string, sym = "NVDA", day = "2026-12-18") =>
    readTarget("OPTION_IV_BELOW", "O:NVDA261218C00145000", value, sym, day);
  expect(iv("35.25")).toMatchObject({ threshold: 0.3525, issue: "" });
  expect(labelThreshold("OPTION_IV_ABOVE", iv("35.25").threshold)).toBe("35.25%");
  expect(iv("0.001").issue).toBeTruthy();
  expect(iv("35", "NVDA", "2026-12-19").issue).toBeTruthy();
  expect(iv("35", "MSFT").issue).toBeTruthy();
  expect(readTarget("STOCK_PRICE_ABOVE", "O:NVDA261218C00145000", "120", "SPY", "2026-12-19")).toMatchObject({
    threshold: 120,
    issue: "",
    code: "SPY",
  });
});
