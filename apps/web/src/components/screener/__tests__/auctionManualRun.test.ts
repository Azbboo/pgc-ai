import { QueryClient, QueryObserver, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { dispatchIntradayWsFrame } from "@/hooks/intradaySocketHelpers";
import { receiveAuctionUpdate } from "@/lib/auctionUpdates";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { observeAuctionDetail } from "../useAuctionDetail";
import { useAuctionMatrix } from "../useAuctionMatrix";

vi.mock("react", async (original) => ({
  ...await original<typeof import("react")>(),
  useCallback: (fn: unknown) => fn, useEffect: vi.fn(),
  useRef: (current: unknown) => ({ current }), useState: (v: unknown) => [v, vi.fn()],
}));
vi.mock("@tanstack/react-query", async (original) => ({
  ...await original<typeof import("@tanstack/react-query")>(),
  useQueryClient: vi.fn(), useQuery: () => ({ isFetching: false, isPlaceholderData: false }),
}));
vi.mock("@/stores/useAuthStore", () => ({ useAuthStore: { getState: () => ({ accessToken: true }) } }));
vi.mock("@/stores/useTerminalStore", () => ({ useTerminalStore: () => vi.fn() }));

const day = "2026-12-04", other = "2026-12-03";
const keys = [
  ["auction", "matrix", day, "all", "T"], ["auction", "dates", 60], ["auction", "sector", "T", day],
  ["auction", "matrix", other, "all", "T"], ["auction", "sector", "T", other],
];
let cache: QueryClient;
let version: number;
const cleanup: Array<() => void> = [];
const unmount: Array<() => void> = [];

beforeEach(async () => {
  vi.useFakeTimers();
  vi.stubGlobal("window", { setTimeout, clearTimeout });
  vi.mocked(useEffect).mockImplementation((fn) => {
    const stop = fn();
    if (stop) unmount.push(stop);
  });
  version = 0;
  cache = new QueryClient({ defaultOptions: { queries: { gcTime: Infinity, staleTime: Infinity } } });
  vi.mocked(useQueryClient).mockReturnValue(cache);
  for (const queryKey of keys) {
    const query = new QueryObserver(cache, { queryKey, queryFn: async () => version });
    cleanup.push(query.subscribe(() => {}));
    await query.refetch();
  }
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

it.each(["发布通知", "离线补读"])("手动补算历史日先读到旧版，%s 后矩阵、日期、板块与已展开详情一致更新", async (mode) => {
  const display = vi.fn();
  cleanup.push(observeAuctionDetail(day, "600410.SH", new Map(), display));
  const matrix = useAuctionMatrix(day, "T", "all");
  await matrix.handleManualRun();
  const data = () => keys.map((key) => cache.getQueryData(key));
  expect(data()).toEqual([0, 0, 0, 0, 0]);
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
    expect(data()[0]).toBe(0);
    await vi.advanceTimersByTimeAsync(1);
  }
  expect(data()).toEqual([1, 1, 1, 0, 0]);
  expect(display.mock.lastCall?.[1]).toMatchObject({ history: { name: "样本1" }, trace: { ai_prob: 1 } });
  const calls = vi.mocked(callAuctionApi.getStockAuctionHistory).mock.calls.length;
  version = 2;
  await vi.advanceTimersByTimeAsync(22_000);
  expect(data()[0]).toBe(mode === "发布通知" ? 1 : 2);
  expect(callAuctionApi.getStockAuctionHistory).toHaveBeenCalledTimes(calls + (mode === "发布通知" ? 0 : 2));
  await vi.advanceTimersByTimeAsync(60_000);
  expect(vi.getTimerCount()).toBe(0);
});

it.each(["排队后离开", "请求中离开", "通知早于排队响应"])("%s 均不留下补读定时器", async (scenario) => {
  const matrix = useAuctionMatrix(day, "T", "all");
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
  expect(cache.getQueryData(keys[0])).toBe(0);
  expect(vi.getTimerCount()).toBe(0);
});
