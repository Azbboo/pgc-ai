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
  round: number;
  context: string;
  item: T;
  index: number;
  succeeded: boolean;
  waitVersion: number;
}

/**
 * Same-round dismiss row collapse controller:
 * - Only collapses once when THIS round's dismiss returns `true` and unfiltered `allItems` drops the ID.
 * - Immediately settles if the round's refresh still retains the ID (so later unrelated refreshes produce 0 collapses).
 * - Synthesizes exiting rows synchronously during render (preventing empty-state flash on the last row).
 * - Immediately restores interactivity if the item reappears, and immediately clears on `motionPaused` or context change.
 */
export function useDismissCollapse<T>({
  allItems,
  visibleItems,
  getId,
  displayContext,
  motionPaused,
  refreshKey,
  collapseMs = 190,
  settleMs = 450,
}: {
  allItems: T[];
  visibleItems: T[];
  getId: (item: T) => string;
  displayContext: string;
  motionPaused: boolean;
  refreshKey?: unknown;
  collapseMs?: number;
  settleMs?: number;
}) {
  const motionPausedRef = useRef(motionPaused);
  motionPausedRef.current = motionPaused;
  const contextRef = useRef(displayContext);
  const allRef = useRef(allItems);
  allRef.current = allItems;
  const prevRefreshKeyRef = useRef(refreshKey);
  const versionRef = useRef(0);
  if (prevRefreshKeyRef.current !== refreshKey) {
    prevRefreshKeyRef.current = refreshKey;
    versionRef.current += 1;
  }
  const mountedRef = useRef(true);
  const roundRef = useRef(0);
  const pendingRef = useRef(new Map<string, PendingDismiss<T>>());
  const settleTimersRef = useRef(new Map<string, number>());
  const collapseTimersRef = useRef(new Map<string, number>());
  const [armed, setArmed] = useState<Array<PendingDismiss<T>>>([]);
  const [collapsing, setCollapsing] = useState<Array<{ item: T; index: number }>>([]);

  const clearAll = useCallback(() => {
    pendingRef.current.clear();
    for (const timer of settleTimersRef.current.values()) window.clearTimeout(timer);
    settleTimersRef.current.clear();
    for (const timer of collapseTimersRef.current.values()) window.clearTimeout(timer);
    collapseTimersRef.current.clear();
    setArmed([]);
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
      if (mountedRef.current) setArmed((prev) => prev.filter((e) => getId(e.item) !== id));
    },
    [getId]
  );

  const triggerCollapse = useCallback(
    (item: T, index: number) => {
      if (motionPausedRef.current || !mountedRef.current) return;
      const id = getId(item);
      setCollapsing((prev) => (prev.some((e) => getId(e.item) === id) ? prev : [...prev, { item, index }]));
      const prevTimer = collapseTimersRef.current.get(id);
      if (prevTimer !== undefined) window.clearTimeout(prevTimer);
      const timer = window.setTimeout(() => {
        collapseTimersRef.current.delete(id);
        if (!mountedRef.current) return;
        setCollapsing((prev) => prev.filter((e) => getId(e.item) !== id));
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
        const id = getId(entry.item);
        if (!unfilteredIds.has(id)) return true;
        const timer = collapseTimersRef.current.get(id);
        if (timer !== undefined) {
          window.clearTimeout(timer);
          collapseTimersRef.current.delete(id);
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
      if (!entry.succeeded) continue;
      if (!unfilteredIds.has(id)) {
        dropPending(id);
        triggerCollapse(entry.item, entry.index);
      } else if (versionRef.current > entry.waitVersion) {
        dropPending(id);
      }
    }
  }, [allItems, displayContext, refreshKey, getId, clearAll, dropPending, triggerCollapse]);

  const runDismiss = useCallback(
    async (item: T, perform: () => void | Promise<boolean | void>) => {
      const id = getId(item);
      const round = ++roundRef.current;
      const capturedContext = contextRef.current;
      const visibleIndex = visibleItems.findIndex((x) => getId(x) === id);
      const entry: PendingDismiss<T> = {
        round,
        context: capturedContext,
        item,
        index: visibleIndex >= 0 ? visibleIndex : 0,
        succeeded: false,
        waitVersion: versionRef.current,
      };
      pendingRef.current.set(id, entry);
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
      current.succeeded = true;
      current.waitVersion = versionRef.current;
      if (!allRef.current.some((x) => getId(x) === id)) {
        dropPending(id);
        triggerCollapse(current.item, current.index);
        return;
      }
      setArmed((prev) => [...prev.filter((x) => getId(x.item) !== id), { ...current }]);
      const st = window.setTimeout(() => {
        if (pendingRef.current.get(id)?.round === round) dropPending(id);
      }, settleMs);
      settleTimersRef.current.set(id, st);
    },
    [getId, visibleItems, settleMs, dropPending, triggerCollapse]
  );

  const effectiveCollapsing = useMemo(() => {
    if (motionPaused) return [] as Array<{ item: T; index: number }>;
    const unfilteredIds = new Set(allItems.map(getId));
    const list = collapsing.filter((e) => !unfilteredIds.has(getId(e.item)));
    for (const a of armed) {
      const id = getId(a.item);
      if (a.succeeded && a.context === displayContext && !unfilteredIds.has(id)) {
        if (!list.some((e) => getId(e.item) === id)) list.push({ item: a.item, index: a.index });
      }
    }
    return list;
  }, [motionPaused, allItems, collapsing, armed, displayContext, getId]);

  const displayedItems = useMemo(() => {
    if (!effectiveCollapsing.length) return visibleItems;
    const existing = new Set(visibleItems.map(getId));
    const list = [...visibleItems];
    for (const { item, index } of effectiveCollapsing) {
      if (existing.has(getId(item))) continue;
      list.splice(Math.min(index, list.length), 0, item);
    }
    return list;
  }, [visibleItems, effectiveCollapsing, getId]);

  const collapsingIds = useMemo(() => new Set(effectiveCollapsing.map((e) => getId(e.item))), [effectiveCollapsing, getId]);

  return { displayedItems, collapsingIds, runDismiss };
}
