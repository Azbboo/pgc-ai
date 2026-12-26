import { describe, expect, it } from "vitest";
import { buildLoginUrl } from "../authRedirect";
import { legacyBookmark, legacyIntelHref } from "../legacyRoute";

describe("old workspace bookmarks", () => {
  it("carries the original date and filters across a view redirect", () => {
    const source = new URLSearchParams("view=review&day=2026-12-04&tab=signals");
    expect(legacyBookmark(source)?.path).toBe("/review?day=2026-12-04&tab=signals");
    expect(source.get("view")).toBe("review");
    expect(legacyBookmark(new URLSearchParams("view=trade&tab=fills"))?.path).toBe("/trade?tab=fills");
    expect(legacyBookmark(new URLSearchParams("view=us_lab&symbol=NVDA"))).toBeNull();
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
    expect(next(buildLoginUrl({ view: "review", symbol: "600410.SH" }))).toBe("/review?symbol=600410.SH");
    expect(next(buildLoginUrl({ view: "watch", symbol: "600519.SH" }))).toBe("/?symbol=600519.SH");
  });
});
