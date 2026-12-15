import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SOPWizard } from "@/components/deduction/SOPWizard";
import { TomorrowPickStrip } from "@/components/deduction/TomorrowPickStrip";
import { persistSopPicks } from "@/lib/sopSync";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { PlayScriptData } from "@/types/review";
import type { AgentPickItem } from "@/types/tradingAgent";
import { WarRoomOverviewTab } from "../WarRoomOverviewTab";
import { SetupPills } from "../SetupControls";
import { pickSetup } from "../pickSetup";

vi.mock("next/navigation", () => ({ useRouter: () => ({}), useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/sopSync", () => ({ persistSopPicks: vi.fn(async () => true) }));

const day = "2026-12-11";
const labels = ["趋势首动", "分歧低吸", "前排接力"];
const picks: AgentPickItem[] = ["TREND_BREAKOUT", "PULLBACK_DIP", "BOARD_RELAY"].map((setup_type, i) => ({
  setup_type, setup_label: labels[i], setup_reason: ["观察量能", "回踩均线", "关注承接"][i],
  pick_id: "pick" + i, symbol: "60000" + i + ".SH", name: ["首动样本", "低吸样本", "接力样本"][i],
  quant_facts: { price: 10, pct_chg: [4.63, -1.21, 9.99][i], boards: i === 2 ? 2 : 0, candidate_sources: [] },
  run_id: "run", catalyst_id: i === 2 ? "b" : "a", trade_date: day, industry: "百货", style_mode: "",
  grade: i === 0 ? "S" : "A", composite_score: 0, quant_score: 0, catalyst_score: 0, conviction_summary: "",
  bull_points: [], risk_counterpoints: [], strike_low: 9, strike_high: 10, stop_price: 8, target_price: 12,
  rr_ratio: 1, atlas_track_key: "", atlas_part_id: "", arbitration_rule_id: "", auto_sync_eligible: false,
}));
const script: PlayScriptData = {
  headline: "当日剧本", regime_preset: "启动试错", main_theme_line: "零售主线", market_read: "",
  first_hand_plan: "", second_hand_plan: "", avoid_list_note: "", full_review_text: "",
  anchors: [{ symbol: "600099.SH", code: "600099", name: "高标样本", role: "高度", boards: 5,
    pct_chg: 10, amount_yi: 1, watch_point: "观察竞价" }],
};
const onSelectPick = vi.fn();
const toast = vi.fn();
let client: QueryClient;

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  vi.stubGlobal("window", { matchMedia: () => ({ matches: true }) });
  useAuthStore.getState().setAuth({ user_id: "one", username: "one", display_name: "甲", role: "trader" }, "session");
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), sopPicks: ["600100.SH"], pushToast: toast });
  client = new QueryClient();
  client.setQueryData(["advisor", "one", "review", day], { trade_date: day, items: picks });
});
afterEach(() => {
  client.clear();
  useAuthStore.getState().clearAuth();
  useTerminalStore.setState(useTerminalStore.getInitialState());
  vi.restoreAllMocks();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

function render(node: React.ReactElement) {
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
  expect(html).not.toMatch(/TREND_BREAKOUT|PULLBACK_DIP|BOARD_RELAY|NaN|Infinity|undefined|\[object Object\]/);
  return html;
}

function overview() {
  return WarRoomOverviewTab({
    gate: null, briefs: [], loading: false, picks, selectedPick: picks[0], selectedCatalyst: null,
    catalysts: ["a", "b"].map((id) => ({
      catalyst_id: id, title: id === "a" ? "零售主线" : "其他主线", themes: [], summary: "", trade_date: day,
      run_id: "", event_type: "", strength: "", direction: "", atlas_track_key: "", atlas_part_id: "", evidence_item_ids: [],
    })),
    stockVerdict: null, focusedSymbol: "", focusedName: "", actingKey: "", onSelectPick,
    onPickAction: vi.fn(), onDirectAddPool: vi.fn(), onDirectAddWatchlist: vi.fn(), onInspectStock: vi.fn(),
    onJumpWatchChart: vi.fn(), onAskFocusedStock: vi.fn(), onAskPrompt: vi.fn(),
    onOpenBriefsDrawer: vi.fn(), onSwitchTab: vi.fn(),
  });
}

function findClick(node: React.ReactNode, label: string): (() => void) | undefined {
  for (const child of React.Children.toArray(node)) {
    if (!React.isValidElement<{ children?: React.ReactNode; title?: string; onClick?: () => void }>(child)) continue;
    if (child.type === SetupPills) {
      return findClick(SetupPills(child.props as React.ComponentProps<typeof SetupPills>), label);
    }
    const { children, title, onClick } = child.props;
    if (child.type === "button" && (title === label || React.Children.toArray(children).includes(label))) return onClick;
    const nested = findClick(children, label);
    if (nested) return nested;
  }
}

// Run each click in a render pass so React applies the real component state updates in Node.
function interact(view: () => React.ReactNode, ...actions: string[]) {
  function Probe() {
    const tree = view();
    const label = actions.shift();
    if (label) {
      const click = findClick(tree, label);
      if (!click) throw Error("找不到按钮 " + label);
      click();
    }
    return tree;
  }
  return render(<Probe />);
}

const tomorrow = () => TomorrowPickStrip({ tradeDate: day, onAdd: vi.fn() });

describe("明日备选与研究总览", () => {
  it("同步定性保留原有关注，只有手动点击才保存风向标", async () => {
    const spy = vi.spyOn(React, "createElement");
    const html = render(<SOPWizard tradeDate={day} playScript={script} />);
    expect(html).toContain("明早 09:25 情绪风向标（看盘锚定 · 不作追高买点）");
    expect(html).toContain("公开研判 · 明日备选");
    for (const label of labels) expect(html).toContain(">" + label + "</span>");
    const click = (label: string) => {
      const button = spy.mock.calls.find(([tag, , ...children]) => tag === "button" && children.includes(label));
      return (button?.[1] as { onClick: () => void }).onClick();
    };
    click("同步定性");
    expect(useTerminalStore.getState()).toMatchObject({
      sopRegime: script.regime_preset, sopTheme: script.main_theme_line, sopPicks: ["600100.SH"],
    });
    expect(toast).toHaveBeenCalledWith(expect.objectContaining({
      title: "已同步当日情绪定性与主线（风向标仅作看盘锚定，未自动加入关注池）",
    }));
    expect(persistSopPicks).not.toHaveBeenCalled();
    await click("关注");
    expect(persistSopPicks).toHaveBeenCalledWith("session", ["600099.SH"]);
  });

  for (const [name, view] of [["复盘", tomorrow], ["研判", overview]] as const) {
    it(name + "的三个分组、计数和全部切换一致", () => {
      const html = interact(view);
      expect(html).toContain("全部 <span class=\"font-mono-num\">3</span>");
      expect(html).toContain("+4.63%");
      expect(html).toContain("-1.21%");
      expect(html).toContain(">2板<");
      expect(html).not.toContain(">0板<");
      labels.forEach((label, i) => {
        expect(html).toContain(label + ' <span class="font-mono-num">1</span>');
        expect(html).toContain(">" + label + "</span>");
        const selected = interact(view, label);
        expect(selected).toContain('aria-pressed="true"');
        expect(selected).toContain(picks[i].setup_reason);
        picks.forEach((pick, j) => expect(selected.includes(pick.name)).toBe(i === j));
        if (view === overview) expect(selected.split(">" + label + "</span>")).toHaveLength(3);
      });
      const all = interact(view, "分歧低吸", "全部");
      for (const pick of picks) expect(all).toContain(pick.name);
    });
  }

  it("主线内计数，交集为空时不泄露旧结论，并可恢复全部", () => {
    const filtered = interact(overview, "零售主线", "分歧低吸");
    expect(filtered).toContain("低吸样本");
    expect(filtered).not.toMatch(/接力样本|首动样本/);
    expect(filtered).toMatch(/disabled=""[^>]*>前排接力 .*?>0<\/span>/);
    expect(onSelectPick).toHaveBeenCalledWith(picks[1]);
    const none = interact(overview, "前排接力", "零售主线");
    expect(none).toContain("当前筛选下暂无精选标的");
    expect(none).not.toMatch(/接力样本|首动样本|低吸样本/);
    const reset = interact(overview, "前排接力", "零售主线", "查看全部精选");
    for (const pick of picks) expect(reset).toContain(pick.name);
  });

  it("历史快照优先取留档分类，缺失时只按当日证据回退，不直接展示未知值", () => {
    const legacy = { ...picks[0], setup_type: "UNKNOWN", setup_label: "", setup_reason: "仅作 BOARD_RELAY" };
    expect(pickSetup({ ...legacy, quant_facts: { setup_type: "PULLBACK_DIP", boards: 3 } }).label).toBe("分歧低吸");
    expect(pickSetup({ ...legacy, quant_facts: { had_recent_zt_5d: true } }).key).toBe("PULLBACK_DIP");
    expect(pickSetup({ ...legacy, quant_facts: { boards: "2" } }).key).toBe("BOARD_RELAY");
    expect(pickSetup({ ...legacy, quant_facts: { pct_chg: 9.98 } }).key).toBe("BOARD_RELAY");
    expect(pickSetup(legacy).label).toBe("趋势首动");
    expect(pickSetup(legacy).reason).not.toContain("BOARD_RELAY");
  });
});
