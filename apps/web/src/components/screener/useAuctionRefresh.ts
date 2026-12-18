import { useEffect, useRef } from "react";
import { auctionCloseAt, auctionRefresh } from "./auctionPlan";

/** A clock check during breaks can resume the next session without fetching during the break. */
export function useAuctionRefresh(selectedDate: string, loading: boolean, action: () => Promise<unknown>) {
  const pendingClose = useRef<number | null>(null);
  useEffect(() => {
    if (selectedDate) {
      pendingClose.current = null;
      return;
    }
    if (loading) {
      const now = new Date();
      const close = auctionCloseAt(now);
      if (close && now.getTime() < close) pendingClose.current = close;
      return;
    }
    let stopped = false;
    let running = false;
    let timer: number;
    function schedule() {
      window.clearTimeout(timer);
      if (stopped || document.visibilityState !== "visible") return;
      const now = new Date();
      const delay = auctionRefresh(now);
      const nextMinute = 60_000 - (now.getTime() % 60_000);
      const close = auctionCloseAt(now);
      if (close && now.getTime() < close) pendingClose.current = close;
      if (pendingClose.current !== close) pendingClose.current = null;
      const remaining = pendingClose.current == null ? Infinity : Math.max(0, pendingClose.current - now.getTime());
      const wake = Math.min(delay === 60_000 ? nextMinute : delay, remaining);
      timer = window.setTimeout(() => void refresh(false), wake);
    }
    async function refresh(force: boolean) {
      window.clearTimeout(timer);
      if (stopped || running || document.visibilityState !== "visible") return;
      const now = new Date();
      const closing = pendingClose.current !== null && now.getTime() >= pendingClose.current
        && auctionCloseAt(now) === pendingClose.current;
      if (closing) pendingClose.current = null;
      if (closing || force || auctionRefresh(now) !== 60_000) {
        running = true;
        try {
          await action();
        } finally {
          running = false;
          schedule();
        }
      } else schedule();
    }
    const resume = () => void refresh(true);
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("online", resume);
    schedule();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("online", resume);
    };
  }, [selectedDate, action, loading]);
}
