import { describe, expect, it } from "vitest";
import { buildLoginUrl } from "../authRedirect";
import { aliasTarget, legacyBookmark, legacyIntelHref } from "../legacyRoute";

describe("old workspace bookmarks", () => {
  it("keeps the referenced stock and the designated page", () => {
    expect(aliasTarget("us", { symbol: "nvda", expiry: "2026-12-18" })).toBe(
      "/us/options?us=NVDA&expiry=2026-12-18"
    );
    expect(aliasTarget("us", { us: "SPY", symbol: "NVDA", expiry: "2026-02-29" })).toBe("/us/options?us=SPY");
    expect(aliasTarget("us", { symbol: "600410.SH", expiry: "2026-12-18" })).toBe("/us/options");
  });

  it("carries the original date and filters across a view redirect", () => {
    const source = new URLSearchParams("view=review&day=2026-12-04&tab=signals");
    expect(legacyBookmark(source)?.path).toBe("/review?day=2026-12-04&tab=signals");
    expect(source.get("view")).toBe("review");
    expect(legacyBookmark(new URLSearchParams("view=trade&tab=fills"))?.path).toBe("/trade?tab=fills");
    expect(legacyBookmark(new URLSearchParams("view=us_lab&symbol=NVDA"))?.path).toBe("/us/lab?us=NVDA");
    expect(legacyBookmark(new URLSearchParams("view=intel&symbol=600410.SH"))?.path).toBe(
      "/intel?symbol=600410.SH"
    );
    expect(legacyBookmark(new URLSearchParams("view=other"))).toBeNull();
  });

  it("preserves intel filters and redirects only legacy market modes", () => {
    expect(legacyBookmark(new URLSearchParams("view=intel&tab=kol&q=bank"))).toMatchObject({
      view: "intel", path: "/intel?tab=kol&q=bank",
    });
    for (const mode of ["feed", "kol"]) {
      expect(legacyIntelHref(new URLSearchParams({ mode }))).toBe("/intel?tab=" + mode);
    }
    expect(legacyIntelHref(new URLSearchParams("mode=feed&symbol=600410.sh&q=bank"))).toBe(
      "/intel?tab=feed&symbol=600410.SH&q=bank"
    );
    for (const mode of ["intel", "brief", "briefs", "advisor", "study", "library", "methods", "memory"]) {
      expect(legacyIntelHref(new URLSearchParams({ mode }))).toBeNull();
    }
  });

  it("uses the right parameter when returning from login", () => {
    const next = (url: string) => new URL(url, "https://example.org").searchParams.get("next");
    expect(next(buildLoginUrl({ view: "us_options", symbol: "SPY" }))).toBe("/us/options?us=SPY");
    expect(next(buildLoginUrl({ view: "us_stocks", symbol: "NVDA" }))).toBe("/us/stocks?us=NVDA");
    expect(next(buildLoginUrl({ view: "us_review", symbol: "SPY" }))).toBe("/us/review?symbol=SPY");
  });
});
