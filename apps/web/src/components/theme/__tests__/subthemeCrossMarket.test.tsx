import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ApiSubthemePulse, ApiUSSectorTrend } from "@pgc-ai/api-contract";
import { crossMarketApi, crossMarketQuery, subthemeHref } from "@/lib/crossMarketApi";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { readTheme } from "../discoveryRoute";
import { SubthemeCrossMarketView, subthemeRows } from "../SubthemeCrossMarketView";

const push = vi.fn(), watch = vi.fn(), plan = vi.fn();
vi.mock("next/navigation", () => ({ usePathname: () => "/theme", useRouter: () => ({ push }) }));
vi.mock("../useSectorActions", () => ({ useSectorActions: () => ({ handleAddWatchlist: watch, handleAddBattlePlan: plan }) }));
const day = "2026-12-18", code = "SUB:CYBERSEC";
const stages = ["EARLY_IGNITION", "FERMENTING", "CROWDED", "NEUTRAL"] as const;
const rows: ApiSubthemePulse[] = Array.from({ length: 18 }, (_, i) => ({
  subtheme_name: i ? "样本赛道" + i : "网络安全", subtheme_code: i ? "SUB:" + i : code, stage: stages[i % 4],
  trade_date: day, stage_label: "", us_etf_symbol: i ? "SMH" : "CIBR", us_trade_date: "2026-12-17",
  us_etf_ret_1d: -i, us_etf_ret_5d: null, us_etf_ret_20d: null, early_ignition_score: 90 - i,
  avg_pct: i || null, red_ratio_pct: 76, adv_count: 15, member_count: 20, zt_cnt: 2, median_pct: 1,
  rs_1d_pct: -1, rs_5d_pct: 0, rs_20d_pct: i, rank_today: i + 1, rank_delta_3d: 3, mf_net_yi: null, mf_net_5d_yi: 6,
  vol_ratio_5d: 1.4, amount_yi: 72, catalyst_cnt_72h: 3, strategy_cluster_cnt: i || 1,
  strategy_cluster_symbols: i ? [] : ["002268.SZ"], signal_reasons: ["量能放大"],
  top_members: i ? [] : [{ symbol: "002268.SZ", name: "安全样本", pct_chg: -1.5, amount_yi: 12.6 }],
}));
const us: ApiUSSectorTrend = {
  subtheme_code: code, subtheme_name: "网络安全", name_cn: "网络安全指数", symbol: "CIBR", active: true,
  ret_1d: 2.1, ret_5d: null, ret_20d: null, us_trade_date: "2026-12-17", source: "Yahoo",
  leaders: [{ symbol: "CRWD", name_cn: "众击", ret_1d: 1, ret_5d: null, ret_20d: null, us_trade_date: null, source: "Yahoo" }],
};
beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  useTerminalStore.setState(useTerminalStore.getInitialState());
});

function render(date = "", trend = us, selected = code) {
  const client = new QueryClient();
  client.setQueryData(crossMarketQuery(date).queryKey, { trade_date: day, subthemes: rows, us_trends: [trend], strategy_clusters: [] });
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>
    <SubthemeCrossMarketView day={date} selectedSubtheme={selected} mobileDetail={!!selected} />
  </QueryClientProvider>);
  client.clear();
  expect(html.replace(/<[^>]*>/g, "")).not.toMatch(/SUB:|EARLY_IGNITION|FERMENTING|CROWDED|NEUTRAL|Yahoo|NaN|undefined|Infinity|\[object Object\]/);
  return html.replaceAll("&amp;", "&");
}

it.each(["panel=subtheme&subtheme=SUB:CYBERSEC", "sector=sub:cybersec", "panel=map&sector=SUB:old&subtheme=sub:cybersec"])(
  "兼容新旧链接 %s", (query) => {
    expect(readTheme(new URLSearchParams(query))).toMatchObject({ showSubtheme: true, selectedSubtheme: code, mobileDetail: true, showMap: false });
    expect(readTheme(new URLSearchParams("panel=subtheme")).mobileDetail).toBe(false);
    expect(subthemeHref(code, day)).toBe("/theme?panel=subtheme&subtheme=SUB:CYBERSEC&day=" + day);
  }
);

it("18个赛道按阶段、成分、龙头与基金筛选，空值排末", () => {
  const map = new Map([[code, us]]);
  for (const q of ["网络", "cibr", "crwd", "众击", "002268", "安全样本"]) {
    expect(subthemeRows(rows, map, "", q, "early_ignition_score")).toEqual([rows[0]]);
  }
  expect(subthemeRows(rows, map, "EARLY_IGNITION", "", "early_ignition_score")).toHaveLength(5);
  expect(subthemeRows(rows, map, "", "", "avg_pct").at(-1)).toBe(rows[0]);
  expect(subthemeRows(rows, map, "", "", "rs_20d_pct")[0]).toBe(rows[17]);
  expect(subthemeRows(rows, map, "", "不存在", "avg_pct")).toEqual([]);
});

it("摘要、四项指标、美股对标和成分股操作共用同一赛道", () => {
  const selectStock = vi.fn();
  useTerminalStore.setState({ selectStock });
  const spy = vi.spyOn(React, "createElement");
  const html = render();
  expect(html).toMatch(/全部 .*?>18<.*初动潜伏.*策略选股核对.*量能放大.*A股强弱.*相对超额.*资金量能.*多维验证/);
  expect(html).toMatch(/美股交易日 2026-12-17.*CRWD.*众击.*策略命中.*\+自选.*\+计划/);
  for (const label of ["+自选", "+计划"]) {
    const el = spy.mock.calls.find(([type, , text]) => type === "button" && text === label)!;
    (el[1] as { onClick: () => void }).onClick();
  }
  for (const action of [watch, plan]) expect(action).toHaveBeenCalledWith("002268.SZ", "安全样本");
  const row = spy.mock.calls.find(([type, props]) => type === "tr" && props && "onClick" in props)!;
  (row[1] as { onClick: () => void }).onClick();
  expect(selectStock).toHaveBeenCalledWith("002268.SZ", true, expect.anything());
});

it("回看不显示写入口，缺行情或选中目标时明确提示", () => {
  const html = render(day, { ...us, ret_1d: null });
  expect(html).toContain("美股对标行情待同步");
  expect(html).toContain("/screener?mode=radar&cluster=SUB:CYBERSEC&day=" + day);
  expect(html).toContain("当日回放");
  expect(html).not.toMatch(/\+自选|\+计划/);
  expect(render(day, us, "SUB:MISSING")).toMatch(/当日暂无记录.*返回赛道列表/);
});

it("分日缓存、包含成员和错日拒绝", async () => {
  const query = crossMarketQuery(day);
  expect(query.queryKey).toEqual(["theme", "cross-market", day, true]);
  vi.spyOn(crossMarketApi, "getOverview").mockResolvedValue({ trade_date: "2026-12-17", subthemes: [], us_trends: [], strategy_clusters: [] });
  const client = new QueryClient();
  await expect(client.fetchQuery(query)).rejects.toThrow("交易日不匹配");
  client.clear();
});
