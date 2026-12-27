import { describe, expect, it } from "vitest";
import { buildLoginUrl } from "../authRedirect";
import {
  buildLegacyRedirectUrl,
  legacyAgentRedirectUrl,
  legacyBookmark,
  legacyReviewRedirectUrl,
} from "../legacyRoute";

describe("old workspace bookmarks & legacy redirects", () => {
  it("carries the original date and filters across a view redirect", () => {
    const source = new URLSearchParams("view=review&day=2026-12-04&tab=signals");
    expect(legacyBookmark(source)?.path).toBe("/review?day=2026-12-04&tab=signals");
    expect(source.get("view")).toBe("review");
    expect(legacyBookmark(new URLSearchParams("view=trade&tab=fills"))?.path).toBe("/trade?tab=fills");
    expect(legacyBookmark(new URLSearchParams("view=us_lab&symbol=NVDA"))).toBeNull();
    expect(legacyBookmark(new URLSearchParams("view=intel&symbol=600410.SH"))).toMatchObject({
      view: "agent",
      path: "/agent?tab=feed&symbol=600410.SH",
    });
    expect(legacyBookmark(new URLSearchParams("view=intel&tab=kol&q=bank"))).toMatchObject({
      view: "agent",
      path: "/agent?tab=kol&q=bank",
    });
    expect(legacyBookmark(new URLSearchParams("view=plan&symbol=600519.SH"))).toMatchObject({
      view: "trade",
      path: "/trade?tab=plan&symbol=600519.SH",
    });
    expect(legacyBookmark(new URLSearchParams("view=other"))).toBeNull();
  });

  it("builds exact 307 redirect targets for all 6 retired A-share routes", () => {
    expect(buildLegacyRedirectUrl("plan", { day: "2026-12-04", symbol: "600519.SH" })).toBe(
      "/trade?tab=plan&day=2026-12-04&symbol=600519.SH"
    );
    expect(buildLegacyRedirectUrl("echelon", { tab: "safety" })).toBe("/theme?panel=echelon&tab=safety");
    expect(buildLegacyRedirectUrl("atlas", { track: "humanoid_robot", part: "motor" })).toBe(
      "/theme?panel=atlas&track=humanoid_robot&part=motor"
    );
    expect(buildLegacyRedirectUrl("intel", { tab: "kol", q: "芯片", symbol: "600410.sh" })).toBe(
      "/agent?tab=kol&symbol=600410.SH&q=%E8%8A%AF%E7%89%87"
    );
    expect(buildLegacyRedirectUrl("intel", {})).toBe("/agent?tab=feed");
    expect(buildLegacyRedirectUrl("research", { symbol: "600519.sh" })).toBe("/?symbol=600519.SH");
    expect(buildLegacyRedirectUrl("research", {})).toBe("/");
    expect(buildLegacyRedirectUrl("replay", { symbol: "600519.SH" })).toBe("/?symbol=600519.SH");
    expect(buildLegacyRedirectUrl("replay", { focus: "300502.SZ" })).toBe("/?symbol=300502.SZ");
    expect(buildLegacyRedirectUrl("replay", {})).toBe("/");
  });

  it("redirects retired /agent modes and /review tabs cleanly", () => {
    for (const mode of ["study", "library", "methods", "memory"]) {
      expect(legacyAgentRedirectUrl({ mode })).toBe("/agent");
    }
    expect(legacyAgentRedirectUrl({ mode: "feed", symbol: "600410.sh", q: "bank" })).toBe(
      "/agent?tab=feed&symbol=600410.SH&q=bank"
    );
    expect(legacyAgentRedirectUrl({ mode: "kol" })).toBe("/agent?tab=kol");
    expect(legacyAgentRedirectUrl({ mode: "brief" })).toBe("/agent?tab=briefs");
    expect(legacyAgentRedirectUrl({ mode: "advisor" })).toBeNull();

    expect(legacyReviewRedirectUrl({ tab: "ledger" })).toBe("/trade");
    expect(legacyReviewRedirectUrl({ tab: "clips" })).toBe("/review");
    expect(legacyReviewRedirectUrl({ tab: "overview" })).toBeNull();
  });

  it("uses the right parameter when returning from login", () => {
    const next = (url: string) => new URL(url, "https://example.org").searchParams.get("next");
    expect(next(buildLoginUrl({ view: "review", symbol: "600410.SH" }))).toBe("/review?symbol=600410.SH");
    expect(next(buildLoginUrl({ view: "watch", symbol: "600519.SH" }))).toBe("/?symbol=600519.SH");
  });
});
