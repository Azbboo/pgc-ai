import { isReadOnlySession } from "./authSession";
import { todayPlanQuery } from "./todayPlan";
import type { QueryClient } from "@tanstack/react-query";
import { dayIsValid, readScreen, readTheme } from "@/components/theme/discoveryRoute";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import {
  arenaQuery, auctionFilters, evolutionHistoryQuery, evolutionQuery,
  isMorningAuctionFocusWindow, matrixQuery, performanceQuery,
} from "./screenerQueries";
import { briefingQuery, cycleQuery, intelFeedQuery, kolRankingsQuery, journalQuery, ladderQuery, themeBoardQuery } from "./workspaceQueries";

function saveData() {
  return typeof navigator !== "undefined" &&
    (navigator as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData === true;
}

// Read the destination's own date and the live session only when the intent matures.
export function prefetchRouteData(client: QueryClient, href: string) {
  if (saveData()) return;
  const { pathname, searchParams: params } = new URL(href, "http://localhost");
  const { rollingDays, dayIdx, privacyMode, hideSymbols, hideResearch } = useTerminalStore.getState();
  const calendarDay = rollingDays[dayIdx]?.iso;
  const day = params.get("day");
  if (day !== null && !dayIsValid(day)) return;
  switch (pathname) {
    case "/theme":
      void client.prefetchInfiniteQuery(themeBoardQuery(readTheme(params)));
      break;
    case "/echelon":
      if (calendarDay && params.get("tab") !== "safety") void client.prefetchQuery(ladderQuery(calendarDay));
      break;
    case "/review": {
      const date = day ?? calendarDay ?? rollingDays.at(-1)?.iso;
      if (date && !["signals", "clips", "ledger"].includes(params.get("tab") ?? "")) {
        void client.prefetchQuery(cycleQuery(date));
      }
      break;
    }
    case "/screener": {
      const screen = readScreen(params, useTerminalStore.getState().navMode === "classic" && isMorningAuctionFocusWindow());
      if (screen.mode === "auction") {
        const { strategyFilter, selectedSector } = auctionFilters(params);
        void client.prefetchQuery(matrixQuery(screen.day, strategyFilter, selectedSector));
        break;
      }
      const { selectionId, drillSector, origin } = screen;
      const evolution = screen.mode === "evolution";
      void client.prefetchQuery(arenaQuery(selectionId, drillSector, screen.day, origin));
      if (evolution) {
        void import("@/components/screener/StrategyEvolutionPanel").catch(() => undefined);
        const focus = selectionId === "opportunities" || selectionId === "resonance" ? "ALL" : selectionId;
        void client.prefetchQuery(performanceQuery(45, screen.day || undefined));
        void client.prefetchQuery(evolutionQuery());
        void client.prefetchQuery(evolutionHistoryQuery(45, focus, "ALL", "ALL", screen.day || undefined));
      }
      break;
    }
    case "/intel":
    case "/agent":
    case "/plan":
    case "/trade": {
      if (privacyMode || hideSymbols || hideResearch) return;
      const { accessToken, authUser } = useAuthStore.getState();
      const owner = authUser?.user_id ?? null;
      if (pathname === "/plan" && owner && !isReadOnlySession(owner, accessToken) && accessToken) {
        void client.prefetchQuery(todayPlanQuery(owner, accessToken, day));
      } else if (pathname === "/intel") {
        if (params.get("tab") === "kol") {
          void client.prefetchQuery(kolRankingsQuery(accessToken ? owner : null, accessToken));
        } else {
          void client.prefetchQuery(intelFeedQuery("ALL", params.get("q")?.trim().slice(0, 80) ?? ""));
          void client.prefetchQuery(briefingQuery(null, null));
        }
      } else if (pathname === "/agent" && ["", "brief", "briefs", "intel", "advisor"].includes(params.get("mode") ?? "")) {
        // Only the public brief is available without a session.
        if (!owner || accessToken) void client.prefetchQuery(briefingQuery(owner, accessToken));
      } else if (pathname === "/trade" && owner && accessToken) {
        void client.prefetchQuery(journalQuery(owner, accessToken));
      }
    }
  }
}

export function routeIntent(run: () => void) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let touch = false;
  const cancel = () => {
    clearTimeout(timer);
    timer = undefined;
  };
  const start = () => {
    if (timer === undefined && !touch) timer = setTimeout(run, 80);
  };
  return {
    onPointerEnter: ({ pointerType }: { pointerType: string }) => {
      touch = pointerType === "touch";
      if (touch) cancel();
      else start();
    },
    onFocus: start,
    onMouseLeave: cancel,
    onPointerLeave: cancel,
    onBlur: () => {
      touch = false;
      cancel();
    },
  };
}
