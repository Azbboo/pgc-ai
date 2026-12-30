import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider, QueryObserver } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { matrixQuery } from "@/lib/screenerQueries";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AuctionMatrixPayload, AuctionOutcomesSummary } from "@/types/callAuction";
import { CallAuctionWorkspace } from "../CallAuctionWorkspace";
import { isObservationOnlyDay, resolveEmptySnapshotNotice } from "../auctionTableHelpers";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams() }));
vi.mock("@/components/screener/useAuctionPlan", () => ({
  useAuctionPlan: () => ({ plans: null, book: null, pool: null, refresh: vi.fn() }),
}));
vi.mock("@/components/deduction/AuctionJudgePanel", () => ({ AuctionScenarioDialog: () => null }));
vi.mock("@/components/screener/useAuctionRefresh", () => ({ useAuctionRefresh: vi.fn() }));

const td = "2026-12-29";
const prevDay = "2026-12-25";

function makeMatrix(extra: Record<string, unknown> = {}): AuctionMatrixPayload {
  return {
    trade_date: td, phase: "FROZEN_0925", phase_label: "09:25 已定格", is_frozen: true,
    is_historical_replay: false, engine_mode: "量化规则视图", emotion: {}, sector_board: [],
    nuclear_warnings: [], overheat_warnings: [], locked_limit_bellwethers: [],
    strategy_counts: { all: 0 }, candidates: [], calibration_summary: {},
    scorer_version: "v6", recoverable_original: true, observation_items: [],
    display_state: "frozen", is_observation_only_day: false,
    ...extra,
  } as AuctionMatrixPayload;
}

const outcomes = {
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
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
}

let client: QueryClient;

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, getSnapshot) => getSnapshot());
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useTerminalStore.setState(useTerminalStore.getInitialState());
});

afterEach(() => {
  client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function renderWorkspace(matrix: AuctionMatrixPayload, selectedDate = "", dates: unknown[] = []) {
  client.setQueryData(["auction", "matrix", selectedDate, "all", null], matrix);
  if (dates.length) client.setQueryData(["auction", "dates", 60], { latest_date: td, dates });
  client.setQueryData(["auction", "outcomes", 30, "v6"], outcomes);
  client.setQueryData(["auction", "outcomes", 30, "v5"], outcomes);
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <CallAuctionWorkspace selectedDate={selectedDate} setSelectedDate={vi.fn()} onSelectStock={vi.fn()} onAddToPool={vi.fn()} />
    </QueryClientProvider>
  );
}

describe("R1-07 仅预警日保留风向预警栏，明确状态筛空绝不误报无记录", () => {
  it("warnings_only（仅过热 / 仅核单）及旧 empty+预警兜底均保留 AuctionWindVaneStrip 且不走整页空态", () => {
    const overheat = [{ symbol: "600701.SH", name: "过热警示股", auc_pct_chg: 7.4, auc_amt_yi: 0.9 }];
    const nuclear = [{ symbol: "002702.SZ", name: "核单警示股", auc_pct_chg: -9.8, auc_amt_yi: 0.6 }];

    const onlyOverheat = makeMatrix({
      display_state: "warnings_only", is_frozen: false, recoverable_original: false,
      overheat_warnings: overheat, nuclear_warnings: [],
    });
    const onlyNuclear = makeMatrix({
      display_state: "warnings_only", is_frozen: false, recoverable_original: false,
      overheat_warnings: [], nuclear_warnings: nuclear,
    });
    const legacyEmptyWithWarn = makeMatrix({
      display_state: "empty", is_frozen: false, recoverable_original: false,
      overheat_warnings: overheat, nuclear_warnings: [],
    });

    for (const [m, stockName, stripLabel] of [
      [onlyOverheat, "过热警示股", "大幅高开"],
      [onlyNuclear, "核单警示股", "竞价低开"],
      [legacyEmptyWithWarn, "过热警示股", "大幅高开"],
    ] as const) {
      expect(isObservationOnlyDay(m)).toBe(false);
      expect(resolveEmptySnapshotNotice(m, false, null)).toBeNull();
      const html = renderWorkspace(m, td);
      expect(html).toContain(stripLabel);
      expect(html).toContain(stockName);
      expect(html).not.toContain('data-display-state="empty"');
      expect(html).not.toContain("当日暂无竞价记录");
      expect(html).not.toContain("本日仅有观察/题材展示");
    }
  });

  it("明确 frozen / recomputed 筛空且无板块、无观察、dates 未返回时绝不退回整页无记录，保留策略筛选栏", () => {
    for (const ds of ["frozen", "recomputed"] as const) {
      const filteredEmpty = makeMatrix({
        display_state: ds,
        is_frozen: ds === "frozen",
        recoverable_original: ds === "frozen",
        candidates: [],
        sector_board: [],
        observation_items: [],
        locked_limit_bellwethers: [],
        strategy_counts: { all: 2, auction_hunter: 2, r03_leader_relay: 0 },
      });
      expect(resolveEmptySnapshotNotice(filteredEmpty, false, null)).toBeNull();
      const html = renderWorkspace(filteredEmpty, td, []);
      expect(html).toContain("全部主池");
      expect(html).toContain("弱转强共振");
      expect(html).not.toContain("竞价猎手");
      expect(html).toContain("此策略暂无满足条件的竞价候选");
      expect(html).not.toContain("当日暂无竞价记录");
      expect(html).not.toContain("本日仅有观察/题材展示");
    }
  });
});

describe("R1-08 并发预取 prefetchQuery(A) 与活跃观察者 B 竞态仲裁（真实 QueryClient）", () => {
  it.each([
    ["v5 复算 → v6 冻结", { scorer_version: "v5", is_frozen: false, display_state: "recomputed" }, { scorer_version: "v6", is_frozen: true, display_state: "frozen" }],
    ["v6 复算 → v5 冻结", { scorer_version: "v6", is_frozen: false, display_state: "recomputed" }, { scorer_version: "v5", is_frozen: true, display_state: "frozen" }],
    ["v6 复算 → v6 冻结", { scorer_version: "v6", is_frozen: false, display_state: "recomputed" }, { scorer_version: "v6", is_frozen: true, display_state: "frozen" }],
  ] as const)("重叠并发（A 预取先完成，后启动的活跃 B 后完成）：%s -> B 不抛 AbortError 且切回 A 重拉新版", async (_name, payloadA, payloadB) => {
    const { requests } = mockControlledFetch();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    // 1. Start prefetchQuery(A) first (reqSeq=1)
    const prefetchPromise = qc.prefetchQuery(matrixQuery(td, "all", null));
    await flush();
    expect(requests).toHaveLength(1);

    // 2. While A is still in flight, mount active QueryObserver(B) on same-day sector (reqSeq=2)
    const observer = new QueryObserver(qc, matrixQuery(td, "all", "T_AERO"));
    const unsub = observer.subscribe(() => {});
    await flush();
    expect(requests).toHaveLength(2);
    expect(requests[1].signal?.aborted).toBe(false);

    // 3. Older prefetch A resolves FIRST -> must NOT abort or poison newer B!
    requests[0].deferred.resolve(jsonHttpResponse(makeMatrix(payloadA)));
    await prefetchPromise;
    await flush();
    expect(requests[1].signal?.aborted).toBe(false);

    // 4. Newer active B resolves SECOND -> MUST succeed (0 AbortError!) and evict stale cached A!
    requests[1].deferred.resolve(jsonHttpResponse(makeMatrix(payloadB)));
    await flush();
    const resB = observer.getCurrentResult();
    expect(resB.status).toBe("success");
    expect(resB.error).toBeNull();
    expect(resB.data?.scorer_version).toBe(payloadB.scorer_version);
    expect(resB.data?.is_frozen).toBe(payloadB.is_frozen);
    expect(qc.getQueryData(["auction", "matrix", td, "all", null])).toBeUndefined();

    // 5. Switch observer back to A within 30s -> MUST fetch fresh B-version instead of reusing stale A!
    observer.setOptions(matrixQuery(td, "all", null));
    await flush();
    expect(requests).toHaveLength(3);
    requests[2].deferred.resolve(jsonHttpResponse(makeMatrix(payloadB)));
    await flush();
    expect(observer.getCurrentResult().data?.scorer_version).toBe(payloadB.scorer_version);
    expect(observer.getCurrentResult().data?.is_frozen).toBe(payloadB.is_frozen);
    unsub();
  });

  it.each([
    ["v5 复算 → v6 冻结", { scorer_version: "v5", is_frozen: false, display_state: "recomputed" }, { scorer_version: "v6", is_frozen: true, display_state: "frozen" }],
    ["v6 复算 → v5 冻结", { scorer_version: "v6", is_frozen: false, display_state: "recomputed" }, { scorer_version: "v5", is_frozen: true, display_state: "frozen" }],
    ["v6 复算 → v6 冻结", { scorer_version: "v6", is_frozen: false, display_state: "recomputed" }, { scorer_version: "v6", is_frozen: true, display_state: "frozen" }],
  ] as const)("反向完成顺序（后启动的 B 先完成，较早预取 A 后完成）：%s -> A 被安全丢弃不污染缓存", async (_name, payloadA, payloadB) => {
    const { requests } = mockControlledFetch();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    const prefetchPromise = qc.prefetchQuery(matrixQuery(td, "all", null));
    await flush();
    const observer = new QueryObserver(qc, matrixQuery(td, "all", "T_AERO"));
    const unsub = observer.subscribe(() => {});
    await flush();

    // Newer B resolves FIRST
    requests[1].deferred.resolve(jsonHttpResponse(makeMatrix(payloadB)));
    await flush();
    expect(observer.getCurrentResult().data?.scorer_version).toBe(payloadB.scorer_version);
    expect(observer.getCurrentResult().data?.is_frozen).toBe(payloadB.is_frozen);

    // Older prefetch A resolves LATE -> must be rejected and NOT cached
    requests[0].deferred.resolve(jsonHttpResponse(makeMatrix(payloadA)));
    await prefetchPromise;
    await flush();
    expect(qc.getQueryData(["auction", "matrix", td, "all", null])).toBeUndefined();

    // Switching back to A within 30s fetches fresh (request #3)
    observer.setOptions(matrixQuery(td, "all", null));
    await flush();
    expect(requests).toHaveLength(3);
    requests[2].deferred.resolve(jsonHttpResponse(makeMatrix(payloadB)));
    await flush();
    expect(observer.getCurrentResult().data?.scorer_version).toBe(payloadB.scorer_version);
    expect(observer.getCurrentResult().data?.is_frozen).toBe(payloadB.is_frozen);
    unsub();
  });

  it("默认日期('')预取与显式日期并发双向不误杀在途更新请求，且同日同版保持正常缓存共享", async () => {
    const { requests } = mockControlledFetch();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    // Older default-day prefetch returning prevDay/v5 while newer explicit td/v6 is in flight
    const pDefault = qc.prefetchQuery(matrixQuery("", "all", null));
    await flush();
    const observer = new QueryObserver(qc, matrixQuery(td, "all", "T_AERO"));
    const unsub = observer.subscribe(() => {});
    await flush();

    // Default-day prefetch finishes first with td + v5 -> must NOT abort newer explicit td observer
    requests[0].deferred.resolve(jsonHttpResponse(makeMatrix({ trade_date: td, scorer_version: "v5", is_frozen: false, display_state: "recomputed" })));
    await pDefault;
    await flush();
    expect(requests[1].signal?.aborted).toBe(false);

    // Newer explicit td resolves with v6 -> succeeds and evicts stale "" v5 cache
    requests[1].deferred.resolve(jsonHttpResponse(makeMatrix({ trade_date: td, scorer_version: "v6", is_frozen: true, display_state: "frozen" })));
    await flush();
    expect(observer.getCurrentResult().status).toBe("success");
    expect(qc.getQueryData(["auction", "matrix", "", "all", null])).toBeUndefined();

    // Same-day same-signature sibling (e.g. TodayPlanAuctionImportModal / full-market) shares warm cache with 0 extra fetches
    const pSame = qc.prefetchQuery(matrixQuery(td, "all", null));
    await flush();
    requests[2].deferred.resolve(jsonHttpResponse(makeMatrix({ trade_date: td, scorer_version: "v6", is_frozen: true, display_state: "frozen" })));
    await pSame;
    await flush();
    expect(requests).toHaveLength(3);
    observer.setOptions(matrixQuery(td, "all", null));
    await flush();
    expect(requests).toHaveLength(3);
    expect(observer.getCurrentResult().data?.scorer_version).toBe("v6");

    // Different historical date never evicts today's default cache
    const pHist = qc.prefetchQuery(matrixQuery(prevDay, "all", null));
    await flush();
    requests[3].deferred.resolve(jsonHttpResponse(makeMatrix({ trade_date: prevDay, scorer_version: "v5", is_frozen: true, display_state: "frozen" })));
    await pHist;
    await flush();
    expect(qc.getQueryData(["auction", "matrix", td, "all", null])).toBeDefined();
    unsub();
  });
});
