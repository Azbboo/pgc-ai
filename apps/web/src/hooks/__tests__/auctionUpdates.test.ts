import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { invalidateAuctionQueries, onAuctionRevision } from "@/lib/auctionUpdates";
import { expect, it, vi } from "vitest";
import { dispatchIntradayWsFrame } from "../intradaySocketHelpers";

it.each(["auction_matrix_ready", "auction_ai_ready", "auction_snapshot_ready"])("转发 %s 竞价状态", (type) => {
  const payload = { type, trade_date: "2026-12-04", ai_status: type === "auction_matrix_ready" ? "pending" : "ready" };
  const callbacks = {
    onAuctionUpdated: vi.fn(), onSessionStatus: vi.fn(), onTicks: vi.fn(), onFlash: vi.fn(),
    onSentinel: vi.fn(), onRuleTriggered: vi.fn(), onForceLogout: vi.fn(),
  };
  expect(dispatchIntradayWsFrame(JSON.stringify(payload), callbacks)).toBe("handled");
  expect(callbacks.onAuctionUpdated).toHaveBeenCalledExactlyOnceWith(payload);
  expect(callbacks.onTicks).not.toHaveBeenCalled();
});

it("先收到定格、后收到发布通知，重读日期与同日板块和详情，历史日不受影响", async () => {
  const cache = new QueryClient();
  const day = "2026-12-04", prior = "2026-12-03";
  let version = 0;
  const detail = vi.fn(() => version);
  const historical = vi.fn();
  const release = [onAuctionRevision(day, detail), onAuctionRevision(prior, historical)];
  const keys = [
    ["auction", "dates", 60], ["auction", "sector", "T", day],
    ["auction", "matrix", "", "all", null], ["market", "auction-list", "matrix", "selected"],
    ["auction", "sector", "T", prior], ["auction", "matrix", prior, "all", null],
  ];
  const queries = keys.map((queryKey) => new QueryObserver(cache, {
    queryKey, queryFn: async () => version, staleTime: 30_000,
  }));
  release.push(...queries.map((q) => q.subscribe(() => {})));
  try {
    await Promise.all(queries.map((q) => q.refetch()));
    await invalidateAuctionQueries(cache, day);
    expect(keys.map((key) => cache.getQueryData(key))).toEqual([0, 0, 0, 0, 0, 0]);
    version = 1;
    await invalidateAuctionQueries(cache, day);
    expect(keys.map((key) => cache.getQueryData(key))).toEqual([1, 1, 1, 1, 0, 0]);
    expect(detail.mock.results.map((r) => r.value)).toEqual([0, 1]);
    expect(historical).not.toHaveBeenCalled();
  } finally {
    release.forEach((dispose) => dispose());
    cache.clear();
  }
  await invalidateAuctionQueries(cache, day);
  expect(detail).toHaveBeenCalledTimes(2);
});
