import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { crossMarketQuery } from "@/lib/crossMarketApi";
import { AgentBriefsWorkspace } from "../AgentBriefsWorkspace";
import { readBriefMarkets, stripMarketSections } from "../briefCrossMarket";

const day = "2026-12-18";
const code = "SUB:CYBERSEC";
const us = { subtheme_name: "网络安全", subtheme_code: code, us_trade_date: "2026-12-17", ret_1d: 2.1, ret_5d: null };
const structured = {
  cross_market_us: { strong: [us], weak: [{ ...us, subtheme_name: "半导体", subtheme_code: "", ret_1d: -2 }] },
  early_ignition: {
    trade_date: "2026-12-17",
    subthemes: [{ subtheme_name: "网络安全", stage_label: "初动潜伏", strategy_cluster_cnt: 4 }],
    strategy_clusters: [{ cluster_name: "软件服务", cluster_code: "IND:SOFT", stock_count: 5, strategy_count: 3 }],
  },
};
const md = "开篇\n### 【隔夜美股板块风向】\n美股旧段落\n### 【细分初动与策略集群】\n初动旧段落\n## 风险\n交易风险";
beforeEach(() => { vi.stubGlobal("React", React); });
afterEach(() => { vi.unstubAllGlobals(); });

function render(data: Record<string, unknown>) {
  const client = new QueryClient();
  client.setQueryData([...crossMarketQuery("2026-12-17", false).queryKey], {
    trade_date: "2026-12-17", subthemes: [{ subtheme_name: "网络安全", subtheme_code: code }],
  });
  const brief = { trade_date: day, brief_id: "one", title: "盘前", created_at: "", slot_kind: "PREMARKET", run_id: "",
    emotion_stage: "", index_regime: "", arbitration_rule_id: "", position_cap_pct: 0, engine_mode: "", structured: data, summary_md: md };
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>
    <AgentBriefsWorkspace briefs={[brief]} picks={[]} catalysts={[]} loading={false} failed={false}
      onAsk={vi.fn()} onPicks={vi.fn()} onInspect={vi.fn()} />
  </QueryClientProvider>);
  client.clear();
  expect(html.replace(/<[^>]*>/g, "")).not.toMatch(/SUB:|NaN|undefined|Infinity|EARLY_IGNITION|\[object Object\]/);
  return html.replaceAll("&amp;", "&");
}

it("按简报日和观察日分别跳转，两段各渲染一次，保留后文", () => {
  const html = render(structured);
  expect(html).toMatch(/领涨.*网络安全.*美股 2026-12-17.*\+2.10%.*—.*领跌.*半导体.*-2.00%/);
  expect(html).toMatch(/初动潜伏.*策略 4 只.*软件服务.*3策略 · 5只/);
  for (const date of [day, "2026-12-17"]) expect(html).toContain("/theme?panel=subtheme&subtheme=SUB:CYBERSEC&day=" + date);
  expect(html).toContain("/screener?mode=radar&cluster=IND:SOFT&day=2026-12-17");
  expect(html).not.toContain("旧段落");
  expect(html).toMatch(/开篇.*交易风险/s);
});

it("只移除已渲染的对应小节，保留无结构的原文和换行", () => {
  expect(stripMarketSections(md, readBriefMarkets(null))).toBe(md);
  const partial = render({ cross_market_us: structured.cross_market_us });
  expect(partial).toContain("初动旧段落");
  expect(partial).not.toContain("美股旧段落");
  const text = md.replaceAll("\n", "\r\n");
  expect(stripMarketSections(text, readBriefMarkets({ early_ignition: structured.early_ignition })))
    .toBe(text.replace("### 【细分初动与策略集群】\r\n初动旧段落\r\n", ""));
});

it("损坏的数组、名称、缺失或非有限行情不能吞掉正文", () => {
  const html = render({
    cross_market_us: { strong: [null, { ...us, ret_1d: Infinity }, { ...us, subtheme_name: {} }], weak: 1 },
    early_ignition: { trade_date: [], subthemes: "no", strategy_clusters: [null, { cluster_name: "软件", stock_count: NaN }] },
  });
  expect(html).toMatch(/美股旧段落.*初动旧段落/s);
});
