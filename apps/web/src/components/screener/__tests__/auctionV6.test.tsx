import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { auctionDisplayText } from "@/lib/displayText";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { TodayPlanAuctionImportModal } from "@/components/plan/TodayPlanAuctionImportModal";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AuctionCandidateItem, AuctionMatrixPayload, AuctionOutcomesSummary } from "@/types/callAuction";
import { AuctionCandidateCards } from "../AuctionCandidateCards";
import { AuctionPhoneList } from "../AuctionPhoneList";
import { AuctionTailBadge } from "../AuctionTailBadge";
import { CallAuctionWorkspace } from "../CallAuctionWorkspace";
import { sortAuctionCandidates, tailPatternBadge, verdictBadge } from "../auctionTableHelpers";

const initial = vi.hoisted(() => new Map<unknown, unknown>());
vi.mock("react", async (importOriginal) => {
  const react = await importOriginal<typeof React>();
  return { ...react, useState: (value: unknown) => react.useState(initial.get(value) ?? value) };
});
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams() }));
vi.mock("@/components/screener/useAuctionPlan", () => ({
  useAuctionPlan: () => ({ plans: null, book: null, pool: null, refresh: vi.fn() }),
}));
vi.mock("@/components/deduction/AuctionJudgePanel", () => ({ AuctionScenarioDialog: () => null }));
vi.mock("@/components/screener/useAuctionRefresh", () => ({ useAuctionRefresh: vi.fn() }));

const v6Day = "2026-12-29";
const v5Day = "2026-12-11";
const V6_COPY = "以竞价成交价为准，次日最高涨幅至少 5%，且收盘涨幅至少 2%，已校正除权";
const V5_COPY = "当日封住涨停，或次日最高涨幅达到 5%，或次日收涨至少 4%";

const baseCandidate: AuctionCandidateItem = {
  symbol: "600101.SH", code: "600101", name: "主池一号", strategy_tags: ["auction_hunter"],
  strategy_labels: ["竞价猎手抢筹"], hunter_score: 89, hunter_grade: "S", sector_name: "商业航天",
  sector_score: 18, peer_rank: 1, seal_state: "none", chg_risk_flag: false, gate_passed: true,
  veto_reasons: [], dual_ai_prob: 91, dual_ai_raw: 91, pro_score: 88, k3_risk: 8,
  dual_veto: false, verdict_tier: "CORE_MEAT", engine_mode: "量化规则视图", m_price: 18.5, auc_pct_chg: 3.2,
  auc_amt_yi: 1.8, auc_vol_ratio: 3.4, auc_to_pre_vol_pct: 4.1, auc_net_wan: 860,
  cur_price: 18.9, cur_pct_chg: 5.4, after_auc_pct: 2.16, quote_status: "LIVE",
  tail_pattern: "TAIL_AMBUSH", tail_summary: "09:20 +1.0% → 09:24 +1.2% → 09:25 +3.2%",
  tail_60s_chg: 2.0, drop_from_0920_peak: 0, tail_hard_block: false, brief: {},
};

function withV6Meta(item: AuctionCandidateItem, extra: Record<string, unknown>): AuctionCandidateItem {
  return { ...item, ...extra } as AuctionCandidateItem;
}

const cand1 = withV6Meta(baseCandidate, { main_pool_rank: 1, is_observation: false });
const cand2 = withV6Meta({
  ...baseCandidate, symbol: "600102.SH", code: "600102", name: "主池二号",
  hunter_score: 84, dual_ai_prob: 82, verdict_tier: "WATCH", after_auc_pct: 5.85,
  tail_pattern: "DATA_MISSING", tail_summary: "", tail_60s_chg: null,
}, { main_pool_rank: 2, is_observation: false });
const cand3 = withV6Meta({
  ...baseCandidate, symbol: "600103.SH", code: "600103", name: "主池三号",
  hunter_score: 80, dual_ai_prob: 78, verdict_tier: "WATCH", after_auc_pct: 7.42,
  tail_pattern: "TAIL_SURGE", tail_summary: "09:20 +1.5% → 09:24 +1.7% → 09:25 +2.7%", tail_60s_chg: 1.0,
}, { main_pool_rank: 3, is_observation: false });

const obsLowOpen = withV6Meta({
  ...baseCandidate, symbol: "002301.SZ", code: "002301", name: "低开观察股",
  strategy_tags: ["r09_anti_nuke"], strategy_labels: ["断板低开防核反抽"],
  verdict_tier: "WATCH", auc_pct_chg: -3.2, m_price: 9.8, after_auc_pct: 1.5, tail_pattern: "STEADY",
}, { main_pool_rank: null, is_observation: true });
const obsBj30 = withV6Meta({
  ...baseCandidate, symbol: "831010.BJ", code: "831010", name: "北交观察股",
  strategy_tags: [], strategy_labels: [], verdict_tier: "WATCH",
  auc_pct_chg: 6.4, m_price: 22.1, after_auc_pct: 3.1, tail_pattern: "DATA_MISSING",
}, { main_pool_rank: null, is_observation: true });
const obsSector = withV6Meta({
  ...baseCandidate, symbol: "300801.SZ", code: "300801", name: "板块补充股",
  strategy_tags: [], strategy_labels: ["板块领涨补充"], verdict_tier: "WATCH",
  auc_pct_chg: 4.5, m_price: 15.2, after_auc_pct: 2.0, is_sector_supplement: true, tail_pattern: "TAIL_AMBUSH",
}, { main_pool_rank: null, is_observation: true });

function makeMatrix(extra: Record<string, unknown> = {}): AuctionMatrixPayload {
  return {
    trade_date: v6Day, phase: "FROZEN_0925", phase_label: "09:25 已定格", is_frozen: true,
    is_historical_replay: false, engine_mode: "量化规则视图", emotion: {}, sector_board: [],
    nuclear_warnings: [], overheat_warnings: [], locked_limit_bellwethers: [],
    strategy_counts: { all: 3, auction_hunter: 3 }, candidates: [cand1, cand2, cand3],
    calibration_summary: { "80_90": -1.5 } as unknown as AuctionMatrixPayload["calibration_summary"],
    scorer_version: "v6", recoverable_original: true, observation_items: [obsLowOpen, obsBj30, obsSector],
    ...extra,
  } as AuctionMatrixPayload;
}

const outcomesWithV6 = {
  days: 30, total: 128, actual_days: 22, first_date: "2026-11-18", last_date: "2026-12-28",
  big_meat_rate: 45.2, avg_t0_o2c: 1.45, avg_t1_close: 2.15, items: [], bands: [],
  v6: { days: 30, total: 24, actual_days: 2, big_meat_rate: 16.7, avg_t1_close_from_auc: -0.26, items: [] },
} as unknown as AuctionOutcomesSummary;

const outcomesColdStartV6 = {
  days: 30, total: 128, actual_days: 22, first_date: "2026-11-18", last_date: "2026-12-28",
  big_meat_rate: 45.2, avg_t0_o2c: 1.45, avg_t1_close: 2.15, items: [], bands: [],
} as unknown as AuctionOutcomesSummary;

let client: QueryClient;

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, getSnapshot) => getSnapshot());
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useTerminalStore.setState(useTerminalStore.getInitialState());
});

afterEach(() => {
  initial.clear();
  client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function renderWorkspace(matrix: AuctionMatrixPayload, selectedDate = "", outcomes: AuctionOutcomesSummary | null = outcomesWithV6) {
  client.setQueryData(["auction", "matrix", selectedDate, "all", null], matrix);
  client.setQueryData(["auction", "dates", 60], { dates: [], latest_date: matrix.trade_date });
  if (outcomes) {
    client.setQueryData(["auction", "outcomes", 30], outcomes);
    client.setQueryData(["auction", "outcomes", 30, "v6"], outcomes);
    client.setQueryData(["auction", "outcomes", 30, "v5"], outcomes);
  }
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <CallAuctionWorkspace selectedDate={selectedDate} setSelectedDate={vi.fn()} onSelectStock={vi.fn()} onAddToPool={vi.fn()} />
    </QueryClientProvider>
  );
}

describe("PGC-S69 V6 尾段与文案脱敏", () => {
  it("TAIL_AMBUSH 琥珀色警示不标抢筹/已拦截，displayText 剥离新增内部词", () => {
    const html = renderToStaticMarkup(<AuctionTailBadge item={cand1} />);
    expect(html).toContain("尾段暴拉警示");
    expect(html).toContain("text-gold");
    expect(html).not.toMatch(/抢筹|已拦截/);
    expect(html.replace(/data-tail-pattern="[^"]*"/g, "")).not.toContain("TAIL_AMBUSH");
    expect(tailPatternBadge(cand2)?.label).toBe("尾段缺测");
    expect(auctionDisplayText("TAIL_AMBUSH 警示")).toBe("");
    expect(auctionDisplayText("DATA_MISSING")).toBe("");
    expect(auctionDisplayText("shadow_ambush_adj -6")).toBe("");
  });
});

describe("PGC-S69 不可变 main_pool_rank 与 UI 排序解耦", () => {
  it("切换排序字段后保留后端 main_pool_rank 且绝不客户端重算 CORE_MEAT", () => {
    const source = [cand1, cand2, cand3];
    const byAfter = sortAuctionCandidates(source, "after_auc_pct", false);
    expect(byAfter.map((x) => x.symbol)).toEqual([cand3.symbol, cand2.symbol, cand1.symbol]);
    expect(byAfter.map((x) => (x as unknown as Record<string, unknown>).main_pool_rank)).toEqual([3, 2, 1]);
    expect(byAfter.map((x) => verdictBadge(x).label)).toEqual(["盘口观察", "盘口观察", "核心抢筹"]);

    initial.set("score", "after_auc_pct");
    const desktopHtml = renderToStaticMarkup(
      <AuctionCandidateCards candidates={source} tradeDate={v6Day} strategyFilter="all" strategyCounts={{ all: 3 }}
        onChangeStrategyFilter={vi.fn()} selectedSectorName={null} onClearSector={vi.fn()} plans={null} pool={null}
        isHistoricalReplay={false} preview={false} onSelectStock={vi.fn()} onAddToPool={vi.fn()} />
    );
    expect(desktopHtml).toMatch(/主池#3[\s\S]*序1[\s\S]*主池三号[\s\S]*主池#2[\s\S]*序2[\s\S]*主池二号[\s\S]*主池#1[\s\S]*序3[\s\S]*主池一号/);

    const phoneHtml = renderToStaticMarkup(
      <AuctionPhoneList items={byAfter} tradeDate={v6Day} sortKey="after_auc_pct" ascending={false} sort={vi.fn()}
        plans={null} pool={null} historical={false} preview={false} expanded={null} toggle={vi.fn()} loading={false}
        history={null} trace={null} inspect={vi.fn()} add={vi.fn()} />
    );
    expect(phoneHtml).toMatch(/主池#3[\s\S]*序1[\s\S]*主池三号[\s\S]*主池#2[\s\S]*序2[\s\S]*主池二号[\s\S]*主池#1[\s\S]*序3[\s\S]*主池一号/);
  });
});

describe("PGC-S69 独立只读观察区与纯观察日空态", () => {
  it("观察区独立展示计数筛选且绝不混入主池和今日预案导入", () => {
    const matrix = makeMatrix();
    const html = renderWorkspace(matrix, "", outcomesWithV6);
    expect(html).toContain('data-observation-panel="true"');
    expect(html).toContain("独立只读观察区");
    expect(html).toContain("低开观察股");
    expect(html).toContain("北交观察股");
    expect(html).toContain("板块补充股");
    expect(html).toMatch(/共 <b[^>]*>3<\/b> 只/);
    expect(html).toMatch(/观察 <b[^>]*>3<\/b> 只/);

    client.setQueryData(["auction", "matrix", v6Day, "all", null], matrix);
    const modalHtml = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanAuctionImportModal day={v6Day} busy={false} save={vi.fn()} />
      </QueryClientProvider>
    );
    expect(modalHtml).not.toContain("低开观察股");
    expect(modalHtml).not.toContain("北交观察股");

    initial.set("all", "bj30");
    const bjFiltered = renderWorkspace(matrix, "", outcomesWithV6);
    expect(bjFiltered).toContain("北交观察股");
    expect(bjFiltered).not.toContain("低开观察股");
    expect(bjFiltered).not.toContain("板块补充股");

    const emptyObsMatrix = makeMatrix({ observation_items: [] });
    initial.clear();
    const emptyObsHtml = renderWorkspace(emptyObsMatrix, "", outcomesWithV6);
    expect(emptyObsHtml).toContain("本日暂无低开防核、北交所30cm或板块补充观察标的");
  });

  it("纯观察日 recoverable_original=false 显式展示只读空态且无占位股", () => {
    const pureObs = makeMatrix({
      candidates: [], locked_limit_bellwethers: [], strategy_counts: { all: 0 },
      recoverable_original: false, display_state: "observation_only", is_observation_only_day: true,
      observation_items: [obsLowOpen, obsBj30],
    });
    const html = renderWorkspace(pureObs, "", outcomesColdStartV6);
    expect(html).toContain('data-observation-only="true"');
    expect(html).toContain("本日仅有观察/题材展示，无主池可恢复冻结原件");
    expect(html).toContain("低开观察股");
    expect(html).not.toContain("当日暂无竞价记录");
    expect(html).not.toContain("主池#");
  });
});

describe("PGC-S69 版本切换大肉口径、统计隔离与缓存防串", () => {
  it("V6 展示除权大肉口径与 outcomes.v6，冷启动 0 样本不拿 V5 旧统计顶替", () => {
    const withSamples = renderWorkspace(makeMatrix(), "", outcomesWithV6);
    expect(withSamples).toContain(V6_COPY);
    expect(withSamples).toContain("16.7%");
    expect(withSamples).toContain("-0.26%");
    expect(withSamples).not.toContain("45.2%");

    const coldStart = renderWorkspace(makeMatrix(), "", outcomesColdStartV6);
    expect(coldStart).toContain(V6_COPY);
    expect(coldStart).toContain("0 样本");
    expect(coldStart).toContain("待沉淀");
    expect(coldStart).not.toContain("45.2%");
    expect(coldStart).not.toContain("128");
  });

  it("历史 V5（显式 v5 或缺省版本）自动回切旧大肉口径与顶层旧统计", () => {
    for (const versionField of [{ scorer_version: "v5" }, { scorer_version: undefined }]) {
      const legacy = makeMatrix({
        trade_date: v5Day, is_historical_replay: true, observation_items: [],
        recoverable_original: true, ...versionField,
      });
      const html = renderWorkspace(legacy, v5Day, outcomesWithV6);
      expect(html).toContain(V5_COPY);
      expect(html).not.toContain(V6_COPY);
      expect(html).toContain("45.2%");
      expect(html).toContain("128");
      expect(html).not.toContain("16.7%");
    }
  });

  it("切换交易日与版本时隔离 placeholderData、按版本区分 outcomes 键并取消过期在途请求", async () => {
    vi.resetModules();
    const capturedQueries: Array<Record<string, unknown>> = [];
    const effects: Array<() => void> = [];
    const cancelSpy = vi.fn(async () => undefined);
    const removeSpy = vi.fn();
    const refs: Array<{ current: unknown }> = [];
    let refIndex = 0;

    vi.doMock("react", async (orig) => {
      const actual = await orig<typeof React>();
      return {
        ...actual,
        useCallback: (fn: unknown) => fn,
        useEffect: (fn: () => void) => { effects.push(fn); },
        useRef: (init: unknown) => {
          const slot = refs[refIndex] ?? (refs[refIndex] = { current: init });
          refIndex += 1;
          return slot;
        },
        useState: (v: unknown) => [v, vi.fn()],
      };
    });
    vi.doMock("@/stores/useTerminalStore", () => ({ useTerminalStore: () => vi.fn() }));
    let activeVersion: "v6" | "v5" = "v6";
    vi.doMock("@tanstack/react-query", async (orig) => {
      const actual = await orig<typeof import("@tanstack/react-query")>();
      return {
        ...actual,
        useQueryClient: () => ({ cancelQueries: cancelSpy, removeQueries: removeSpy, getQueryData: vi.fn(), invalidateQueries: vi.fn() }),
        useQuery: (opts: Record<string, unknown>) => {
          capturedQueries.push(opts);
          const key = opts.queryKey as unknown[];
          if (key[1] === "matrix") {
            return { data: makeMatrix({ scorer_version: activeVersion }), isFetching: false, isPlaceholderData: false, isPending: false, isRefetchError: false, refetch: vi.fn() };
          }
          return { data: undefined, isFetching: false, isLoading: false, refetch: vi.fn() };
        },
      };
    });
    vi.spyOn(callAuctionApi, "getAuctionOutcomes").mockResolvedValue(outcomesWithV6);

    const { useAuctionMatrix } = await import("../useAuctionMatrix");
    refIndex = 0;
    useAuctionMatrix(v6Day, null, "all");
    effects.splice(0).forEach((fn) => fn());

    const matrixOpts = capturedQueries.find((q) => (q.queryKey as unknown[])[1] === "matrix");
    const ph = matrixOpts?.placeholderData as ((prev: unknown, prevQuery?: { queryKey: unknown[] }) => unknown) | undefined;
    expect(typeof ph).toBe("function");
    const sampleData = makeMatrix();
    expect(ph?.(sampleData, { queryKey: ["auction", "matrix", v5Day, "all", null] })).toBeUndefined();
    expect(ph?.(sampleData, { queryKey: ["auction", "matrix", v6Day, "all", null] })).toBe(sampleData);

    const v6OutcomesOpts = capturedQueries.find((q) => (q.queryKey as unknown[])[1] === "outcomes");
    expect(v6OutcomesOpts?.queryKey).toEqual(["auction", "outcomes", 30, "v6"]);
    expect(v6OutcomesOpts?.enabled).toBe(true);
    expect(cancelSpy).toHaveBeenCalled();

    capturedQueries.length = 0;
    cancelSpy.mockClear();
    activeVersion = "v5";
    refIndex = 0;
    useAuctionMatrix(v5Day, null, "all");
    effects.splice(0).forEach((fn) => fn());

    const v5OutcomesOpts = capturedQueries.find((q) => (q.queryKey as unknown[])[1] === "outcomes");
    expect(v5OutcomesOpts?.queryKey).toEqual(["auction", "outcomes", 30, "v5"]);
    expect(v5OutcomesOpts?.enabled).toBe(true);
    expect(removeSpy).toHaveBeenCalled();
  });
});
