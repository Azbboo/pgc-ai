"use client";

import { useLayoutEffect, useRef } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";

/** Restore just the intended pane, even when its first paint is a skeleton.
 * Once the reader acts, later data may not pull the pane back under their pointer. */
export function useScrollPlace<T extends HTMLElement = HTMLDivElement>(key: string, active?: string) {
  const places = useTerminalStore((s) => s.places);
  const element = useRef<T>(null);
  const restored = useRef(false);
  useLayoutEffect(() => {
    const host = element.current;
    restored.current = false;
    if (!host || !key) return;
    const saved = places.scroll.get(key);
    let pending = !!saved && saved.active === active;
    restored.current = pending;
    if (!pending && !active) host.scrollTo({ top: 0, left: 0, behavior: "instant" });
    let frame = 0;
    let observer: MutationObserver | undefined;
    let resize: ResizeObserver | undefined;
    let timer: number | undefined;
    const stop = () => {
      pending = false;
      window.clearTimeout(timer);
      window.cancelAnimationFrame(frame);
      observer?.disconnect();
      resize?.disconnect();
    };
    function remember() {
      if (!pending && host && (host.clientHeight || host.clientWidth))
        places.scroll.set(key, { top: host.scrollTop, left: host.scrollLeft, active });
    }
    function apply() {
      if (!saved || !pending || !host || !host.clientHeight) return;
      host.scrollTo({ top: saved.top, left: saved.left, behavior: "instant" });
      if (Math.abs(host.scrollTop - saved.top) < 1 && Math.abs(host.scrollLeft - saved.left) < 1) stop();
    }
    function schedule() {
      window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(apply);
    }
    if (pending) {
      apply();
      if (pending) {
        observer = new MutationObserver(schedule);
        observer.observe(host, { childList: true, subtree: true });
        resize = new ResizeObserver(schedule);
        resize.observe(host);
        timer = window.setTimeout(stop, 8000);
      }
    }
    const actions = ["wheel", "pointerdown", "keydown", "touchstart"];
    actions.forEach((name) => host.addEventListener(name, stop, { passive: true }));
    host.addEventListener("scroll", remember, { passive: true });
    return () => {
      remember();
      stop();
      host.removeEventListener("scroll", remember);
      actions.forEach((name) => host.removeEventListener(name, stop));
    };
  }, [active, key, places]);
  return { element, restored };
}
