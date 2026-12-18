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
