"use client";

import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { LayoutGroup } from "motion/react";

/** Memoized LayoutGroup preserves identical wrapper identity across SSR, hydration, and reduced-motion toggles. */
export const StableLayoutGroup = memo(LayoutGroup);

export interface MotionGuardState {
  /** False during SSR and the initial client frame to preserve identical markup. */
  hydrated: boolean;
  /** Live `prefers-reduced-motion: reduce` signal. */
  reducedMotion: boolean;
  /** Live `html[data-theme-switching="true"]` signal. */
  themeSwitching: boolean;
  /** True when either reduced-motion or theme switching is active. */
  motionPaused: boolean;
  /** True only after client mount when motion is explicitly allowed. */
  canAnimate: boolean;
}

function readReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function readThemeSwitching(): boolean {
  if (typeof document === "undefined") return false;
  return document.documentElement.getAttribute("data-theme-switching") === "true";
}

/**
 * Dual-signal motion guard:
 * - Never reads `matchMedia` or DOM attributes during initial render (zero hydration drift).
 * - After mount, listens to both `prefers-reduced-motion` and `html[data-theme-switching]`.
 */
export function useMotionGuard(): MotionGuardState {
  const [state, setState] = useState({
    hydrated: false,
    reducedMotion: false,
    themeSwitching: false,
  });

  useEffect(() => {
    if (typeof window === "undefined" || typeof document === "undefined") return;
    const sync = () => {
      const reducedMotion = readReducedMotion();
      const themeSwitching = readThemeSwitching();
      setState((prev) =>
        prev.hydrated && prev.reducedMotion === reducedMotion && prev.themeSwitching === themeSwitching
          ? prev
          : { hydrated: true, reducedMotion, themeSwitching }
      );
    };

    sync();

    const mql =
      typeof window !== "undefined" && typeof window.matchMedia === "function"
        ? window.matchMedia("(prefers-reduced-motion: reduce)")
        : null;

    if (mql) {
      if (typeof mql.addEventListener === "function") mql.addEventListener("change", sync);
      else if (typeof mql.addListener === "function") mql.addListener(sync);
    }

    let observer: MutationObserver | null = null;
    if (typeof MutationObserver !== "undefined" && typeof document !== "undefined") {
      observer = new MutationObserver(sync);
      observer.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ["data-theme-switching"],
      });
    }

    return () => {
      if (mql) {
        if (typeof mql.removeEventListener === "function") mql.removeEventListener("change", sync);
        else if (typeof mql.removeListener === "function") mql.removeListener(sync);
      }
      observer?.disconnect();
    };
  }, []);

  const motionPaused = state.reducedMotion || state.themeSwitching;
  return {
    hydrated: state.hydrated,
    reducedMotion: state.reducedMotion,
    themeSwitching: state.themeSwitching,
    motionPaused,
    canAnimate: state.hydrated && !motionPaused,
  };
}

/** Hydration-safe fine-pointer detection for cursor-following showroom effects. */
export function useFinePointer(): boolean {
  const [fine, setFine] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const mql = window.matchMedia("(hover: hover) and (pointer: fine)");
    const sync = () => setFine(mql.matches);
    sync();
    if (typeof mql.addEventListener === "function") mql.addEventListener("change", sync);
    else if (typeof mql.addListener === "function") mql.addListener(sync);
    return () => {
      if (typeof mql.removeEventListener === "function") mql.removeEventListener("change", sync);
      else if (typeof mql.removeListener === "function") mql.removeListener(sync);
    };
  }, []);

  return fine;
}

/**
 * Keeps custom non-Radix floating layers mounted during a bounded exit animation,
 * while collapsing immediately when `immediate` (reduced-motion / theme-switch / privacy) is true.
 */
export function useExitPresence(open: boolean, durationMs: number, immediate: boolean): boolean {
  const [present, setPresent] = useState(open);

  useEffect(() => {
    if (open) {
      setPresent(true);
      return;
    }
    if (immediate) {
      setPresent(false);
      return;
    }
    if (!present) return;
    const timer = window.setTimeout(() => setPresent(false), durationMs + 20);
    return () => window.clearTimeout(timer);
  }, [open, durationMs, immediate, present]);

  if (open) return true;
  if (immediate) return false;
  return present;
}

interface PendingDismiss<T> {
  id: string;
  round: number;
  context: string;
  item: T;
  index: number;
  phase: "inflight" | "awaiting_refresh";
  startEpoch: number;
  resolvedEpoch: number;
}

interface CollapsingEntry<T> {
  id: string;
  context: string;
  item: T;
  index: number;
}

/**
 * Same-round dismiss row collapse controller:
 * - Tracks real parent query refresh completion (`refreshEpoch` + `refreshFetching`) rather than object identity or short timeouts.
 * - Keeps an inflight placeholder in render when the item disappears before `DISMISS` resolves (zero empty-state flicker on last row).
 * - Settles immediately once the associated refresh finishes and still contains the item (0 collapse on later unrelated refreshes).
 * - Filters both inflight placeholders and collapsing rows by `displayContext` during render so filter/date/user switches never flash old rows.
 */
export function useDismissCollapse<T>({
  allItems,
  visibleItems,
  getId,
  displayContext,
  motionPaused,
  refreshEpoch = 0,
  refreshFetching = false,
  collapseMs = 190,
  stallGuardMs = 15_000,
}: {
  allItems: T[];
  visibleItems: T[];
  getId: (item: T) => string;
  displayContext: string;
  motionPaused: boolean;
  refreshEpoch?: number;
  refreshFetching?: boolean;
  collapseMs?: number;
  stallGuardMs?: number;
}) {
  const motionPausedRef = useRef(motionPaused);
  motionPausedRef.current = motionPaused;
  const contextRef = useRef(displayContext);
  const allRef = useRef(allItems);
  allRef.current = allItems;
  const epochRef = useRef(refreshEpoch);
  epochRef.current = refreshEpoch;
  const fetchingRef = useRef(refreshFetching);
  fetchingRef.current = refreshFetching;

  const mountedRef = useRef(true);
  const roundRef = useRef(0);
  const pendingRef = useRef(new Map<string, PendingDismiss<T>>());
  const settleTimersRef = useRef(new Map<string, number>());
  const collapseTimersRef = useRef(new Map<string, number>());
  const [pendingList, setPendingList] = useState<Array<PendingDismiss<T>>>([]);
  const [collapsing, setCollapsing] = useState<Array<CollapsingEntry<T>>>([]);

  const syncPendingState = useCallback(() => {
    if (!mountedRef.current) return;
    setPendingList(Array.from(pendingRef.current.values(), (entry) => ({ ...entry })));
  }, []);

  const clearAll = useCallback(() => {
    pendingRef.current.clear();
    for (const timer of settleTimersRef.current.values()) window.clearTimeout(timer);
    settleTimersRef.current.clear();
    for (const timer of collapseTimersRef.current.values()) window.clearTimeout(timer);
    collapseTimersRef.current.clear();
    setPendingList([]);
    setCollapsing([]);
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    const cTimers = collapseTimersRef.current;
    const sTimers = settleTimersRef.current;
    const pMap = pendingRef.current;
    return () => {
      mountedRef.current = false;
      pMap.clear();
      for (const t of sTimers.values()) window.clearTimeout(t);
      sTimers.clear();
      for (const t of cTimers.values()) window.clearTimeout(t);
      cTimers.clear();
    };
  }, []);

  useEffect(() => {
    if (motionPaused) clearAll();
  }, [motionPaused, clearAll]);

  const dropPending = useCallback(
    (id: string) => {
      pendingRef.current.delete(id);
      const st = settleTimersRef.current.get(id);
      if (st !== undefined) {
        window.clearTimeout(st);
        settleTimersRef.current.delete(id);
      }
      syncPendingState();
    },
    [syncPendingState]
  );

  const triggerCollapse = useCallback(
    (item: T, index: number, context: string) => {
      if (motionPausedRef.current || !mountedRef.current || contextRef.current !== context) return;
      const id = getId(item);
      setCollapsing((prev) => (prev.some((e) => e.id === id) ? prev : [...prev, { id, context, item, index }]));
      const prevTimer = collapseTimersRef.current.get(id);
      if (prevTimer !== undefined) window.clearTimeout(prevTimer);
      const timer = window.setTimeout(() => {
        collapseTimersRef.current.delete(id);
        if (!mountedRef.current) return;
        setCollapsing((prev) => prev.filter((e) => e.id !== id));
      }, collapseMs);
      collapseTimersRef.current.set(id, timer);
    },
    [collapseMs, getId]
  );

  useEffect(() => {
    if (contextRef.current !== displayContext) {
      contextRef.current = displayContext;
      clearAll();
      return;
    }
    const unfilteredIds = new Set(allItems.map(getId));
    setCollapsing((prev) => {
      const next = prev.filter((entry) => {
        if (entry.context === displayContext && !unfilteredIds.has(entry.id)) return true;
        const timer = collapseTimersRef.current.get(entry.id);
        if (timer !== undefined) {
          window.clearTimeout(timer);
          collapseTimersRef.current.delete(entry.id);
        }
        return false;
      });
      return next.length === prev.length ? prev : next;
    });
    for (const [id, entry] of Array.from(pendingRef.current.entries())) {
      if (entry.context !== displayContext) {
        dropPending(id);
        continue;
      }
      if (entry.phase !== "awaiting_refresh") continue;
      if (!unfilteredIds.has(id)) {
        dropPending(id);
        triggerCollapse(entry.item, entry.index, entry.context);
      } else if (!refreshFetching && refreshEpoch > entry.resolvedEpoch) {
        // Real query refresh finished and still contains this item -> settle immediately so later refreshes never collapse it.
        dropPending(id);
      }
    }
  }, [allItems, displayContext, refreshEpoch, refreshFetching, getId, clearAll, dropPending, triggerCollapse]);

  const runDismiss = useCallback(
    async (item: T, perform: () => void | Promise<boolean | void>) => {
      const id = getId(item);
      const round = ++roundRef.current;
      const capturedContext = contextRef.current;
      const visibleIndex = visibleItems.findIndex((x) => getId(x) === id);
      const entry: PendingDismiss<T> = {
        id,
        round,
        context: capturedContext,
        item,
        index: visibleIndex >= 0 ? visibleIndex : 0,
        phase: "inflight",
        startEpoch: epochRef.current,
        resolvedEpoch: epochRef.current,
      };
      pendingRef.current.set(id, entry);
      syncPendingState();
      let result: boolean | void = false;
      try {
        result = await perform();
      } catch {
        dropPending(id);
        return;
      }
      const current = pendingRef.current.get(id);
      if (!mountedRef.current || !current || current.round !== round) return;
      if (result !== true || contextRef.current !== capturedContext || motionPausedRef.current) {
        dropPending(id);
        return;
      }
      if (!allRef.current.some((x) => getId(x) === id)) {
        dropPending(id);
        triggerCollapse(current.item, current.index, capturedContext);
        return;
      }
      // If a real refresh already completed during perform() and is no longer fetching while item remains, settle immediately.
      if (!fetchingRef.current && epochRef.current > current.startEpoch) {
        dropPending(id);
        return;
      }
      current.phase = "awaiting_refresh";
      current.resolvedEpoch = epochRef.current;
      syncPendingState();
      const prevSt = settleTimersRef.current.get(id);
      if (prevSt !== undefined) window.clearTimeout(prevSt);
      const st = window.setTimeout(() => {
        if (pendingRef.current.get(id)?.round === round) dropPending(id);
      }, stallGuardMs);
      settleTimersRef.current.set(id, st);
    },
    [getId, visibleItems, stallGuardMs, syncPendingState, dropPending, triggerCollapse]
  );

  const { displayedItems, collapsingIds } = useMemo(() => {
    const unfilteredIds = new Set(allItems.map(getId));
    const activeCollapsing: Array<{ id: string; item: T; index: number }> = [];
    const inflightHold: Array<{ id: string; item: T; index: number }> = [];

    if (!motionPaused) {
      for (const e of collapsing) {
        if (e.context === displayContext && !unfilteredIds.has(e.id)) {
          activeCollapsing.push(e);
        }
      }
      for (const p of pendingList) {
        if (p.context !== displayContext || unfilteredIds.has(p.id)) continue;
        if (p.phase === "awaiting_refresh") {
          if (!activeCollapsing.some((e) => e.id === p.id)) activeCollapsing.push(p);
        } else if (p.phase === "inflight") {
          if (!activeCollapsing.some((e) => e.id === p.id)) inflightHold.push(p);
        }
      }
    }

    const list = [...visibleItems];
    const existing = new Set(list.map(getId));
    for (const entry of [...inflightHold, ...activeCollapsing]) {
      if (existing.has(entry.id)) continue;
      existing.add(entry.id);
      list.splice(Math.min(entry.index, list.length), 0, entry.item);
    }
    return {
      displayedItems: list,
      collapsingIds: new Set(activeCollapsing.map((e) => e.id)),
    };
  }, [motionPaused, allItems, visibleItems, collapsing, pendingList, displayContext, getId]);

  return { displayedItems, collapsingIds, runDismiss };
}
