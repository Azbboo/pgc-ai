"use client";

import { useSyncExternalStore } from "react";

const subscribers = new Set<() => void>();
const interval = 15_000;
let timer: number | undefined;
let now = new Date();
function refresh() {
  window.clearTimeout(timer);
  now = new Date();
  // Align updates with session boundaries. Resume immediately after an inactive tab returns.
  if (subscribers.size && !document.hidden) {
    timer = window.setTimeout(refresh, interval - (now.getTime() % interval));
  }
  for (const notify of subscribers) notify();
}
function subscribe(notify: () => void) {
  subscribers.add(notify);
  if (subscribers.size === 1) {
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("pageshow", refresh);
    window.addEventListener("focus", refresh);
    refresh();
  }
  return () => {
    subscribers.delete(notify);
    if (!subscribers.size) {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("pageshow", refresh);
      window.removeEventListener("focus", refresh);
    }
  };
}
const read = () => now;
export function useQuoteClock() {
  return useSyncExternalStore(subscribe, read, read);
}
