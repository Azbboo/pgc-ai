"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { startView } from "@/components/workstation/dayBrief";
import { isLocalDay, stockFromLink } from "@/lib/decisionSource";
import { marketModeForView, pathToView, viewToPath, validTicker } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { WorkstationView } from "@/types/terminal";
import { legacyBookmark } from "@/lib/legacyRoute";

const state = useTerminalStore.getState;

/** Only explicit links carry an instrument. Returning to a sheet already restored its own selections. */
function readLink(view: WorkstationView, params: URLSearchParams, initial: boolean) {
  if (view === "us_options" || view === "us_lab") {
    const us = params.get("us")?.trim().toUpperCase();
    if (validTicker(us, "US")) {
      state().setUsSelectedSymbol(us);
      const expiry = params.get("expiry");
      if (expiry && isLocalDay(expiry) && expiry !== state().usSelectedExpiration) {
        state().setUsCycleFilter("ALL");
        state().setUsSelectedExpiration(expiry);
      }
    }
  } else if (view === "watch" || (initial && view !== "replay" && marketModeForView(view) === "CN_A")) {
    const stock = stockFromLink(params);
    if (stock) {
      state().selectStock(stock, false);
      if (view === "watch") {
        const period = params.get("period"),
          range = params.get("range"),
          adjust = params.get("adjust");
        if (period === "intraday" || period === "day" || period === "week" || period === "month")
          state().setKlinePeriod(period);
        if (range === "6m" || range === "1y" || range === "3y" || range === "all")
          state().setKlineRange(range);
        if (adjust === "none" || adjust === "qfq") state().setKlineAdjustMode(adjust);
      }
    } else if (view === "watch" && params.get("panel") === "overview") {
      useTerminalStore.setState({ watchPanel: "overview", mobileWatchPane: "chart" });
    } else if (view === "watch" && initial && !params.size) {
      useTerminalStore.setState(startView(state().deskStart, new Date()));
    }
  }
}

/** Wait for both the pathname and the query to arrive before mounting the next sheet.
 * This keeps the old page from writing its filters or forms into a new sheet. */
export function useWorkspaceRoute() {
  const pathname = usePathname() || "/";
  const search = useSearchParams().toString();
  const router = useRouter();
  const view = pathToView(pathname);
  const active = useTerminalStore((s) => s.activeView);
  const pending = useTerminalStore((s) => s.pendingTabSearch);
  const mode = useTerminalStore((s) => s.marketMode);
  const [started, setStarted] = useState(false);
  const previous = useRef<{ pathname: string; search: string; active: WorkstationView } | null>(null);
  const sent = useRef<string | null>(null);
  const sheet = useTerminalStore((s) => s.sheetId);
  const incoming = !previous.current || pathname !== previous.current.pathname;
  const market = marketModeForView(incoming && pending === null ? view : active);

  useLayoutEffect(() => {
    const last = previous.current;
    if (state().activeView !== active || state().pendingTabSearch !== pending) return;
    if (!last) setStarted(true);
    if (pending !== null) {
      const path = viewToPath(active);
      const target = path + pending;
      if (mode !== market) state().setMarketMode(market);
      if (pathname !== path || new URLSearchParams(pending).toString() !== search) {
        if (sent.current !== target) {
          sent.current = target;
          router.push(target, { scroll: false });
        }
        return;
      }
      sent.current = null;
      previous.current = { pathname, search, active };
      useTerminalStore.setState({ pendingTabSearch: null });
      return;
    }
    const params = new URLSearchParams(search);
    if (!last || last.pathname !== pathname) {
      const legacy = !last ? legacyBookmark(params) : null;
      const destination = legacy?.view ?? view;
      const nextMarket = marketModeForView(destination);
      previous.current = { pathname, search, active: destination };
      sent.current = null;
      if (mode !== nextMarket) state().setMarketMode(nextMarket);
      state().syncViewFromRoute(destination);
      readLink(destination, legacy?.params ?? params, !last);
      if (legacy && viewToPath(destination) !== pathname) {
        router.replace(legacy.path + window.location.hash);
      } else if (params.has("view")) {
        params.delete("view");
        const target = legacy?.path ?? pathname + (params.size ? "?" + params : "");
        window.history.replaceState(null, "", target + window.location.hash);
      }
      return;
    }
    previous.current = { pathname, search, active };
    if (active !== last.active) {
      if (mode !== market) state().setMarketMode(market);
      if (view !== active || sent.current) {
        sent.current = viewToPath(active);
        router.push(sent.current);
      }
    } else if (last.search !== search && active === view) readLink(view, params, false);
  }, [active, market, mode, pathname, pending, router, search, sheet, view]);

  // Keep an explicit instrument link in sync after a local selection. Never replay
  // an old query during back/forward navigation or when restoring a different sheet.
  useLayoutEffect(() => {
    if (active !== view || (view !== "us_options" && view !== "us_lab")) return;
    return useTerminalStore.subscribe((next, prev) => {
      if (
        next.activeView !== view ||
        next.sheetId !== prev.sheetId ||
        next.pendingTabSearch !== null ||
        next.hideSymbols ||
        window.location.pathname !== pathname
      )
        return;
      const changed = next.usSelectedSymbol !== prev.usSelectedSymbol;
      if (!changed && (view !== "us_options" || next.usSelectedExpiration === prev.usSelectedExpiration))
        return;
      const url = new URL(window.location.href);
      const params = url.searchParams;
      if (params.get("us")?.toUpperCase() !== prev.usSelectedSymbol) return;
      if (changed) {
        params.set("us", next.usSelectedSymbol);
        params.delete("expiry");
      } else if (params.has("expiry") && params.get("expiry") === prev.usSelectedExpiration) {
        if (next.usSelectedExpiration) params.set("expiry", next.usSelectedExpiration);
        else params.delete("expiry");
      } else return;
      window.history.replaceState(null, "", url.pathname + url.search + url.hash);
    });
  }, [active, view, pathname]);

  return {
    pathname,
    search,
    routeView: view,
    effectiveMarketMode: market,
    sheetId: sheet,
    // An incoming link already has the destination pathname and filters. Keep Next's
    // route boundary mounted during that transition, but wait for restored sheets.
    ready: started && pending === null && mode === market && (active === view || incoming),
  };
}
