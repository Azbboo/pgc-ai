import type { QueryClient, QueryKey } from "@tanstack/react-query";

const detailListeners = new Map<string, Set<() => void>>();

export function onAuctionRevision(day: string, listener: () => void) {
  const listeners = detailListeners.get(day) ?? new Set();
  listeners.add(listener);
  detailListeners.set(day, listeners);
  return () => {
    listeners.delete(listener);
    if (!listeners.size) detailListeners.delete(day);
  };
}

export async function invalidateAuctionQueries(cache: QueryClient, day: string, snapshotOnly = false) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return;
  detailListeners.get(day)?.forEach((listener) => listener());
  const keys: QueryKey[] = [["auction", "dates"], ["auction", "sector"]];
  if (!snapshotOnly) keys.push(["auction", "matrix"], ["market", "auction-list"]);
  await Promise.all(keys.map(async (queryKey) => {
    const filters = {
      queryKey,
      predicate: ({ queryKey: key }: { queryKey: QueryKey }) => {
        if (key[1] === "sector") return key[3] === day;
        if (key[1] === "matrix") return !key[2] || key[2] === day;
        return true;
      },
    };
    // An in-flight first load can still be reading the previous published snapshot.
    await cache.cancelQueries(filters);
    await cache.invalidateQueries(filters);
  }));
}

const publicationListeners = new Set<(day: string) => void>();

export async function receiveAuctionUpdate(cache: QueryClient, payload: Record<string, unknown>) {
  const day = payload.trade_date;
  if (typeof day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return;
  if (payload.type === "auction_snapshot_ready") {
    publicationListeners.forEach((listener) => listener(day));
  }
  await invalidateAuctionQueries(cache, day);
}

/** Subscribe before submitting so a fast publication cannot race the queue response. */
export function manualAuctionReadback(cache: QueryClient) {
  const timers: number[] = [];
  const early = new Set<string>();
  let target: string | undefined;
  let stopped = false;

  function stop() {
    stopped = true;
    publicationListeners.delete(published);
    timers.forEach((timer) => window.clearTimeout(timer));
  }
  function published(day: string) {
    if (!target) early.add(day);
    else if (day === target) stop();
  }
  publicationListeners.add(published);

  async function refresh(day: string | undefined, queued: boolean) {
    if (stopped) return;
    if (!day) {
      stop();
      await cache.invalidateQueries({ queryKey: ["auction", "matrix"] });
      return;
    }
    target = day;
    if (early.has(day)) return stop();
    if (queued) {
      const delays = [3_000, 10_000, 25_000];
      delays.forEach((delay, index) => {
        timers.push(window.setTimeout(() => {
          if (stopped) return;
          if (index === delays.length - 1) stop();
          void invalidateAuctionQueries(cache, day);
        }, delay));
      });
    } else stop();
    await invalidateAuctionQueries(cache, day);
  }
  return { stop, refresh };
}
