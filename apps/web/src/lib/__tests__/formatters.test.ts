import { describe, expect, it } from "vitest";
import { buildLoginUrl, sanitizeNextUrl } from "../authRedirect";
import { computeLocalOdds, fmtPct, fmtPrice, fmtRR, safeDiv, safeNum } from "../formatters";

describe("formatters zero-NaN & financial safety", () => {
  it("guards against NaN, Infinity, undefined, and division by zero", () => {
    expect(safeNum(NaN, 1)).toBe(1);
    expect(safeNum(Infinity, 0)).toBe(0);
    expect(safeNum("12.34")).toBe(12.34);
    expect(safeDiv(10, 0, -1)).toBe(-1);
    expect(safeDiv(10, 1e-12, 0)).toBe(0);
    expect(fmtPrice(undefined)).toBe("--");
    expect(fmtPrice(12.345)).toBe("12.35");
    expect(fmtPct(5.2)).toBe("+5.20%");
    expect(fmtPct(-3.1)).toBe("-3.10%");
    expect(fmtRR(0)).toBe("0.0 : 1");
    expect(fmtRR(2.5)).toBe("2.50 : 1");
  });

  it("computes bounded odds and position sizing without NaN", () => {
    const res = computeLocalOdds(12.0, 11.5, 10.8, 13.8, 2.0);
    expect(res.lowRR).toBeGreaterThan(2);
    expect(res.suggestedPosPct).toBeGreaterThan(0);
    expect(res.suggestedPosPct).toBeLessThanOrEqual(35);

    const zeroRisk = computeLocalOdds(10, 10, 10, 12, 1.5);
    expect(Number.isFinite(zeroRisk.lowRR)).toBe(true);
    expect(zeroRisk.suggestedPosPct).toBe(0);
  });
});

describe("authRedirect open-redirect protection", () => {
  it("rejects protocol-relative, external, and auth-loop redirect URLs", () => {
    expect(sanitizeNextUrl("https://evil.example/phish")).toBe("/");
    expect(sanitizeNextUrl("//evil.example")).toBe("/");
    expect(sanitizeNextUrl("/login?next=/")).toBe("/");
    expect(sanitizeNextUrl("/register")).toBe("/");
    expect(sanitizeNextUrl("/?view=review&symbol=600410.SH")).toBe("/?view=review&symbol=600410.SH");
  });

  it("builds login URL preserving view and symbol", () => {
    const url = buildLoginUrl({ view: "screener", symbol: "600410.SH", reason: "请登录" });
    expect(url).toContain("/login?");
    expect(url).toContain("view%3Dscreener");
    expect(url).toContain("600410.SH");
  });
});
