import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FlightDeckBar } from "../FlightDeckBar";
import { WorkspaceTabs } from "../WorkspaceTabs";
import IntelPage from "@/app/(terminal)/intel/page";
import AgentPage from "@/app/(terminal)/agent/page";
import { BriefingEvidence } from "@/components/agent/BriefingEvidence";
import { WarRoomPickList } from "@/components/agent/WarRoomPickList";
import { ResearchForm, researchPrimary } from "@/components/research/ResearchForm";
import { StockResearch } from "@/components/research/StockResearch";
import { UnderlineTabs } from "@/components/shared/UnderlineTabs";
import { JournalTotals } from "@/components/trade/JournalGlance";
import { TradeComposer } from "@/components/trade/TradeComposer";
import type { Journal } from "@/components/trade/journal";
import { nextSession } from "@/lib/domesticSession";
import { chartQuoteKey } from "@/lib/klineHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AgentPickItem } from "@/types/tradingAgent";

const route = vi.hoisted(() => ({ search: "" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({}),
  useSearchParams: () => new URLSearchParams(route.search),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));

const source = (file: string) => readFileSync(resolve(__dirname, "../..", file), "utf8");
let client: QueryClient;
beforeEach(() => {
  vi.stubGlobal("React", React);
  route.search = "";
  client = new QueryClient();
});
afterEach(() => {
  client.clear();
  vi.unstubAllGlobals();
});

function render(element: React.ReactElement) {
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>{element}</QueryClientProvider>);
  expect(html).not.toMatch(/NaN|Infinity|undefined|\[object Object\]/);
  return html;
}

describe("工作区导航与主题", () => {
  it("共用页签只让当前项进入键盘顺序，保留零计数并以主题色下划线标记", () => {
    const html = render(
      <UnderlineTabs
        items={[{ key: "a", label: "持仓", badge: 0 }, { key: "b", label: "成交" }]}
        activeKey="b"
        ariaLabel="我的交易"
        onChange={vi.fn()}
      />
    );
    expect(html).toMatch(/role="tablist" aria-label="我的交易"/);
    expect(html).toMatch(/aria-selected="false" tabIndex="-1"[^>]*>.*持仓.*>0<\/span>/i);
    expect(html).toMatch(/aria-selected="true" tabIndex="0"[^>]*><span>成交/i);
    const css = source("shared/DeskTabs.module.css");
    expect(css).toMatch(/\[aria-selected="true"\]::after\s*\{[^}]*height: 2px;[^}]*var\(--control-rgb\)/);
    expect(css).toContain("overflow-x: auto");
  });

  it.each(["", "mode=intel"])("精选默认打开今日精选，兼容旧入口 %s", (search) => {
    route.search = search;
    const html = render(<AgentPage />);
    expect(html.match(/role="tab"/g)).toHaveLength(2);
    expect(html).toMatch(/aria-selected="true"[^>]*>[^]*?今日精选/);
    expect(html).toContain("每日简报");
    expect(html).not.toMatch(/简报正文|查看每日简报|我的关注/);
  });

  it.each(["tab=briefs", "mode=brief", "mode=briefs"])("简报直链 %s 首屏展示最新正文", (search) => {
    route.search = search;
    const key = ["agent", "briefings", null];
    client.setQueryData(key, { briefs: [], picks: [], catalysts: [] });
    expect(render(<AgentPage />)).toContain("去问参谋总结今日盘面");
    const row = { slot_kind: "AUCTION_0926", engine_mode: "大模型", title: "竞价观察" };
    client.setQueryData(key, {
      picks: [], catalysts: [],
      briefs: [
        { ...row, brief_id: "old", trade_date: "2026-12-10", summary_md: "前一日正文" },
        { ...row, brief_id: "latest", trade_date: "2026-12-11", summary_md: "## 关注量能变化" },
      ],
    });
    const html = render(<AgentPage />);
    expect(html).toContain('aria-label="简报目录"');
    expect(html).toMatch(/<article[^>]+简报正文[^]*09:26 竞价定格[^]*大模型研判[^]*问参谋深挖这份简报[^]*关注量能变化/);
    expect(html).not.toContain("前一日正文");
  });

  it("市场情报仅有两个主视图，选手热议内只提供三个平级入口", () => {
    const feed = render(<IntelPage />);
    expect(feed.match(/role="tab"/g)).toHaveLength(2);
    expect(feed).toContain("催化快讯");
    expect(feed).toContain("问参谋核对");
    expect(feed).not.toContain("选手热议子视图");
    route.search = "tab=kol";
    const kol = render(<IntelPage />);
    expect(kol).toMatch(/选手热议子视图[^]*热议方向与个股[^]*最新实盘点评[^]*实盘博主胜率榜/);
    expect(kol).not.toMatch(/游资席位|席位胜率榜|后台维护|选手维护|白名单|我的关注/);
  });

  it("AI 精选没有二级导航，个人专项仅保留返回条", () => {
    const brief = render(<AgentPage />);
    expect(brief).not.toMatch(/投研工作区|返回 AI 精选|<nav/);
    for (const [mode, label] of Object.entries({
      study: "研究任务", library: "资料库", methods: "个人方法", memory: "记忆与纪律",
    })) {
      route.search = "mode=" + mode;
      const html = render(<AgentPage />);
      expect(html).not.toContain("投研工作区");
      expect(html.match(/<a /g)).toHaveLength(1);
      expect(html).toMatch(/href="\/agent".*返回 AI 精选/);
      expect(html).toContain("个人投研库 · " + label);
    }
  });

  it("默认四幕与回溯态共用单行导航，单个工作标签不占位", () => {
    const deck = (day: string | null) => render(
      <WorkspaceTabs>
        {(controls) => (
          <FlightDeckBar controls={controls} date={{ day, index: 0, endReview: vi.fn() }} onOpenQuickFill={vi.fn()} />
        )}
      </WorkspaceTabs>
    );
    const current = deck(null);
    const nav = current.match(/<nav[^>]*aria-label="交易日作战导航".*?<\/nav>/)?.[0] ?? "";
    expect(nav.match(/<a /g)).toHaveLength(4);
    expect(nav.match(/aria-current="page"/g)).toHaveLength(1);
    expect(nav).toMatch(/08:45.*早盘竞价.*09:30.*盘中看盘.*选股策略.*15:00.*盘后复盘/);
    const scenes = current.split('aria-label="看盘视图"')[1].split("</div>")[0];
    expect(scenes.match(/<(?:a|button) /g)).toHaveLength(5);
    expect(scenes).toMatch(/今日总览.*总览.*实盘看盘.*看盘.*市场主线.*主线.*连板梯队.*连板.*多股对比.*对比/);
    expect(current).toContain('aria-label="更多工具箱"');
    expect(current).toContain("盘中速记成交 (B)");
    expect(current).not.toMatch(/回溯校准|工作标签/);
    expect(deck("2026-11-20")).toMatch(/data-historical="true".*回溯校准 · 11-20.*返回今日/);
    expect(deck("日期待核")).toContain("回溯校准 · 待核");
  });

  it.each([
    ["screener", "", "选股雷达"], ["screener", "mode=radar", "选股雷达"],
    ["screener", "mode=evolution", "策略进化"], ["agent", "", "AI 精选"],
    ["agent", "tab=briefs", "AI 精选"], ["intel", "tab=kol", "市场情报"],
    ["agent", "mode=study", ""], ["research", "", ""],
  ] as const)("选股策略下的 %s %s 只标记当前视图", (activeView, search, label) => {
    const html = render(
      <WorkspaceTabs>
        {(controls) => <FlightDeckBar controls={{ ...controls, current: { ...controls.current, activeView }, search }}
          date={{ day: null, index: 0, endReview: vi.fn() }} onOpenQuickFill={vi.fn()} />}
      </WorkspaceTabs>
    );
    const group = html.split('aria-label="本幕视图"')[1].split("</div>")[0];
    expect(group).toMatch(/href="\/screener\?mode=radar".*选股雷达.*href="\/agent".*AI 精选.*href="\/intel".*市场情报.*href="\/screener\?mode=evolution".*策略进化/);
    expect(group.match(/aria-current="page"/g) ?? []).toHaveLength(label ? 1 : 0);
    if (label) expect(group).toMatch(new RegExp('aria-current="page"[^>]*>' + label));
    if (activeView === "research") expect(html).toContain("个股研究");
  });

  it("研究主操作和参谋按钮在实色背景上使用主题前景色", () => {
    expect(researchPrimary).toContain("bg-optic");
    expect(researchPrimary).toContain("text-[var(--control-ink)]");
    expect(researchPrimary).not.toMatch(/#|text-white/);
    for (const name of ["AgentWarRoomWorkspace", "WarRoomOverviewTab", "WarRoomConclusionPane"]) {
      const buttons = source(`agent/${name}.tsx`).match(/className="inline-flex [^"]*\bbg-(?:optic|gold) [^"]*"/g) ?? [];
      expect(buttons.length).toBeGreaterThan(0);
      for (const button of buttons) {
        const [, state, tone] = button.match(/(hover:)?bg-(optic|gold) /)!;
        const ink = tone === "gold" ? "text-[var(--gold-ink)]" : "text-[var(--control-ink)]";
        expect(button).toContain((state ?? "") + ink);
        expect(button).not.toMatch(/text-(?:slate|white|black)/);
      }
    }
  });
});

describe("双轨账本", () => {
  it.each([
    ["actual", "buy", "真实记录", "买入", "预计支出", "border-optic/35"],
    ["paper", "sell", "模拟组合", "卖出", "预计收回", "border-gold/40"],
  ] as const)("保留 %s 账户与 %s 方向的独立提示", (account, side, label, action, estimate, tone) => {
    const html = render(
      <TradeComposer
        account={account} side={side} setSide={vi.fn()} plans={[]} initialPlan="" save={vi.fn()}
        pending={false} available={{}} pick={vi.fn()} hidden={false} onDone={vi.fn()}
      />
    );
    expect(html).toContain(tone);
    expect(html).toContain(label);
    expect(html).toContain(`data-side="${side}"`);
    expect(html).toContain(`aria-pressed="true">${action}`);
    expect(html).toContain(estimate);
  });

  it("缺失和非有限盈亏不染色，零成本仍按金额格式展示", () => {
    const data: Journal = {
      account: "actual", revision: 1, as_of: null, daily: {}, plans: [], fills: [],
      cost: 0, unrealized: Infinity, realized: 0, fees_missing: Infinity,
      positions: [{
        symbol: "600000.SH", name: "测试股票", quantity: 100, average: 0,
        close: null, cost: 0, unrealized: null, valuation: null,
      }],
    };
    const html = render(<JournalTotals data={data} />);
    expect(html.match(/<dd /g)).toHaveLength(3);
    expect(html).toContain(">0.00</dd>");
    expect(html.match(/>—<\/dd>/g)).toHaveLength(2);
    expect(html).toContain("部分持仓待核");
    expect(html).not.toMatch(/text-(up|down)/);
  });
});

describe("个股证据与反证", () => {
  it.each([
    [11, "before:bg-up", "+10.00%"],
    [9, "before:bg-down", "-10.00%"],
    [10, "before:bg-gold", "0.00%"],
    [NaN, "before:bg-gold", "--"],
  ] as const)("收盘价 %s 的证据带按二十日线偏离着色", (close, tone, pct) => {
    const { activeSymbol, klineAdjustMode } = useTerminalStore.getInitialState();
    let day = "2026-02-27";
    client.setQueryData(chartQuoteKey(null, activeSymbol, "day", "1y", klineAdjustMode), {
      name: "测试股票", code: "600000", period: "day",
      bars: Array.from({ length: 20 }, () => ({
        iso: (day = nextSession(day)!), c: close, ma20: 10, hasTrades: true, referenceRatio: 1, turnoverYi: 5,
      })),
    });
    const html = render(<StockResearch />);
    const strip = html.match(/<dl .*?<\/dl>/)?.[0] ?? "";
    expect(html).toMatch(/返回看盘.*测试股票.*加入交易计划.*AI 一键深研.*挑战我的逻辑.*强弱回放/);
    expect(strip).toContain(tone);
    expect(strip).toMatch(/最新日线价.*近五日.*偏离二十日线.*成交额/);
    expect(strip.match(/<dd class="font-mono-num/g)).toHaveLength(4);
    expect(strip.split("偏离二十日线")[1]).toContain(`>${pct}</dd>`);
    expect(html).toMatch(/aria-pressed="true">事件与价格/);
    expect(html).toMatch(/aria-pressed="true">[^<]*<svg.*写笔记/);
  });

  it("两项证伪字段位于同一校验区，保留草稿字段名和可选状态", () => {
    const html = render(
      <ResearchForm symbol="600000.SH" horizon="general" keepPeriod={vi.fn()} evidence="" busy={false} onSubmit={vi.fn()} />
    );
    expect(html).toMatch(/一句话核心逻辑.*name="title".*name="thesis".*必须认错的失效位.*引用依据与保存/);
    const box = html.split("必须认错的失效位")[2].split("</section>")[0];
    expect(box).toMatch(/name="deadline".*什么情况会推翻判断.*name="counter".*name="opposing".*已知反证/);
    expect(box).not.toContain("required");
    expect(html).toContain("保存研究档案");
  });
});

describe("盘面和精选列表", () => {
  it("选中行保留独立看图入口，缺价不能渲染为涨跌", () => {
    const pick: AgentPickItem = {
      pick_id: "p", symbol: "600000.SH", name: "测试股票", quant_facts: { price: null, pct_chg: NaN },
      run_id: "r", catalyst_id: "", trade_date: "2026-03-02", industry: "", style_mode: "", grade: "B",
      composite_score: 0, quant_score: 0, catalyst_score: 0, conviction_summary: "",
      bull_points: [], risk_counterpoints: [], strike_low: NaN, strike_high: 0, stop_price: Infinity,
      target_price: 0, rr_ratio: 0, atlas_track_key: "", atlas_part_id: "", arbitration_rule_id: "",
      auto_sync_eligible: false,
    };
    const html = render(
      <WarRoomPickList picks={[pick]} selected={pick.symbol} onSelect={vi.fn()} onInspect={vi.fn()} />
    );
    expect(html).toContain("before:w-[2.5px]");
    expect(html).toContain('aria-pressed="true"');
    expect(html).toContain('title="查看测试股票的走势与情报"');
    expect(html.match(/<button /g)).toHaveLength(2);
    expect(html).not.toMatch(/text-(up|down)/);
  });

  it.each([0, 65, 100, null, -1, 101, NaN, Infinity])("收盘涨跌比 %s 只在有效范围内绘制", (ratio) => {
    const day = "2026-03-02";
    client.setQueryData(["review", "cycle", day], {
      trade_date: day,
      emotion_header: { stage_key: "ebb", pulse_metrics: { red_ratio_pct: ratio } },
    });
    const html = render(<BriefingEvidence day={day} onAsk={vi.fn()} onInspect={vi.fn()} onSwitch={vi.fn()} />);
    expect(html).toContain('data-mood="ebb"');
    if (ratio != null && ratio >= 0 && ratio <= 100) {
      expect(html).toContain(`style="flex:${ratio}"`);
      expect(html).toContain(`style="flex:${100 - ratio}"`);
    } else expect(html).not.toContain('style="flex:');
  });
});
