import { useEffect } from "react";
import { cnSession } from "@/lib/domesticSession";
import { auctionRefresh } from "./auctionPlan";

export function useAuctionRefresh(
  selectedDate: string,
  date: string | undefined,
  stale: boolean,
  loading: boolean,
  action: () => Promise<void>
) {
  useEffect(() => {
    if (selectedDate || loading) return;
    let stopped = false;
    let timer: number;
    let running = false;
    let previous = cnSession(new Date());
    const next = () => {
      window.clearTimeout(timer);
      if (!stopped) timer = window.setTimeout(() => void refresh(false), auctionRefresh(new Date()));
    };
    const refresh = async (force: boolean) => {
      if (stopped || running) return;
      const now = cnSession(new Date());
      const during =
        now.state === "trading" &&
        now.minute >= 554 &&
        now.minute < 905 &&
        (now.minute < 691 || now.minute >= 779);
      if (
        document.visibilityState === "visible" &&
        (force || during || now.day !== previous.day || now.phase !== previous.phase || !date || stale)
      ) {
        previous = now;
        running = true;
        await action();
        running = false;
      }
      next();
    };
    const resume = () => void refresh(true);
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("online", resume);
    next();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("online", resume);
    };
  }, [selectedDate, date, stale, action, loading]);
}
