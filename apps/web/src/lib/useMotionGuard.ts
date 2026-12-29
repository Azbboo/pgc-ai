"use client";

import { useEffect, useState } from "react";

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
