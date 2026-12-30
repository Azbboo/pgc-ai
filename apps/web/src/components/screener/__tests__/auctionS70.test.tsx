import React, { type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { formatPoolPatternLabel, formatPoolText } from "@/lib/poolLabels";
import { auctionFilters } from "@/lib/screenerQueries";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { AuctionCandidateItem, AuctionMatrixPayload, AuctionOutcomesSummary } from "@/types/callAuction";
import type { StrategyTimelineItem } from "@/types/terminal";
import { EmotionMoodPlayground, MOOD_PROFILES } from "@/components/about/EmotionMoodPlayground";
import { TodayPlanAuctionImportModal } from "@/components/plan/TodayPlanAuctionImportModal";
import { getAuctionRows, LeftAuctionList } from "@/components/workstation/LeftAuctionList";
import { AuctionCandidateCards } from "../AuctionCandidateCards";
import { AuctionPhoneList } from "../AuctionPhoneList";
import { CallAuctionWorkspace } from "../CallAuctionWorkspace";
import { IntradayTimelineRow, signalTag } from "../IntradayTimelineRow";
import { shanghaiDay } from "../auctionPlan";
import { STRATEGY_PILLS, auctionStrategyLabels } from "../auctionTableHelpers";

const navState = vi.hoisted(() => ({ query: "" }));
const initial = vi.hoisted(() => new Map<unknown, unknown>());

vi.mock("react", async (importOriginal) => {
  const react = await importOriginal<typeof React>();
  return { ...react, useState: (value: unknown) => react.useState(initial.get(value) ?? value) };
});
vi.mock("@radix-ui/react-dialog", () => ({
  Root: ({ children }: { children?: ReactNode }) => React.createElement("div", { "data-dialog-root": "true" }, children),
  Trigger: ({ children }: { children?: ReactNode }) => React.createElement("button", { type: "button" }, children),
  Portal: ({ children }: { children?: ReactNode }) => React.createElement("div", { "data-dialog-portal": "true" }, children),
  Overlay: () => null,
  Content: ({ children }: { children?: ReactNode }) => React.createElement("div", { role: "dialog" }, children),
  Title: ({ children }: { children?: ReactNode }) => React.createElement("h2", null, children),
  Description: ({ children }: { children?: ReactNode }) => React.createElement("p", null, children),
  Close: ({ children }: { children?: ReactNode }) => React.createElement("button", { type: "button" }, children),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(navState.query),
}));
vi.mock("@/components/screener/useAuctionPlan", () => ({
  useAuctionPlan: () => ({ plans: null, book: null, pool: null, refresh: vi.fn() }),
}));
vi.mock("@/components/deduction/AuctionJudgePanel", () => ({
  AuctionScenarioDialog: () => React.createElement("button", { "data-testid": "scenario-dialog" }, "情景推演"),
}));
vi.mock("@/components/screener/useAuctionRefresh", () => ({ useAuctionRefresh: vi.fn() }));

type NodeProps = {
  children?: ReactNode;
  disabled?: boolean;
  onClick?: (e?: { stopPropagation?: () => void }) => void;
};
function collectElements(node: ReactNode): ReactElement<NodeProps>[] {
  return React.Children.toArray(node).flatMap((child): ReactElement<NodeProps>[] =>
    React.isValidElement<NodeProps>(child) ? [child, ...collectElements(child.props.children)] : []
  );
}

const today = shanghaiDay();
const oldDay = "2026-12-11";

function mkCand(extra: Partial<AuctionCandidateItem> = {}): AuctionCandidateItem {
  return {
    symbol: "600501.SH", code: "600501", name: "稳健一号", strategy_tags: ["v6_steady"],
    strategy_labels: ["竞价稳健主池"], hunter_score: 84, hunter_grade: "A", sector_name: "商业航天",
    sector_score: 18, peer_rank: 1, seal_state: "none", chg_risk_flag: false, gate_passed: true,
    veto_reasons: [], dual_ai_prob: 86, dual_ai_raw: 85, pro_score: 84, k3_risk: 6, dual_veto: false,
    verdict_tier: "CORE_MEAT", engine_mode: "量化规则视图", m_price: 15.2, auc_pct_chg: 3.1,
    auc_amt_yi: 1.5, auc_vol_ratio: 2.8, auc_to_pre_vol_pct: 4.0, auc_net_wan: 680,
    cur_price: 15.6, cur_pct_chg: 5.8, after_auc_pct: 2.6, quote_status: "LIVE",
    main_pool_rank: 1, is_observation: false, brief: {}, ...extra,
  };
}

const steadyCand = mkCand({
  symbol: "600501.SH", code: "600501", name: "稳健一号", hunter_score: 81,
  ...({ v6_score: 88.5 } as Partial<AuctionCandidateItem>),
});
const resonanceCand = mkCand({
  symbol: "600502.SH", code: "600502", name: "共振二号",
  strategy_tags: ["v6_steady", "r08_weak_to_strong"],
  strategy_labels: ["竞价猎手抢筹", "主线分歧弱转强"], hunter_score: 86, main_pool_rank: 2,
});
const legacyV6Cand = mkCand({
  symbol: "600503.SH", code: "600503", name: "旧签正例",
  strategy_tags: ["auction_hunter"], strategy_labels: ["竞价猎手抢筹"], hunter_score: 82, main_pool_rank: 3,
});
const obsCand = mkCand({
  symbol: "002901.SZ", code: "002901", name: "混入观察股", strategy_tags: ["r09_anti_nuke"],
  strategy_labels: ["断板低开防核反抽"], hunter_score: 76, verdict_tier: "WATCH", is_observation: true, main_pool_rank: null,
});
const supCand = mkCand({
  symbol: "300902.SZ", code: "300902", name: "混入补充股", strategy_tags: ["sector_supplement"],
  strategy_labels: ["板块领涨补充"], hunter_score: 79, verdict_tier: "WATCH", is_sector_supplement: true, main_pool_rank: null,
});
const lockedCand = mkCand({
  symbol: "600903.SH", code: "600903", name: "混入一字股", strategy_tags: ["locked_limit"],
  strategy_labels: ["一字风向标"], hunter_score: 95, verdict_tier: "LOCKED_LIMIT", main_pool_rank: null,
});

function mkMatrix(extra: Partial<AuctionMatrixPayload> = {}): AuctionMatrixPayload {
  return {
    trade_date: today, phase: "FROZEN_0925", phase_label: "09:25 已定格", is_frozen: true,
    is_historical_replay: false, engine_mode: "量化规则视图", emotion: {}, sector_board: [],
    nuclear_warnings: [], overheat_warnings: [], locked_limit_bellwethers: [lockedCand],
    strategy_counts: { all: 2, v6_steady: 2, r08_weak_to_strong: 1, auction_hunter: 0 },
    candidates: [steadyCand, resonanceCand], calibration_summary: {}, scorer_version: "v6",
    recoverable_original: true, observation_items: [], display_state: "frozen",
    is_observation_only_day: false, ai_status: "ready", ai_status_label: "AI 双通道已就绪",
    ...extra,
  };
}

const sampleOutcomes = {
  days: 30, total: 120, actual_days: 20, first_date: "2026-11-18", last_date: "2026-12-28",
  big_meat_rate: 45.2, avg_t0_o2c: 1.4, avg_t1_close: 2.1, items: [], bands: [],
  v6: { days: 30, total: 12, actual_days: 2, big_meat_rate: 25.0, avg_t1_close_from_auc: 1.2, items: [] },
} as unknown as AuctionOutcomesSummary;

let client: QueryClient;

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, getSnapshot) => getSnapshot());
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  navState.query = "";
  useTerminalStore.setState(useTerminalStore.getInitialState());
  useAuthStore.setState({
    ...useAuthStore.getInitialState(),
    authUser: { user_id: "u_admin", username: "admin", role: "admin" } as never,
    accessToken: "tok",
  });
});

afterEach(() => {
  initial.clear();
  client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function renderWorkspace(matrix: AuctionMatrixPayload, selectedDate = "", strategy = "all") {
  client.setQueryData(["auction", "matrix", selectedDate, strategy, null], matrix);
  client.setQueryData(["auction", "dates", 60], { latest_date: today, dates: [] });
  client.setQueryData(["auction", "outcomes", 30, "v6"], sampleOutcomes);
  client.setQueryData(["auction", "outcomes", 30, "v5"], sampleOutcomes);
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <CallAuctionWorkspace selectedDate={selectedDate} setSelectedDate={vi.fn()} onSelectStock={vi.fn()} onAddToPool={vi.fn()} />
    </QueryClientProvider>
  );
}

describe("PGC-S70 旧链接归一化与 V6 双胶囊解耦", () => {
  it("前置归一化三个退役参数至 all，保留 r08_weak_to_strong 与板块参数", () => {
    for (const retired of ["auction_hunter", "r03_leader_relay", "r09_anti_nuke"]) {
      const parsed = auctionFilters(new URLSearchParams(`auctionScene=${retired}&auctionSector=T_AI`));
      expect(parsed.strategyFilter).toBe("all");
      expect(parsed.selectedSector).toBe("T_AI");
    }
    const res = auctionFilters(new URLSearchParams("auctionScene=r08_weak_to_strong&auctionSector=T_AI"));
    expect(res.strategyFilter).toBe("r08_weak_to_strong");
    expect(res.selectedSector).toBe("T_AI");
  });

  it("V6 仅渲染 2 枚胶囊，标签字典按角色投影且不裸透传旧称", () => {
    expect(STRATEGY_PILLS).toEqual([
      { key: "all", label: "全部主池" },
      { key: "r08_weak_to_strong", label: "弱转强共振" },
    ]);
    expect(auctionStrategyLabels(legacyV6Cand)).toEqual(["竞价稳健主池"]);
    expect(auctionStrategyLabels(resonanceCand)).toEqual(["竞价稳健主池", "弱转强共振"]);
    expect(auctionStrategyLabels(lockedCand)).toEqual(["一字风向标"]);
    expect(auctionStrategyLabels(supCand)).toEqual(["板块领涨补充"]);
    expect(auctionStrategyLabels(obsCand)).toEqual(["低开观察"]);
    expect(auctionStrategyLabels({ ...obsCand, strategy_tags: ["observation"] })).toEqual(["竞价观察"]);

    const v6Html = renderWorkspace(mkMatrix());
    expect(v6Html).toContain("全部主池");
    expect(v6Html).toContain("弱转强共振");
    expect(v6Html).toContain("量化 89");
    expect(v6Html).not.toContain("猎手");
    expect(v6Html).not.toContain("主线龙头温和接力");
    expect(v6Html).not.toContain("断板低开防核反抽");
  });

  it("历史 V5 归档日隐藏旧五胶囊，带 r08_weak_to_strong 展示可清除的历史弱转强筛选与最近已结样本", () => {
    navState.query = "auctionScene=r08_weak_to_strong";
    const v5Hist = mkMatrix({
      trade_date: oldDay, scorer_version: "v5", is_historical_replay: true,
      ai_status: "historical", ai_status_label: "历史旧口径只读归档", candidates: [legacyV6Cand],
    });
    const html = renderWorkspace(v5Hist, oldDay, "r08_weak_to_strong");
    expect(html).toContain("历史旧口径只读归档");
    expect(html).toContain("历史弱转强筛选");
    expect(html).toContain("最近已结样本");
    expect(html).not.toContain("全部主池");
    expect(html).not.toContain("猎手");
    expect(html).not.toContain("scenario-dialog");
  });
});

describe("PGC-S70 动作闸门、结构化入计划来源与左栏/导入隔离", () => {
  it("桌面与手机点击加入预案按成员结构化传 v6_steady / r08_weak_to_strong，绝不硬编码 auction_hunter", () => {
    const onAdd = vi.fn();
    function DesktopProbe() {
      const tree = AuctionCandidateCards({
        candidates: [steadyCand, resonanceCand], tradeDate: today, strategyFilter: "all",
        strategyCounts: { all: 2, r08_weak_to_strong: 1 }, onChangeStrategyFilter: vi.fn(),
        selectedSectorName: null, onClearSector: vi.fn(), plans: null, pool: null,
        isHistoricalReplay: false, preview: false, onSelectStock: vi.fn(), onAddToPool: onAdd,
      });
      collectElements(tree)
        .filter((el) => el.type === "button" && React.Children.toArray(el.props.children).includes("待买预案"))
        .forEach((btn) => btn.props.onClick?.({ stopPropagation: vi.fn() }));
      return tree;
    }
    renderToStaticMarkup(<DesktopProbe />);
    expect(onAdd).toHaveBeenNthCalledWith(1, "600501.SH", "09:25 竞价精选", "v6_steady");
    expect(onAdd).toHaveBeenNthCalledWith(2, "600502.SH", "09:25 竞价弱转强", "r08_weak_to_strong");

    onAdd.mockClear();
    function PhoneProbe({ symbol }: { symbol: string }) {
      const tree = AuctionPhoneList({
        tradeDate: today, items: [steadyCand, resonanceCand], plans: null, pool: null,
        historical: false, preview: false, sortKey: "score", ascending: false, sort: vi.fn(),
        expanded: symbol, toggle: vi.fn(), loading: false, history: null, trace: null,
        inspect: vi.fn(), add: onAdd,
      });
      collectElements(tree)
        .find((el) => el.type === "button" && el.props.children === "加入待买预案")
        ?.props.onClick?.({ stopPropagation: vi.fn() });
      return tree;
    }
    renderToStaticMarkup(<PhoneProbe symbol="600501.SH" />);
    renderToStaticMarkup(<PhoneProbe symbol="600502.SH" />);
    expect(onAdd).toHaveBeenNthCalledWith(1, "600501.SH", "09:25 竞价精选", "v6_steady");
    expect(onAdd).toHaveBeenNthCalledWith(2, "600502.SH", "09:25 竞价弱转强", "r08_weak_to_strong");
  });

  it("同日旧 V5（含 pending 热缓存）、刷新失败残留旧数据与损坏归档禁用管理员按钮与全部写动作", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(`${today}T10:00:00+08:00`));
    const sameDayV5 = mkMatrix({
      trade_date: today, scorer_version: "v5", is_historical_replay: false,
      ai_status: "pending", ai_status_label: "量化秒出 · AI 评分中", candidates: [legacyV6Cand],
    });
    const html = renderWorkspace(sameDayV5);
    expect(html).toContain("历史旧口径只读归档");
    expect(html).not.toContain("AI 评分中");
    expect(html).not.toContain("scenario-dialog");
    expect(html).not.toContain("待买预案");
    expect(html).toMatch(/disabled=""[^>]*>.*手动定格/);

    const corrupted = mkMatrix({ trade_date: today, scorer_version: "v6", display_state: "corrupted_archive", candidates: [] });
    const corruptHtml = renderWorkspace(corrupted);
    expect(corruptHtml).not.toContain("scenario-dialog");
    expect(corruptHtml).toMatch(/disabled=""[^>]*>.*手动定格/);

    // Simulate refresh failure while cached V6 data remains in QueryClient
    client.setQueryData(["auction", "matrix", "", "all", null], mkMatrix());
    const q = client.getQueryCache().find({ queryKey: ["auction", "matrix", "", "all", null] });
    q?.setState({ ...q.state, status: "error", error: new Error("network down"), fetchStatus: "idle" });
    const staleErrHtml = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <CallAuctionWorkspace selectedDate="" setSelectedDate={vi.fn()} onSelectStock={vi.fn()} onAddToPool={vi.fn()} />
      </QueryClientProvider>
    );
    expect(staleErrHtml).toContain("更新中断，显示上次记录");
    expect(staleErrHtml).not.toContain("scenario-dialog");
    expect(staleErrHtml).toMatch(/disabled=""[^>]*>.*手动定格/);
    expect(staleErrHtml).toMatch(/disabled=""[^>]*>.*?待买预案<\/button>/);
    vi.useRealTimers();
  });

  it("左栏保留版本标记，V6 短显稳健，同日 V5 无进行中徽标或战术入口，刷新失败只读", async () => {
    vi.spyOn(callAuctionApi, "getAuctionMatrix").mockResolvedValue(mkMatrix({ candidates: [legacyV6Cand, steadyCand] }));
    const v6Rows = await getAuctionRows("matrix", "selected");
    expect((v6Rows as { scorer_version?: string }).scorer_version).toBe("v6");
    client.setQueryData(["market", "auction-list", "matrix", "selected"], v6Rows);
    const renderLeft = () => renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <LeftAuctionList mode="matrix" broken="selected" setMode={vi.fn()} setBroken={vi.fn()} order={null} onOrder={vi.fn()} onSelect={vi.fn()} />
      </QueryClientProvider>
    );
    const v6Html = renderLeft();
    expect(v6Html).toContain("稳健");
    expect(v6Html).toContain("落入战术带");
    expect(v6Html).not.toContain("猎手");

    // Refresh error retaining cached V6 rows -> tactical action must disappear
    const leftQ = client.getQueryCache().find({ queryKey: ["market", "auction-list", "matrix", "selected"] });
    leftQ?.setState({ ...leftQ.state, status: "error", error: new Error("fail"), fetchStatus: "idle" });
    expect(renderLeft()).not.toContain("落入战术带");

    vi.spyOn(callAuctionApi, "getAuctionMatrix").mockResolvedValue(mkMatrix({
      scorer_version: "v5", ai_status: "pending", ai_status_label: "量化秒出 · AI 评分中", candidates: [legacyV6Cand],
    }));
    client.clear();
    client.setQueryData(["market", "auction-list", "matrix", "selected"], await getAuctionRows("matrix", "selected"));
    const v5Html = renderLeft();
    expect(v5Html).toContain("历史旧口径只读归档");
    expect(v5Html).not.toContain("AI 评分中");
    expect(v5Html).not.toContain("落入战术带");
    expect(v5Html).not.toContain("猎手");
  });

  it("TodayPlanAuctionImportModal 仅接受同日 V6 主池并排除混入观察/补充/一字行，V5 与错日只读", () => {
    const mixedV6 = mkMatrix({ trade_date: today, scorer_version: "v6", candidates: [steadyCand, legacyV6Cand, obsCand, supCand, lockedCand] });
    client.setQueryData(["auction", "matrix", today, "all", null], mixedV6);
    initial.set(false, true);
    const v6Html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanAuctionImportModal day={today} busy={false} save={vi.fn()} />
      </QueryClientProvider>
    );
    expect(v6Html).toContain("稳健一号");
    expect(v6Html).toContain("88.5 分");
    expect(v6Html).toContain("旧签正例");
    expect(v6Html).not.toContain("混入观察股");
    expect(v6Html).not.toContain("混入补充股");
    expect(v6Html).not.toContain("混入一字股");

    client.setQueryData(["auction", "matrix", oldDay, "all", null], mkMatrix({
      trade_date: oldDay, scorer_version: "v5", is_historical_replay: true, candidates: [legacyV6Cand],
    }));
    const v5Html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanAuctionImportModal day={oldDay} busy={false} save={vi.fn()} />
      </QueryClientProvider>
    );
    expect(v5Html).toContain("历史旧口径只读归档");
    expect(v5Html).not.toContain('type="checkbox"');

    client.setQueryData(["auction", "matrix", "2026-12-28", "all", null], mkMatrix({ trade_date: today, scorer_version: "v6" }));
    const mismatchHtml = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanAuctionImportModal day="2026-12-28" busy={false} save={vi.fn()} />
      </QueryClientProvider>
    );
    expect(mismatchHtml).toContain("日期与当前预案日不一致");
    expect(mismatchHtml).not.toContain('type="checkbox"');
  });
});

describe("PGC-S70 计划标签纯汉字映射与系统文案清零", () => {
  it("poolLabels 支持 v6_steady 与旧中文定向映射，不改写用户手写笔记", () => {
    expect(formatPoolPatternLabel("v6_steady")).toBe("竞价稳健");
    expect(formatPoolPatternLabel("v6_steady")).toMatch(/^[\p{Script=Han}]+$/u);
    expect(formatPoolPatternLabel("auction_hunter")).toBe("竞价精选");
    expect(formatPoolPatternLabel("竞价猎手抢筹")).toBe("竞价精选");
    expect(formatPoolPatternLabel("09:25 竞价猎手")).toBe("09:25 竞价精选");
    expect(formatPoolText("个人手写笔记：保持波段猎手心态")).toBe("个人手写笔记：保持波段猎手心态");
  });

  it("情绪交互区与时间轴历史短名清零竞价猎手", () => {
    expect(MOOD_PROFILES.find((m) => m.key === "start")?.focusStrategies).toContain("09:25 竞价精选");
    const moodHtml = renderToStaticMarkup(<EmotionMoodPlayground activeMood="start" onChangeMood={vi.fn()} />);
    expect(moodHtml).toContain("09:25 竞价精选");
    expect(moodHtml).not.toContain("猎手");

    const rowItem = {
      trade_date: oldDay, symbol: "600100.SH", name: "样本甲", code: "600100", industry: "机械",
      strategy_id: "vol_breakout", strategy_track: "short", first_grade: "A", first_score: 84,
      first_signal_tag: "放量突破", first_reason: "量价齐升", segment_key: "MORNING_EARLY",
      first_seen_at: "09:42", first_price: 18.4, first_pct_chg: 4.12, latest_price: 19.48,
      latest_pct_chg: 10, after_trigger_pct: 5.87, max_gain_after_pct: 6.42, peak_at: "",
      peak_price_after: 19.58, trough_at: "10:28", trough_price_after: 18.24, max_drawdown_after_pct: -0.85,
      last_seen_at: "11:00", last_active_at: "11:00", status: "ACTIVE", hit_count: 1, reentry_count: 0,
      streak_count: 1, exited_at: "", max_score: 84, close_price: null, close_pct_chg: null,
      close_after_trigger_pct: null, t1_close_price: null, t1_after_trigger_pct: null, updated_at: "11:00",
      events: [{ at: "09:42", type: "FIRST_HIT", price: 18.4, pct_chg: 4.12 }],
      strategy_trail: [{
        strategy_id: "auction_hunter", short_name: "竞价猎手", first_seen_at: "09:25",
        first_price: 18.4, first_pct_chg: 4.12, status: "ACTIVE", score: 84,
      }],
    } as StrategyTimelineItem;
    expect(signalTag(rowItem)).toContain("竞价精选");
    expect(signalTag(rowItem)).not.toContain("猎手");
    const rowHtml = renderToStaticMarkup(
      <IntradayTimelineRow
        item={rowItem}
        actions={{ analyzing: false, inPoolSet: new Set(), onSelectStock: vi.fn(), onAddBattlePlan: vi.fn() }}
        aggregate
        closed={false}
      />
    );
    expect(rowHtml).toContain("09:25 竞价精选");
    expect(rowHtml).not.toContain("猎手");
  });
});
