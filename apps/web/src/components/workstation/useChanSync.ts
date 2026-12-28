"use client";

import { useEffect, useRef, useState } from "react";
import { useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { marketQueryKeys } from "@/hooks/useMarketQueries";
import { createChanAttempt, createChanRecovery, queryVersion, tradeDay, type Packet } from "./chanSyncHelpers";
import type { ChanOverlayResponse, ChanPeriod } from "@/lib/chanApi";
import { ApiError } from "@/lib/httpClient";
import { chartQuoteKey } from "@/lib/klineHelpers";
import { useAuthStore } from "@/stores/useAuthStore";
import type { UniversalKlineBar, UniversalKlineResponse } from "@/types/terminal";

const WAIT_INFLIGHT_MS = 160;
const SUCCESS_COOLDOWN_MS = 5_000;
const DEFAULT_RATE_LIMIT_SEC = 5;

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

type Subscriber<T> = { ready: () => boolean; receive: (packet: Packet<T>) => void };
type InflightEntry<T> = {
  promise: Promise<void>; controller: AbortController; subscribers: Map<symbol, Subscriber<T>>;
};
type ClientCoordinator = {
  inflight: Map<string, InflightEntry<unknown>>;
  rateLimitedUntil: Map<string, number>;
  successCooldownUntil: Map<string, number>;
  listeners: Map<string, Set<(limited: boolean) => void>>;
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

function deadline(coord: ClientCoordinator, key: string) {
  return Math.max(coord.rateLimitedUntil.get(key) ?? 0, coord.successCooldownUntil.get(key) ?? 0);
}

function detachSubscriber(coord: ClientCoordinator, token: symbol): void {
  for (const [key, entry] of coord.inflight) {
    if (entry.subscribers.delete(token) && entry.subscribers.size === 0) {
      coord.inflight.delete(key);
      entry.controller.abort();
    }
  }
}

function publishCooldown(coord: ClientCoordinator, key: string, rateLimitSec?: number) {
  const limited = rateLimitSec !== undefined;
  const map = limited ? coord.rateLimitedUntil : coord.successCooldownUntil;
  const until = Date.now() + (limited ? rateLimitSec * 1000 : SUCCESS_COOLDOWN_MS);
  map.set(key, Math.max(map.get(key) ?? 0, until));
  for (const notify of coord.listeners.get(key) ?? []) notify(limited);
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

function fetchCoalescedSide<T extends { data_origin?: unknown; stale_reason?: unknown }>(args: {
  client: QueryClient; queryKey: QueryKey; generation: number; subToken: symbol; serverKey: string;
  fetchFresh: (signal: AbortSignal) => Promise<T>; chan?: boolean; ordinary?: boolean;
} & Subscriber<T>): Promise<void> {
  const { client, queryKey, generation, subToken, serverKey, fetchFresh, ready, receive } = args;
  const coord = getCoordinator(client);
  const key = JSON.stringify([generation, queryKey, !!args.ordinary]);
  const existing = coord.inflight.get(key) as InflightEntry<T> | undefined;
  if (existing) {
    existing.subscribers.set(subToken, { ready, receive });
    return existing.promise;
  }

  const controller = new AbortController();
  const subscribers = new Map([[subToken, { ready, receive }]]);
  const canStart = () => !controller.signal.aborted && deadline(coord, serverKey) <= Date.now() &&
    Array.from(subscribers.values()).some(sub => sub.ready());
  const execute = async () => {
    if (!canStart()) return;
    if (!args.ordinary && client.getQueryState(queryKey)?.fetchStatus !== "idle") {
      const status = await waitForQueryIdle(client, queryKey, WAIT_INFLIGHT_MS, controller.signal);
      if (!canStart()) return;
      if (status !== "idle") {
        await client.cancelQueries({ queryKey, exact: true });
        if (!canStart()) return;
      }
    }
    try {
      const data = await fetchFresh(controller.signal);
      if (controller.signal.aborted) return;
      if (args.chan && (data?.data_origin === "live" ||
          (data?.data_origin === "cached" && data.stale_reason === "previous_session"))) {
        publishCooldown(coord, serverKey);
      }
      const packet = { data };
      for (const subscriber of subscribers.values()) subscriber.receive(packet);
    } catch (err) {
      const sec = extractRateLimitSeconds(err);
      if (!controller.signal.aborted && sec != null) publishCooldown(coord, serverKey, sec);
    }
  };

  // Detaching the last view also releases its await, even when the K-line
  // transport does not consume an AbortSignal.
  const detached = new Promise<void>(resolve => controller.signal.addEventListener("abort", () => resolve(), { once: true }));
  const entry: InflightEntry<T> = { controller, subscribers, promise: Promise.race([execute(), detached]) };
  coord.inflight.set(key, entry as InflightEntry<unknown>);
  return entry.promise.finally(() => {
    if (coord.inflight.get(key) === entry) coord.inflight.delete(key);
  });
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
  const syncingView = useRef("");
  const pendingAttempts = useRef(new Set<symbol>());
  const manualBusyRef = useRef<symbol | null>(null);
  const cancelAutoRef = useRef<(() => void) | null>(null);
  const wakeTimerRef = useRef<number | undefined>(undefined);

  const chanKey = marketQueryKeys.chanStructure(symbol, period, range, adjust);
  const klineKey = mini ? marketQueryKeys.kline(symbol, period, range, adjust) : chartQuoteKey(owner, symbol, period, range, adjust);
  const srvKey = JSON.stringify([generation, symbol.trim().toUpperCase(), chanPeriod]);
  const plottedRef = useRef({ bars, viewKey, version: queryVersion(client, klineKey) });
  if (plottedRef.current.bars !== bars || plottedRef.current.viewKey !== viewKey) {
    plottedRef.current = { bars, viewKey, version: queryVersion(client, klineKey) };
  }
  const coord = getCoordinator(client);

  const hasPair = () => !!client.getQueryState(chanKey) && !!client.getQueryState(klineKey);
  const scheduleCooldownWake = (until: number) => {
    const remaining = until - Date.now();
    if (remaining <= 0 || typeof window === "undefined") return;
    if (wakeTimerRef.current !== undefined) window.clearTimeout(wakeTimerRef.current);
    wakeTimerRef.current = window.setTimeout(() => {
      wakeTimerRef.current = undefined;
      if (hasPair() || error) setCooldownTick(n => n + 1);
    }, remaining);
  };

  const read = async (): Promise<SyncAttemptOutcome> => {
    const until = deadline(coord, srvKey);
    if (until > Date.now()) {
      scheduleCooldownWake(until);
      return (coord.rateLimitedUntil.get(srvKey) ?? 0) > Date.now() ? { stop: true } : { deferMs: until - Date.now() };
    }
    const subToken = subTokenRef.current;
    const active = () => {
      const auth = useAuthStore.getState();
      return mountedRef.current && subTokenRef.current === subToken && latestRef.current.viewKey === viewKey &&
        auth.generation === generation && (auth.authUser?.user_id ?? null) === owner;
    };
    const basis = { symbol, period: chanPeriod, range, adjust, count, latest, adjusted };
    const common = { client, generation, subToken, serverKey: srvKey };
    if (!priceMismatch || asOf || period === "intraday") {
      const datedPair = client.getQueryData<ChanOverlayResponse>(chanKey)?.latest_trade_date &&
        client.getQueryData<UniversalKlineResponse>(klineKey)?.latest_trade_date;
      if (!asOf && period !== "intraday" && mismatch && datedPair) {
        // Stage a normal read outside the cache. refetchQueries publishes even
        // HTTP 200 no_data responses before the caller can validate them.
        const recovery = createChanRecovery(client, chanKey, klineKey, basis, active);
        if (!recovery) return {};
        const options = { ...common, ordinary: true, ready: recovery.ready };
        const readChan = () => fetchCoalescedSide<ChanOverlayResponse>({
          ...options, queryKey: chanKey, receive: recovery.receiveChan,
          fetchFresh: signal => api.getChanOverlay(symbol, chanPeriod, range, adjust, undefined, undefined, signal),
        });
        const readKline = () => fetchCoalescedSide<UniversalKlineResponse>({
          ...options, queryKey: klineKey, receive: recovery.receiveKline,
          fetchFresh: () => api.kline(symbol, period, range, { adjust }),
        });
        const [first, companion] = recovery.side === "chan" ? [readChan, readKline] : [readKline, readChan];
        await first();
        const paired = recovery.needsCompanion();
        if (paired && recovery.ready()) {
          await companion();
        }
        recovery.commit();
        // A companion failure leaves a manual retry. Do not chase a moving
        // upstream session with another automatic pair.
        return { stop: paired };
      } else if (!mini) {
        await Promise.allSettled([
          client.refetchQueries({ queryKey: klineKey, exact: true, type: "active" }, { cancelRefetch: false }),
          refetch({ cancelRefetch: false }),
        ]);
      }
      return {};
    }

    const attempt = createChanAttempt(client, chanKey, klineKey, basis, () => mini ? {} : plottedRef.current, active);
    const pending = Symbol("chan-attempt");
    pendingAttempts.current.add(pending);
    try {
      await Promise.allSettled([
        fetchCoalescedSide<ChanOverlayResponse>({
          ...common, ready: attempt.ready, queryKey: chanKey, chan: true, receive: attempt.receiveChan,
          fetchFresh: signal => api.getChanOverlay(symbol, chanPeriod, range, adjust, undefined, true, signal),
        }),
        fetchCoalescedSide<UniversalKlineResponse>({
          ...common, ready: attempt.ready, queryKey: klineKey, receive: attempt.receiveKline,
          fetchFresh: () => api.kline(symbol, period, range, { refresh: true, adjust }),
        }),
      ]);
    } finally {
      pendingAttempts.current.delete(pending);
    }
    if (!active() || (coord.rateLimitedUntil.get(srvKey) ?? 0) > Date.now()) return { stop: true };
    if (mini && createChanRecovery(client, chanKey, klineKey, basis, active)) {
      syncingView.current = viewKey;
      setFailed(latestRef.current.identity);
    }
    return { nextDelayMs: deadline(coord, srvKey) - Date.now() };
  };

  const latestRef = useRef({ read, mismatch, identity, viewKey });
  latestRef.current = { read, mismatch, identity, viewKey };

  useEffect(() => {
    mountedRef.current = true;
    const attempts = pendingAttempts.current;
    return () => {
      const token = subTokenRef.current;
      mountedRef.current = false;
      syncingView.current = "";
      attempts.clear();
      subTokenRef.current = Symbol("chan-sync");
      manualBusyRef.current = null;
      detachSubscriber(coord, token);
    };
  }, [viewKey, coord]);

  useEffect(() => {
    setFailed("");
    // A reconnect may align the old day for one render while our shared read is still running.
    if (!mismatch && !pendingAttempts.current.size && !manualBusyRef.current) syncingView.current = "";
    else if (priceMismatch) syncingView.current = viewKey;
    const onCooldown = (limited: boolean) => {
      if (limited) {
        cancelAutoRef.current?.();
        cancelAutoRef.current = null;
        const token = subTokenRef.current;
        subTokenRef.current = Symbol("chan-sync");
        manualBusyRef.current = null;
        detachSubscriber(coord, token);
        setFailed(identity);
      }
      if (hasPair() || error) {
        scheduleCooldownWake(deadline(coord, srvKey));
        setCooldownTick(n => n + 1);
      }
    };
    const set = coord.listeners.get(srvKey) ?? new Set();
    coord.listeners.set(srvKey, set);
    set.add(onCooldown);
    const until = deadline(coord, srvKey);
    scheduleCooldownWake(until);
    let stopAuto: (() => void) | undefined;
    if (mismatch) {
      const cDay = tradeDay(client.getQueryData<ChanOverlayResponse>(chanKey)?.latest_trade_date);
      const kDay = tradeDay(client.getQueryData<UniversalKlineResponse>(klineKey)?.latest_trade_date);
      const crossDay = cDay && kDay && cDay !== kDay;
      if ((coord.rateLimitedUntil.get(srvKey) ?? 0) > Date.now()) {
        setFailed(identity);
      } else if (mini && !priceMismatch && (!crossDay || syncingView.current === viewKey)) {
        // A partial refresh is already an attempted sync. Only a fresh
        // cross-day mismatch needs an automatic ordinary read.
        if (syncingView.current === viewKey) setFailed(identity);
      } else {
        const firstDelay = Math.max(500, until - Date.now());
        const startedWithPair = hasPair();
        const removed = () => startedWithPair && !hasPair();
        stopAuto = scheduleChanSync(
          () => removed() ? Promise.resolve({ stop: true }) : latestRef.current.read(),
          () => { if (!removed()) setFailed(identity); }, firstDelay,
        );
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
      set.delete(onCooldown);
      if (set.size === 0) coord.listeners.delete(srvKey);
    };
  }, [viewKey, identity, mismatch, mini, priceMismatch, coord, srvKey, error]); // eslint-disable-line react-hooks/exhaustive-deps

  if (deadline(coord, srvKey) > Date.now()) return;
  if (!(mismatch ? failed === identity : error)) return;
  return () => {
    if (latestRef.current.identity !== identity || !mountedRef.current || manualBusyRef.current ||
        deadline(coord, srvKey) > Date.now()) return;
    const token = Symbol("manual");
    const paired = hasPair();
    manualBusyRef.current = token;
    cancelAutoRef.current?.();
    cancelAutoRef.current = null;
    setFailed("");
    void latestRef.current.read().finally(() => {
      if (manualBusyRef.current !== token) return;
      manualBusyRef.current = null;
      if (mountedRef.current && latestRef.current.mismatch && (!paired || hasPair())) setFailed(latestRef.current.identity);
    });
  };
}
