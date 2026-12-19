import { describe, expect, it } from "vitest";
import { pathToView, VIEW_TO_PATH, isUsView } from "@/lib/routes";
import { marketDate } from "@/lib/marketDate";
import {
  CN_FLIGHT_ACTS, US_FLIGHT_ACTS, TOOLBOX_GROUPS, cnFlightPhase, historicalStamp, resolveCnAct, toolHref,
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

describe("时间轨路由", () => {
  it("四幕链接与原有地址均可直接进入", () => {
    expect(CN_FLIGHT_ACTS.map((a) => [a.id, a.time, a.href])).toEqual([
      ["auction", "08:45", "/screener?mode=auction"], ["watch", "09:30", "/"],
      ["research", "策略", "/screener"], ["review", "15:00", "/review"],
    ]);
    const views = Object.entries(VIEW_TO_PATH).filter(([, path]) => !isUsView(pathToView(path)));
    expect(Object.fromEntries(views.map(([, path]) => [path, resolveCnAct(pathToView(path)).act]))).toEqual({
      "/": "watch", "/theme": "watch", "/echelon": "watch", "/atlas": "watch", "/replay": "watch",
      "/trade": "review", "/review": "review", "/research": "research", "/agent": "research", "/intel": "research",
      "/screener": "research", "/plan": "auction",
    });
    expect(resolveCnAct(pathToView("/intel"), "mode=brief")).toEqual({ act: "research" });
    expect(resolveCnAct("screener", "?day=2026-11-23&mode=auction")).toEqual({ act: "auction" });
    expect(resolveCnAct("screener", "mode=radar")).toEqual({ act: "research" });
    expect(resolveCnAct("screener", "mode=evolution")).toEqual({ act: "research" });
    expect(CN_FLIGHT_ACTS[2]).toMatchObject({ label: "选股策略", shortLabel: "策略", keyHint: "3" });
    for (const search of ["", "tab=mine", "tab=tasks"]) {
      expect(resolveCnAct("research", search)).toEqual({ act: "research", specialistLabel: "个股研究" });
    }
    expect(TOOLBOX_GROUPS.find((g) => g.title === "个人投研库")?.items)
      .toContainEqual({ label: "个股研究", href: "/research" });
  });
  it("观点剪藏归入个人投研库，旧账本地址仍属复盘", () => {
    expect(TOOLBOX_GROUPS.find((g) => g.title === "个人投研库")?.items)
      .toContainEqual({ label: "观点剪藏", href: "/review?tab=clips" });
    expect(resolveCnAct("review", "?tab=clips")).toEqual({ act: "review", specialistLabel: "观点剪藏" });
    expect(resolveCnAct("review", "?tab=ledger")).toEqual({ act: "review" });
  });
  it("专项页面有明确归属，遮挡时回放链接不传股票", () => {
    expect(resolveCnAct("echelon")).toEqual({ act: "watch" });
    const entries = TOOLBOX_GROUPS.flatMap((group) => group.items);
    expect(entries.map(({ href }) => href)).toEqual([
      "/atlas", "/replay", "/agent?mode=study", "/agent?mode=library",
      "/agent?mode=methods", "/agent?mode=memory", "/research", "/research?tab=circle", "/review?tab=clips",
    ]);
    for (const [index, item] of entries.entries()) {
      const [path, search] = item.href.split("?");
      expect(resolveCnAct(pathToView(path), search)).toEqual({
        act: index < 2 ? "watch" : path === "/review" ? "review" : "research", specialistLabel: item.label,
      });
    }
    expect(toolHref("/replay", "600410.SH")).toBe("/replay?focus=600410.SH");
    expect(toolHref("/replay", null)).toBe("/replay");
  });
  it("美股五幕顺序稳定，保留市场首页别名", () => {
    expect(US_FLIGHT_ACTS.map(({ href, label }) => [href, label])).toEqual([
      ["/us/options", "期权链"], ["/us/flow", "异动雷达"], ["/us/lab", "策略沙盘"],
      ["/us/stocks", "核心正股"], ["/us/review", "美股复盘"],
    ]);
    for (const { href, id } of US_FLIGHT_ACTS) expect(pathToView(href)).toBe(id);
    expect(pathToView("/us")).toBe("us_options");
  });
  it("链接、日历与总览均进入回溯态，缺失或无效的日期不会当作今日", () => {
    const input = { days: [{ iso: "2026-11-20" }, { iso: "2026-11-23" }], calendar: 0, overview: null, search: "" };
    const stamp = (patch: Partial<Parameters<typeof marketDate>[0]>) =>
      historicalStamp(marketDate({ ...input, view: "watch", ...patch }).day);
    expect(stamp({})).toBeNull();
    expect(stamp({ view: "review" })).toBe("11-20");
    expect(stamp({ overview: "2026-11-20" })).toBe("11-20");
    expect(stamp({ view: "theme", search: "day=2026-11-23" })).toBe("11-23");
    expect(stamp({ view: "research", search: "cutoff=1" })).toBe("待核");
    expect(stamp({ view: "theme", search: "day=2026-02-30" })).toBe("待核");
  });
});
