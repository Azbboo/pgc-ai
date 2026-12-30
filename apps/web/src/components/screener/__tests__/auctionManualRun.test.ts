import { QueryClient, QueryObserver, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { dispatchIntradayWsFrame } from "@/hooks/intradaySocketHelpers";
import { receiveAuctionUpdate } from "@/lib/auctionUpdates";
import { callAuctionApi } from "@/lib/callAuctionApi";
import type { AuctionMatrixPayload } from "@/types/callAuction";
import { observeAuctionDetail } from "../useAuctionDetail";
import { useAuctionMatrix } from "../useAuctionMatrix";

const queryResult = vi.hoisted(() => ({
  current: {
    data: undefined as AuctionMatrixPayload | undefined,
    isFetching: false,
    isPlaceholderData: false,
    isError: false,
    isRefetchError: false,
  },
}));

vi.mock("react", async (original) => ({
  ...await original<typeof import("react")>(),
  useCallback: (fn: unknown) => fn,
  useEffect: vi.fn(),
  useRef: (current: unknown) => ({ current }),
  useState: (v: unknown) => [v, vi.fn()],
}));
vi.mock("@tanstack/react-query", async (original) => ({
  ...await original<typeof import("@tanstack/react-query")>(),
  useQueryClient: vi.fn(),
  useQuery: (opts: { queryKey?: readonly unknown[] }) =>
    opts?.queryKey?.[1] === "matrix"
      ? queryResult.current
      : opts?.queryKey?.[1] === "dates"
        ? { data: { dates: [{ trade_date: day, is_frozen: true }], latest_date: day }, isFetching: false, isPlaceholderData: false, isError: false, isRefetchError: false }
        : { data: undefined, isFetching: false, isPlaceholderData: false, isError: false, isRefetchError: false },
}));
vi.mock("../useAuctionRefresh", () => ({ useAuctionRefresh: vi.fn() }));
vi.mock("@/stores/useAuthStore", () => ({ useAuthStore: { getState: () => ({ accessToken: true }) } }));
vi.mock("@/stores/useTerminalStore", () => ({ useTerminalStore: () => vi.fn() }));

const day = "2026-12-30";
const other = "2026-12-29";
const keys = [
  ["auction", "matrix", "", "all", "T"],
  ["auction", "dates", 60],
  ["auction", "sector", "T", day],
  ["auction", "matrix", other, "all", "T"],
  ["auction", "sector", "T", other],
] as const;

function makeLiveV6Matrix(extra: Partial<AuctionMatrixPayload> = {}): AuctionMatrixPayload {
  return {
    trade_date: day,
    phase: "FROZEN_0925",
    phase_label: "09:25 已定格",
    is_frozen: true,
    is_historical_replay: false,
    scorer_version: "v6",
    display_state: "frozen",
    engine_mode: "量化规则视图",
    emotion: {},
    sector_board: [],
    nuclear_warnings: [],
    overheat_warnings: [],
    locked_limit_bellwethers: [],
    strategy_counts: { all: 0 },
    candidates: [],
    calibration_summary: {},
    ...extra,
  };
}

let cache: QueryClient;
let version: number;
const cleanup: Array<() => void> = [];
const unmount: Array<() => void> = [];

beforeEach(async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-30T10:00:00+08:00"));
  vi.stubGlobal("window", { setTimeout, clearTimeout });
  vi.mocked(useEffect).mockImplementation((fn) => {
    const stop = fn();
    if (stop) unmount.push(stop);
  });
  version = 0;
  cache = new QueryClient({ defaultOptions: { queries: { gcTime: Infinity, staleTime: Infinity } } });
  vi.mocked(useQueryClient).mockReturnValue(cache);
  for (const queryKey of keys) {
    const isLiveMatrix = queryKey[1] === "matrix" && queryKey[2] === "";
    const query = new QueryObserver(cache, {
      queryKey,
      queryFn: async () => (isLiveMatrix ? makeLiveV6Matrix({ phase_label: `rev-${version}` }) : version),
    });
    cleanup.push(query.subscribe(() => {}));
    await query.refetch();
  }
  queryResult.current = {
    data: makeLiveV6Matrix({ phase_label: "rev-0" }),
    isFetching: false,
    isPlaceholderData: false,
    isError: false,
    isRefetchError: false,
  };
  vi.spyOn(callAuctionApi, "triggerManualAuctionRun").mockResolvedValue({ ok: true, queued: true, trade_date: day });
  vi.spyOn(callAuctionApi, "getAuctionTraceDetail").mockImplementation(async () => ({ ai_prob: version }));
  vi.spyOn(callAuctionApi, "getStockAuctionHistory").mockImplementation(async () => ({
    symbol: "600410.SH", name: "样本" + version, trade_date: day, daily_series: [], ticks: [],
    pattern_tag: "", pattern_tone: "neutral", seal_timeline: [],
  }));
});

function leave() {
  unmount.splice(0).forEach((fn) => fn());
}

afterEach(() => {
  leave();
  cleanup.splice(0).forEach((fn) => fn());
  cache.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function frame(trade_date = day, type = "auction_snapshot_ready") {
  let update: Promise<void> | undefined;
  dispatchIntradayWsFrame(JSON.stringify({ type, trade_date }), {
    onAuctionUpdated: (payload) => { update = receiveAuctionUpdate(cache, payload); },
    onSessionStatus: vi.fn(), onTicks: vi.fn(), onFlash: vi.fn(), onSentinel: vi.fn(),
    onRuleTriggered: vi.fn(), onForceLogout: vi.fn(),
  });
  return update;
}

const matrixRev = () => (cache.getQueryData(keys[0]) as AuctionMatrixPayload | undefined)?.phase_label;

it.each(["发布通知", "离线补读"])("手动触发当日 V6 先读到旧版，%s 后矩阵、日期、板块与已展开详情一致更新", async (mode) => {
  const display = vi.fn();
  cleanup.push(observeAuctionDetail(day, "600410.SH", new Map(), display));
  const matrix = useAuctionMatrix("", "T", "all");
  await matrix.handleManualRun();
  const data = () => [matrixRev(), ...keys.slice(1).map((key) => cache.getQueryData(key))];
  expect(data()).toEqual(["rev-0", 0, 0, 0, 0]);
  expect(callAuctionApi.triggerManualAuctionRun).toHaveBeenCalledWith(expect.objectContaining({ trade_date: day }));
  if (mode === "离线补读") {
    await frame(other);
    await frame(day, "auction_matrix_ready");
    await frame(day, "auction_ai_ready");
  }
  version = 1;
  if (mode === "发布通知") await frame();
  else {
    await vi.advanceTimersByTimeAsync(2999);
    expect(matrixRev()).toBe("rev-0");
    await vi.advanceTimersByTimeAsync(1);
  }
  expect(data()).toEqual(["rev-1", 1, 1, 0, 0]);
  expect(display.mock.lastCall?.[1]).toMatchObject({ history: { name: "样本1" }, trace: { ai_prob: 1 } });
  const calls = vi.mocked(callAuctionApi.getStockAuctionHistory).mock.calls.length;
  version = 2;
  await vi.advanceTimersByTimeAsync(22_000);
  expect(matrixRev()).toBe(mode === "发布通知" ? "rev-1" : "rev-2");
  expect(callAuctionApi.getStockAuctionHistory).toHaveBeenCalledTimes(calls + (mode === "发布通知" ? 0 : 2));
  await vi.advanceTimersByTimeAsync(60_000);
  expect(vi.getTimerCount()).toBe(0);
});

it.each(["排队后离开", "请求中离开", "通知早于排队响应"])("%s 均不留下补读定时器", async (scenario) => {
  const matrix = useAuctionMatrix("", "T", "all");
  const request = matrix.handleManualRun();
  if (scenario === "请求中离开") leave();
  if (scenario === "通知早于排队响应") await frame();
  await request;
  if (scenario === "排队后离开") {
    expect(vi.getTimerCount()).toBeGreaterThanOrEqual(3);
    leave();
  }
  version = 1;
  await vi.advanceTimersByTimeAsync(30_000);
  expect(matrixRev()).toBe("rev-0");
  expect(vi.getTimerCount()).toBe(0);
});

it("S70-R0-04 未解析、缺日期、历史日、V5、刷新失败与旧闭包重读缓存均拒绝手动触发", async () => {
  // 1. Unresolved matrix (data == null)
  queryResult.current = { data: undefined, isFetching: false, isPlaceholderData: false, isError: false, isRefetchError: false };
  await useAuctionMatrix("", "T", "all").handleManualRun();

  // 2. Missing/empty trade_date
  const missingDate = makeLiveV6Matrix({ trade_date: "" });
  cache.setQueryData(keys[0], missingDate);
  queryResult.current = { data: missingDate, isFetching: false, isPlaceholderData: false, isError: false, isRefetchError: false };
  await useAuctionMatrix("", "T", "all").handleManualRun();

  // 3. Historical day
  const histV6 = makeLiveV6Matrix({ trade_date: other });
  cache.setQueryData(["auction", "matrix", other, "all", "T"], histV6);
  queryResult.current = { data: histV6, isFetching: false, isPlaceholderData: false, isError: false, isRefetchError: false };
  await useAuctionMatrix(other, "T", "all").handleManualRun();

  // 4. Same-day V5
  const sameDayV5 = makeLiveV6Matrix({ scorer_version: "v5" });
  cache.setQueryData(keys[0], sameDayV5);
  queryResult.current = { data: sameDayV5, isFetching: false, isPlaceholderData: false, isError: false, isRefetchError: false };
  await useAuctionMatrix("", "T", "all").handleManualRun();

  // 5. Refresh error retaining valid V6 data
  const validToday = makeLiveV6Matrix();
  cache.setQueryData(keys[0], validToday);
  queryResult.current = { data: validToday, isFetching: false, isPlaceholderData: false, isError: true, isRefetchError: true };
  await useAuctionMatrix("", "T", "all").handleManualRun();

  // 6. Stale closure callback captured while valid V6, then cache flips to V5 or error before invocation
  queryResult.current = { data: validToday, isFetching: false, isPlaceholderData: false, isError: false, isRefetchError: false };
  const staleHook = useAuctionMatrix("", "T", "all");
  cache.setQueryData(keys[0], sameDayV5);
  await staleHook.handleManualRun();
  cache.setQueryData(keys[0], validToday);
  const q = cache.getQueryCache().find({ queryKey: keys[0], exact: true });
  q?.setState({ ...q.state, status: "error", error: new Error("refresh failed"), fetchStatus: "idle" });
  await staleHook.handleManualRun();

  expect(callAuctionApi.triggerManualAuctionRun).not.toHaveBeenCalled();
});
