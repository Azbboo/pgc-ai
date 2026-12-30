import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider, QueryObserver } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { matrixQuery } from "@/lib/screenerQueries";
import { TodayPlanAuctionImportModal } from "@/components/plan/TodayPlanAuctionImportModal";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AuctionCandidateItem, AuctionMatrixPayload, AuctionOutcomesSummary } from "@/types/callAuction";
import { AuctionTailBadge } from "../AuctionTailBadge";
import { CallAuctionWorkspace } from "../CallAuctionWorkspace";
import { isObservationOnlyDay, tailPatternBadge } from "../auctionTableHelpers";

const initial = vi.hoisted(() => new Map<unknown, unknown>());
vi.mock("react", async (importOriginal) => {
  const react = await importOriginal<typeof React>();
  return { ...react, useState: (value: unknown) => react.useState(initial.get(value) ?? value) };
});
vi.mock("@radix-ui/react-dialog", () => ({
  Root: ({ children }: { children?: React.ReactNode }) => React.createElement("div", { "data-dialog-root": "true" }, children),
  Trigger: ({ children }: { children?: React.ReactNode }) => React.createElement("button", { type: "button" }, children),
  Portal: ({ children }: { children?: React.ReactNode }) => React.createElement("div", { "data-dialog-portal": "true" }, children),
  Overlay: () => null,
  Content: ({ children }: { children?: React.ReactNode }) => React.createElement("div", { role: "dialog" }, children),
  Title: ({ children }: { children?: React.ReactNode }) => React.createElement("h2", null, children),
  Description: ({ children }: { children?: React.ReactNode }) => React.createElement("p", null, children),
  Close: ({ children }: { children?: React.ReactNode }) => React.createElement("button", { type: "button" }, children),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams() }));
vi.mock("@/components/screener/useAuctionPlan", () => ({
  useAuctionPlan: () => ({ plans: null, book: null, pool: null, refresh: vi.fn() }),
}));
vi.mock("@/components/deduction/AuctionJudgePanel", () => ({ AuctionScenarioDialog: () => null }));
vi.mock("@/components/screener/useAuctionRefresh", () => ({ useAuctionRefresh: vi.fn() }));

const v6Day = "2026-12-29";
const closedDay = "2026-12-26";
const prevDay = "2026-12-25";

const baseCand: AuctionCandidateItem = {
  symbol: "600101.SH", code: "600101", name: "主池一号", strategy_tags: ["auction_hunter"],
  strategy_labels: ["竞价猎手抢筹"], hunter_score: 89, hunter_grade: "S", sector_name: "商业航天",
  sector_score: 19, peer_rank: 1, seal_state: "none", chg_risk_flag: false, gate_passed: true,
  veto_reasons: [], dual_ai_prob: 91, dual_ai_raw: 91, pro_score: 88, k3_risk: 8,
  dual_veto: false, verdict_tier: "CORE_MEAT", engine_mode: "量化规则视图", m_price: 18.5, auc_pct_chg: 3.4,
  auc_amt_yi: 1.8, auc_vol_ratio: 3.4, auc_to_pre_vol_pct: 4.1, auc_net_wan: 860,
  cur_price: 18.9, cur_pct_chg: 5.4, after_auc_pct: 2.16, quote_status: "LIVE",
  tail_pattern: "TAIL_AMBUSH", tail_summary: "09:20 +1.0% → 09:24 +1.1% → 09:25 +3.4%",
  tail_60s_chg: 2.3, drop_from_0920_peak: 0, tail_hard_block: false, main_pool_rank: 1, is_observation: false, brief: {},
};

const r09AmbushObs = {
  ...baseCand, symbol: "002301.SZ", code: "002301", name: "低开暴拉股",
  strategy_tags: ["r09_anti_nuke"], strategy_labels: ["断板低开防核反抽"],
  hunter_score: 72.7, hunter_grade: "B", verdict_tier: "WATCH", m_price: 9.8, auc_pct_chg: -2.0,
  tail_pattern: "TAIL_AMBUSH", tail_label: "尾段暴拉警示", tail_v6: 0,
  tail_summary: "", tail_60s_chg: 2.0, main_pool_rank: null, is_observation: true,
} as AuctionCandidateItem;

const r09MissingObs = {
  ...r09AmbushObs, symbol: "002302.SZ", code: "002302", name: "低开缺测股",
  tail_pattern: "DATA_MISSING", tail_label: "尾段缺测", tail_v6: 0, tail_60s_chg: null,
} as AuctionCandidateItem;

function makeMatrix(extra: Record<string, unknown> = {}): AuctionMatrixPayload {
  return {
    trade_date: v6Day, phase: "FROZEN_0925", phase_label: "09:25 已定格", is_frozen: true,
    is_historical_replay: false, engine_mode: "量化规则视图", emotion: {}, sector_board: [],
    nuclear_warnings: [], overheat_warnings: [], locked_limit_bellwethers: [],
    strategy_counts: { all: 1, auction_hunter: 1 }, candidates: [baseCand],
    calibration_summary: {}, scorer_version: "v6", recoverable_original: true,
    observation_items: [], display_state: "frozen", is_observation_only_day: false,
    ...extra,
  } as AuctionMatrixPayload;
}

const sampleOutcomes = {
  days: 30, total: 120, actual_days: 20, first_date: "2026-11-18", last_date: "2026-12-28",
  big_meat_rate: 45.2, avg_t0_o2c: 1.4, avg_t1_close: 2.1, items: [], bands: [],
  v6: { days: 30, total: 22, actual_days: 2, big_meat_rate: 18.2, avg_t1_close_from_auc: -0.13, items: [] },
} as unknown as AuctionOutcomesSummary;

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function jsonHttpResponse(payload: unknown): Response {
  return { ok: true, status: 200, headers: new Headers(), json: async () => payload } as unknown as Response;
}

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

function renderWorkspace(matrix: AuctionMatrixPayload, selectedDate: string) {
  client.setQueryData(["auction", "matrix", selectedDate, "all", null], matrix);
  client.setQueryData(["auction", "dates", 60], {
    latest_date: v6Day,
    dates: [{ trade_date: v6Day, stock_count: 3, is_frozen: true, top_sector_name: "商业航天", top_sector_score: 19, emotion_label: "发酵" }],
  });
  client.setQueryData(["auction", "outcomes", 30, "v6"], sampleOutcomes);
  client.setQueryData(["auction", "outcomes", 30, "v5"], sampleOutcomes);
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <CallAuctionWorkspace selectedDate={selectedDate} setSelectedDate={vi.fn()} onSelectStock={vi.fn()} onAddToPool={vi.fn()} />
    </QueryClientProvider>
  );
}

describe("B13 七态 display_state 与 is_observation_only_day 严格判定", () => {
  it("绝不仅凭 recoverable_original=false 误报纯观察日，六类非观察态和旧载荷一律返回 false", () => {
    const emptyBase = { candidates: [], locked_limit_bellwethers: [], recoverable_original: false, is_frozen: false };
    for (const ds of ["market_closed", "pre_open", "empty", "corrupted_archive", "frozen", "recomputed"] as const) {
      const m = makeMatrix({ ...emptyBase, display_state: ds, is_observation_only_day: false });
      expect(isObservationOnlyDay(m), ds).toBe(false);
    }
    const legacyMissingFields = makeMatrix({ ...emptyBase, display_state: undefined, is_observation_only_day: undefined });
    expect(isObservationOnlyDay(legacyMissingFields)).toBe(false);

    const obsWithItems = makeMatrix({ ...emptyBase, display_state: "observation_only", is_observation_only_day: true, observation_items: [r09AmbushObs] });
    const obsThemeOnly = makeMatrix({
      ...emptyBase, display_state: "observation_only", is_observation_only_day: true,
      observation_items: [], sector_board: [{ theme_code: "T1", theme_name: "低空经济", stock_count: 10, strong_cnt: 3, strong_ratio: 0.3, auc_net: 1e7, auc_buy: 2e7, auc_sell: 1e7, bs_ratio: 2, out_ratio: 0.1, avg_vr: 2, avg_chg: 1.5, has_net_data: true, sector_score: 14, is_emerging_small: false, is_fake_strong: false }],
    });
    expect(isObservationOnlyDay(obsWithItems)).toBe(true);
    expect(isObservationOnlyDay(obsThemeOnly)).toBe(true);
  });

  it("休市、原件损坏、V5/V6 无数据、盘前空态保留恢复入口，绝不显示纯观察提示", () => {
    const cases = [
      { label: "当日休市", state: "market_closed", td: closedDay, version: "v6" },
      { label: "原始竞价记录不完整，暂不可用", state: "corrupted_archive", td: prevDay, version: "v6" },
      { label: "缺少当日竞价量价记录", state: "empty", td: prevDay, version: "v6" },
      { label: "缺少当日竞价量价记录", state: "empty", td: prevDay, version: "v5" },
      { label: "盘前准备 · 等待 09:15", state: "pre_open", td: "2026-12-30", version: "v6" },
    ] as const;
    for (const c of cases) {
      const m = makeMatrix({
        trade_date: c.td, phase_label: c.label, scorer_version: c.version, is_frozen: false,
        recoverable_original: false, candidates: [], locked_limit_bellwethers: [], sector_board: [],
        observation_items: [], display_state: c.state, is_observation_only_day: false,
      });
      const html = renderWorkspace(m, c.td);
      expect(html, c.state).toContain(c.label);
      expect(html, c.state).toContain("回到最新竞价");
      expect(html, c.state).toContain("查看");
      expect(html, c.state).not.toContain("本日仅有观察/题材展示");
      expect(html, c.state).not.toContain('data-observation-only="true"');
    }
  });

  it("策略/板块筛空主池绝不误触纯观察提示，纯题材日正确渲染纯观察提示", () => {
    const filteredEmpty = makeMatrix({
      is_frozen: false, recoverable_original: false, candidates: [], locked_limit_bellwethers: [],
      display_state: "recomputed", is_observation_only_day: false,
      strategy_counts: { all: 3, r03_leader_relay: 0 },
    });
    const filteredHtml = renderWorkspace(filteredEmpty, "");
    expect(filteredHtml).toContain("此策略暂无满足条件的竞价候选");
    expect(filteredHtml).not.toContain("本日仅有观察/题材展示");

    const themeOnly = makeMatrix({
      trade_date: prevDay, is_frozen: false, recoverable_original: false, candidates: [],
      locked_limit_bellwethers: [], observation_items: [], display_state: "observation_only",
      is_observation_only_day: true,
      sector_board: [{ theme_code: "T_LOW", theme_name: "低空经济", stock_count: 15, strong_cnt: 4, strong_ratio: 0.27, auc_net: 5e7, auc_buy: 8e7, auc_sell: 3e7, bs_ratio: 2.6, out_ratio: 0.2, avg_vr: 2.1, avg_chg: 1.8, has_net_data: true, sector_score: 15, is_emerging_small: false, is_fake_strong: false }],
    });
    const themeHtml = renderWorkspace(themeOnly, prevDay);
    expect(themeHtml).toContain('data-observation-only="true"');
    expect(themeHtml).toContain("本日仅有观察/题材展示，无主池可恢复冻结原件");
    expect(themeHtml).toContain("低空经济");
    expect(themeHtml).not.toContain("主池#");
  });
});

describe("B14 真实 QueryClient + QueryObserver 同日兄弟键与跨版竞态隔离", () => {
  type ReqRec = { url: string; signal?: AbortSignal; deferred: ReturnType<typeof createDeferred<Response>> };

  function mockControlledFetch() {
    const requests: ReqRec[] = [];
    const fetchSpy = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const deferred = createDeferred<Response>();
      requests.push({ url: String(input), signal: init?.signal ?? undefined, deferred });
      return deferred.promise;
    });
    vi.stubGlobal("fetch", fetchSpy);
    return { requests, fetchSpy };
  }

  async function flush() {
    for (let i = 0; i < 6; i += 1) await Promise.resolve();
  }

  it("全市场 A 慢请求(v5) → 切同日板块 B 先返 v6 → A 迟到返回 → 30 秒内切回 A 必须展示 v6 且实时中止 A", async () => {
    const { requests } = mockControlledFetch();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const observer = new QueryObserver(qc, matrixQuery(v6Day, "all", null));
    const unsub = observer.subscribe(() => {});
    await flush();

    expect(requests).toHaveLength(1);
    const reqA1 = requests[0];
    expect(reqA1.signal).toBeInstanceOf(AbortSignal);
    expect(reqA1.signal?.aborted).toBe(false);

    // Switch to same-day sector B while A is still in flight
    observer.setOptions(matrixQuery(v6Day, "all", "T_AERO"));
    await flush();
    expect(reqA1.signal?.aborted).toBe(true);
    expect(requests).toHaveLength(2);
    const reqB = requests[1];

    // Sector B resolves first with v6
    reqB.deferred.resolve(jsonHttpResponse(makeMatrix({ scorer_version: "v6", is_frozen: true, display_state: "frozen" })));
    await flush();
    expect(observer.getCurrentResult().data?.scorer_version).toBe("v6");

    // Slow A finally resolves late with stale v5
    reqA1.deferred.resolve(jsonHttpResponse(makeMatrix({ scorer_version: "v5", is_frozen: false, display_state: "recomputed" })));
    await flush();
    expect(qc.getQueryData(["auction", "matrix", v6Day, "all", null])).toBeUndefined();

    // Switch back to full-market A within 30s -> must fetch fresh v6, never stale v5
    observer.setOptions(matrixQuery(v6Day, "all", null));
    await flush();
    expect(requests).toHaveLength(3);
    requests[2].deferred.resolve(jsonHttpResponse(makeMatrix({ scorer_version: "v6", is_frozen: true, display_state: "frozen" })));
    await flush();
    expect(observer.getCurrentResult().data?.scorer_version).toBe("v6");
    unsub();
  });

  it("反向：全市场 A 慢请求(v6) → 切同日板块 B 先返 v5 → A 迟到返回 → 切回 A 不得展示陈旧 v6", async () => {
    const { requests } = mockControlledFetch();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const observer = new QueryObserver(qc, matrixQuery(v6Day, "all", null));
    const unsub = observer.subscribe(() => {});
    await flush();

    const reqA1 = requests[0];
    observer.setOptions(matrixQuery(v6Day, "all", "T_AERO"));
    await flush();
    expect(reqA1.signal?.aborted).toBe(true);

    requests[1].deferred.resolve(jsonHttpResponse(makeMatrix({ scorer_version: "v5", is_frozen: false, display_state: "recomputed" })));
    await flush();
    expect(observer.getCurrentResult().data?.scorer_version).toBe("v5");

    reqA1.deferred.resolve(jsonHttpResponse(makeMatrix({ scorer_version: "v6", is_frozen: false, display_state: "recomputed" })));
    await flush();
    expect(qc.getQueryData(["auction", "matrix", v6Day, "all", null])).toBeUndefined();

    observer.setOptions(matrixQuery(v6Day, "all", null));
    await flush();
    expect(requests).toHaveLength(3);
    requests[2].deferred.resolve(jsonHttpResponse(makeMatrix({ scorer_version: "v5", is_frozen: false, display_state: "recomputed" })));
    await flush();
    expect(observer.getCurrentResult().data?.scorer_version).toBe("v5");
    unsub();
  });

  it("已缓存兄弟键失效：A 先缓存 v5 → 切 B 返回 v6 → 30 秒内切回 A 清退旧缓存；同版复用不变", async () => {
    const { requests } = mockControlledFetch();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const observer = new QueryObserver(qc, matrixQuery(v6Day, "all", null));
    const unsub = observer.subscribe(() => {});
    await flush();

    // A completes and caches v5
    requests[0].deferred.resolve(jsonHttpResponse(makeMatrix({ scorer_version: "v5", is_frozen: false, display_state: "recomputed" })));
    await flush();
    expect(observer.getCurrentResult().data?.scorer_version).toBe("v5");

    // Switch to same-day sector B, which returns v6 -> must evict cached v5 sibling A
    observer.setOptions(matrixQuery(v6Day, "all", "T_AERO"));
    await flush();
    requests[1].deferred.resolve(jsonHttpResponse(makeMatrix({ scorer_version: "v6", is_frozen: true, display_state: "frozen" })));
    await flush();
    expect(qc.getQueryData(["auction", "matrix", v6Day, "all", null])).toBeUndefined();

    // Switch back to A within 30s -> must refetch instead of reusing stale v5
    observer.setOptions(matrixQuery(v6Day, "all", null));
    await flush();
    expect(requests).toHaveLength(3);
    requests[2].deferred.resolve(jsonHttpResponse(makeMatrix({ scorer_version: "v6", is_frozen: true, display_state: "frozen" })));
    await flush();
    expect(observer.getCurrentResult().data?.scorer_version).toBe("v6");

    // Same-day same-version switch back to B within 30s -> reuses warm v6 cache (0 new requests!)
    observer.setOptions(matrixQuery(v6Day, "all", "T_AERO"));
    await flush();
    expect(requests).toHaveLength(3);
    expect(observer.getCurrentResult().data?.scorer_version).toBe("v6");
    unsub();
  });

  it("默认日期('')与显式日期双向切版、切日及快速连续切换均中止旧请求并清退异版兄弟键", async () => {
    const { requests } = mockControlledFetch();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const observer = new QueryObserver(qc, matrixQuery("", "all", null));
    const unsub = observer.subscribe(() => {});
    await flush();

    // Default latest day caches v5
    requests[0].deferred.resolve(jsonHttpResponse(makeMatrix({ trade_date: v6Day, scorer_version: "v5", is_frozen: false, display_state: "recomputed" })));
    await flush();

    // Rapid switch: prevDay (in-flight) -> default day sector (returns v6 for v6Day)
    observer.setOptions(matrixQuery(prevDay, "all", null));
    await flush();
    const reqPrev = requests[1];
    observer.setOptions(matrixQuery("", "all", "T_AERO"));
    await flush();
    expect(reqPrev.signal?.aborted).toBe(true);

    requests[2].deferred.resolve(jsonHttpResponse(makeMatrix({ trade_date: v6Day, scorer_version: "v6", is_frozen: true, display_state: "frozen" })));
    await flush();
    // Stale default-day v5 sibling must be evicted
    expect(qc.getQueryData(["auction", "matrix", "", "all", null])).toBeUndefined();
    unsub();
  });
});

describe("B08 r09 观察行尾段联动与 P2 展开计划导入弹窗正反样本", () => {
  it("r09 低开断板观察行准确渲染琥珀色尾段暴拉警示与尾段缺测，绝不标抢筹", () => {
    const ambushBadge = tailPatternBadge(r09AmbushObs);
    expect(ambushBadge?.label).toBe("尾段暴拉警示");
    expect(ambushBadge?.chipCls).toContain("text-gold");
    expect(tailPatternBadge(r09MissingObs)?.label).toBe("尾段缺测");

    const m = makeMatrix({ observation_items: [r09AmbushObs, r09MissingObs] });
    const html = renderWorkspace(m, "");
    expect(html).toContain("低开暴拉股");
    expect(html).toContain("低开缺测股");
    expect(html).toContain("尾段暴拉警示");
    expect(html).toContain("尾段缺测");
    expect(html).not.toContain("尾段抢筹");
    expect(renderToStaticMarkup(<AuctionTailBadge item={r09AmbushObs} />)).toContain("尾段暴拉警示");
  });

  it("展开 TodayPlanAuctionImportModal 后，主池标的可勾选且观察标的不可选（含有限 hunter_score 的 r09）", () => {
    const m = makeMatrix({
      candidates: [baseCand],
      observation_items: [r09AmbushObs, r09MissingObs],
    });
    client.setQueryData(["auction", "matrix", v6Day, "all", null], m);
    initial.set(false, true);
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanAuctionImportModal day={v6Day} busy={false} save={vi.fn()} />
      </QueryClientProvider>
    );
    expect(html).toContain('role="dialog"');
    expect(html).toContain("主池一号");
    expect(html).toContain('type="checkbox"');
    expect(html).toContain("尾段暴拉警示");
    expect(html).not.toContain("低开暴拉股");
    expect(html).not.toContain("低开缺测股");
  });
});
