import { describe, expect, it } from "vitest";
import { buildLoginUrl, sanitizeNextUrl } from "../authRedirect";
import { isUsPath, isUsView, marketModeForView, pathToView, viewToPath } from "../routes";

describe("App Router workstation route mapping", () => {
  it("maps every WorkstationView bidirectionally to its App Router path", () => {
    expect(viewToPath("research")).toBe("/research");
    expect(viewToPath("trade")).toBe("/trade");
    expect(viewToPath("watch")).toBe("/");
    expect(viewToPath("screener")).toBe("/screener");
    expect(viewToPath("theme")).toBe("/theme");
    expect(viewToPath("echelon")).toBe("/echelon");
    expect(viewToPath("review")).toBe("/review");
    expect(viewToPath("atlas")).toBe("/atlas");
    expect(viewToPath("us_options")).toBe("/us/options");
    expect(viewToPath("us_flow")).toBe("/us/flow");
    expect(viewToPath("us_lab")).toBe("/us/lab");
    expect(viewToPath("us_stocks")).toBe("/us/stocks");
    expect(viewToPath("us_review")).toBe("/us/review");

    expect(pathToView("/")).toBe("watch");
    expect(pathToView("/screener")).toBe("screener");
    expect(pathToView("/screener/")).toBe("screener");
    expect(pathToView("/theme")).toBe("theme");
    expect(pathToView("/echelon")).toBe("echelon");
    expect(pathToView("/research")).toBe("research");
    expect(pathToView("/trade")).toBe("trade");
    expect(pathToView("/review")).toBe("review");
    expect(pathToView("/atlas")).toBe("atlas");
    expect(pathToView("/atlas/")).toBe("atlas");
    expect(pathToView("/us")).toBe("us_options");
    expect(pathToView("/us/options")).toBe("us_options");
    expect(pathToView("/us/options/")).toBe("us_options");
    expect(pathToView("/us/flow")).toBe("us_flow");
    expect(pathToView("/us/lab")).toBe("us_lab");
    expect(pathToView("/us/stocks")).toBe("us_stocks");
    expect(pathToView("/us/review")).toBe("us_review");
    expect(pathToView("/unknown")).toBe("watch");
  });

  it("derives market mode cleanly from US vs CN_A views and paths", () => {
    expect(isUsPath("/us/options")).toBe(true);
    expect(isUsPath("/us")).toBe(true);
    expect(isUsPath("/")).toBe(false);
    expect(isUsPath("/screener")).toBe(false);

    expect(isUsView("us_options")).toBe(true);
    expect(isUsView("us_lab")).toBe(true);
    expect(isUsView("watch")).toBe(false);

    expect(marketModeForView("us_flow")).toBe("US");
    expect(marketModeForView("review")).toBe("CN_A");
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
