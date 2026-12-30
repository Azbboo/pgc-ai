import React, { type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { AuctionCandidateItem, AuctionMatrixPayload, AuctionOutcomesSummary } from "@/types/callAuction";
import type { StrategyTimelineItem } from "@/types/terminal";
import { TodayPlanAuctionImportModal } from "@/components/plan/TodayPlanAuctionImportModal";
import { getAuctionRows, LeftAuctionList } from "@/components/workstation/LeftAuctionList";
import { AuctionCandidateCards } from "../AuctionCandidateCards";
import { AuctionPhoneList } from "../AuctionPhoneList";
import { AuctionStockDetailPanel } from "../AuctionStockDetailPanel";
import { CallAuctionWorkspace } from "../CallAuctionWorkspace";
import { IntradayTimelineRow, signalTag } from "../IntradayTimelineRow";
import { mainPoolRankValue, verdictBadge } from "../auctionTableHelpers";

const FIXED_DAY = "2026-12-30";
const NEXT_DAY = "2026-12-31";
const stateHook = vi.hoisted(() => ({
  chosen: [] as string[],
  openModal: false,
  setChosenSpy: vi.fn(),
}));

vi.mock("react", async (importOriginal) => {
  const react = await importOriginal<typeof React>();
  return {
    ...react,
    useState: (value: unknown) => {
      if (stateHook.openModal && value === false) return [true, vi.fn()];
      if (stateHook.openModal && Array.isArray(value) && value.length === 0 && stateHook.chosen.length > 0) {
        return [stateHook.chosen, stateHook.setChosenSpy];
      }
      return react.useState(value);
    },
  };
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
  useSearchParams: () => new URLSearchParams("mode=auction"),
  useRouter: () => ({ push: vi.fn() }),
}));
vi.mock("@/hooks/useNarrowScreen", () => ({ useSmallWorkspace: () => false }));
vi.mock("@/components/deduction/AuctionJudgePanel", () => ({ AuctionScenarioDialog: () => null }));
vi.mock("../useAuctionPlan", () => ({
  useAuctionPlan: () => ({ book: null, plans: null, pool: null, refresh: vi.fn() }),
}));
vi.mock("../useAuctionRefresh", () => ({ useAuctionRefresh: vi.fn() }));
vi.mock("../AuctionCharts", () => ({
  MiniAuctionSpark: () => null,
  AuctionIntradayTickChart: () => null,
  AuctionMultiDayHistoryChart: () => null,
}));

const baseCand: AuctionCandidateItem = {
  symbol: "600501.SH", code: "600501", name: "稳健一号",
  strategy_tags: ["v6_steady"], strategy_labels: ["竞价稳健主池"],
  v6_score: 88.5, hunter_score: 88.5, hunter_grade: "S",
  sector_name: "商业航天", sector_score: 18, peer_rank: 1, seal_state: "none",
  chg_risk_flag: false, gate_passed: true, veto_reasons: [],
  dual_ai_prob: 91, dual_ai_raw: 91, pro_score: 89, k3_risk: 6, dual_veto: false,
  verdict_tier: "CORE_MEAT", engine_mode: "量化规则视图", m_price: 18.5, auc_pct_chg: 3.4,
  auc_amt_yi: 1.85, auc_vol_ratio: 3.4, auc_to_pre_vol_pct: 4.2, auc_net_wan: 860,
  cur_price: 19.12, cur_pct_chg: 6.85, after_auc_pct: 3.35, quote_status: "LIVE",
  main_pool_rank: 2, is_observation: false, is_sector_supplement: false, brief: {},
};

const steady1850: AuctionCandidateItem = { ...baseCand, m_price: 18.5, strategy_tags: ["v6_steady"] };
const resonance1910: AuctionCandidateItem = {
  ...baseCand, m_price: 19.1, strategy_tags: ["v6_steady", "r08_weak_to_strong"],
  strategy_labels: ["竞价稳健主池", "弱转强共振"],
};
const steady1910: AuctionCandidateItem = { ...baseCand, m_price: 19.1, strategy_tags: ["v6_steady"] };

const v6R03Only: AuctionCandidateItem = {
  ...baseCand, symbol: "600511.SH", code: "600511", name: "纯R03非主池",
  strategy_tags: ["r03_leader_relay"], strategy_labels: ["主线龙头温和接力"],
  main_pool_rank: 1, verdict_tier: "CORE_MEAT", is_observation: false, is_sector_supplement: false,
};
const v6R09NoFlag = {
  ...baseCand, symbol: "002512.SZ", code: "002512", name: "R09缺标志",
  strategy_tags: ["r09_anti_nuke"], strategy_labels: ["断板低开防核反抽"],
  main_pool_rank: 1, verdict_tier: "CORE_MEAT", is_observation: undefined, is_sector_supplement: false,
} as unknown as AuctionCandidateItem;

function mkMatrix(candidates: AuctionCandidateItem[] = [steady1850], over: Partial<AuctionMatrixPayload> = {}): AuctionMatrixPayload {
  return {
    trade_date: FIXED_DAY, phase: "FROZEN_0925", phase_label: "09:25 已定格", is_frozen: true,
    is_historical_replay: false, engine_mode: "量化规则视图", emotion: {}, sector_board: [],
    nuclear_warnings: [], overheat_warnings: [], locked_limit_bellwethers: [],
    strategy_counts: { all: candidates.length, v6_steady: candidates.length },
    candidates, calibration_summary: {}, scorer_version: "v6", recoverable_original: true,
    observation_items: [], display_state: "frozen", is_observation_only_day: false,
    ai_status: "ready", ai_status_label: "AI 双通道已就绪", ...over,
  };
}

const outcomes: AuctionOutcomesSummary = {
  days: 30, total: 100, actual_days: 20, first_date: "2026-11-18", last_date: "2026-12-28",
  big_meat_rate: 45, avg_t0_o2c: 1.4, avg_t1_close: 2.1, items: [], bands: [],
  v6: { days: 30, total: 12, actual_days: 2, big_meat_rate: 25, avg_t1_close_from_auc: 1.5, items: [] },
} as unknown as AuctionOutcomesSummary;

function walkElements(node: ReactNode, out: ReactElement<Record<string, unknown>>[] = []): ReactElement<Record<string, unknown>>[] {
  if (!node || typeof node !== "object") return out;
  if (Array.isArray(node)) {
    node.forEach((child) => walkElements(child, out));
    return out;
  }
  const el = node as ReactElement<Record<string, unknown>>;
  out.push(el);
  if (el.props && "children" in el.props) walkElements(el.props.children as ReactNode, out);
  return out;
}

function captureWorkspaceCardsProps(client: QueryClient, onAddToPool: (s: string, l: string, id?: string) => void) {
  let captured: Record<string, unknown> | null = null;
  function Probe() {
    const tree = CallAuctionWorkspace({
      selectedDate: "", setSelectedDate: vi.fn(), onSelectStock: vi.fn(), onAddToPool,
    });
    const cards = walkElements(tree).find((el) => el.type === AuctionCandidateCards);
    captured = cards?.props ?? null;
    return null;
  }
  renderToStaticMarkup(
    <QueryClientProvider client={client}><Probe /></QueryClientProvider>
  );
  if (!captured) throw new Error("Failed to capture AuctionCandidateCards props");
  return captured as {
    onAddToPool: (symbol: string, label: string, sourceStrategy?: string) => void;
    onVerifyTactical?: (arg: AuctionCandidateItem) => boolean;
  };
}

let client: QueryClient;

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date(`${FIXED_DAY}T10:00:00+08:00`));
  vi.stubGlobal("React", React);
  stateHook.openModal = false;
  stateHook.chosen = [];
  stateHook.setChosenSpy = vi.fn();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["auction", "dates", 60], { dates: [], latest_date: FIXED_DAY });
  client.setQueryData(["auction", "outcomes", 30, "v6"], outcomes);
  useAuthStore.setState({ authUser: { user_id: "u_r2", username: "admin", role: "admin" } as never, accessToken: "tok" });
  useTerminalStore.setState({ privacyMode: false, hideResearch: false, hideSymbols: false });
});

afterEach(() => {
  vi.useRealTimers();
  client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function captureCardHandlers(
  cand: AuctionCandidateItem,
  props: {
    onAddToPool: (symbol: string, label: string, sourceStrategy?: string) => void;
    onVerifyTactical?: (arg: AuctionCandidateItem) => boolean;
  },
  preview = false
) {
  const out: {
    deskAdd?: ReactElement<Record<string, unknown>>;
    phoneAdd?: ReactElement<Record<string, unknown>>;
    tacGuards: Array<ReactElement<Record<string, unknown>> | undefined>;
  } = { tacGuards: [] };
  function Probe() {
    const dTree = AuctionCandidateCards({
      candidates: [cand], tradeDate: FIXED_DAY, strategyFilter: "all", strategyCounts: { all: 1 },
      onChangeStrategyFilter: vi.fn(), selectedSectorName: null, onClearSector: vi.fn(), plans: null, pool: null,
      isHistoricalReplay: false, preview, liveActionsEnabled: true,
      onVerifyTactical: props.onVerifyTactical, onSelectStock: vi.fn(), onAddToPool: props.onAddToPool,
    });
    const pTree = AuctionPhoneList({
      tradeDate: FIXED_DAY, items: [cand], plans: null, pool: null, liveActionsEnabled: true,
      onVerifyTactical: props.onVerifyTactical, historical: false, preview,
      sortKey: "score", ascending: false, sort: vi.fn(), expanded: cand.symbol, toggle: vi.fn(),
      loading: false, history: null, trace: null, inspect: vi.fn(), add: props.onAddToPool,
    });
    const detail = AuctionStockDetailPanel({
      item: cand, history: null, trace: null, loading: false, historical: false,
      canLaunchTactical: true, onBeforeTactical: props.onVerifyTactical,
    });
    out.deskAdd = walkElements(dTree).find((e) => e.type === "button" && React.Children.toArray(e.props.children as ReactNode).includes("待买预案"));
    out.phoneAdd = walkElements(pTree).find((e) => e.type === "button" && React.Children.toArray(e.props.children as ReactNode).includes("加入待买预案"));
    out.tacGuards = [
      walkElements(dTree).find((e) => typeof e.props.onClickCapture === "function"),
      walkElements(pTree).find((e) => typeof e.props.onClickCapture === "function"),
      walkElements(detail).find((e) => typeof e.props.onClickCapture === "function"),
    ];
    return null;
  }
  renderToStaticMarkup(<Probe />);
  return out;
}

describe("PGC-S70 R2B 终轮定点回归（S70-R1-02 至 S70-R1-06）", () => {
  it("S70-R1-02 跨上海午夜无重绘点击旧回调，双端加入预案与外层/详情推演全部拦截", () => {
    vi.setSystemTime(new Date(`${FIXED_DAY}T23:59:59+08:00`));
    const onAdd = vi.fn();
    client.setQueryData(["auction", "matrix", "", "all", null], mkMatrix([steady1850]));
    const cardsProps = captureWorkspaceCardsProps(client, onAdd);
    const stale = captureCardHandlers(steady1850, cardsProps);

    // Advance clock past Shanghai midnight WITHOUT re-rendering!
    vi.setSystemTime(new Date(`${NEXT_DAY}T00:00:01+08:00`));
    const seedSpy = vi.spyOn(useTerminalStore.getState(), "openTacticalSeed");

    (stale.deskAdd?.props.onClick as (e: unknown) => void)?.({ stopPropagation: vi.fn() });
    (stale.phoneAdd?.props.onClick as () => void)?.();
    expect(onAdd).not.toHaveBeenCalled();

    for (const guard of stale.tacGuards) {
      const stopPropagation = vi.fn();
      const preventDefault = vi.fn();
      (guard?.props.onClickCapture as (e: unknown) => void)?.({ stopPropagation, preventDefault });
      expect(stopPropagation).toHaveBeenCalledOnce();
      expect(preventDefault).toHaveBeenCalledOnce();
    }
    expect(seedSpy).not.toHaveBeenCalled();
  });

  it("S70-R1-03 同键同股刷新后拒绝混拼两版来源与旧锚价推演，稳态正例原子成对通过", async () => {
    vi.setSystemTime(new Date(`${FIXED_DAY}T09:24:55+08:00`));
    const onAdd = vi.fn();
    client.setQueryData(["auction", "matrix", "", "all", null], mkMatrix([steady1850]));
    const cardsProps = captureWorkspaceCardsProps(client, onAdd);
    const staleSteady = captureCardHandlers(steady1850, cardsProps, true);
    // 1) Forward mutation: v6_steady (18.50) -> r08_weak_to_strong (19.10) without re-render
    client.setQueryData(["auction", "matrix", "", "all", null], mkMatrix([resonance1910]));
    (staleSteady.deskAdd?.props.onClick as (e: unknown) => void)?.({ stopPropagation: vi.fn() });
    (staleSteady.phoneAdd?.props.onClick as () => void)?.();
    expect(onAdd).not.toHaveBeenCalled();
    for (const g of staleSteady.tacGuards) {
      const stop = vi.fn();
      const prevent = vi.fn();
      (g?.props.onClickCapture as (e: unknown) => void)?.({ stopPropagation: stop, preventDefault: prevent });
      expect(stop).toHaveBeenCalledOnce();
      expect(prevent).toHaveBeenCalledOnce();
    }

    // 2) Reverse mutation: rendered as r08_weak_to_strong (19.10) -> cache flips back to v6_steady (18.50)
    const r08Props = captureWorkspaceCardsProps(client, onAdd);
    const staleR08 = captureCardHandlers(resonance1910, r08Props, true);
    client.setQueryData(["auction", "matrix", "", "all", null], mkMatrix([steady1850]));
    (staleR08.deskAdd?.props.onClick as (e: unknown) => void)?.({ stopPropagation: vi.fn() });
    expect(onAdd).not.toHaveBeenCalled();

    // 3) Pure anchor price change: v6_steady (18.50) -> v6_steady (19.10)
    client.setQueryData(["auction", "matrix", "", "all", null], mkMatrix([steady1910]));
    (staleSteady.deskAdd?.props.onClick as (e: unknown) => void)?.({ stopPropagation: vi.fn() });
    expect(onAdd).not.toHaveBeenCalled();
    for (const g of staleSteady.tacGuards) {
      const stop = vi.fn();
      const prevent = vi.fn();
      (g?.props.onClickCapture as (e: unknown) => void)?.({ stopPropagation: stop, preventDefault: prevent });
      expect(stop).toHaveBeenCalledOnce();
      expect(prevent).toHaveBeenCalledOnce();
    }

    // 4) LeftAuctionList stale anchor price change (18.50 -> 19.10) blocks openTacticalSeed
    vi.spyOn(callAuctionApi, "getAuctionMatrix").mockResolvedValue(mkMatrix([steady1850]));
    const left1850 = await getAuctionRows("matrix", "selected");
    client.setQueryData(["market", "auction-list", "matrix", "selected"], left1850);
    const leftRef: { click?: (e: unknown) => void } = {};
    function LeftProbe() {
      const tree = LeftAuctionList({
        mode: "matrix", broken: "selected", setMode: vi.fn(), setBroken: vi.fn(),
        order: null, onOrder: vi.fn(), onSelect: vi.fn(),
      });
      const row = walkElements(tree).find((e) => e.props.symbol === steady1850.symbol && e.props.action);
      const act = row?.props.action as ReactElement<{ onClick?: (e: unknown) => void }> | undefined;
      leftRef.click = act?.props.onClick;
      return null;
    }
    renderToStaticMarkup(<QueryClientProvider client={client}><LeftProbe /></QueryClientProvider>);
    expect(leftRef.click).toBeTypeOf("function");

    vi.spyOn(callAuctionApi, "getAuctionMatrix").mockResolvedValue(mkMatrix([steady1910]));
    const left1910 = await getAuctionRows("matrix", "selected");
    client.setQueryData(["market", "auction-list", "matrix", "selected"], left1910);
    const seedSpy = vi.spyOn(useTerminalStore.getState(), "openTacticalSeed");
    const stopLeft = vi.fn();
    const prevLeft = vi.fn();
    leftRef.click?.({ stopPropagation: stopLeft, preventDefault: prevLeft });
    expect(stopLeft).toHaveBeenCalledOnce();
    expect(prevLeft).toHaveBeenCalledOnce();
    expect(seedSpy).not.toHaveBeenCalled();

    // 5) Positive steady case: cache unchanged -> atomic paired tag + strategy passes
    client.setQueryData(["auction", "matrix", "", "all", null], mkMatrix([resonance1910]));
    const okProps = captureWorkspaceCardsProps(client, onAdd);
    const okR08 = captureCardHandlers(resonance1910, okProps, true);
    (okR08.deskAdd?.props.onClick as (e: unknown) => void)?.({ stopPropagation: vi.fn() });
    expect(onAdd).toHaveBeenCalledOnce();
    expect(onAdd).toHaveBeenCalledWith("600501.SH", "09:25 竞价弱转强", "r08_weak_to_strong");
  });

  it("S70-R1-04 仅更新预案日缓存而旧日矩阵保持成功空闲时，旧提交按钮立即中止并清空勾选", async () => {
    const deskKey = ["today-plan-desk", "u_r2", null] as const;
    const save = vi.fn().mockResolvedValue(true);
    client.setQueryData(deskKey, { trade_date: FIXED_DAY, items: [] });
    client.setQueryData(["auction", "matrix", FIXED_DAY, "all", null], mkMatrix([steady1850]));
    stateHook.openModal = true;
    stateHook.chosen = [steady1850.symbol];

    const captureModalSubmit = (): (() => Promise<void>) => {
      const ref: { onClick?: () => Promise<void> } = {};
      function ModalProbe() {
        const modal = TodayPlanAuctionImportModal({ day: FIXED_DAY, deskQueryKey: deskKey, busy: false, save } as never);
        const bodyEl = walkElements(modal).find((el) => typeof el.type === "function" && el.props.snapshotKey);
        const bodyTree = bodyEl ? (bodyEl.type as (p: unknown) => ReactNode)(bodyEl.props) : null;
        const submitBtn = walkElements(bodyTree).find(
          (el) => el.type === "button" && React.Children.toArray(el.props.children as ReactNode).join("").includes("加入今日预案")
        );
        ref.onClick = submitBtn?.props.onClick as (() => Promise<void>) | undefined;
        return null;
      }
      renderToStaticMarkup(<QueryClientProvider client={client}><ModalProbe /></QueryClientProvider>);
      if (!ref.onClick) throw new Error("Failed to capture modal submit onClick");
      return ref.onClick;
    };

    const staleSubmit = captureModalSubmit();

    // Case 1: Desk cache rolled over to NEXT_DAY while FIXED_DAY matrix remains success/idle!
    client.setQueryData(deskKey, { trade_date: NEXT_DAY, items: [] });
    await staleSubmit();
    expect(save).not.toHaveBeenCalled();
    expect(stateHook.setChosenSpy).toHaveBeenCalledWith([]);

    // Case 2: Desk query is fetching
    stateHook.setChosenSpy.mockClear();
    client.setQueryData(deskKey, { trade_date: FIXED_DAY, items: [] });
    const dq = client.getQueryCache().find({ queryKey: deskKey, exact: true });
    dq?.setState({ ...dq.state, fetchStatus: "fetching" });
    await staleSubmit();
    expect(save).not.toHaveBeenCalled();
    expect(stateHook.setChosenSpy).toHaveBeenCalledWith([]);

    // Case 3: Desk query errored
    stateHook.setChosenSpy.mockClear();
    dq?.setState({ ...dq.state, status: "error", error: new Error("desk err"), fetchStatus: "idle" });
    await staleSubmit();
    expect(save).not.toHaveBeenCalled();
    expect(stateHook.setChosenSpy).toHaveBeenCalledWith([]);

    // Case 4: Same-day steady positive case submits normally
    dq?.setState({ ...dq.state, status: "success", error: null, data: { trade_date: FIXED_DAY, items: [] }, fetchStatus: "idle" });
    await staleSubmit();
    expect(save).toHaveBeenCalledOnce();
    expect(save).toHaveBeenCalledWith({ kind: "add", body: { symbols: [steady1850.symbol], origin_tag: "09:25竞价" } });
  });

  it("S70-R1-05 非主池 V6 行（纯R03 / 缺标志R09）在桌面、手机与左栏禁显主池排名与精选定级", async () => {
    expect(mainPoolRankValue(v6R03Only, "v6")).toBeNull();
    expect(mainPoolRankValue(v6R09NoFlag, "v6")).toBeNull();
    expect(mainPoolRankValue(steady1850, "v6")).toBe(2);
    expect(verdictBadge(v6R03Only, "v6").label).toBe("盘口观察");
    expect(verdictBadge(v6R09NoFlag, "v6").label).toBe("盘口观察");
    expect(verdictBadge(steady1850, "v6").label).toBe("核心抢筹");
    // V5 historical keeps legacy rank & badge
    expect(mainPoolRankValue(v6R03Only, "v5")).toBe(1);
    expect(verdictBadge(v6R03Only, "v5").label).toBe("核心抢筹");

    // 1) Desktop AuctionCandidateCards
    const deskHtml = renderToStaticMarkup(
      <AuctionCandidateCards candidates={[steady1850, v6R03Only, v6R09NoFlag]} tradeDate={FIXED_DAY}
        strategyFilter="all" strategyCounts={{ all: 3 }} onChangeStrategyFilter={vi.fn()} selectedSectorName={null}
        onClearSector={vi.fn()} plans={null} pool={null} isHistoricalReplay={false} preview={false}
        scorerVersion="v6" liveActionsEnabled onSelectStock={vi.fn()} onAddToPool={vi.fn()} />
    );
    expect(deskHtml).toContain("主池#2");
    expect(deskHtml).not.toContain("主池#1");
    expect(deskHtml.match(/核心抢筹/g)?.length).toBe(1);
    expect(deskHtml.match(/aria-label="战术推演"/g)?.length).toBe(1);

    // 2) Mobile AuctionPhoneList expanded on non-main-pool rows
    for (const badRow of [v6R03Only, v6R09NoFlag]) {
      const phoneHtml = renderToStaticMarkup(
        <AuctionPhoneList tradeDate={FIXED_DAY} items={[badRow]} plans={null} pool={null} scorerVersion="v6"
          liveActionsEnabled historical={false} preview={false} sortKey="score" ascending={false} sort={vi.fn()}
          expanded={badRow.symbol} toggle={vi.fn()} loading={false} history={null} trace={null} inspect={vi.fn()} add={vi.fn()} />
      );
      expect(phoneHtml).not.toContain("主池#1");
      expect(phoneHtml).not.toContain("核心抢筹");
      expect(phoneHtml).not.toContain("战术推演");
      expect(phoneHtml).toMatch(/disabled=""[^>]*>加入待买预案<\/button>/);
    }

    // 3) Watch LeftAuctionList
    vi.spyOn(callAuctionApi, "getAuctionMatrix").mockResolvedValue(mkMatrix([steady1850, v6R03Only, v6R09NoFlag]));
    const leftData = await getAuctionRows("matrix", "selected");
    client.setQueryData(["market", "auction-list", "matrix", "selected"], leftData);
    const leftHtml = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <LeftAuctionList mode="matrix" broken="selected" setMode={vi.fn()} setBroken={vi.fn()} order={null} onOrder={vi.fn()} onSelect={vi.fn()} />
      </QueryClientProvider>
    );
    expect(leftHtml.match(/>核心<\/span>/g)?.length).toBe(1);
    expect(leftHtml.match(/aria-label="落入战术带"/g)?.length).toBe(1);
    expect(leftHtml).toContain("纯R03非主池");
    expect(leftHtml).toContain("R09缺标志");
  });

  it("S70-R1-06 时间轴全面映射已知英文竞价键并保留无关策略与用户笔记原样", () => {
    const timelineBase: StrategyTimelineItem = {
      trade_date: FIXED_DAY, symbol: "600501.SH", name: "稳健一号", code: "600501", industry: "商业航天",
      strategy_id: "auction_hunter", strategy_track: "short", first_grade: "A", first_score: 88,
      first_signal_tag: "r03_leader_relay", first_reason: "个人复盘-早盘强承接", segment_key: "AUCTION_0925",
      first_seen_at: "09:42", first_price: 18.4, first_pct_chg: 3.4, latest_price: 19.1, latest_pct_chg: 6.5,
      after_trigger_pct: 3.0, max_gain_after_pct: 3.8, peak_at: "10:10", peak_price_after: 19.2,
      trough_at: "09:45", trough_price_after: 18.3, max_drawdown_after_pct: -0.5, last_seen_at: "10:15",
      last_active_at: "10:15", status: "ACTIVE", hit_count: 1, reentry_count: 0, streak_count: 1, exited_at: "",
      max_score: 88, close_price: null, close_pct_chg: null, close_after_trigger_pct: null,
      t1_close_price: null, t1_after_trigger_pct: null, updated_at: "10:15",
      events: [{ at: "09:42", type: "FIRST_HIT", price: 18.4, pct_chg: 3.4 }], strategy_trail: [],
    };
    const rowActions = { analyzing: false, inPoolSet: new Set<string>(), onSelectStock: vi.fn(), onAddBattlePlan: vi.fn() };
    const cases: Array<[string, string]> = [
      ["r03_leader_relay", "主线龙头接力"], ["r09_anti_nuke", "低开观察"], ["r08_weak_to_strong", "弱转强共振"],
      ["auction_hunter", "竞价精选"], ["v6_steady", "竞价稳健"], ["locked_limit", "一字风向标"],
    ];

    for (const [rawKey, expectedZh] of cases) {
      const emptyTrailItem: StrategyTimelineItem = { ...timelineBase, first_signal_tag: rawKey, strategy_trail: [] };
      const aggItem: StrategyTimelineItem = {
        ...timelineBase, first_signal_tag: rawKey,
        strategy_trail: [{ strategy_id: rawKey, short_name: rawKey, first_seen_at: "09:42", first_price: 18.4, first_pct_chg: 3.4, status: "ACTIVE", score: 88 }],
      };
      const nonAggHtml = renderToStaticMarkup(<IntradayTimelineRow item={aggItem} actions={rowActions} aggregate={false} closed={false} />);
      expect(nonAggHtml).toContain(expectedZh);
      expect(nonAggHtml).not.toContain(rawKey);
      expect(nonAggHtml).toContain("个人复盘-早盘强承接");

      const emptyHtml = renderToStaticMarkup(<IntradayTimelineRow item={emptyTrailItem} actions={rowActions} aggregate closed={false} />);
      expect(emptyHtml).toContain(expectedZh);
      expect(emptyHtml).not.toContain(rawKey);
      expect(signalTag(emptyTrailItem)).toBe(`首触09:42·18.40·${expectedZh}`);

      const aggHtml = renderToStaticMarkup(<IntradayTimelineRow item={aggItem} actions={rowActions} aggregate closed={false} />);
      expect(aggHtml).toContain(`title="09:42 ${expectedZh}"`);
      expect(aggHtml).not.toContain(rawKey);
    }

    const controlItem: StrategyTimelineItem = {
      ...timelineBase, first_signal_tag: "趋势主升", first_reason: "用户手写笔记-回踩5日线低吸",
      strategy_trail: [{ strategy_id: "first_board", short_name: "今日首板精选", first_seen_at: "09:50", first_price: 18.4, first_pct_chg: 3.4, status: "ACTIVE", score: 88 }],
    };
    const ctrlNonAgg = renderToStaticMarkup(<IntradayTimelineRow item={controlItem} actions={rowActions} aggregate={false} closed={false} />);
    const ctrlAgg = renderToStaticMarkup(<IntradayTimelineRow item={controlItem} actions={rowActions} aggregate closed={false} />);
    expect(ctrlNonAgg).toContain("趋势主升");
    expect(ctrlNonAgg).toContain("用户手写笔记-回踩5日线低吸");
    expect(ctrlAgg).toContain(`title="09:50 今日首板精选"`);
  });
});
