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

describe("当日研究到当前交易计划", () => {
  it("保留板块、历史日期和对比顺序，舍弃无关参数", () => {
    const latest = new URL(latestResearch(picked, focus), "http://localhost");
    expect(latest.pathname).toBe("/research");
    for (const key of ["next", "token", "author", "cutoff"]) expect(latest.searchParams.has(key)).toBe(false);
    const info = decisionSource(latest.searchParams, focus);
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
    const link = new URL(path, latest);
    expect(link.pathname).toBe("/theme");
    expect(link.hash).toBe("#theme-stocks");
    expect(link.searchParams.get("peers")).toBe(peer + "," + focus);
    expect(link.searchParams.get("day")).toBe(day);
    expect(link.searchParams.get("panel")).toBe("detail");
    expect(link.searchParams.get("metric")).toBe("amount_yi");
    expect(link.searchParams.has("reason")).toBe(false);
  });
  it("报告跳回当日并保留确切版本，切股和非法引用清除来源", () => {
    const report = { key: "a".repeat(32), revision: 3 };
    const href = new URL(reportStockHref(focus, day, report), "http://localhost");
    expect(href.searchParams.get("cutoff")).toBe("1");
    const back = "/agent?mode=study&job=" + report.key + "&version=3";
    const context = decisionSource(href.searchParams, focus);
    expect(context.sourceHref).toBe(back);
    expect(context.selection).toBeUndefined();
    href.searchParams.set("reason", "私人全文");
    const latest = new URL(latestResearch(href.searchParams, focus), href);
    expect(latest.searchParams.has("reason")).toBe(false);
    expect(latest.searchParams.has("cutoff")).toBe(false);
    expect(decisionSource(latest.searchParams, focus).sourceHref).toBe(back);
    expect(decisionSource(href.searchParams, peer)).toEqual({});
    for (const [key, value] of [
      ["job", "/elsewhere"],
      ["version", "0"],
      ["version", "3&job=other"],
    ]) {
      const changed = new URLSearchParams(href.search);
      changed.set(key, value);
      expect(decisionSource(changed, focus)).toEqual({});
    }
  });
  it("切股不带入其他股票的依据，对比必须是包含当前股的二至四只不同股票", () => {
    expect(decisionSource(picked, peer)).toEqual({});
    expect(latestResearch(picked, peer)).toBe("/research?symbol=" + peer);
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
