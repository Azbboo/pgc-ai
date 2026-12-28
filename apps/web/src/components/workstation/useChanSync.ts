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

type SyncAttemptOutcome = { stop?: boolean; nextDelayMs?: number };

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
      if (meta?.stop || last) exhausted();
      else attempt(true, Math.max(1200, meta?.nextDelayMs ?? 1200));
    }, delay);
  };
  attempt(false, Math.max(0, initialDelay));
  return () => {
    cancelled = true;
    if (typeof window !== "undefined") window.clearTimeout(timer);
  };
}

type InflightEntry<T> = { promise: Promise<T>; controller: AbortController; subscribers: Set<symbol> };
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

function extractRateLimitSeconds(err: unknown): number | null {
  if (!err || typeof err !== "object") return null;
  const status = err instanceof ApiError ? err.status : (err as { status?: unknown }).status;
  if (status !== 429) return null;
  const retryAfter = err instanceof ApiError ? err.retryAfter : (err as { retryAfter?: unknown }).retryAfter;
  if (typeof retryAfter === "number" && Number.isFinite(retryAfter) && retryAfter > 0) return Math.ceil(retryAfter);
  const msg = err instanceof Error ? err.message : String((err as { detail?: unknown }).detail ?? "");
  const m = msg.match(/(\d+)\s*秒/);
  if (m && Number(m[1]) > 0) return Math.ceil(Number(m[1]));
  return DEFAULT_RATE_LIMIT_SEC;
}

function waitForQueryIdle(
  client: QueryClient, queryKey: QueryKey, timeoutMs: number, signal: AbortSignal
): Promise<"idle" | "paused" | "timeout" | "aborted"> {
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
      window.clearTimeout(timer);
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

type Basis = { symbol: string; period: string; range: string; adjust: string; count: number; latest?: string | null; adjusted?: boolean };
const isPos = (n: unknown): n is number => typeof n === "number" && Number.isFinite(n) && n > 0;

function isValidChanCandidate(c: ChanOverlayResponse | undefined, b: Basis): c is ChanOverlayResponse {
  if (!c || typeof c !== "object") return false;
  if (c.symbol !== b.symbol || c.period !== b.period || c.range !== b.range || c.adjust_mode !== b.adjust) return false;
  if (!(c.bar_count > 0) || !c.latest_trade_date || c.data_origin === "unavailable") return false;
  if (c.stale_reason && DEGRADED_REASONS.has(c.stale_reason)) return false;
  if (b.latest && c.latest_trade_date < b.latest) return false;
  if (b.latest && c.latest_trade_date === b.latest && b.count > 0 && c.bar_count !== b.count) return false;
  if (b.adjusted != null && c.adj_applied !== b.adjusted) return false;
  if (c.visible_price_digest !== undefined && (!c.visible_price_digest || typeof c.visible_price_digest !== "string")) return false;
  if (c.latest_bar_high !== undefined || c.latest_bar_low !== undefined || c.latest_bar_close !== undefined) {
    if (!isPos(c.latest_bar_high) || !isPos(c.latest_bar_low) || !isPos(c.latest_bar_close)) return false;
  }
  return true;
}

function isValidKlineCandidate(c: UniversalKlineResponse | undefined, b: Basis): c is UniversalKlineResponse {
  if (!c || typeof c !== "object") return false;
  if (c.symbol !== b.symbol || c.period !== b.period || c.range !== b.range || c.adjust_mode !== b.adjust) return false;
  if (!Array.isArray(c.bars) || c.bars.length === 0 || c.data_origin === "unavailable") return false;
  if (c.stale_reason && DEGRADED_REASONS.has(c.stale_reason)) return false;
  const last = c.bars.at(-1);
  if (!last || !isPos(last.h) || !isPos(last.l) || !isPos(last.c)) return false;
  const lastIso = last.iso?.slice(0, 10);
  if (!c.latest_trade_date || (lastIso && c.latest_trade_date !== lastIso)) return false;
  if (b.latest && c.latest_trade_date < b.latest) return false;
  if (b.adjusted != null && typeof c.adj_applied === "boolean" && c.adj_applied !== b.adjusted) return false;
  return true;
}

const isLiveRefreshOrigin = (c: ChanOverlayResponse) =>
  c.data_origin === "live" || (c.data_origin === "cached" && c.stale_reason === "previous_session");

type RefreshResult<T> = { applied: boolean; candidate?: T; rateLimitSec?: number };

function runSerializedRefresh<T>(args: {
  client: QueryClient; queryKey: QueryKey; generation: number; owner: string | null; subToken: symbol;
  fetchFresh: (signal: AbortSignal) => Promise<T>;
  validateCandidate: (candidate: T) => boolean;
  isStillMismatched: () => boolean;
}): Promise<RefreshResult<T>> {
  const { client, queryKey, generation, owner, subToken, fetchFresh, validateCandidate, isStillMismatched } = args;
  const coord = getCoordinator(client);
  const key = coordKey(generation, queryKey);
  const existing = coord.inflight.get(key) as InflightEntry<RefreshResult<T>> | undefined;
  if (existing) {
    existing.subscribers.add(subToken);
    return existing.promise.finally(() => { existing.subscribers.delete(subToken); });
  }

  const controller = new AbortController();
  const subscribers = new Set<symbol>([subToken]);
  const sessionValid = () => {
    const auth = useAuthStore.getState();
    return auth.generation === generation && (auth.authUser?.user_id ?? null) === owner;
  };
  const canCommit = () => !controller.signal.aborted && sessionValid() && subscribers.size > 0;

  const execute = async (): Promise<RefreshResult<T>> => {
    const startQuery = client.getQueryCache().find({ queryKey, exact: true });
    if (startQuery && startQuery.state.fetchStatus !== "idle") {
      const waitStatus = await waitForQueryIdle(client, queryKey, WAIT_INFLIGHT_MS, controller.signal);
      if (!canCommit()) return { applied: false };
      if (waitStatus === "idle") {
        if (!isStillMismatched()) return { applied: false };
      } else {
        await client.cancelQueries({ queryKey, exact: true });
        if (!canCommit()) return { applied: false };
      }
    }

    const preFetchQuery = client.getQueryCache().find({ queryKey, exact: true });
    const preFetchUpdateCount = preFetchQuery?.state.dataUpdateCount ?? 0;

    let candidate: T;
    try {
      candidate = await fetchFresh(controller.signal);
    } catch (err) {
      const sec = extractRateLimitSeconds(err);
      if (sec != null) return { applied: false, rateLimitSec: sec };
      throw err;
    }

    if (!canCommit() || !validateCandidate(candidate)) return { applied: false };

    const midQuery = client.getQueryCache().find({ queryKey, exact: true });
    if (midQuery && midQuery.state.fetchStatus !== "idle") {
      // query.cancel({ revert: true }) synchronously cancels the retryer and resets fetchStatus
      // so setQueryData commits immediately with zero async gap for late-arriving normal reads.
      void client.cancelQueries({ queryKey, exact: true });
    }
    if (!canCommit()) return { applied: false };

    const currentQuery = client.getQueryCache().find({ queryKey, exact: true });
    if (preFetchQuery && currentQuery && currentQuery !== preFetchQuery) return { applied: false };
    if (currentQuery && currentQuery.state.dataUpdateCount > preFetchUpdateCount && !isStillMismatched()) {
      return { applied: false };
    }
    client.setQueryData(queryKey, candidate);
    return { applied: true, candidate };
  };

  const entry: InflightEntry<RefreshResult<T>> = {
    controller,
    subscribers,
    promise: execute().finally(() => {
      if (coord.inflight.get(key) === entry) coord.inflight.delete(key);
      subscribers.delete(subToken);
    }),
  };
  coord.inflight.set(key, entry as InflightEntry<unknown>);
  return entry.promise;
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
  const identity = JSON.stringify([generation, owner, symbol, period, range, adjust, count, latest, adjusted, asOf ?? ""]);
  const [failed, setFailed] = useState("");
  const [cycle, setCycle] = useState(0);
  const [, setCooldownTick] = useState(0);
  const subTokenRef = useRef<symbol>(Symbol("chan-sync"));
  const manualBusyRef = useRef(false);
  const cancelAutoRef = useRef<(() => void) | null>(null);
  const wakeTimerRef = useRef<number | undefined>(undefined);

  const chanKey = marketQueryKeys.chanStructure(symbol, period, range, adjust);
  const klineKey = mini ? marketQueryKeys.kline(symbol, period, range, adjust) : chartQuoteKey(owner, symbol, period, range, adjust);
  const cooldownKey = coordKey(generation, chanKey);
  const coord = getCoordinator(client);

  const scheduleCooldownWake = (until: number) => {
    const remaining = until - Date.now();
    if (remaining <= 0) return;
    if (wakeTimerRef.current !== undefined) window.clearTimeout(wakeTimerRef.current);
    wakeTimerRef.current = window.setTimeout(() => {
      wakeTimerRef.current = undefined;
      setCooldownTick((n) => n + 1);
    }, remaining);
  };

  const read = async (): Promise<SyncAttemptOutcome> => {
    const limitedUntil = coord.rateLimitedUntil.get(cooldownKey) ?? 0;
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

    const chanPeriod: ChanPeriod = period === "week" || period === "month" ? period : "day";
    const basis: Basis = { symbol, period: chanPeriod, range, adjust, count, latest, adjusted };
    const subToken = subTokenRef.current;

    const chanStillMismatched = () => {
      const curChan = client.getQueryData<ChanOverlayResponse>(chanKey);
      const liveBars = latestRef.current.bars?.length
        ? latestRef.current.bars
        : sanitizeAshareBars(client.getQueryData<UniversalKlineResponse>(klineKey)?.bars ?? []);
      if (!curChan || !liveBars.length) return true;
      return !(
        curChan.symbol === symbol && curChan.period === chanPeriod && curChan.range === range &&
        curChan.adjust_mode === adjust && curChan.bar_count === liveBars.length &&
        curChan.latest_trade_date === liveBars.at(-1)?.iso?.slice(0, 10) && matchesChanPrices(curChan, liveBars)
      );
    };

    const klineStillMismatched = () => {
      const curChan = client.getQueryData<ChanOverlayResponse>(chanKey);
      const cachedBars = sanitizeAshareBars(client.getQueryData<UniversalKlineResponse>(klineKey)?.bars ?? []);
      if (!curChan || !cachedBars.length) return true;
      return !(
        curChan.bar_count === cachedBars.length &&
        curChan.latest_trade_date === cachedBars.at(-1)?.iso?.slice(0, 10) &&
        matchesChanPrices(curChan, cachedBars)
      );
    };

    const [chanRes, klineRes] = await Promise.allSettled([
      runSerializedRefresh<ChanOverlayResponse>({
        client, queryKey: chanKey, generation, owner, subToken,
        fetchFresh: (signal) => api.getChanOverlay(symbol, chanPeriod, range, adjust, undefined, true, signal),
        validateCandidate: (cand) => isValidChanCandidate(cand, basis),
        isStillMismatched: chanStillMismatched,
      }),
      runSerializedRefresh<UniversalKlineResponse>({
        client, queryKey: klineKey, generation, owner, subToken,
        fetchFresh: () => api.kline(symbol, period, range, { refresh: true, adjust }),
        validateCandidate: (cand) => isValidKlineCandidate(cand, basis),
        isStillMismatched: klineStillMismatched,
      }),
    ]);

    let rateLimitSec: number | null = null;
    for (const res of [chanRes, klineRes]) {
      const sec = res.status === "fulfilled" ? (res.value.rateLimitSec ?? null) : extractRateLimitSeconds(res.reason);
      if (sec != null) rateLimitSec = Math.max(rateLimitSec ?? 0, sec);
    }
    if (rateLimitSec != null) {
      const next = Math.max(coord.rateLimitedUntil.get(cooldownKey) ?? 0, Date.now() + rateLimitSec * 1000);
      coord.rateLimitedUntil.set(cooldownKey, next);
      for (const notify of coord.listeners.get(cooldownKey) ?? []) notify();
      return { stop: true };
    }
    if (chanRes.status === "fulfilled" && chanRes.value.candidate && isLiveRefreshOrigin(chanRes.value.candidate)) {
      const nextAllowed = Date.now() + SUCCESS_COOLDOWN_MS;
      coord.successCooldownUntil.set(cooldownKey, nextAllowed);
      return { nextDelayMs: Math.max(1200, nextAllowed - Date.now()) };
    }
    const prevUntil = coord.successCooldownUntil.get(cooldownKey) ?? 0;
    return prevUntil > Date.now() ? { nextDelayMs: Math.max(1200, prevUntil - Date.now()) } : {};
  };

  // Keep latest read/bars accessible without resetting the retry budget across mismatch stages.
  const latestRef = useRef({ read, bars });
  useEffect(() => { latestRef.current = { read, bars }; });

  useEffect(() => {
    setFailed("");
    const token = subTokenRef.current;
    const onRateLimit = () => {
      cancelAutoRef.current?.();
      cancelAutoRef.current = null;
      setFailed(identity);
      scheduleCooldownWake(coord.rateLimitedUntil.get(cooldownKey) ?? 0);
      setCooldownTick((n) => n + 1);
    };
    const set = coord.listeners.get(cooldownKey) ?? new Set<() => void>();
    coord.listeners.set(cooldownKey, set);
    set.add(onRateLimit);

    const limitedUntil = coord.rateLimitedUntil.get(cooldownKey) ?? 0;
    let stopAuto: (() => void) | undefined;
    if (mismatch) {
      if (limitedUntil > Date.now()) {
        setFailed(identity);
        scheduleCooldownWake(limitedUntil);
      } else {
        const firstDelay = Math.max(500, (coord.successCooldownUntil.get(cooldownKey) ?? 0) - Date.now());
        stopAuto = scheduleChanSync(() => latestRef.current.read(), () => setFailed(identity), firstDelay);
        cancelAutoRef.current = stopAuto;
      }
    }
    return () => {
      stopAuto?.();
      cancelAutoRef.current = null;
      if (wakeTimerRef.current !== undefined) {
        window.clearTimeout(wakeTimerRef.current);
        wakeTimerRef.current = undefined;
      }
      set.delete(onRateLimit);
      if (set.size === 0) coord.listeners.delete(cooldownKey);
      for (const entry of coord.inflight.values()) {
        if (entry.subscribers.delete(token) && entry.subscribers.size === 0) entry.controller.abort();
      }
    };
  }, [identity, mismatch, cycle]); // eslint-disable-line react-hooks/exhaustive-deps

  if ((coord.rateLimitedUntil.get(cooldownKey) ?? 0) > Date.now()) return;
  if (!(mismatch ? failed === identity : error)) return;
  return () => {
    if (manualBusyRef.current || (coord.rateLimitedUntil.get(cooldownKey) ?? 0) > Date.now()) return;
    manualBusyRef.current = true;
    setCycle((n) => n + 1);
    void latestRef.current.read().finally(() => { manualBusyRef.current = false; });
  };
}
