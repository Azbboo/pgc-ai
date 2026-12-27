import { describe, expect, it } from "vitest";
import { pathToView, VIEW_TO_PATH } from "@/lib/routes";
import { marketDate } from "@/lib/marketDate";
import {
  CN_ACT_DESTINATIONS,
  CN_FLIGHT_ACTS,
  cnFlightPhase,
  historicalStamp,
  resolveCnAct,
  resolveCnDestination,
} from "../flightDeckModel";

const at = (time: string) => cnFlightPhase(new Date("2026-11-23T" + time + ":00+08:00"));

describe("北京时间交易日节拍", () => {
  it.each([
    ["08:29", "research", false, "盘前准备"],
    ["08:30", "auction", false, "盘前准备"],
    ["08:45", "auction", false, "盘前准备"],
    ["09:14", "auction", false, "盘前准备"],
    ["09:15", "auction", true, "集合竞价"],
    ["09:20", "auction", true, "集合竞价"],
    ["09:25", "auction", true, "集合竞价"],
    ["09:26", "watch", false, "盘前准备"],
    ["09:30", "watch", false, "早盘交易"],
    ["11:29", "watch", false, "早盘交易"],
    ["11:30", "watch", false, "午间休市"],
    ["12:59", "watch", false, "午间休市"],
    ["13:00", "watch", false, "午盘交易"],
    ["14:58", "watch", false, "午盘交易"],
    ["15:01", "watch", false, "盘后复盘"],
    ["15:02", "review", false, "盘后复盘"],
  ] as const)("%s 正确提示当前阶段", (time, liveAct, pulseAuction, phaseLabel) => {
    expect(at(time)).toMatchObject({ isTradingDay: true, liveAct, pulseAuction, phaseLabel });
  });

  it("从竞价到收盘进度连续，跨午夜归零", () => {
    expect(at("08:44").progressPct).toBe(0);
    expect(at("08:45").progressPct).toBe(0);
    expect(at("10:00").progressPct).toBe(20);
    expect(at("12:30").progressPct).toBe(60);
    expect(at("15:00").progressPct).toBe(100);
    expect(at("23:59").progressPct).toBe(100);
    expect(cnFlightPhase(new Date("2026-11-23T16:00:00Z"))).toMatchObject({
      liveAct: "research", progressPct: 0,
    });
    for (let minute = 0; minute < 1440; minute++) {
      const result = cnFlightPhase(new Date(Date.UTC(2026, 10, 23, -8, minute)));
      expect(result.progressPct).toBeGreaterThanOrEqual(0);
      expect(result.progressPct).toBeLessThanOrEqual(100);
    }
  });

  it.each(["2026-11-22", "2026-10-06", "2099-01-05", "bad"])("休市或无效日期 %s 不渲染进度", (day) => {
    expect(cnFlightPhase(new Date(day + "T09:20:00+08:00"))).toEqual({
      isTradingDay: false, progressPct: null, liveAct: "research", phaseLabel: "休市研究", pulseAuction: false,
    });
  });
});

describe("时间轨路由与 6 大核心工作台映射", () => {
  it("四幕与 6 大核心工作台精确对齐", () => {
    expect(CN_FLIGHT_ACTS.map((a) => [a.id, a.time, a.label, a.href])).toEqual([
      ["auction", "08:45", "早盘", "/trade?tab=plan"],
      ["watch", "09:30", "盘中", "/"],
      ["research", "策略", "选股与 AI", "/screener?mode=radar"],
      ["review", "15:00", "盘后", "/review"],
    ]);
    const views = Object.entries(VIEW_TO_PATH);
    expect(Object.fromEntries(views.map(([, path]) => [path, resolveCnAct(pathToView(path)).act]))).toEqual({
      "/": "watch",
      "/theme": "watch",
      "/screener": "research",
      "/agent": "research",
      "/review": "review",
      "/trade": "auction",
    });
    expect(resolveCnAct("trade", "tab=plan")).toEqual({ act: "auction" });
    expect(resolveCnAct("trade", "tab=plans")).toEqual({ act: "auction" });
    expect(resolveCnAct("trade", "tab=positions")).toEqual({ act: "review" });
    expect(resolveCnAct("trade", "tab=fills")).toEqual({ act: "review" });
    expect(resolveCnAct("screener", "?day=2026-11-23&mode=auction")).toEqual({ act: "auction" });
    expect(resolveCnAct("screener", "mode=radar")).toEqual({ act: "research" });
    expect(resolveCnAct("screener", "mode=evolution")).toEqual({ act: "research" });
    expect(resolveCnAct("agent", "tab=briefs")).toEqual({ act: "auction" });
    expect(resolveCnAct("agent", "tab=feed")).toEqual({ act: "research" });
    expect(resolveCnAct("agent", "tab=kol")).toEqual({ act: "research" });
    expect(resolveCnDestination("review", "review", "tab=hotmoney")).toBe("hotmoney");
    expect(resolveCnDestination("trade", "review", "tab=positions")).toBe("positions");
    expect(CN_ACT_DESTINATIONS.auction.map(([, , href]) => href)).toEqual([
      "/trade?tab=plan", "/screener?mode=auction", "/agent?tab=briefs",
    ]);
    expect(CN_ACT_DESTINATIONS.watch.map(([, , href]) => href)).toEqual([
      "/", "/?panel=overview", "/theme",
    ]);
    expect(CN_ACT_DESTINATIONS.research.map(([, , href]) => href)).toEqual([
      "/screener?mode=radar", "/screener?mode=evolution", "/agent?tab=picks",
    ]);
    expect(CN_ACT_DESTINATIONS.review.map(([, , href]) => href)).toEqual([
      "/review", "/review?tab=hotmoney", "/trade?tab=positions",
    ]);
  });

  it("链接、日历与总览均进入回溯态，缺失或无效的日期不会当作今日", () => {
    const input = { days: [{ iso: "2026-11-20" }, { iso: "2026-11-23" }], calendar: 0, overview: null, search: "" };
    const stamp = (patch: Partial<Parameters<typeof marketDate>[0]>) =>
      historicalStamp(marketDate({ ...input, view: "watch", ...patch }).day);
    expect(stamp({})).toBeNull();
    expect(stamp({ view: "review" })).toBe("11-20");
    expect(stamp({ overview: "2026-11-20" })).toBe("11-20");
    expect(stamp({ view: "theme", search: "day=2026-11-23" })).toBe("11-23");
    expect(stamp({ view: "theme", search: "panel=echelon" })).toBe("11-20");
    expect(stamp({ view: "theme", search: "day=2026-02-30" })).toBe("待核");
  });
});
