import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ApiStrategyClusterItem } from "@pgc-ai/api-contract";
import type { StrategyArenaPickItem } from "@/types/terminal";
import { arenaQuery } from "@/lib/screenerQueries";
import { readScreen } from "@/components/theme/discoveryRoute";
import { StockScreenerWorkspace } from "../StockScreenerWorkspace";
import { StrategyClusterStrip } from "../StrategyClusterStrip";

let params = new URLSearchParams();
vi.mock("next/navigation", () => ({
  useSearchParams: () => params, useRouter: () => ({ push: vi.fn() }), usePathname: () => "/screener",
}));
const cluster: ApiStrategyClusterItem = {
  cluster_kind: "SUBTHEME", cluster_code: "SUB:CYBERSEC", cluster_name: "网络安全", has_catalyst: true,
  stock_count: 3, strategy_count: 2, symbols: ["002268.sz", "002439.SZ", "300369.SZ"], stocks: [],
  avg_score: 86, signal_tag: "", us_etf_symbol: "CIBR", us_etf_ret_1d: 2.1,
};
const pick: StrategyArenaPickItem = {
  symbol: "002268.SZ", code: "002268", name: "命中样本", price: 19.48, pct_chg: 10, amount_yi: 3,
  sector_zt_count: 3, grade: "A", score: 84, quadrant: { sweet: false, x: 1, y: 2, size: 8 }, signal_tag: "突破",
  industry: "软件", rank_idx: 1, emotion_stage: "start", emotion_temp: 55, reason_brief: "放量", factors: {},
  levels: { strike_low: 18, strike_high: 20, stop_price: 17, target_price: 21, rr_ratio: 1, ma5: 18, ma10: 17 },
};
const other = { ...pick, symbol: "600100.SH", code: "600100", name: "无关样本" };
const day = "2026-12-18";
function screen(query: string) {
  params = new URLSearchParams("day=" + day + "&scope=all&mode=radar&" + query);
  const { selectionId } = readScreen(params, false);
  const client = new QueryClient();
  client.setQueryData(arenaQuery(selectionId, null, day, "").queryKey, {
    trade_date: day, total_scanned: 5000, history_days: 12, pending_proposals: 0, active_params: {}, strategies: [],
    selected_strategy: { strategy_id: selectionId, name: "样本策略", short_name: "样本策略", best_stages: [], tagline: "全部",
      quadrant: { x_label: "涨幅", y_label: "策略分", sweet_x: [1, 2], sweet_y: [80, 90], sweet_label: "甜区" } },
    emotion: { temp: 55, stage_key: "start", stage_label: "启动", stage_blocked: false, today_banner: "", position_cap_pct: 30 },
    items: selectionId === "first_board" ? [other] : [other, pick], strategy_clusters: [cluster],
  });
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><StockScreenerWorkspace /></QueryClientProvider>);
  client.clear();
  return html.replaceAll("&amp;", "&");
}

beforeEach(() => { vi.stubGlobal("React", React); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

function click(label: string, query: string) {
  const spy = vi.spyOn(React, "createElement");
  screen(query);
  const el = spy.mock.calls.find(([type, , ...children]) => type === "button" && children.includes(label))!;
  const replaceState = vi.fn();
  vi.stubGlobal("window", { location: { href: "http://localhost/screener?" + params }, history: { replaceState } });
  (el[1] as { onClick: () => void }).onClick();
  vi.unstubAllGlobals();
  vi.stubGlobal("React", React);
  spy.mockRestore();
  return new URL(replaceState.mock.calls[0][2], "http://localhost").searchParams;
}

it("单行最多八个集群，含催化标志与有效对标，激活项可见", () => {
  const clusters = Array.from({ length: 9 }, (_, i) => ({ ...cluster, cluster_code: "IND:" + i, cluster_name: "行业" + i, us_etf_ret_1d: null }));
  const html = renderToStaticMarkup(<StrategyClusterStrip clusters={[...clusters, cluster]} active={cluster} day={day} />);
  expect(html.match(/<button/g)).toHaveLength(8);
  expect(html).toMatch(/whitespace-nowrap.*overflow-x-auto.*网络安全.*3只.*CIBR.*\+2.1%.*有消息催化.*赛道详情/);
  expect(html.match(/CIBR/g)).toHaveLength(1);
  expect(html).not.toMatch(/NaN|undefined|Infinity/);
});

it("点击芯片写入筛选，代码不分大小写，重复点击恢复全表并保留回看日", () => {
  const filtered = click("网络安全", "");
  expect(filtered.get("cluster")).toBe(cluster.cluster_code);
  const html = screen("cluster=sub:cybersec");
  expect(html).toContain("命中样本");
  expect(html).not.toContain("无关样本");
  expect(html).toContain("/theme?panel=subtheme&subtheme=SUB:CYBERSEC&day=" + day);
  const cleared = click("网络安全", filtered.toString());
  expect(cleared.has("cluster")).toBe(false);
  expect(screen(cleared.toString())).toContain("无关样本");
});

it("当前单一策略无交集可保留集群切全机会，或仅清除集群", () => {
  const query = "scene=first_board&cluster=SUB:CYBERSEC";
  expect(screen(query)).toContain("当前策略下「网络安全」暂无入选（全策略集中命中 3 只）");
  const switched = click("切到全机会视图", query);
  expect(switched.get("scene")).toBe("opportunities");
  expect(switched.get("cluster")).toBe(cluster.cluster_code);
  expect(screen(switched.toString())).toContain("命中样本");
  const clear = click("清除集群筛选", query);
  expect(clear.get("scene")).toBe("first_board");
  expect(clear.has("cluster")).toBe(false);
});
