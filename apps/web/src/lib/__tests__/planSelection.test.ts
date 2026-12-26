import { describe, expect, it } from "vitest";
import { decisionSource, latestResearch, readPeers, reportStockHref, selectionHref } from "../decisionSource";

const focus = "600410.SH";
const peer = "000012.SZ";
const day = "2026-12-04";
const picked = new URLSearchParams({
  symbol: focus,
  day,
  source: "theme",
  cutoff: "1",
  sector: "C10",
  level: "CONCEPT",
  track: "confirmed",
  horizon: "20",
  peers: [peer, focus].join(","),
  metric: "amount_yi",
  order: "asc",
  tier: "2",
  reason: "同板块比较",
  next: "/account",
  token: "ignored",
  author: "ignored",
});

describe("板块选择与来源链接", () => {
  it("保留板块、历史日期和对比顺序，舍弃无关参数", () => {
    const info = decisionSource(picked, focus);
    expect(info.selection).toEqual({
      source: "theme",
      day,
      sector: "C10",
      level: "CONCEPT",
      compared: [peer, focus],
      filters: { track: "confirmed", horizon: "20", metric: "amount_yi", order: "asc", tier: "2" },
    });
    expect(info.sourceHref).toContain("day=" + day);
    const peers = [peer, focus].map((symbol) => ({
      symbol,
      name: "同业",
      price: 12,
      pct_chg: 1,
      amount_yi: 3,
      role_tag: "成员",
    }));
    const path = selectionHref({ ...info.selection!, partial: false, peers }, focus);
    const link = new URL(path, "http://localhost");
    expect(link.pathname).toBe("/theme");
    expect(link.hash).toBe("#theme-stocks");
    expect(link.searchParams.get("peers")).toBe(peer + "," + focus);
    expect(link.searchParams.get("day")).toBe(day);
    expect(link.searchParams.get("panel")).toBe("detail");
    expect(link.searchParams.get("metric")).toBe("amount_yi");
    expect(link.searchParams.has("reason")).toBe(false);
  });

  it("快捷研究与报告跳转统一回实盘看盘，切股和非法引用清除来源", () => {
    const report = { key: "a".repeat(32), revision: 3 };
    expect(reportStockHref(focus, day, report)).toBe("/?symbol=" + focus);
    expect(latestResearch(picked, peer)).toBe("/?symbol=" + peer);
    expect(decisionSource(picked, peer)).toEqual({});
    for (const raw of [
      focus,
      peer + "," + peer,
      focus + ",NVDA",
      peer + ",000013.SZ",
      focus + "," + peer + ",600411.SH,600412.SH,600413.SH",
    ]) {
      expect(readPeers(raw, focus)).toEqual([]);
    }
  });
});
