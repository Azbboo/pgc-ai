"use client";

import dynamic from "next/dynamic";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { MiniTickerDock } from "@/components/layout/MiniTickerDock";
import { ToastViewport } from "@/components/layout/ToastViewport";
import { TopWorkstationBar } from "@/components/layout/TopWorkstationBar";
import { useGlobalShortcuts } from "@/hooks/useGlobalShortcuts";
import { useIntradaySocket } from "@/hooks/useIntradaySocket";
import { useRollingDaysQuery, useUserSessionBundleQuery } from "@/hooks/useMarketQueries";
import { api } from "@/lib/api";
import { pathToView, viewToPath } from "@/lib/routes";
import {
  performLocalLogout,
  useAuthStore,
  useTerminalStore,
} from "@/stores/useTerminalStore";
import type { WorkstationView } from "@/types/terminal";

const StockQuickViewModal = dynamic(
  () => import("@/components/modals/StockQuickViewModal").then((m) => m.StockQuickViewModal),
  { ssr: false }
);
const SeatDossierModal = dynamic(
  () => import("@/components/modals/SeatDossierModal").then((m) => m.SeatDossierModal),
  { ssr: false }
);
const KlineDrillModal = dynamic(
  () => import("@/components/modals/KlineDrillModal").then((m) => m.KlineDrillModal),
  { ssr: false }
);
const CommandPaletteModal = dynamic(
  () => import("@/components/modals/CommandPaletteModal").then((m) => m.CommandPaletteModal),
  { ssr: false }
);
const ShortcutsHelpModal = dynamic(
  () => import("@/components/modals/ShortcutsHelpModal").then((m) => m.ShortcutsHelpModal),
  { ssr: false }
);
const SettingsModal = dynamic(
  () => import("@/components/modals/SettingsModal").then((m) => m.SettingsModal),
  { ssr: false }
);
const StockContextMenu = dynamic(
  () => import("@/components/shared/StockContextMenu").then((m) => m.StockContextMenu),
  { ssr: false }
);

const VALID_VIEWS: ReadonlySet<string> = new Set(["watch", "screener", "theme", "echelon", "review"]);

export function TerminalShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "/";
  const router = useRouter();

  const activeView = useTerminalStore((s) => s.activeView);
  const syncViewFromRoute = useTerminalStore((s) => s.syncViewFromRoute);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const visualStyle = useTerminalStore((s) => s.visualStyle);
  const marketMoodStage = useTerminalStore((s) => s.marketMoodStage);
  const setRollingDays = useTerminalStore((s) => s.setRollingDays);
  const setDayIdx = useTerminalStore((s) => s.setDayIdx);
  const applyRiskBook = useTerminalStore((s) => s.applyRiskBook);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);

  const quickViewSymbol = useTerminalStore((s) => s.quickViewSymbol);
  const seatDossierTrader = useTerminalStore((s) => s.seatDossierTrader);
  const drillModalOpen = useTerminalStore((s) => s.drillModalOpen);
  const commandPaletteOpen = useTerminalStore((s) => s.commandPaletteOpen);
  const shortcutsHelpOpen = useTerminalStore((s) => s.shortcutsHelpOpen);
  const settingsModalOpen = useTerminalStore((s) => s.settingsModalOpen);
  const stockContextMenu = useTerminalStore((s) => s.stockContextMenu);

  const accessToken = useAuthStore((s) => s.accessToken);
  const setAuth = useAuthStore((s) => s.setAuth);

  const [refreshAttempted, setRefreshAttempted] = useState(false);

  useGlobalShortcuts();
  useIntradaySocket();

  // Bidirectional App Router URL <-> Zustand activeView sync (zero feedback loops)
  const didInitRouteRef = useRef(false);
  const prevPathRef = useRef(pathname);
  const prevViewRef = useRef<WorkstationView>(pathToView(pathname));

  useEffect(() => {
    if (!didInitRouteRef.current) {
      didInitRouteRef.current = true;
      const initialView = pathToView(pathname);
      prevPathRef.current = pathname;
      prevViewRef.current = initialView;
      syncViewFromRoute(initialView);

      if (typeof window !== "undefined") {
        const sp = new URLSearchParams(window.location.search);
        const legacyView = sp.get("view");
        const symParam = sp.get("symbol");
        if (symParam && symParam.trim().length >= 4) {
          selectStock(symParam.trim(), false);
        }
        if (legacyView && VALID_VIEWS.has(legacyView)) {
          const target = viewToPath(legacyView as WorkstationView);
          prevViewRef.current = legacyView as WorkstationView;
          syncViewFromRoute(legacyView as WorkstationView);
          if (target !== pathname) {
            router.replace(target);
            return;
          }
        }
        if (sp.has("view") || sp.has("symbol")) {
          window.history.replaceState({}, "", pathname);
        }
      }
      return;
    }

    if (pathname !== prevPathRef.current) {
      prevPathRef.current = pathname;
      const routeView = pathToView(pathname);
      prevViewRef.current = routeView;
      if (activeView !== routeView) {
        syncViewFromRoute(routeView);
      }
      return;
    }

    if (activeView !== prevViewRef.current) {
      prevViewRef.current = activeView;
      const targetPath = viewToPath(activeView);
      if (targetPath !== pathname) {
        router.push(targetPath);
      }
    }
  }, [pathname, activeView, router, syncViewFromRoute, selectStock]);

  // Keep HTML data attributes synced for dual skins, dark/light theme & ambient mood pulse
  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-optic", opticTheme);
    root.setAttribute("data-style", visualStyle);
    root.setAttribute("data-mood", marketMoodStage);
  }, [opticTheme, visualStyle, marketMoodStage]);

  // TanStack Query: rolling trading days pulse (deduplicated & cached across all routes)
  const rollingQuery = useRollingDaysQuery(120);
  useEffect(() => {
    if (rollingQuery.data && rollingQuery.data.length > 0) {
      setRollingDays(rollingQuery.data);
      setDayIdx(rollingQuery.data.length - 1);
    }
  }, [rollingQuery.data, setRollingDays, setDayIdx]);

  // Hydrate authenticated session silently via HttpOnly Refresh Token cookie on page load
  useEffect(() => {
    if (accessToken || refreshAttempted) return;
    let active = true;
    api
      .refreshSession()
      .then((res) => {
        if (active && res.access_token) {
          setAuth(res.user, res.access_token);
        }
      })
      .catch(() => {
        if (active) setResearchPool([]);
      })
      .finally(() => {
        if (active) setRefreshAttempted(true);
      });
    return () => {
      active = false;
    };
  }, [accessToken, refreshAttempted, setAuth, setResearchPool]);

  // TanStack Query: authenticated user portfolio, watchlist, rules & research pool
  const bundleQuery = useUserSessionBundleQuery(accessToken);
  useEffect(() => {
    if (!accessToken) {
      setResearchPool([]);
      return;
    }
    if (bundleQuery.data) {
      const { meRes, riskBook, watchlist, rules, pool } = bundleQuery.data;
      setAuth(meRes.user, accessToken);
      applyRiskBook(riskBook);
      setWatchlist(watchlist.groups, watchlist.items);
      setMonitorRules(rules);
      setResearchPool(pool);
    }
  }, [
    accessToken,
    bundleQuery.data,
    setAuth,
    applyRiskBook,
    setWatchlist,
    setMonitorRules,
    setResearchPool,
  ]);

  useEffect(() => {
    if (accessToken && bundleQuery.isError) {
      performLocalLogout();
    }
  }, [accessToken, bundleQuery.isError]);

  const bootError = rollingQuery.isError
    ? "行情服务暂未连接，请确认本地行情服务已启动。"
    : null;

  return (
    <div className="flex min-h-screen flex-col text-ink1">
      <TopWorkstationBar />

      {bootError && (
        <div className="border-b border-up/40 bg-up/10 px-4 py-1.5 text-center text-xs text-up">
          {bootError}
        </div>
      )}

      <main key={pathname} className="pgc-view-enter min-w-0 flex-1">
        {children}
      </main>

      <MiniTickerDock />
      {quickViewSymbol && <StockQuickViewModal />}
      {seatDossierTrader && <SeatDossierModal />}
      {drillModalOpen && <KlineDrillModal />}
      {commandPaletteOpen && <CommandPaletteModal />}
      {shortcutsHelpOpen && <ShortcutsHelpModal />}
      {stockContextMenu && <StockContextMenu />}
      {settingsModalOpen && <SettingsModal />}
      <ToastViewport />
    </div>
  );
}
