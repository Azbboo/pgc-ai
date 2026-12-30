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
import { AuctionStockDetailPanel } from "../AuctionStockDetailPanel";
import { CallAuctionWorkspace } from "../CallAuctionWorkspace";
import { IntradayTimelineRow, signalTag } from "../IntradayTimelineRow";
import {
  auctionImportSnapshotKey,
  canRunLiveAuctionActions,
  filterV6ImportCandidates,
  isV6MainPoolCandidate,
  leftAuctionShortStrategy,
  resolveAuctionPlanSource,
} from "../auctionPresentation";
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
  onClick?: (e?: { stopPropagation?: () => void; preventDefault?: () => void }) => void;
  onClickCapture?: (e?: { stopPropagation?: () => void; preventDefault?: () => void }) => void;
};
function collectElements(node: ReactNode): ReactElement<NodeProps>[] {
  return React.Children.toArray(node).flatMap((child): ReactElement<NodeProps>[] =>
    React.isValidElement<NodeProps>(child) ? [child, ...collectElements(child.props.children)] : []
  );
}

// Fixed verified trading day from CN_CASH_SESSIONS (independent of host clock / weekend).
const FIXED_DAY = "2026-12-30";
const FIXED_NOW = new Date("2026-12-30T10:00:00+08:00");
const OLD_DAY = "2026-12-11";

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

const steadyCand = mkCand({ symbol: "600501.SH", code: "600501", name: "稳健一号", hunter_score: 81, v6_score: 88.5 });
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
    trade_date: FIXED_DAY, phase: "FROZEN_0925", phase_label: "09:25 已定格", is_frozen: true,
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
  vi.useFakeTimers();
  vi.setSystemTime(FIXED_NOW);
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
  vi.useRealTimers();
});

function renderWorkspace(matrix: AuctionMatrixPayload, selectedDate = "", strategy = "all") {
  client.setQueryData(["auction", "matrix", selectedDate, strategy, null], matrix);
  client.setQueryData(["auction", "dates", 60], { latest_date: FIXED_DAY, dates: [] });
  client.setQueryData(["auction", "outcomes", 30, "v6"], sampleOutcomes);
  client.setQueryData(["auction", "outcomes", 30, "v5"], sampleOutcomes);
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <CallAuctionWorkspace selectedDate={selectedDate} setSelectedDate={vi.fn()} onSelectStock={vi.fn()} onAddToPool={vi.fn()} />
    </QueryClientProvider>
  );
}

describe("PGC-S70 旧链接归一化、V6 双胶囊与历史 V5 空态清除", () => {
  it("前置归一化三个退役参数至 all，保留 r08_weak_to_strong 与板块参数", () => {
    for (const retired of ["auction_hunter", "r03_leader_relay", "r09_anti_nuke"]) {
      const parsed = auctionFilters(new URLSearchParams(`auctionScene=${retired}&auctionSector=T_AI`));
      expect(parsed).toEqual({ strategyFilter: "all", selectedSector: "T_AI" });
    }
    expect(auctionFilters(new URLSearchParams("auctionScene=r08_weak_to_strong&auctionSector=T_AI"))).toEqual({
      strategyFilter: "r08_weak_to_strong", selectedSector: "T_AI",
    });
  });

  it("V6 仅渲染 2 枚胶囊；S70-R0-06 四类边界输入统一结构化角色判定", () => {
    expect(STRATEGY_PILLS).toEqual([
      { key: "all", label: "全部主池" },
      { key: "r08_weak_to_strong", label: "弱转强共振" },
    ]);
    // 1. V5 tags=null with raw English IDs in strategy_labels -> neutral Chinese, never raw IDs
    const v5RawIds = mkCand({ strategy_tags: null as unknown as string[], strategy_labels: ["auction_hunter", "r03_leader_relay"] });
    expect(auctionStrategyLabels(v5RawIds, "v5")).toEqual(["竞价精选", "主线龙头温和接力"]);
    expect(leftAuctionShortStrategy(v5RawIds, "v5")).toBe("精选");
    const v5Unknown = mkCand({ strategy_tags: null as unknown as string[], strategy_labels: ["unknown_raw_id"] });
    expect(auctionStrategyLabels(v5Unknown, "v5")).toEqual(["历史竞价"]);
    expect(leftAuctionShortStrategy(v5Unknown, "v5")).toBe("历史竞价");

    // 2. V6 v6_steady with legacy resonance copy but NO r08 tag -> NO resonance appended!
    const v6NoR08Tag = mkCand({ strategy_tags: ["v6_steady"], strategy_labels: ["主线分歧弱转强"] });
    expect(auctionStrategyLabels(v6NoR08Tag, "v6")).toEqual(["竞价稳健主池"]);
    expect(leftAuctionShortStrategy(v6NoR08Tag, "v6")).toBe("稳健");
    expect(resolveAuctionPlanSource(v6NoR08Tag)?.sourceStrategy).toBe("v6_steady");

    // 3. V6 r09_anti_nuke missing is_observation boolean -> observation role, never main pool!
    const v6R09NoBool = mkCand({ strategy_tags: ["r09_anti_nuke"], is_observation: undefined, main_pool_rank: null });
    expect(auctionStrategyLabels(v6R09NoBool, "v6")).toEqual(["低开观察"]);
    expect(leftAuctionShortStrategy(v6R09NoBool, "v6")).toBe("低开观察");
    expect(isV6MainPoolCandidate(v6R09NoBool)).toBe(false);
    expect(resolveAuctionPlanSource(v6R09NoBool)).toBeNull();

    // 4. V6 retired r03_leader_relay only or empty tags without main_pool_rank -> readonly, excluded from import
    const v6R03Only = mkCand({ strategy_tags: ["r03_leader_relay"], main_pool_rank: 1 });
    const v6NoProof = mkCand({ strategy_tags: [], main_pool_rank: null });
    for (const bad of [v6R03Only, v6NoProof]) {
      expect(isV6MainPoolCandidate(bad)).toBe(false);
      expect(resolveAuctionPlanSource(bad)).toBeNull();
    }
    expect(filterV6ImportCandidates(mkMatrix({ candidates: [steadyCand, legacyV6Cand, v6R09NoBool, v6R03Only, v6NoProof] }))
      .map((c) => c.symbol)).toEqual(["600501.SH", "600503.SH"]);

    const v6Html = renderWorkspace(mkMatrix());
    expect(v6Html).toContain("全部主池");
    expect(v6Html).toContain("弱转强共振");
    expect(v6Html).toContain("量化 89");
    expect(v6Html).not.toContain("猎手");
  });

  it("S70-R0-07 历史 V5 正常与 display_state=empty 资料不足空态均保留可清除的历史弱转强筛选", () => {
    navState.query = "auctionScene=r08_weak_to_strong";
    const v5Hist = mkMatrix({
      trade_date: OLD_DAY, scorer_version: "v5", is_historical_replay: true,
      ai_status: "historical", ai_status_label: "历史旧口径只读归档", candidates: [legacyV6Cand],
    });
    const html = renderWorkspace(v5Hist, OLD_DAY, "r08_weak_to_strong");
    expect(html).toContain("历史旧口径只读归档");
    expect(html).toContain("历史弱转强筛选");
    expect(html).toContain("最近已结样本");
    expect(html).not.toContain("全部主池");

    // Backend display_state="empty" for V5 with unverifiable frozen prices
    const v5Empty = mkMatrix({
      trade_date: OLD_DAY, scorer_version: "v5", is_historical_replay: true, is_frozen: false,
      display_state: "empty", phase_label: "历史旧口径只读归档 · 资料不足",
      candidates: [], locked_limit_bellwethers: [], sector_board: [], strategy_counts: { all: 0 },
    });
    const emptyHtml = renderWorkspace(v5Empty, OLD_DAY, "r08_weak_to_strong");
    expect(emptyHtml).toContain('data-display-state="empty"');
    expect(emptyHtml).toContain("历史旧口径只读归档 · 资料不足");
    expect(emptyHtml).toContain("历史弱转强筛选");
    expect(emptyHtml).not.toContain("猎手");
  });
});

describe("PGC-S70 动作闸门、详情次级入口、日期强校与导入往返清空", () => {
  it("桌面与手机按成员传 v6_steady / r08_weak_to_strong；S70-R0-03 详情次级推演服从只读态与行资格", () => {
    const onAdd = vi.fn();
    function DesktopProbe() {
      const tree = AuctionCandidateCards({
        candidates: [steadyCand, resonanceCand], tradeDate: FIXED_DAY, strategyFilter: "all",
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

    // Normal V6 detail panel renders secondary tactical launch
    const okDetail = renderToStaticMarkup(
      <AuctionStockDetailPanel item={resonanceCand} history={null} trace={null} loading={false} historical={false} canLaunchTactical />
    );
    expect(okDetail).toContain("战术推演");

    // Refresh error (canLaunchTactical=false while historical=false) hides secondary tactical launch
    const errDetail = renderToStaticMarkup(
      <AuctionStockDetailPanel item={resonanceCand} history={null} trace={null} loading={false} historical={false} canLaunchTactical={false} />
    );
    expect(errDetail).not.toContain("战术推演");

    // Non-main-pool rows (obs / sup / locked) never render secondary tactical launch even if historical=false
    for (const nonMain of [obsCand, supCand, lockedCand]) {
      const html = renderToStaticMarkup(
        <AuctionStockDetailPanel item={nonMain} history={null} trace={null} loading={false} historical={false} canLaunchTactical />
      );
      expect(html).not.toContain("战术推演");
    }

    // Stale-closure click guard on AuctionStockDetailPanel blocks openTacticalSeed
    const seedSpy = vi.spyOn(useTerminalStore.getState(), "openTacticalSeed");
    const panelTree = AuctionStockDetailPanel({
      item: resonanceCand, history: null, trace: null, loading: false, historical: false,
      canLaunchTactical: true, onBeforeTactical: () => false,
    });
    const guardSpan = collectElements(panelTree).find((el) => typeof el.props.onClickCapture === "function");
    const stopPropagation = vi.fn();
    const preventDefault = vi.fn();
    guardSpan?.props.onClickCapture?.({ stopPropagation, preventDefault });
    expect(stopPropagation).toHaveBeenCalledOnce();
    expect(preventDefault).toHaveBeenCalledOnce();
    expect(seedSpy).not.toHaveBeenCalled();

    // Mobile PhoneList expanded when liveActionsEnabled=false (refresh error) hides BOTH tactical buttons
    const phoneErr = renderToStaticMarkup(
      <AuctionPhoneList
        tradeDate={FIXED_DAY} items={[resonanceCand]} plans={null} pool={null} liveActionsEnabled={false}
        historical={false} preview={false} sortKey="score" ascending={false} sort={vi.fn()}
        expanded={resonanceCand.symbol} toggle={vi.fn()} loading={false} history={null} trace={null}
        inspect={vi.fn()} add={vi.fn()}
      />
    );
    expect(phoneErr).not.toContain("战术推演");
  });

  it("S70-R0-04 缺响应日期、同日 V5、损坏归档与刷新失败残留旧数据全链路禁用写动作", () => {
    // Missing/empty trade_date MUST fail canRunLiveAuctionActions even on latest view
    expect(canRunLiveAuctionActions({ matrix: mkMatrix({ trade_date: "" }), expectedDate: FIXED_DAY })).toBe(false);
    expect(canRunLiveAuctionActions({ matrix: mkMatrix({ trade_date: "invalid" }), expectedDate: FIXED_DAY })).toBe(false);
    expect(canRunLiveAuctionActions({ matrix: mkMatrix({ trade_date: FIXED_DAY }), expectedDate: FIXED_DAY })).toBe(true);

    const noDateHtml = renderWorkspace(mkMatrix({ trade_date: "" }));
    expect(noDateHtml).not.toContain("scenario-dialog");
    expect(noDateHtml).toMatch(/disabled=""[^>]*>.*?待买预案<\/button>/);

    const sameDayV5 = mkMatrix({
      trade_date: FIXED_DAY, scorer_version: "v5", is_historical_replay: false,
      ai_status: "pending", ai_status_label: "量化秒出 · AI 评分中", candidates: [legacyV6Cand],
    });
    const v5Html = renderWorkspace(sameDayV5);
    expect(v5Html).toContain("历史旧口径只读归档");
    expect(v5Html).not.toContain("AI 评分中");
    expect(v5Html).not.toContain("scenario-dialog");
    expect(v5Html).toMatch(/disabled=""[^>]*>.*手动定格/);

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
  });

  it("左栏缺日期/同日 V5/刷新失败均无战术入口，V6 合法行短显稳健", async () => {
    const renderLeft = () => renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <LeftAuctionList mode="matrix" broken="selected" setMode={vi.fn()} setBroken={vi.fn()} order={null} onOrder={vi.fn()} onSelect={vi.fn()} />
      </QueryClientProvider>
    );
    vi.spyOn(callAuctionApi, "getAuctionMatrix").mockResolvedValue(mkMatrix({ candidates: [legacyV6Cand, steadyCand] }));
    client.setQueryData(["market", "auction-list", "matrix", "selected"], await getAuctionRows("matrix", "selected"));
    const v6Html = renderLeft();
    expect(v6Html).toContain("稳健");
    expect(v6Html).toContain("落入战术带");
    expect(v6Html).not.toContain("猎手");

    // Missing trade_date on V6 -> NO tactical button!
    vi.spyOn(callAuctionApi, "getAuctionMatrix").mockResolvedValue(mkMatrix({ trade_date: "", candidates: [steadyCand] }));
    client.clear();
    client.setQueryData(["market", "auction-list", "matrix", "selected"], await getAuctionRows("matrix", "selected"));
    expect(renderLeft()).not.toContain("落入战术带");

    // Same-day V5 pending -> readonly label, NO pending copy, NO tactical button
    vi.spyOn(callAuctionApi, "getAuctionMatrix").mockResolvedValue(mkMatrix({
      scorer_version: "v5", ai_status: "pending", ai_status_label: "量化秒出 · AI 评分中", candidates: [legacyV6Cand],
    }));
    client.clear();
    client.setQueryData(["market", "auction-list", "matrix", "selected"], await getAuctionRows("matrix", "selected"));
    const v5Html = renderLeft();
    expect(v5Html).toContain("历史旧口径只读归档");
    expect(v5Html).not.toContain("AI 评分中");
    expect(v5Html).not.toContain("落入战术带");
  });

  it("S70-R0-05 TodayPlanAuctionImportModal 仅接受同日 V6 主池，切版与切日快照键变化销毁旧实例", () => {
    const v6Today = mkMatrix({ trade_date: FIXED_DAY, scorer_version: "v6", candidates: [steadyCand, legacyV6Cand, obsCand, supCand, lockedCand] });
    const v5Today = mkMatrix({ trade_date: FIXED_DAY, scorer_version: "v5", candidates: [legacyV6Cand] });
    const v6Prev = mkMatrix({ trade_date: "2026-12-29", scorer_version: "v6", candidates: [steadyCand] });
    // Snapshot keys must differ across V6->V5->V6 and Day A->Day B->Day A so keyed body unmounts & discards selection
    const kV6 = auctionImportSnapshotKey(FIXED_DAY, v6Today, true, false);
    const kV5 = auctionImportSnapshotKey(FIXED_DAY, v5Today, false, false);
    const kPrev = auctionImportSnapshotKey("2026-12-29", v6Prev, true, false);
    expect(kV6).not.toBe(kV5);
    expect(kV6).not.toBe(kPrev);

    client.setQueryData(["auction", "matrix", FIXED_DAY, "all", null], v6Today);
    initial.set(false, true);
    const v6Html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanAuctionImportModal day={FIXED_DAY} busy={false} save={vi.fn()} />
      </QueryClientProvider>
    );
    expect(v6Html).toContain("稳健一号");
    expect(v6Html).toContain("88.5 分");
    expect(v6Html).toContain("旧签正例");
    expect(v6Html).not.toContain("混入观察股");
    expect(v6Html).not.toContain("混入补充股");
    expect(v6Html).not.toContain("混入一字股");

    client.setQueryData(["auction", "matrix", OLD_DAY, "all", null], mkMatrix({
      trade_date: OLD_DAY, scorer_version: "v5", is_historical_replay: true, candidates: [legacyV6Cand],
    }));
    const v5Html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanAuctionImportModal day={OLD_DAY} busy={false} save={vi.fn()} />
      </QueryClientProvider>
    );
    expect(v5Html).toContain("历史旧口径只读归档");
    expect(v5Html).not.toContain('type="checkbox"');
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

  it("情绪交互区与时间轴聚合/非聚合/空轨迹分支均清零竞价猎手", () => {
    expect(MOOD_PROFILES.find((m) => m.key === "start")?.focusStrategies).toContain("09:25 竞价精选");
    const moodHtml = renderToStaticMarkup(<EmotionMoodPlayground activeMood="start" onChangeMood={vi.fn()} />);
    expect(moodHtml).toContain("09:25 竞价精选");
    expect(moodHtml).not.toContain("猎手");

    const rowItem = {
      trade_date: OLD_DAY, symbol: "600100.SH", name: "样本甲", code: "600100", industry: "机械",
      strategy_id: "vol_breakout", strategy_track: "short", first_grade: "A", first_score: 84,
      first_signal_tag: "竞价猎手", first_reason: "量价齐升", segment_key: "MORNING_EARLY",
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
    const dummyActions = { analyzing: false, inPoolSet: new Set<string>(), onSelectStock: vi.fn(), onAddBattlePlan: vi.fn() };
    expect(signalTag(rowItem)).toContain("竞价精选");
    expect(signalTag(rowItem)).not.toContain("猎手");
    // Aggregate with trail, non-aggregate, AND empty trail (S70-R0-06)
    const variants: Array<[boolean, StrategyTimelineItem]> = [
      [true, rowItem],
      [false, rowItem],
      [true, { ...rowItem, strategy_trail: [] }],
    ];
    for (const [agg, itm] of variants) {
      const html = renderToStaticMarkup(
        <IntradayTimelineRow item={itm} actions={dummyActions} aggregate={agg} closed={false} />
      );
      expect(html).toContain("竞价精选");
      expect(html).not.toContain("猎手");
    }
  });
});
