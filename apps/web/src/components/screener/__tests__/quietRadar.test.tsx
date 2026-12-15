import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { StockScreenerWorkspace } from "../StockScreenerWorkspace";
import { ScreenerResultsTable } from "../ScreenerResultsTable";
import { StrategyBriefBar } from "../StrategyBriefBar";
import { StrategyNavSidebar } from "../StrategyNavSidebar";
import { AuctionCandidateCards } from "../AuctionCandidateCards";
import type { AuctionCandidateItem } from "@/types/callAuction";
import type { StrategyArenaPayload, StrategyArenaPickItem } from "@/types/terminal";

const route = vi.hoisted(() => ({ params: new URLSearchParams(), fields: new Map<string, unknown>() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => route.params, useRouter: () => ({}), usePathname: () => "/screener",
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));
vi.mock("../useScreenerArena", () => ({ useScreenerArena: () => ({ arena }) }));
vi.mock("@/hooks/useSheetField", () => ({
  useSheetField: (key: string, fallback: unknown) => [
    route.fields.get(key) ?? fallback, (value: unknown) => route.fields.set(key, value),
  ],
}));

const item: StrategyArenaPickItem = {
  name: "样本甲", symbol: "600410.SH", code: "600410", grade: "S", price: 15, score: 99,
  sector_zt_count: 2, pct_chg: 3, amount_yi: 6, industry: "测试行业", rank_idx: 1,
  signal_tag: "放量突破", reason_brief: "量价齐升", factors: { main_net_yi: 1 },
  emotion_stage: "diverge", emotion_temp: 60,
  levels: { strike_low: 14, strike_high: 15, stop_price: 12, target_price: 19, rr_ratio: 2, ma5: 12, ma10: 11 },
  quadrant: { x: 2, y: 2, size: 3, sweet: true },
};
const arena: StrategyArenaPayload = {
  trade_date: "2026-12-11", total_scanned: 1234, history_days: 12, pending_proposals: 0, strategies: [], active_params: {},
  selected_strategy: {
    strategy_id: "opportunities", name: "全部机会", short_name: "机会", tagline: "全部", best_stages: [],
    quadrant: { x_label: "涨幅", y_label: "量比", sweet_x: [0, 3], sweet_y: [0, 3], sweet_label: "甜区" },
  },
  emotion: { stage_key: "diverge", stage_label: "分歧", temp: 60, position_cap_pct: 40, today_banner: "", stage_blocked: false },
  items: [item],
};

let client: QueryClient;
beforeEach(() => {
  route.fields.clear();
  route.params = new URLSearchParams();
  vi.stubGlobal("React", React);
  vi.stubGlobal("window", {
    location: { href: "http://localhost/screener", pathname: "/screener", search: "", hash: "" },
    history: { replaceState: (_: unknown, __: string, path: string) => {
      route.params = new URL(path, "http://localhost").searchParams;
    } },
  });
  client = new QueryClient();
});
afterEach(() => {
  client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function render(view: React.ReactNode) {
  const spy = vi.spyOn(React, "createElement");
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>{view}</QueryClientProvider>);
  const calls = spy.mock.calls.slice();
  spy.mockRestore();
  return {
    html,
    click(label: string) {
      const found = calls.find(([tag, props, ...children]) => tag === "button" &&
        (children.includes(label) || (props as { "aria-label"?: string })?.["aria-label"] === label));
      expect(found, label).toBeDefined();
      (found![1] as { onClick: (event: unknown) => void }).onClick({ stopPropagation: vi.fn() });
    },
    check() {
      const input = calls.find(([tag, props]) => tag === "input" && (props as { type?: string }).type === "checkbox");
      (input![1] as { onChange: () => void }).onChange();
    },
  };
}

describe("实时选股", () => {
  it("首次仅显示明细表，切换两种图形并保留明细入口", () => {
    const view = render(<StockScreenerWorkspace />);
    expect(view.html).toMatch(/选股视图.*aria-pressed="true".*明细表.*图\+表.*象限图/);
    expect(view.html).toContain('id="screener-rows"');
    expect(view.html).not.toContain("战略象限图");
    view.click("图+表");
    const split = render(<StockScreenerWorkspace />);
    expect(split.html).toContain("战略象限图");
    expect(split.html).toContain('id="screener-rows"');
    split.click("象限图");
    const chart = render(<StockScreenerWorkspace />);
    expect(chart.html).toContain("战略象限图");
    expect(chart.html).not.toContain('id="screener-rows"');
    chart.click("明细表");
    expect(route.params.get("display")).toBe("table");
  });

  it("展开目录后只留一处场景选择，收起与回看均恢复下拉", () => {
    const view = render(<StockScreenerWorkspace />);
    expect(view.html).not.toContain('aria-label="搜索策略"');
    expect(view.html).toMatch(/<button[^>]*aria-label="切换选股场景"[^>]*aria-haspopup="listbox"/);
    expect(view.html).not.toMatch(/<select[^>]*切换选股场景/);
    view.click("展开策略目录");
    const open = render(<StockScreenerWorkspace />);
    expect(open.html).toContain('aria-label="搜索策略"');
    expect(open.html).not.toContain("切换选股场景");
    open.click("收起策略导航栏");
    expect(render(<StockScreenerWorkspace />).html).toContain("切换选股场景");
    view.click("展开策略目录");
    route.params.set("day", arena.trade_date);
    const past = render(<StockScreenerWorkspace />);
    expect(past.html).toContain("切换选股场景");
    expect(past.html).not.toMatch(/搜索策略|展开策略目录|加入待买预案/);
  });

  it("目录仅在有可核验样本时展示回测胜率，保留零值", () => {
    const summary = (verified: number, rate: number) => render(
      <StrategyNavSidebar strategies={[{
        strategy_id: "vol_breakout", name: "放量突破", short_name: "突破", tagline: "放量",
        version_id: "sample", version_tag: "样本", suitability: "适度参与", suit_tone: "gold",
        win_rate: rate, verified_picks: verified, meat_rate: 0, avg_close_pct: 0, big_noodle_rate: 0,
        portfolio_return_pct: 0, stage_win_rate: 0, stage_avg_pct: 0,
      }]} loading={false} selectedId="opportunities" mobileOpen={false}
        onCloseMobile={vi.fn()} onCollapseDesktop={vi.fn()} onSelect={vi.fn()} />
    ).html;
    expect(summary(10, 0)).toContain("回测胜率 0.0%");
    expect(summary(0, 50)).not.toContain("回测胜率");
    expect(summary(10, Number.NaN)).not.toContain("回测胜率");
  });

  it("保留单选、对比、练盘、看盘、研究、预案和批量操作", () => {
    const add = vi.fn(), check = vi.fn(), compare = vi.fn(), drill = vi.fn(), inspect = vi.fn();
    const queue = { title: "测试", items: [] };
    const view = render(<ScreenerResultsTable items={[item]} selectedSyms={[]} day={arena.trade_date}
      historical={false} inPoolSet={new Set()} analyzing={false} sortCol={null} sortAsc={false}
      arenaQueue={queue} evaluations={new Map()} onToggleSort={vi.fn()} onToggleSelect={check}
      onSelectStock={inspect} onOpenContextMenu={vi.fn()} onOpenDualCompare={compare}
      onOpenDrill={drill} onAddBattlePlan={add} />);
    expect(view.html).toContain('href="/research?');
    expect(view.html.match(/pgc-quiet-actions/g)).toHaveLength(4);
    view.check();
    for (const name of ["对比", "练盘", "看K线", "+预案"]) view.click(name);
    for (const fn of [check, compare, drill]) expect(fn).toHaveBeenCalledWith(item.symbol);
    expect(inspect).toHaveBeenCalledWith(item.symbol, true, queue);
    expect(add).toHaveBeenCalledWith([item.symbol]);
    const batch = vi.fn();
    const bar = render(<StrategyBriefBar arena={arena} selectionId="opportunities" activeSummary={null}
      ranking={null} selectedCount={2} analyzing={false} navCollapsed onExpandNav={vi.fn()}
      onOpenMobileNav={vi.fn()} onOpenPlaybook={vi.fn()} onGoEvolution={vi.fn()}
      onBatchAdd={batch} onStudy={vi.fn()} />);
    bar.click("加入待买预案 (2)");
    expect(batch).toHaveBeenCalledOnce();
  });

  it("竞价推演与预案独立可达，回看不提供写操作", () => {
    const add = vi.fn(), inspect = vi.fn();
    const candidate: AuctionCandidateItem = {
      ...item, m_price: 12, auc_pct_chg: 2, after_auc_pct: 1.5, hunter_score: 85, hunter_grade: "A",
      seal_state: "none", strategy_tags: [], strategy_labels: ["抢筹"], veto_reasons: [], spark_5d: [],
      sector_name: "示例", sector_score: 66, peer_rank: 1, chg_risk_flag: false, gate_passed: true,
      dual_ai_prob: 90, dual_ai_raw: 88, pro_score: 80, k3_risk: 0, dual_veto: false, verdict_tier: "A_PICK",
      engine_mode: "", auc_amt_yi: 2, auc_vol_ratio: 1, auc_to_pre_vol_pct: 3, auc_net_wan: 88, brief: {},
    };
    const auction = (historical: boolean) => render(<AuctionCandidateCards strategyFilter="all" onChangeStrategyFilter={vi.fn()}
      selectedSectorName={null} onClearSector={vi.fn()} strategyCounts={{}} candidates={[candidate]}
      tradeDate={arena.trade_date} plans={null} pool={null} isHistoricalReplay={historical} preview={false}
      onSelectStock={inspect} onAddToPool={add} />);
    const live = auction(false);
    expect(live.html).toContain('aria-label="战术推演"');
    live.click("待买预案");
    live.click(item.name);
    expect(add).toHaveBeenCalledWith(item.symbol, "抢筹");
    expect(inspect).toHaveBeenCalledWith(item.symbol);
    expect(auction(true).html).not.toMatch(/战术推演|待买预案/);
  });

  it("仅桌面精细指针隐藏操作，聚焦、触控、窄屏和减少动画均有保底", () => {
    const css = readFileSync(resolve(__dirname, "../../../app/workspace.css"), "utf8");
    expect(css).toMatch(/@media \(hover: hover\) and \(pointer: fine\) and \(min-width: 970px\)/);
    expect(css).toMatch(/\.pgc-quiet-row:is\(:hover, :focus-within, \[data-selected="true"\]\) \.pgc-quiet-actions/);
    expect(css).toMatch(/@media \(hover: none\), \(pointer: coarse\), \(max-width: 969px\)\s*\{\s*\.pgc-quiet-actions\s*\{ opacity: 1; pointer-events: auto/);
    expect(css).toContain("prefers-reduced-motion: no-preference");
  });
});
