import { decisionSource } from "@/lib/decisionSource";
import { describe, expect, it } from "vitest";
import {
  dayIsValid,
  exactDay,
  readTheme,
  readScreen,
  sectorTarget,
  replayStock,
  researchHref,
  withFilters,
} from "../discoveryRoute";

describe("从市场到研究的日期与筛选范围", () => {
  it("返回时保留分类、板块、周期、排序和筛选，清除筛选后保留日期", () => {
    const initial = "/theme?level=INDUSTRY&track=trend&sort=amount&day=2026-11-23#theme-stocks";
    const updated = withFilters(initial, { pick: "H001", q: "电子", panel: "detail", horizon: 60 });
    const config = readTheme(new URL(updated, "https://localhost").searchParams);
    expect(config).toMatchObject({
      dimension: "INDUSTRY",
      track: "trend",
      sortBy: "amount",
      selectedCode: "H001",
      keyword: "电子",
      day: "2026-11-23",
      mobileDetail: true,
      horizon: "60",
    });
    expect(withFilters(updated, { pick: null, q: null, panel: null, horizon: null })).toBe(initial);
  });
  it("选中与搜索分开，同名板块不替代原代码", () => {
    const route = readTheme(new URLSearchParams("sector=IND%3A光通信&level=INDUSTRY&day=2026-12-04"));
    expect(route).toMatchObject({
      keyword: "",
      selectedCode: "IND:光通信",
      mobileDetail: true,
      showMap: false,
    });
    const rows = ["C1", "C12"].map((sector_code) => ({ sector_code, sector_name: "光通信" }));
    expect(sectorTarget(rows, "C1", false)).toBe(rows[0]);
    expect(sectorTarget(rows, "C", true)).toBeUndefined();
    expect(sectorTarget(rows, "光通信", true)).toBeUndefined();
    expect(sectorTarget(rows.slice(1), "光通信", false)).toBeUndefined();
    expect(sectorTarget(rows.slice(1), "光通信", true)).toBe(rows[1]);
  });
  it("默认明细表，保留明确指定的图表视图", () => {
    const mode = (s: string) => readScreen(new URLSearchParams(s), false).displayMode;
    expect(mode("")).toBe("table");
    expect(mode("display=unknown")).toBe("table");
    expect(mode("display=split")).toBe("split");
    expect(mode("display=chart")).toBe("chart");
  });
  it("早盘明确的板块或回看入口默认展示选股，指定竞价始终优先", () => {
    const read = (s: string) => readScreen(new URLSearchParams(s), true);
    expect(read("").mode).toBe("auction");
    expect(read("sector=H001&level=INDUSTRY&observed=2026-11-23")).toMatchObject({
      mode: "radar",
      origin: "2026-11-23",
      selectionId: "sector_resonance_trend",
      scope: "all",
      drillSector: { code: "H001", level: "INDUSTRY" },
    });
    expect(read("mode=auction&day=2026-11-23").mode).toBe("auction");
    expect(
      read("day=2026-11-23&scene=first_board&display=table&scope=core&sort=amount_yi&direction=asc")
    ).toMatchObject({
      mode: "radar",
      day: "2026-11-23",
      selectionId: "first_board",
      displayMode: "table",
      scope: "core",
      sortCol: "amount_yi",
      sortAsc: true,
    });
  });
  it("未识别的排序与策略回落，不能直接进入查询", () => {
    expect(
      readScreen(new URLSearchParams("scene=no-such&scope=no-such&sort=constructor"), false)
    ).toMatchObject({ selectionId: "r08_weak_to_strong", scope: "focus", sortCol: "score" });
    expect(readTheme(new URLSearchParams("track=toString&sort=no-such"))).toMatchObject({
      track: "all",
      sortBy: "resonance",
    });
  });
  it("研究完成返回同日行业和选股范围，只传递明确的筛选参数", () => {
    const from = new URLSearchParams(
      "day=2026-11-23&scene=sector_resonance_trend&scope=all&display=table&extra=ignored"
    );
    const href = researchHref("screener", "600519.SH", "2026-11-23", "观察", "IND:元器件", "INDUSTRY", from);
    const params = new URL(href, "http://localhost").searchParams;
    const back = decisionSource(params, "600519.SH").sourceHref!;
    expect(Object.fromEntries(new URL(back, "http://localhost").searchParams)).toEqual({
      day: "2026-11-23",
      scene: "sector_resonance_trend",
      scope: "all",
      display: "table",
      sector: "IND:元器件",
      level: "INDUSTRY",
    });
    const liveHref = researchHref(
      "theme",
      "600519.SH",
      "2026-11-23",
      "观察",
      undefined,
      undefined,
      new URLSearchParams()
    );
    expect(decisionSource(new URL(liveHref, "http://localhost").searchParams, "600519.SH").sourceHref).toBe(
      "/theme?observed=2026-11-23"
    );
  });
  it("日期必须真实存在，拒绝将最近结果当作所选日", () => {
    expect(dayIsValid("2026-02-29")).toBe(false);
    expect(dayIsValid("2024-02-29")).toBe(true);
    expect(dayIsValid("2026-1-12")).toBe(false);
    expect(() => exactDay({ trade_date: "2026-12-04" }, "2026-11-23")).toThrow();
    expect(exactDay({ trade_date: "2026-11-23" }, "2026-11-23").trade_date).toBe("2026-11-23");
  });
  it("只携带本次公开依据、日期和标的，回放路径不含名单和个人筛选", () => {
    const q = new URL(
      researchHref("theme", "600519.SH", "2026-11-23", "食品&饮料 #".repeat(50), "AB&1", "INDUSTRY"),
      "http://localhost"
    ).searchParams;
    expect(q.get("sector")).toBe("AB&1");
    expect(q.get("reason")).toHaveLength(160);
    expect(q.get("symbol")).toBe("600519.SH");
    expect(replayStock("600519.SH", "2026-11-23")).toBe("/replay?focus=600519.SH&day=2026-11-23");
  });
});
