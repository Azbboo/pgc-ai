"use client";

import { useEffect, useRef, useState } from "react";
import { useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { marketQueryKeys } from "@/hooks/useMarketQueries";
import { matchesChanPrices } from "@/lib/chanAnchors";
import type { ChanOverlayResponse, ChanPeriod } from "@/lib/chanApi";
import { ApiError } from "@/lib/httpClient";
import { chartQuoteKey, sanitizeAshareBars } from "@/lib/klineHelpers";
import { useAuthStore } from "@/stores/useAuthStore";
import type { UniversalKlineBar, UniversalKlineResponse } from "@/types/terminal";

const WAIT_INFLIGHT_MS = 160;
const SUCCESS_COOLDOWN_MS = 5_000;
const DEFAULT_RATE_LIMIT_SEC = 5;
const DEGRADED_REASONS = new Set(["upstream_timeout_or_empty", "no_data", "offline_empty"]);

type SyncAttemptOutcome = { stop?: boolean; nextDelayMs?: number; deferMs?: number };

export function scheduleChanSync(read: () => Promise<unknown>, exhausted: () => void, initialDelay = 500) {
  let cancelled = false;
  let timer: number;
  const attempt = (last: boolean, delay: number) => {
    if (typeof window === "undefined") return;
    timer = window.setTimeout(async () => {
      let outcome: unknown;
      try {
        outcome = await read();
      } catch {
        // A transient transport failure consumes one attempt as well.
      }
      if (cancelled || typeof window === "undefined") return;
      const meta = outcome && typeof outcome === "object" ? (outcome as SyncAttemptOutcome) : undefined;
      if (meta?.stop) { exhausted(); return; }
      if (meta?.deferMs && meta.deferMs > 0) { attempt(last, meta.deferMs); return; }
      if (last) exhausted();
      else attempt(true, Math.max(1200, meta?.nextDelayMs ?? 1200));
    }, delay);
  };
  attempt(false, Math.max(0, initialDelay));
  return () => {
    cancelled = true;
    if (typeof window !== "undefined") window.clearTimeout(timer);
  };
}

type Basis = { symbol: string; period: string; range: string; adjust: string; count: number; latest?: string | null; adjusted?: boolean };
type FetchedSide<T> = { candidate?: T; preFetchQuery?: object; preFetchUpdateCount: number; rateLimitSec?: number };
type InflightEntry<T> = { promise: Promise<FetchedSide<T>>; controller: AbortController; subscribers: Set<symbol> };
type ClientCoordinator = {
  inflight: Map<string, InflightEntry<unknown>>;
  rateLimitedUntil: Map<string, number>;
  successCooldownUntil: Map<string, number>;
  listeners: Map<string, Set<() => void>>;
};

const coordinators = new WeakMap<QueryClient, ClientCoordinator>();
function getCoordinator(client: QueryClient): ClientCoordinator {
  let coord = coordinators.get(client);
  if (!coord) {
    coord = { inflight: new Map(), rateLimitedUntil: new Map(), successCooldownUntil: new Map(), listeners: new Map() };
    coordinators.set(client, coord);
  }
  return coord;
}
const coordKey = (generation: number, queryKey: QueryKey) => `${generation}|${JSON.stringify(queryKey)}`;
const serverCooldownKey = (generation: number, symbol: string, period: string) => `${generation}|${symbol.trim().toUpperCase()}|${period}`;
const isPos = (n: unknown): n is number => typeof n === "number" && Number.isFinite(n) && n > 0;
const maxDate = (a?: string | null, b?: string | null) => (!a ? b ?? null : !b ? a : a >= b ? a : b);
const isLiveRefreshOrigin = (c: { data_origin?: unknown; stale_reason?: unknown }) =>
  c.data_origin === "live" || (c.data_origin === "cached" && c.stale_reason === "previous_session");

function detachSubscriber(coord: ClientCoordinator, token: symbol): void {
  for (const entry of coord.inflight.values()) {
    if (entry.subscribers.delete(token) && entry.subscribers.size === 0) entry.controller.abort();
  }
}

function publishRateLimit(coord: ClientCoordinator, srvKey: string, sec: number): void {
  const next = Math.max(coord.rateLimitedUntil.get(srvKey) ?? 0, Date.now() + sec * 1000);
  coord.rateLimitedUntil.set(srvKey, next);
  for (const notify of coord.listeners.get(srvKey) ?? []) notify();
}

function extractRateLimitSeconds(err: unknown): number | null {
  if (!err || typeof err !== "object") return null;
  const status = err instanceof ApiError ? err.status : (err as { status?: unknown }).status;
  if (status !== 429) return null;
  const retryAfter = err instanceof ApiError ? err.retryAfter : (err as { retryAfter?: unknown }).retryAfter;
  if (typeof retryAfter === "number" && Number.isFinite(retryAfter) && retryAfter > 0) return Math.ceil(retryAfter);
  const msg = err instanceof Error ? err.message : String((err as { detail?: unknown }).detail ?? "");
  const m = msg.match(/(\d+)\s*秒/);
  return m && Number(m[1]) > 0 ? Math.ceil(Number(m[1])) : DEFAULT_RATE_LIMIT_SEC;
}

function waitForQueryIdle(client: QueryClient, queryKey: QueryKey, timeoutMs: number, signal: AbortSignal): Promise<"idle" | "paused" | "timeout" | "aborted"> {
  const found = client.getQueryCache().find({ queryKey, exact: true });
  if (!found || found.state.fetchStatus === "idle") return Promise.resolve("idle");
  if (found.state.fetchStatus === "paused") return Promise.resolve("paused");
  if (signal.aborted) return Promise.resolve("aborted");
  return new Promise((resolve) => {
    let done = false;
    const finish = (st: "idle" | "paused" | "timeout" | "aborted") => {
      if (done) return;
      done = true;
      unsub();
      if (typeof window !== "undefined") window.clearTimeout(timer);
      signal.removeEventListener("abort", onAbort);
      resolve(st);
    };
    const onAbort = () => finish("aborted");
    const unsub = client.getQueryCache().subscribe(() => {
      const cur = client.getQueryCache().find({ queryKey, exact: true });
      if (!cur || cur.state.fetchStatus === "idle") finish("idle");
      else if (cur.state.fetchStatus === "paused") finish("paused");
    });
    const timer = window.setTimeout(() => finish("timeout"), timeoutMs);
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

function isAcceptableForceOrigin(origin: unknown, staleReason: unknown, existingOrigin: unknown): boolean {
  if (typeof staleReason === "string" && DEGRADED_REASONS.has(staleReason)) return false;
  if (origin === "unavailable" || origin === "offline") return false;
  if (origin === "live") return true;
  if (origin === "cached") return staleReason === "previous_session";
  return origin === undefined && existingOrigin === undefined;
}

function isValidChanCandidate(c: ChanOverlayResponse | undefined, b: Basis, existing: ChanOverlayResponse | undefined, allowAdvance = false): c is ChanOverlayResponse {
  if (!c || typeof c !== "object") return false;
  if (c.symbol !== b.symbol || c.period !== b.period || c.range !== b.range || c.adjust_mode !== b.adjust) return false;
  if (!(c.bar_count > 0) || !c.latest_trade_date || typeof c.adj_applied !== "boolean") return false;
  if (!isAcceptableForceOrigin(c.data_origin, c.stale_reason, existing?.data_origin)) return false;
  if (!isPos(c.latest_bar_high) || !isPos(c.latest_bar_low) || !isPos(c.latest_bar_close)) return false;
  if (typeof c.visible_price_digest !== "string" || !c.visible_price_digest) return false;
  const floorDate = maxDate(existing?.latest_trade_date, b.latest);
  const liveCount = existing?.bar_count ?? b.count;
  if (floorDate && c.latest_trade_date < floorDate) return false;
  if (floorDate && c.latest_trade_date === floorDate && liveCount > 0 && c.bar_count !== liveCount) return false;
  if (floorDate && c.latest_trade_date > floorDate && liveCount > 1 && c.bar_count < Math.max(2, Math.floor(liveCount * 0.8))) return false;
  return allowAdvance || b.adjusted == null || c.adj_applied === b.adjusted;
}

function isValidKlineCandidate(c: UniversalKlineResponse | undefined, b: Basis, existing: UniversalKlineResponse | undefined, allowAdvance = false): c is UniversalKlineResponse {
  if (!c || typeof c !== "object") return false;
  if (c.symbol !== b.symbol || c.period !== b.period || c.range !== b.range || c.adjust_mode !== b.adjust) return false;
  if (!Array.isArray(c.bars) || !c.bars.length || typeof c.adj_applied !== "boolean") return false;
  if (c.bar_count !== undefined && c.bar_count !== c.bars.length) return false;
  if (!isAcceptableForceOrigin(c.data_origin, c.stale_reason, existing?.data_origin)) return false;
  const last = c.bars.at(-1);
  if (!last || !isPos(last.h) || !isPos(last.l) || !isPos(last.c)) return false;
  const lastIso = last.iso?.slice(0, 10);
  if (!c.latest_trade_date || !lastIso || c.latest_trade_date !== lastIso) return false;
  const floorDate = maxDate(existing?.latest_trade_date, b.latest);
  const liveCount = existing?.bars?.length ?? b.count;
  if (floorDate && c.latest_trade_date < floorDate) return false;
  if (floorDate && c.latest_trade_date === floorDate && liveCount > 0 && c.bars.length !== liveCount) return false;
  if (floorDate && c.latest_trade_date > floorDate && liveCount > 1 && c.bars.length < Math.max(2, Math.floor(liveCount * 0.8))) return false;
  return allowAdvance || b.adjusted == null || c.adj_applied === b.adjusted;
}

function isLivePairAligned(chan: ChanOverlayResponse | undefined, kline: UniversalKlineResponse | undefined, plottedBars: UniversalKlineBar[] | undefined, b: Basis): boolean {
  if (!chan) return false;
  const bars = plottedBars?.length ? plottedBars : sanitizeAshareBars(kline?.bars ?? []);
  if (!bars.length) return false;
  if (chan.symbol !== b.symbol || chan.period !== b.period || chan.range !== b.range || chan.adjust_mode !== b.adjust) return false;
  if (kline && (kline.adj_applied !== chan.adj_applied || kline.latest_trade_date !== chan.latest_trade_date || kline.bars.length !== chan.bar_count)) return false;
  return chan.bar_count === bars.length && chan.latest_trade_date === bars.at(-1)?.iso?.slice(0, 10) && matchesChanPrices(chan, bars);
}

function fetchCoalescedSide<T extends { latest_trade_date?: string | null }>(args: {
  client: QueryClient; queryKey: QueryKey; generation: number; owner: string | null; subToken: symbol; serverKey: string;
  fetchFresh: (signal: AbortSignal) => Promise<T>;
  isStillMismatched: () => boolean;
  canCommitImmediately: (cand: T) => boolean;
  isCandidatePlausible: (cand: T) => boolean;
  oppositeLatestDate: () => string | null;
  onServerResponse?: (cand: T) => void;
}): Promise<FetchedSide<T>> {
  const { client, queryKey, generation, owner, subToken, serverKey, fetchFresh, isStillMismatched, canCommitImmediately, isCandidatePlausible, oppositeLatestDate, onServerResponse } = args;
  const coord = getCoordinator(client);
  const key = coordKey(generation, queryKey);
  const existing = coord.inflight.get(key) as InflightEntry<T> | undefined;
  if (existing) {
    existing.subscribers.add(subToken);
    return existing.promise.finally(() => { existing.subscribers.delete(subToken); });
  }

  const controller = new AbortController();
  const subscribers = new Set<symbol>([subToken]);
  const alive = () => {
    const auth = useAuthStore.getState();
    return !controller.signal.aborted && auth.generation === generation && (auth.authUser?.user_id ?? null) === owner && subscribers.size > 0;
  };

  const entry: InflightEntry<T> = { controller, subscribers, promise: null as unknown as Promise<FetchedSide<T>> };
  const execute = async (): Promise<FetchedSide<T>> => {
    try {
      const startQuery = client.getQueryCache().find({ queryKey, exact: true });
      if (startQuery && startQuery.state.fetchStatus !== "idle") {
        const waitStatus = await waitForQueryIdle(client, queryKey, WAIT_INFLIGHT_MS, controller.signal);
        if (!alive()) return { preFetchUpdateCount: 0 };
        if (waitStatus === "idle") {
          if (!isStillMismatched()) return { preFetchUpdateCount: 0 };
        } else {
          await client.cancelQueries({ queryKey, exact: true });
          if (!alive()) return { preFetchUpdateCount: 0 };
        }
      }
      const preFetchQuery = client.getQueryCache().find({ queryKey, exact: true });
      const preFetchUpdateCount = preFetchQuery?.state.dataUpdateCount ?? 0;
      let candidate: T;
      try {
        candidate = await fetchFresh(controller.signal);
      } catch (err) {
        const sec = extractRateLimitSeconds(err);
        if (sec != null) {
          publishRateLimit(coord, serverKey, sec);
          return { preFetchQuery, preFetchUpdateCount, rateLimitSec: sec };
        }
        throw err;
      }
      onServerResponse?.(candidate);
      if (!alive()) return { preFetchQuery, preFetchUpdateCount };
      const fetched: FetchedSide<T> = { candidate, preFetchQuery, preFetchUpdateCount };
      // Same-series updates cannot break sameSeries on the peer side, so commit immediately
      // with synchronous cancelQueries -> setQueryData (zero async gap). Basis-advancing
      // updates (e.g., new trading day) wait for the peer to commit atomically as a pair.
      if (canCommitImmediately(candidate) && isStillMismatched()) {
        commitSideSafely(client, queryKey, candidate, fetched, oppositeLatestDate());
        return { preFetchQuery, preFetchUpdateCount };
      }
      if (isCandidatePlausible(candidate)) {
        const midQuery = client.getQueryCache().find({ queryKey, exact: true });
        if (midQuery && midQuery.state.fetchStatus !== "idle") void client.cancelQueries({ queryKey, exact: true });
      }
      return fetched;
    } finally {
      if (coord.inflight.get(key) === entry) coord.inflight.delete(key);
      subscribers.delete(subToken);
    }
  };
  entry.promise = execute();
  coord.inflight.set(key, entry as InflightEntry<unknown>);
  return entry.promise;
}

function commitSideSafely<T extends { latest_trade_date?: string | null }>(
  client: QueryClient, queryKey: QueryKey, candidate: T, fetched: FetchedSide<T>, oppositeLatestDate?: string | null
): boolean {
  const currentQuery = client.getQueryCache().find({ queryKey, exact: true });
  if (!currentQuery || (fetched.preFetchQuery && currentQuery !== fetched.preFetchQuery)) return false;
  const liveData = currentQuery.state.data as { latest_trade_date?: string | null } | undefined;
  const candDate = candidate.latest_trade_date ?? null;
  if (liveData?.latest_trade_date && candDate && candDate < liveData.latest_trade_date) return false;
  if (oppositeLatestDate && candDate && candDate < oppositeLatestDate) return false;
  if (currentQuery.state.dataUpdateCount > fetched.preFetchUpdateCount) {
    if (!liveData?.latest_trade_date || !candDate || candDate <= liveData.latest_trade_date) return false;
  }
  if (currentQuery.state.fetchStatus !== "idle") void client.cancelQueries({ queryKey, exact: true });
  const verified = client.getQueryCache().find({ queryKey, exact: true });
  if (!verified || verified !== currentQuery) return false;
  client.setQueryData(queryKey, candidate);
  return true;
}

type Key = ReturnType<typeof chartQuoteKey>;
type SyncOptions = {
  mismatch: boolean; priceMismatch?: boolean; error?: boolean;
  refetch: (options?: { cancelRefetch: boolean }) => Promise<unknown>;
  symbol: Key[2]; period: Key[3]; range: Key[4]; adjust: Key[5];
  count: number; latest?: string | null; adjusted?: boolean; mini?: boolean; asOf?: string;
  bars?: UniversalKlineBar[];
};

export function useChanSync({
  mismatch, priceMismatch, error, refetch, symbol, period, range, adjust, count, latest, adjusted, mini, asOf, bars,
}: SyncOptions) {
  const owner = useAuthStore((s) => s.authUser?.user_id ?? null);
  const generation = useAuthStore((s) => s.generation);
  const client = useQueryClient();
  const chanPeriod: ChanPeriod = period === "week" || period === "month" ? period : "day";
  const viewKey = JSON.stringify([generation, owner, symbol, period, range, adjust, asOf ?? ""]);
  const identity = JSON.stringify([viewKey, count, latest, adjusted]);
  const [failed, setFailed] = useState("");
  const [, setCooldownTick] = useState(0);
  const subTokenRef = useRef<symbol>(Symbol("chan-sync"));
  const mountedRef = useRef(true);
  const manualBusyRef = useRef(false);
  const cancelAutoRef = useRef<(() => void) | null>(null);
  const wakeTimerRef = useRef<number | undefined>(undefined);

  const chanKey = marketQueryKeys.chanStructure(symbol, period, range, adjust);
  const klineKey = mini ? marketQueryKeys.kline(symbol, period, range, adjust) : chartQuoteKey(owner, symbol, period, range, adjust);
  const srvKey = serverCooldownKey(generation, symbol, chanPeriod);
  const coord = getCoordinator(client);

  const scheduleCooldownWake = (until: number) => {
    const remaining = until - Date.now();
    if (remaining <= 0 || typeof window === "undefined") return;
    if (wakeTimerRef.current !== undefined) window.clearTimeout(wakeTimerRef.current);
    wakeTimerRef.current = window.setTimeout(() => {
      wakeTimerRef.current = undefined;
      setCooldownTick((n) => n + 1);
    }, remaining);
  };

  const read = async (opts?: { manual?: boolean }): Promise<SyncAttemptOutcome> => {
    const limitedUntil = coord.rateLimitedUntil.get(srvKey) ?? 0;
    if (limitedUntil > Date.now()) {
      scheduleCooldownWake(limitedUntil);
      return { stop: true };
    }
    if (!priceMismatch || asOf || period === "intraday") {
      await Promise.allSettled([
        refetch({ cancelRefetch: false }),
        client.refetchQueries({ queryKey: klineKey, exact: true, type: "active" }),
      ]);
      return {};
    }
    const successUntil = coord.successCooldownUntil.get(srvKey) ?? 0;
    if (successUntil > Date.now() && !opts?.manual) {
      return { deferMs: Math.max(50, successUntil - Date.now()) };
    }

    const basis: Basis = { symbol, period: chanPeriod, range, adjust, count, latest, adjusted };
    const subToken = subTokenRef.current;
    const stillMismatched = () => !isLivePairAligned(
      client.getQueryData<ChanOverlayResponse>(chanKey),
      client.getQueryData<UniversalKlineResponse>(klineKey),
      latestRef.current.bars,
      basis
    );

    const [chanSettled, klineSettled] = await Promise.allSettled([
      fetchCoalescedSide<ChanOverlayResponse>({
        client, queryKey: chanKey, generation, owner, subToken, serverKey: srvKey,
        fetchFresh: (signal) => api.getChanOverlay(symbol, chanPeriod, range, adjust, undefined, true, signal),
        isStillMismatched: stillMismatched,
        canCommitImmediately: (cand) => {
          const liveC = client.getQueryData<ChanOverlayResponse>(chanKey);
          const liveK = client.getQueryData<UniversalKlineResponse>(klineKey);
          return isValidChanCandidate(cand, basis, liveC, false) &&
            (!liveK?.latest_trade_date || cand.latest_trade_date === liveK.latest_trade_date);
        },
        isCandidatePlausible: (cand) => isValidChanCandidate(cand, basis, client.getQueryData(chanKey), true),
        oppositeLatestDate: () => client.getQueryData<UniversalKlineResponse>(klineKey)?.latest_trade_date ?? null,
        onServerResponse: (cand) => {
          if (cand && isLiveRefreshOrigin(cand)) {
            coord.successCooldownUntil.set(srvKey, Math.max(coord.successCooldownUntil.get(srvKey) ?? 0, Date.now() + SUCCESS_COOLDOWN_MS));
          }
        },
      }),
      fetchCoalescedSide<UniversalKlineResponse>({
        client, queryKey: klineKey, generation, owner, subToken, serverKey: srvKey,
        fetchFresh: () => api.kline(symbol, period, range, { refresh: true, adjust }),
        isStillMismatched: stillMismatched,
        canCommitImmediately: (cand) => {
          const liveK = client.getQueryData<UniversalKlineResponse>(klineKey);
          const liveC = client.getQueryData<ChanOverlayResponse>(chanKey);
          return isValidKlineCandidate(cand, basis, liveK, false) &&
            (!liveC?.latest_trade_date || cand.latest_trade_date === liveC.latest_trade_date);
        },
        isCandidatePlausible: (cand) => isValidKlineCandidate(cand, basis, client.getQueryData(klineKey), true),
        oppositeLatestDate: () => client.getQueryData<ChanOverlayResponse>(chanKey)?.latest_trade_date ?? null,
      }),
    ]);

    const chanRes = chanSettled.status === "fulfilled" ? chanSettled.value : undefined;
    const klineRes = klineSettled.status === "fulfilled" ? klineSettled.value : undefined;
    if ((coord.rateLimitedUntil.get(srvKey) ?? 0) > Date.now() || chanRes?.rateLimitSec || klineRes?.rateLimitSec) {
      return { stop: true };
    }

    const auth = useAuthStore.getState();
    const stillValid = mountedRef.current && auth.generation === generation &&
      (auth.authUser?.user_id ?? null) === owner && latestRef.current.viewKey === viewKey;
    if (stillValid) {
      const liveChan = client.getQueryData<ChanOverlayResponse>(chanKey);
      const liveKline = client.getQueryData<UniversalKlineResponse>(klineKey);
      if (!isLivePairAligned(liveChan, liveKline, undefined, basis)) {
        const chanCand = chanRes?.candidate;
        const klineCand = klineRes?.candidate;
        const pairMatch =
          isValidChanCandidate(chanCand, basis, liveChan, true) &&
          isValidKlineCandidate(klineCand, basis, liveKline, true) &&
          chanCand.latest_trade_date === klineCand.latest_trade_date &&
          chanCand.bar_count === klineCand.bars.length &&
          chanCand.adj_applied === klineCand.adj_applied;
        if (pairMatch) {
          commitSideSafely(client, chanKey, chanCand, chanRes!, klineCand.latest_trade_date);
          commitSideSafely(client, klineKey, klineCand, klineRes!, chanCand.latest_trade_date);
        } else {
          if (isValidChanCandidate(chanCand, basis, liveChan, false)) {
            const kDate = liveKline?.latest_trade_date ?? null;
            if (!kDate || chanCand.latest_trade_date === kDate) commitSideSafely(client, chanKey, chanCand, chanRes!, kDate);
          }
          if (isValidKlineCandidate(klineCand, basis, liveKline, false)) {
            const cDate = liveChan?.latest_trade_date ?? null;
            if (!cDate || klineCand.latest_trade_date === cDate) commitSideSafely(client, klineKey, klineCand, klineRes!, cDate);
          }
        }
      }
    }

    const latestSuccessUntil = coord.successCooldownUntil.get(srvKey) ?? 0;
    return latestSuccessUntil > Date.now() ? { nextDelayMs: Math.max(1200, latestSuccessUntil - Date.now()) } : {};
  };

  const latestRef = useRef({ read, bars, mismatch, identity, viewKey });
  latestRef.current = { read, bars, mismatch, identity, viewKey };

  // Effect 1: view-switch / unmount lifecycle ONLY — never aborted by manual retry or data advancement.
  useEffect(() => {
    mountedRef.current = true;
    const token = subTokenRef.current;
    return () => {
      mountedRef.current = false;
      detachSubscriber(coord, token);
    };
  }, [viewKey, client]); // eslint-disable-line react-hooks/exhaustive-deps

  // Effect 2: auto-retry schedule & immediate 429 cooldown listener.
  useEffect(() => {
    setFailed("");
    const onRateLimit = () => {
      cancelAutoRef.current?.();
      cancelAutoRef.current = null;
      setFailed(identity);
      scheduleCooldownWake(coord.rateLimitedUntil.get(srvKey) ?? 0);
      setCooldownTick((n) => n + 1);
    };
    const set = coord.listeners.get(srvKey) ?? new Set<() => void>();
    coord.listeners.set(srvKey, set);
    set.add(onRateLimit);

    const limitedUntil = coord.rateLimitedUntil.get(srvKey) ?? 0;
    let stopAuto: (() => void) | undefined;
    if (mismatch) {
      if (limitedUntil > Date.now()) {
        setFailed(identity);
        scheduleCooldownWake(limitedUntil);
      } else {
        const firstDelay = Math.max(500, (coord.successCooldownUntil.get(srvKey) ?? 0) - Date.now());
        stopAuto = scheduleChanSync(() => latestRef.current.read(), () => setFailed(identity), firstDelay);
        cancelAutoRef.current = stopAuto;
      }
    }
    return () => {
      stopAuto?.();
      cancelAutoRef.current = null;
      if (wakeTimerRef.current !== undefined && typeof window !== "undefined") {
        window.clearTimeout(wakeTimerRef.current);
        wakeTimerRef.current = undefined;
      }
      set.delete(onRateLimit);
      if (set.size === 0) coord.listeners.delete(srvKey);
    };
  }, [identity, mismatch]); // eslint-disable-line react-hooks/exhaustive-deps

  if ((coord.rateLimitedUntil.get(srvKey) ?? 0) > Date.now()) return;
  if (!(mismatch ? failed === identity : error)) return;
  return () => {
    if (manualBusyRef.current || (coord.rateLimitedUntil.get(srvKey) ?? 0) > Date.now()) return;
    manualBusyRef.current = true;
    cancelAutoRef.current?.();
    cancelAutoRef.current = null;
    setFailed("");
    void latestRef.current.read({ manual: true }).finally(() => {
      manualBusyRef.current = false;
      if (mountedRef.current && latestRef.current.mismatch) setFailed(latestRef.current.identity);
    });
  };
}
