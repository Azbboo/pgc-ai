import { useEffect } from "react";
import { auctionRefresh } from "./auctionPlan";

/** A clock check during breaks can resume the next session without fetching during the break. */
export function useAuctionRefresh(selectedDate: string, loading: boolean, action: () => Promise<unknown>) {
  useEffect(() => {
    if (selectedDate || loading) return;
    let stopped = false;
    let running = false;
    let timer: number;
    function schedule() {
      window.clearTimeout(timer);
      if (stopped || document.visibilityState !== "visible") return;
      const now = new Date();
      const delay = auctionRefresh(now);
      const nextMinute = 60_000 - (now.getTime() % 60_000);
      const wake = delay === 60_000 ? nextMinute : delay;
      timer = window.setTimeout(() => void refresh(false), wake);
    }
    async function refresh(force: boolean) {
      window.clearTimeout(timer);
      if (stopped || running || document.visibilityState !== "visible") return;
      if (force || auctionRefresh(new Date()) !== 60_000) {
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
