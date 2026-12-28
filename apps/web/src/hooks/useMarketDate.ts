"use client";

import { normalizeHotmoneySub } from "@/components/deduction/lhbHelpers";
import { option, setFilters } from "@/components/theme/discoveryRoute";
import { useSheetField } from "@/hooks/useSheetField";
import { marketDate } from "@/lib/marketDate";
import { pathToView } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { WorkstationView } from "@/types/core";

const REVIEW_PRIMARY_TABS = ["overview", "signals", "hotmoney"] as const;

export function useMarketDate(view: WorkstationView, search: string) {
  const days = useTerminalStore((s) => s.rollingDays);
  const calendar = useTerminalStore((s) => s.dayIdx);
  const overview = useTerminalStore((s) => (s.watchPanel === "overview" ? s.overviewDay : null));
  const [savedReviewTab] = useSheetField<string>("review/active", "overview");
  const { day, index, source, latest } = marketDate({ view, search, days, calendar, overview });

  function endReview() {
    if (typeof window !== "undefined") {
      const liveView = pathToView(window.location.pathname || "/");
      const liveSearch = new URLSearchParams(window.location.search).toString();
      const expectedSearch = new URLSearchParams(search).toString();
      if (liveView !== view || liveSearch !== expectedSearch) return;
    }

    const params = new URLSearchParams(
      typeof window !== "undefined" ? window.location.search : search
    );
    const rawTab = params.get("tab");
    const effectiveTab = option(
      rawTab,
      REVIEW_PRIMARY_TABS,
      option(savedReviewTab, REVIEW_PRIMARY_TABS, "overview")
    );
    const isHotmoneyDaily =
      view === "review" &&
      rawTab !== "deduction" &&
      effectiveTab === "hotmoney" &&
      normalizeHotmoneySub(params.get("sub")) === "lhb";

    if (isHotmoneyDaily && (source === "link" || source === "calendar")) {
      setFilters({
        day: null,
        date: null,
        observed: null,
        cutoff: null,
        reviewAt: null,
        symbol: null,
        camp: null,
        flag: null,
      });
    } else if (source === "link") {
      setFilters(
        view === "review"
          ? { day: null, date: null, observed: null, cutoff: null, reviewAt: null }
          : { day: null, observed: null, cutoff: null, reviewAt: null }
      );
    }
    if (source === "overview") useTerminalStore.setState({ overviewDay: null, mobileWatchPane: "chart" });
    if (source === "calendar" || view === "review") {
      const store = useTerminalStore.getState();
      const targetLatest = Math.max(latest, store.rollingDays.length - 1);
      store.setDayIdx(targetLatest);
    }
  }

  return { day, index, endReview };
}
