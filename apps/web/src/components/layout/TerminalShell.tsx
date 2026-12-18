"use client";

import dynamic from "next/dynamic";
import { BarrageStage } from "@/components/barrage/BarrageStage";
import { useBarrageSocket } from "@/hooks/useBarrageSocket";
import { useBarrageStore } from "@/stores/useBarrageStore";
import { UsMarketAccessContext, useUsMarketAccess } from "@/hooks/usePublicConfig";
import { UsMarketGate } from "@/components/us/UsMarketGate";
import { TerminalBootScreen, WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { ClientErrorBoundary, ClientErrorListeners } from "@/components/shared/ClientErrorBoundary";
import { useMarketDate } from "@/hooks/useMarketDate";
import { syncAppearance } from "@/lib/syncAppearance";
import { useEffect, useLayoutEffect, useState } from "react";
import { FirstLoginOnboarding } from "@/components/onboarding/FirstLoginOnboarding";
import { BetaOnboardingBanner } from "@/components/layout/BetaOnboardingBanner";
import { MiniTickerDock } from "@/components/layout/MiniTickerDock";
import { MobileBottomNav, PrimaryNavRail } from "@/components/layout/PrimaryNavRail";
import { ToastViewport } from "@/components/layout/ToastViewport";
import { SelectionBubble } from "@/components/research/SelectionBubble";
import { useMemberChanges } from "@/hooks/useMemberChanges";
import { useWindowGroup } from "@/hooks/useWindowGroup";
import { privacyCover, PrivacyCover } from "./PrivacyControls";
import { FlightDeckBar } from "./FlightDeckBar";
import { ClassicWorkbar } from "./ClassicWorkbar";
import { WorkspaceTabs } from "./WorkspaceTabs";
import { TopWorkstationBar } from "@/components/layout/TopWorkstationBar";
import { useStockPreview } from "@/hooks/useStockPreview";
import { useGlobalShortcuts } from "@/hooks/useGlobalShortcuts";
import { useIntelFollowAlertPoller } from "@/hooks/useIntelFollows";
import { useIntradaySocket } from "@/hooks/useIntradaySocket";
import { useUsOptionsSocket } from "@/hooks/useUsOptionsSocket";
import { useRollingDaysQuery, useUserSessionBundleQuery } from "@/hooks/useMarketQueries";
import { api } from "@/lib/api";
import { useWorkspaceRoute } from "@/hooks/useWorkspaceRoute";
import { ApiError } from "@/lib/httpClient";
import { isUsPath, VIEW_LABELS } from "@/lib/routes";
import {
  hasSessionHint,
  performLocalLogout,
  setSessionHint,
  useAuthStore,
  useTerminalStore,
} from "@/stores/useTerminalStore";

const BarrageDrawer = dynamic(
  () => import("@/components/barrage/BarrageDrawer").then((m) => m.BarrageDrawer),
  { ssr: false }
);
const QuickFillDrawer = dynamic(
  () => import("@/components/trade/QuickFillDrawer").then((m) => m.QuickFillDrawer),
  { ssr: false }
);
const QuickPlan = dynamic(() => import("@/components/trade/QuickPlan").then((m) => m.QuickPlan), {
  ssr: false,
});
const UsStockPreview = dynamic(() => import("@/components/us/UsStockPreview").then((m) => m.UsStockPreview), {
  ssr: false,
});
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
  () => import("@/components/layout/UnifiedNotificationDrawer").then((m) => m.UnifiedNotificationDrawer),
  { ssr: false }
);
const StockContextMenu = dynamic(
  () => import("@/components/shared/StockContextMenu").then((m) => m.StockContextMenu),
  { ssr: false }
);

function loadingVariant(view: keyof typeof VIEW_LABELS) {
  if (view === "watch") return "watch";
  if (view === "echelon") return "ladder";
  if (view === "trade" || view === "review" || view === "us_review") return "ledger";
  return view.startsWith("us_") ? "options" : "split";
}

export function TerminalShell({ children }: { children: React.ReactNode }) {
  const access = useUsMarketAccess();
  return (
    <UsMarketAccessContext.Provider value={access.canAccessUsMarket}>
      <ClientErrorListeners />
      <ClientErrorBoundary>
        <MarketWorkspace {...access}>{children}</MarketWorkspace>
      </ClientErrorBoundary>
    </UsMarketAccessContext.Provider>
  );
}

function MarketWorkspace({
  children, canAccessUsMarket, isLoading,
}: React.PropsWithChildren<ReturnType<typeof useUsMarketAccess>>) {
  const { pathname, search, routeView, effectiveMarketMode, sheetId, ready } = useWorkspaceRoute();
  const date = useMarketDate(routeView, search);
  const domestic = effectiveMarketMode === "CN_A";
  const usRoute = isUsPath(pathname);
  const blocked = !canAccessUsMarket && (usRoute || !domestic);
  const mode = useTerminalStore((s) => s.marketMode);
  const barrageScope = useBarrageStore((s) => s.channelScope);
  useEffect(() => {
    if (isLoading || canAccessUsMarket) return;
    if (!usRoute && mode === "US") useTerminalStore.getState().setMarketMode("CN_A");
    if (barrageScope === "US") useBarrageStore.getState().setPreferences({ channelScope: "FOLLOW" });
  }, [isLoading, canAccessUsMarket, mode, usRoute, barrageScope]);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const density = useTerminalStore((s) => s.density);
  const followSystem = useTerminalStore((s) => s.followSystem);
  const fontLevel = useTerminalStore((s) => s.fontLevel);
  const privacyMode = useTerminalStore((s) => s.privacyMode);
  const visualStyle = useTerminalStore((s) => s.visualStyle);
  const navMode = useTerminalStore((s) => s.navMode);
  const marketMoodStage = useTerminalStore((s) => s.marketMoodStage);
  const setRollingDays = useTerminalStore((s) => s.setRollingDays);
  const setDayIdx = useTerminalStore((s) => s.setDayIdx);
  const applyRiskBook = useTerminalStore((s) => s.applyRiskBook);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);

  const planDraft = useTerminalStore((s) => s.planDraft);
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

  const [dockHost, setDockHost] = useState<HTMLDivElement | null>(null);
  const [tabToolsHost, setTabToolsHost] = useState<HTMLDivElement | null>(null);
  const quickFillOpen = useTerminalStore((s) => s.quickFillOpen);
  const setQuickFillOpen = useTerminalStore((s) => s.setQuickFillOpen);
  const openQuickFill = () => setQuickFillOpen(true);
  const [refreshAttempted, setRefreshAttempted] = useState(false);

  const hideSymbols = useTerminalStore((s) => s.hideSymbols);
  const hideResearch = useTerminalStore((s) => s.hideResearch);
  const covered = privacyCover(routeView, hideSymbols, hideResearch);
  const replay = routeView === "replay";
  const historical = replay || Boolean(date.day);
  const allowFill = domestic && !hideSymbols && !hideResearch && !privacyMode && !replay;
  useEffect(() => {
    if (quickFillOpen && (!allowFill || !ready)) setQuickFillOpen(false);
  }, [quickFillOpen, allowFill, ready, setQuickFillOpen]);
  const canSubscribe = !blocked && !hideSymbols && Boolean(accessToken || refreshAttempted);
  const allowBarrage = !privacyMode && !hideSymbols && !hideResearch;
  const barrageOpen = useBarrageStore((s) => s.drawerOpen);
  useBarrageSocket(canSubscribe && allowBarrage && (barrageScope !== "US" || canAccessUsMarket));
  useWindowGroup(effectiveMarketMode);
  useMemberChanges();
  useGlobalShortcuts();
  useStockPreview();
  useIntelFollowAlertPoller(domestic && !historical && !hideSymbols && !hideResearch);
  useIntradaySocket(canSubscribe && !historical && effectiveMarketMode === "CN_A");
  useUsOptionsSocket(canSubscribe && canAccessUsMarket && effectiveMarketMode === "US");

  useLayoutEffect(() => {
    if (!followSystem) return;
    const pref = window.matchMedia("(prefers-color-scheme: dark)");
    const applyTheme = () => {
      const { lastDarkTheme, lastLightTheme, followSystem } = useTerminalStore.getState();
      if (followSystem) useTerminalStore.setState({ opticTheme: pref.matches ? lastDarkTheme : lastLightTheme });
    };
    applyTheme();
    pref.addEventListener("change", applyTheme);
    return () => pref.removeEventListener("change", applyTheme);
  }, [followSystem]);

  // Keep HTML data attributes synced for dual skins, dark/light theme, color scheme & ambient mood pulse
  useLayoutEffect(() => {
    const root = document.documentElement;
    root.dataset.navMode = navMode;
    root.dataset.density = density;
    root.dataset.fontLevel = fontLevel;
    root.dataset.privacy = String(privacyMode);
    syncAppearance(opticTheme, visualStyle, colorScheme);
    root.setAttribute("data-mood", marketMoodStage);
    root.setAttribute("data-terminal-ready", "1");
  }, [opticTheme, visualStyle, marketMoodStage, colorScheme, density, fontLevel, privacyMode, navMode]);

  // TanStack Query: rolling trading days pulse (deduplicated & cached across all routes)
  const rollingQuery = useRollingDaysQuery(120, domestic);
  useEffect(() => {
    if (domestic && rollingQuery.data && rollingQuery.data.length > 0) {
      const current = useTerminalStore.getState();
      const pinnedDate =
        current.dayIdx < current.rollingDays.length - 1
          ? current.rollingDays[current.dayIdx]?.iso
          : undefined;
      const position = pinnedDate ? rollingQuery.data.findIndex((day) => day.iso === pinnedDate) : -1;
      setRollingDays(rollingQuery.data);
      setDayIdx(position < 0 ? rollingQuery.data.length - 1 : position);
    }
  }, [rollingQuery.data, setRollingDays, setDayIdx, domestic]);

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
  const bundleQuery = useUserSessionBundleQuery(accessToken, domestic);
  useEffect(() => {
    if (!accessToken) {
      setResearchPool([]);
      return;
    }
    if (domestic && bundleQuery.data) {
      const { meRes, riskBook, watchlist, rules, pool } = bundleQuery.data;
      const session = useAuthStore.getState();
      if (session.accessToken !== accessToken || session.authUser?.user_id !== meRes.user.user_id) return;
      setAuth(meRes.user, accessToken);
      applyRiskBook(riskBook);
      setWatchlist(watchlist.groups, watchlist.items);
      setMonitorRules(rules);
      setResearchPool(pool);
    }
  }, [
    accessToken,
    domestic,
    bundleQuery.data,
    setAuth,
    applyRiskBook,
    setWatchlist,
    setMonitorRules,
    setResearchPool,
  ]);

  useEffect(() => {
    if (!domestic || !accessToken || !bundleQuery.isError) return;
    const err = bundleQuery.error;
    if (err instanceof ApiError && err.status === 401) {
      performLocalLogout();
    }
  }, [accessToken, bundleQuery.isError, bundleQuery.error, domestic]);

  const bundleTransientError =
    Boolean(domestic && accessToken && bundleQuery.isError) &&
    !(bundleQuery.error instanceof ApiError && bundleQuery.error.status === 401);

  const isWatch = pathname === "/";
  const locked = isWatch || replay || routeView === "trade";
  const bootError =
    !replay && effectiveMarketMode === "CN_A" && rollingQuery.isError ? "大盘行情暂时无法更新" : null;

  if (blocked) return isLoading ? <TerminalBootScreen /> : <UsMarketGate />;

  return (
    <div
      className={`pgc-terminal flex flex-col text-ink1 ${locked ? "h-dvh overflow-hidden" : "min-h-dvh lg:h-dvh lg:overflow-hidden"}`}
    >
      {!replay && (ready ? <TopWorkstationBar date={date} /> : <div className="h-11 shrink-0 bg-rail" />)}

      {bootError && (
        <div
          role="status"
          className="shrink-0 border-b border-gold/20 bg-gold/5 px-3 py-1.5 text-center text-xs text-gold"
        >
          {bootError}
          <button
            className="ml-3 underline underline-offset-2"
            disabled={rollingQuery.isFetching}
            onClick={() => void rollingQuery.refetch()}
          >
            {rollingQuery.isFetching ? "连接中…" : "重新连接"}
          </button>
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

      <div
        className={`flex min-h-0 flex-1 flex-col lg:overflow-hidden ${navMode === "classic" ? "md:flex-row" : ""} ${locked ? "overflow-hidden" : ""}`}
      >
        {!replay && <PrimaryNavRail tabToolsRef={setTabToolsHost} />}
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          {/* Keep open and recently closed sheets mounted, including while replay hides the controls. */}
          <WorkspaceTabs>
            {(controls) => navMode === "flight" ? (
              <FlightDeckBar controls={controls} date={date} onOpenQuickFill={openQuickFill} />
            ) : (
              <ClassicWorkbar
                controls={controls}
                date={date}
                toolsHost={tabToolsHost}
                onOpenQuickFill={allowFill ? openQuickFill : undefined}
              />
            )}
          </WorkspaceTabs>
          <div data-barrage-host="" className="relative flex min-h-0 min-w-0 flex-1 flex-col">
            {ready && allowBarrage && !replay && <BarrageStage />}
            <main
              key={sheetId}
              aria-label={VIEW_LABELS[routeView]}
              data-workspace={routeView}
              className={`pgc-view-enter min-h-0 min-w-0 flex-1 ${replay ? "" : "pb-14 md:pb-0"} ${locked ? "overflow-hidden" : "lg:overflow-y-auto"}`}
            >
              {!ready ? (
                <WorkspaceRouteSkeleton
                  variant={loadingVariant(routeView)}
                  label={`正在载入${VIEW_LABELS[routeView]}`}
                />
              ) : covered ? (
                <PrivacyCover field={covered} />
              ) : (
                children
              )}
            </main>
          </div>
          {!replay && <MobileBottomNav />}
        </div>
      </div>

      {ready &&
        !hideSymbols &&
        !hideResearch &&
        !covered &&
        effectiveMarketMode === "CN_A" &&
        ["watch", "agent", "intel", "research"].includes(routeView) && (
          <SelectionBubble key={pathname + "." + sheetId} />
        )}
      {allowFill && ready && quickFillOpen && (
        <QuickFillDrawer open={quickFillOpen} onOpenChange={setQuickFillOpen} reviewDay={date.day ?? undefined} />
      )}
      {planDraft && <QuickPlan />}
      <FirstLoginOnboarding ready={ready && isWatch} />
      {ready && isWatch && <BetaOnboardingBanner dockRef={setDockHost} index={date.index} />}
      {ready && !hideSymbols && !hideResearch && !historical && effectiveMarketMode === "CN_A" && (
        <MiniTickerDock host={dockHost} />
      )}
      {!hideSymbols &&
        !hideResearch &&
        quickViewSymbol &&
        (domestic ? <StockQuickViewModal /> : <UsStockPreview />)}
      {!hideSymbols && !hideResearch && seatDossierTrader && <SeatDossierModal />}
      {!hideSymbols && !hideResearch && drillModalOpen && <KlineDrillModal />}
      {!hideSymbols && commandPaletteOpen && <CommandPaletteModal />}
      {shortcutsHelpOpen && <ShortcutsHelpModal />}
      {!hideSymbols && stockContextMenu && <StockContextMenu />}
      {settingsModalOpen && <SettingsModal />}
      {guestAuthGate && <GuestLoginGateModal />}
      {notificationDrawerOpen && <UnifiedNotificationDrawer />}
      {allowBarrage && barrageOpen && <BarrageDrawer />}
      {!hideSymbols && !hideResearch && <ToastViewport />}
    </div>
  );
}
