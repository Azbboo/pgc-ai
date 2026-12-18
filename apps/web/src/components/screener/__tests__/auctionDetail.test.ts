import { QueryClient } from "@tanstack/react-query";
import { expect, it, vi } from "vitest";
import { invalidateAuctionQueries } from "@/lib/auctionUpdates";
import { callAuctionApi } from "@/lib/callAuctionApi";
import type { AuctionStockHistoryPayload } from "@/types/callAuction";
import { observeAuctionDetail } from "../useAuctionDetail";

vi.mock("@/stores/useAuthStore", () => ({ useAuthStore: { getState: () => ({ accessToken: true }) } }));

it("同日快照发布后重读展开股的行情与评分，旧请求迟到不能覆盖新版", async () => {
  const day = "2026-12-04", symbol = "600410.SH";
  const client = new QueryClient();
  let resolveOld!: (value: AuctionStockHistoryPayload) => void;
  const old = new Promise<AuctionStockHistoryPayload>((resolve) => { resolveOld = resolve; });
  const current: AuctionStockHistoryPayload = {
    symbol, name: "示例", trade_date: day, daily_series: [], ticks: [],
    pattern_tag: "", pattern_tone: "neutral", seal_timeline: [],
  };
  const history = vi.spyOn(callAuctionApi, "getStockAuctionHistory").mockReturnValueOnce(old).mockResolvedValue(current);
  const trace = vi.spyOn(callAuctionApi, "getAuctionTraceDetail").mockResolvedValue({ ai_prob: 80 });
  const display = vi.fn();
  const cache = new Map();
  const stop = observeAuctionDetail(day, symbol, cache, display);
  try {
    await invalidateAuctionQueries(client, "2026-12-03");
    expect(history).toHaveBeenCalledTimes(1);
    await invalidateAuctionQueries(client, day);
    expect(history).toHaveBeenCalledTimes(2);
    expect(trace).toHaveBeenCalledTimes(2);
    expect(trace).toHaveBeenLastCalledWith(symbol, day);
    expect(display).toHaveBeenLastCalledWith(day + ":" + symbol, { history: current, trace: { ai_prob: 80 } }, false);
    resolveOld({ ...current, symbol: "600411.SH" });
    await old;
    await Promise.resolve();
    expect(cache.get(day + ":" + symbol).history).toBe(current);
    stop();
    await invalidateAuctionQueries(client, day);
    expect(history).toHaveBeenCalledTimes(2);
  } finally {
    stop();
    vi.restoreAllMocks();
    client.clear();
  }
});
