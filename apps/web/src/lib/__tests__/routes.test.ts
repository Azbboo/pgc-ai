import { describe, expect, it } from "vitest";
import { buildLoginUrl, sanitizeNextUrl } from "../authRedirect";
import { pathToView, viewToPath } from "../routes";

describe("App Router workstation route mapping", () => {
  it("maps every WorkstationView bidirectionally to its App Router path", () => {
    expect(viewToPath("watch")).toBe("/");
    expect(viewToPath("screener")).toBe("/screener");
    expect(viewToPath("theme")).toBe("/theme");
    expect(viewToPath("echelon")).toBe("/echelon");
    expect(viewToPath("review")).toBe("/review");

    expect(pathToView("/")).toBe("watch");
    expect(pathToView("/screener")).toBe("screener");
    expect(pathToView("/screener/")).toBe("screener");
    expect(pathToView("/theme")).toBe("theme");
    expect(pathToView("/echelon")).toBe("echelon");
    expect(pathToView("/review")).toBe("review");
    expect(pathToView("/unknown")).toBe("watch");
  });

  it("builds login redirect URLs preserving true App Router path and symbol", () => {
    const url = buildLoginUrl({
      tab: "login",
      view: "screener",
      symbol: "600410.SH",
      reason: "请登录",
    });
    expect(url).toContain("/login?");
    const qs = new URLSearchParams(url.split("?")[1]);
    expect(qs.get("next")).toBe("/screener?symbol=600410.SH");
    expect(qs.get("reason")).toBe("请登录");
  });

  it("blocks open redirects and auth redirect loops in sanitizeNextUrl", () => {
    expect(sanitizeNextUrl("/screener?symbol=600410.SH")).toBe("/screener?symbol=600410.SH");
    expect(sanitizeNextUrl("https://evil.example/phish")).toBe("/");
    expect(sanitizeNextUrl("//evil.example")).toBe("/");
    expect(sanitizeNextUrl("/login?next=/")).toBe("/");
    expect(sanitizeNextUrl("/register")).toBe("/");
    expect(sanitizeNextUrl(null)).toBe("/");
  });
});
