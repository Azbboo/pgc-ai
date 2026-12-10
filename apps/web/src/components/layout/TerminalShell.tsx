"use client";

import dynamic from "next/dynamic";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { BetaOnboardingBanner } from "@/components/layout/BetaOnboardingBanner";
import { MiniTickerDock } from "@/components/layout/MiniTickerDock";
import { MobileBottomNav, PrimaryNavRail } from "@/components/layout/PrimaryNavRail";
import { ToastViewport } from "@/components/layout/ToastViewport";
import { TopWorkstationBar } from "@/components/layout/TopWorkstationBar";
import { useGlobalShortcuts } from "@/hooks/useGlobalShortcuts";
import { useIntelFollowAlertPoller } from "@/hooks/useIntelFollows";
import { useIntradaySocket } from "@/hooks/useIntradaySocket";
import { useUsOptionsSocket } from "@/hooks/useUsOptionsSocket";
import { useRollingDaysQuery, useUserSessionBundleQuery } from "@/hooks/useMarketQueries";
import { api } from "@/lib/api";
import { ApiError } from "@/lib/httpClient";
import { marketModeForView, pathToView, viewToPath } from "@/lib/routes";
import {
  hasSessionHint,
  performLocalLogout,
  setSessionHint,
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
const GuestLoginGateModal = dynamic(
  () => import("@/components/modals/GuestLoginGateModal").then((m) => m.GuestLoginGateModal),
  { ssr: false }
);
const UnifiedNotificationDrawer = dynamic(
  () =>
    import("@/components/layout/UnifiedNotificationDrawer").then(
      (m) => m.UnifiedNotificationDrawer
    ),
  { ssr: false }
);
const StockContextMenu = dynamic(
  () => import("@/components/shared/StockContextMenu").then((m) => m.StockContextMenu),
  { ssr: false }
);

const VALID_VIEWS: ReadonlySet<string> = new Set([
  "watch",
  "agent",
  "screener",
  "theme",
  "echelon",
  "review",
  "atlas",
  "us_options",
  "us_flow",
  "us_lab",
  "us_stocks",
  "us_review",
]);

export function TerminalShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "/";
  const router = useRouter();

  const marketMode = useTerminalStore((s) => s.marketMode);
  const setMarketMode = useTerminalStore((s) => s.setMarketMode);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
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
  const guestAuthGate = useTerminalStore((s) => s.guestAuthGate);
  const notificationDrawerOpen = useTerminalStore((s) => s.notificationDrawerOpen);
  const stockContextMenu = useTerminalStore((s) => s.stockContextMenu);

  const accessToken = useAuthStore((s) => s.accessToken);
  const setAuth = useAuthStore((s) => s.setAuth);

  const [refreshAttempted, setRefreshAttempted] = useState(false);

  // Bidirectional App Router URL <-> Zustand activeView & marketMode sync (zero feedback loops)
  const didInitRouteRef = useRef(false);
  const prevPathRef = useRef(pathname);
  const prevViewRef = useRef<WorkstationView>(pathToView(pathname));

  const routeMarket = marketModeForView(pathToView(pathname));
  const effectiveMarketMode =
    !didInitRouteRef.current || pathname !== prevPathRef.current ? routeMarket : marketMode;

  useGlobalShortcuts();
  useIntelFollowAlertPoller();
  useIntradaySocket(effectiveMarketMode === "CN_A");
  useUsOptionsSocket(effectiveMarketMode === "US");

  useEffect(() => {
    if (!didInitRouteRef.current) {
      didInitRouteRef.current = true;
      const initialView = pathToView(pathname);
      prevPathRef.current = pathname;
      prevViewRef.current = initialView;
      setMarketMode(marketModeForView(initialView));
      syncViewFromRoute(initialView);

      if (typeof window !== "undefined") {
        const sp = new URLSearchParams(window.location.search);
        const legacyView = sp.get("view");
        const symParam = sp.get("symbol");
        if (symParam && symParam.trim().length >= 4 && marketModeForView(initialView) === "CN_A") {
          selectStock(symParam.trim(), false);
        }
        if (legacyView && VALID_VIEWS.has(legacyView)) {
          const lv = legacyView as WorkstationView;
          const target = viewToPath(lv);
          prevViewRef.current = lv;
          setMarketMode(marketModeForView(lv));
          syncViewFromRoute(lv);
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
      const nextMarket = marketModeForView(routeView);
      if (marketMode !== nextMarket) {
        setMarketMode(nextMarket);
      }
      if (activeView !== routeView) {
        syncViewFromRoute(routeView);
      }
      return;
    }

    if (activeView !== prevViewRef.current) {
      prevViewRef.current = activeView;
      const nextMarket = marketModeForView(activeView);
      if (marketMode !== nextMarket) {
        setMarketMode(nextMarket);
      }
      const targetPath = viewToPath(activeView);
      if (targetPath !== pathname) {
        router.push(targetPath);
      }
    }
  }, [pathname, activeView, marketMode, router, setMarketMode, syncViewFromRoute, selectStock]);

  // Keep HTML data attributes synced for dual skins, dark/light theme, color scheme & ambient mood pulse
  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-optic", opticTheme);
    root.setAttribute("data-style", visualStyle);
    root.setAttribute("data-mood", marketMoodStage);
    root.setAttribute("data-color-scheme", colorScheme);
    root.setAttribute("data-terminal-ready", "1");
  }, [opticTheme, visualStyle, marketMoodStage, colorScheme]);

  // TanStack Query: rolling trading days pulse (deduplicated & cached across all routes)
  const rollingQuery = useRollingDaysQuery(120);
  useEffect(() => {
    if (rollingQuery.data && rollingQuery.data.length > 0) {
      setRollingDays(rollingQuery.data);
      setDayIdx(rollingQuery.data.length - 1);
    }
  }, [rollingQuery.data, setRollingDays, setDayIdx]);

  // Hydrate authenticated session silently via HttpOnly Refresh Token cookie on page load
  // only when a non-sensitive prior-session hint exists (avoids guest 401 noise).
  useEffect(() => {
    if (accessToken || refreshAttempted) return;
    if (!hasSessionHint()) {
      setRefreshAttempted(true);
      return;
    }
    let active = true;
    api
      .refreshSession()
      .then((res) => {
        if (active && res.access_token) {
          setAuth(res.user, res.access_token);
        }
      })
      .catch(() => {
        if (active) {
          setSessionHint(false);
          setResearchPool([]);
        }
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
    if (!accessToken || !bundleQuery.isError) return;
    const err = bundleQuery.error;
    if (err instanceof ApiError && err.status === 401) {
      performLocalLogout();
    }
  }, [accessToken, bundleQuery.isError, bundleQuery.error]);

  const bundleTransientError =
    Boolean(accessToken && bundleQuery.isError) &&
    !(bundleQuery.error instanceof ApiError && bundleQuery.error.status === 401);

  const bootError =
    marketMode === "CN_A" && rollingQuery.isError
      ? "行情服务暂未连接，请确认本地行情服务已启动。"
      : null;

  return (
    <div className="flex min-h-screen flex-col text-ink1 lg:h-screen lg:overflow-hidden">
      <TopWorkstationBar />

      {bootError && (
        <div className="border-b border-statusDanger/40 bg-statusDanger/10 px-4 py-1.5 text-center text-xs text-statusDanger">
          {bootError}
        </div>
      )}

      {bundleTransientError && (
        <div className="flex items-center justify-center gap-2 border-b border-statusDanger/40 bg-statusDanger/10 px-4 py-1.5 text-xs text-statusDanger">
          <span>个人自选与作战数据同步暂时异常，你的登录状态已保留</span>
          <button
            type="button"
            onClick={() => void bundleQuery.refetch()}
            className="rounded border border-statusDanger/50 px-2 py-0.5 font-semibold hover:bg-statusDanger hover:text-white"
          >
            重新同步
          </button>
        </div>
      )}

      <BetaOnboardingBanner />

      <div className="flex min-h-0 flex-1 flex-col md:flex-row lg:overflow-hidden">
        <PrimaryNavRail />
        <main
          key={pathname}
          className="pgc-view-enter min-h-0 min-w-0 flex-1 pb-14 md:pb-0 lg:overflow-y-auto"
        >
          {children}
        </main>
        <MobileBottomNav />
      </div>

      {marketMode === "CN_A" && <MiniTickerDock />}
      {quickViewSymbol && <StockQuickViewModal />}
      {seatDossierTrader && <SeatDossierModal />}
      {drillModalOpen && <KlineDrillModal />}
      {commandPaletteOpen && <CommandPaletteModal />}
      {shortcutsHelpOpen && <ShortcutsHelpModal />}
      {stockContextMenu && <StockContextMenu />}
      {settingsModalOpen && <SettingsModal />}
      {guestAuthGate && <GuestLoginGateModal />}
      {notificationDrawerOpen && <UnifiedNotificationDrawer />}
      <ToastViewport />
    </div>
  );
}
