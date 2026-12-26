import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { crossMarketQuery, marketLabel } from "@/lib/crossMarketApi";
import { updateStockList } from "@/lib/stockLists";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { ApiLatentDirection, ApiSubthemeMember } from "@pgc-ai/api-contract";
import type { AgentPickItem } from "@/types/tradingAgent";
import { filterSetups, pickSetup } from "@/components/agent/pickSetup";
import { SetupPills } from "@/components/agent/SetupControls";
import { readBriefMarkets } from "@/components/agent/briefCrossMarket";
import { BriefCrossMarketSummary } from "@/components/agent/BriefCrossMarketSummary";
import { DiscoveryFeed } from "@/components/alerts/DiscoveryFeed";
import { SubthemeCrossMarketView } from "../SubthemeCrossMarketView";

vi.mock("next/navigation", () => ({ usePathname: () => "/theme", useRouter: () => ({ push: vi.fn() }) }));
vi.mock("../useSectorActions", () => ({ useSectorActions: () => ({}) }));
vi.mock("@/lib/stockLists", () => ({
  updateStockList: vi.fn(), useTodayPlanSymbols: () => new Set(["600001.SH"]),
}));

const day = "2026-12-17", code = "SUB:CYBERSEC";
const first: ApiSubthemeMember = { symbol: "002268.SZ", name: "网安样本", pct_chg: 2.5, amount_yi: 1, latent_selected: true,
  latent_wave: "WAVE1", latent_reason: "主力温和净流入，收盘承接较强。" };
const second: ApiSubthemeMember = { ...first, symbol: "600001.SH", name: "轮机样本", latent_wave: "WAVE2", latent_reason: "KPLLIB:406" };
const stats = { dir_score: 75, mf_net_yi: 2, red_ratio_pct: 80, rs_1d_pct: 2 };
const directions: ApiLatentDirection[] = [
  { ...stats, code, name: "网络安全", source: "SUBTHEME_18", wave: "WAVE1", wave_label: "一浪初动", picks: [first], avg_pct: 2 },
  { ...stats, code: "gas", name: "燃气轮机", source: "DYNAMIC_CONCEPT", wave: "WAVE2", wave_label: "二波重启", picks: [second], avg_pct: 3 },
];
const client = new QueryClient();
beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  useAuthStore.getState().setAuth({ user_id: "one", username: "a", role: "trader", display_name: "甲" }, "fixture");
});
afterEach(() => {
  client.clear();
  useAuthStore.getState().clearAuth();
  useTerminalStore.setState(useTerminalStore.getInitialState());
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

function render(node: React.ReactNode) {
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
  expect(html.replace(/<[^>]*>/g, "")).not.toMatch(/SUB:|WAVE[12]|EARLY_LURK|KPLLIB:|NaN|undefined|Infinity/);
  return html.replaceAll("&amp;", "&");
}

it("双源速览、置顶和预案去重，历史页仍只读", () => {
  const spy = vi.spyOn(React, "createElement");
  function view(date: string) {
    client.setQueryData(crossMarketQuery(date).queryKey, { trade_date: day, us_trends: [], latent_directions: directions,
      strategy_clusters: [], subthemes: [{
        member_count: 2, adv_count: 2, red_ratio_pct: 100, avg_pct: 3, median_pct: 3, rs_1d_pct: 2, rs_5d_pct: 4,
        rs_20d_pct: 9, amount_yi: 6, vol_ratio_5d: 1.2, mf_net_yi: 1, mf_net_5d_yi: 1, zt_cnt: 0,
        strategy_cluster_cnt: 0, catalyst_cnt_72h: 0, us_etf_symbol: "CIBR", us_trade_date: null,
        us_etf_ret_1d: null, us_etf_ret_5d: null, us_etf_ret_20d: null, rank_today: 1, rank_delta_3d: 3,
        early_ignition_score: 80, stage_label: "轮动观察", trade_date: day, subtheme_code: code, subtheme_name: "网络安全", stage: "NEUTRAL",
        signal_reasons: [], strategy_cluster_symbols: [], top_members: [
          { symbol: "002439.SZ", name: "普通成员", pct_chg: 4, amount_yi: 5 }, first,
        ] }],
    });
    return render(<SubthemeCrossMarketView day={date} selectedSubtheme={code} mobileDetail={false} />);
  }
  const html = view("");
  expect(html).toMatch(/今日盘后潜伏.*一浪初动.*二波重启.*燃气轮机.*已在预案/);
  expect(html).toContain("/theme?sector=gas&level=CONCEPT&day=" + day);
  expect(html).toMatch(/核心成分股.*一浪潜伏.*主力温和净流入.*普通成员/);
  const add = spy.mock.calls.find(([tag, , text]) => tag === "button" && text === "+预案")!;
  (add[1] as { onClick: () => void }).onClick();
  expect(updateStockList).toHaveBeenCalledWith("plan", first.symbol, first.name, client, false, "盘后潜伏");
  expect(view(day)).not.toContain("+预案");
});

it("主动发现按波次展示涨幅、证据和快捷操作", () => {
  const item = { id: "one", kind: "sector", title: "燃气轮机", day, wave: "WAVE2", sector: "gas",
    symbols: [first.symbol], matched: [], receipt: "abc", revision: 0,
    latent_picks: [{ ...first, reason: first.latent_reason }] };
  client.setQueryData(["member-inbox", "one", "CN_A", "discoveries"], { day, items: [item], overnight: { items: [] } });
  const spy = vi.spyOn(React, "createElement");
  expect(render(<DiscoveryFeed />)).toContain("二波重启");
  const [Entry, props] = spy.mock.calls.find(([, p]) => p && "item" in p && p.item === item)!;
  function Expand() {
    const article = (Entry as React.FunctionComponent)(props!) as React.ReactElement<{ children: React.ReactElement[] }>;
    const button = article.props.children[0] as React.ReactElement<{ "aria-expanded": boolean; onClick: () => void }>;
    if (!button.props["aria-expanded"]) button.props.onClick();
    return article;
  }
  expect(render(<Expand />)).toMatch(/网安样本.*002268.*\+2.50%.*\+预案.*主力温和净流入/);
  const add = spy.mock.calls.find(([tag, , text]) => tag === "button" && text === "+预案")!;
  (add[1] as { onClick: () => void }).onClick();
  expect(updateStockList).toHaveBeenCalledWith("plan", first.symbol, first.name, client, false, "盘后潜伏");
});

it("晨报和精选区分二波，过滤内部标记", () => {
  const pick: AgentPickItem = { symbol: second.symbol, name: second.name, pick_id: "one", setup_type: "TREND_BREAKOUT", early_setup_type: "WAVE2_REIGNITE",
    run_id: "run", catalyst_id: "", trade_date: day, industry: "", style_mode: "", grade: "A",
    composite_score: 80, quant_score: 80, catalyst_score: 0, conviction_summary: "", bull_points: [],
    risk_counterpoints: [], strike_low: 9, strike_high: 10, stop_price: 8, target_price: 12, rr_ratio: 1,
    atlas_track_key: "", atlas_part_id: "", arbitration_rule_id: "", auto_sync_eligible: false,
    quant_facts: { latent_reason: "温和放量" } };
  expect(filterSetups([pick], "WAVE2_REIGNITE")).toEqual([pick]);
  expect(pickSetup(pick)).toMatchObject({ label: "二波重启", reason: "温和放量" });
  expect(render(<SetupPills picks={[pick]} value="ALL" onChange={vi.fn()} />)).toContain("二波重启");
  for (const value of ["WAVE1", "WAVE2", "WAVE2_REIGNITE", "EARLY_LURK", "KPLLIB:84"]) {
    expect(marketLabel("线索" + value)).toBe("");
  }
  const summary = readBriefMarkets({ early_ignition: { trade_date: day, latent_directions: directions } });
  expect(render(<BriefCrossMarketSummary summary={summary} tradeDate={day} />))
    .toMatch(/一浪初动.*网安样本.*二波重启.*轮机样本/);
});
