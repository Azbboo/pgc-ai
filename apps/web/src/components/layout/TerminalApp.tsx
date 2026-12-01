"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useGlobalShortcuts } from "@/hooks/useGlobalShortcuts";
import { useIntradaySocket } from "@/hooks/useIntradaySocket";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { WorkstationView } from "@/types/terminal";
import { DeductionWorkspace } from "@/components/deduction/DeductionWorkspace";
import { EchelonWorkspace } from "@/components/echelon/EchelonWorkspace";
import { MiniTickerDock } from "@/components/layout/MiniTickerDock";
import { ToastViewport } from "@/components/layout/ToastViewport";
import { TopWorkstationBar } from "@/components/layout/TopWorkstationBar";
import { CommandPaletteModal } from "@/components/modals/CommandPaletteModal";
import { KlineDrillModal } from "@/components/modals/KlineDrillModal";
import { SeatDossierModal } from "@/components/modals/SeatDossierModal";
import { SettingsModal } from "@/components/modals/SettingsModal";
import { ShortcutsHelpModal } from "@/components/modals/ShortcutsHelpModal";
import { StockQuickViewModal } from "@/components/modals/StockQuickViewModal";
import { StockContextMenu } from "@/components/shared/StockContextMenu";
import { StockScreenerWorkspace } from "@/components/screener/StockScreenerWorkspace";
import { ThemeRadarWorkstation } from "@/components/theme/ThemeRadarWorkstation";
import { TradingWorkstation } from "@/components/workstation/TradingWorkstation";

const VALID_VIEWS: ReadonlySet<string> = new Set(["watch", "screener", "theme", "echelon", "review"]);

export function TerminalApp() {
  const activeView = useTerminalStore((s) => s.activeView);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const visualStyle = useTerminalStore((s) => s.visualStyle);
  const marketMoodStage = useTerminalStore((s) => s.marketMoodStage);
  const accessToken = useTerminalStore((s) => s.accessToken);
  const setRollingDays = useTerminalStore((s) => s.setRollingDays);
  const setDayIdx = useTerminalStore((s) => s.setDayIdx);
  const applyRiskBook = useTerminalStore((s) => s.applyRiskBook);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);
  const setAuth = useTerminalStore((s) => s.setAuth);
  const logoutLocal = useTerminalStore((s) => s.logoutLocal);

  const [bootError, setBootError] = useState<string | null>(null);

  useGlobalShortcuts();
  useIntradaySocket();

  // Sync browser Back / mouse side-back button with Quick-View modal & previous view return
  useEffect(() => {
    const onPopState = () => {
      const st = useTerminalStore.getState();
      if (st.quickViewSymbol) {
        st.closeQuickView();
        return;
      }
      if ((st.activeView === "watch" || st.activeView === "theme") && st.previousView) {
        st.returnToPreviousView();
      }
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  // Restore deep-linked view & stock when returning from /login?next=/?view=...&symbol=...
  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    const viewParam = sp.get("view");
    const symParam = sp.get("symbol");
    let touched = false;
    if (viewParam && VALID_VIEWS.has(viewParam)) {
      setActiveView(viewParam as WorkstationView);
      touched = true;
    }
    if (symParam && symParam.trim().length >= 4) {
      selectStock(symParam.trim(), false);
      touched = true;
    }
    if (touched) {
      window.history.replaceState({}, "", "/");
    }
  }, [setActiveView, selectStock]);

  // Keep HTML data attributes synced for dual skins, dark/light theme & ambient mood pulse
  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-optic", opticTheme);
    root.setAttribute("data-style", visualStyle);
    root.setAttribute("data-mood", marketMoodStage);
  }, [opticTheme, visualStyle, marketMoodStage]);

  useEffect(() => {
    let active = true;
    api
      .rolling20d(120)
      .then((days) => {
        if (!active) return;
        setRollingDays(days);
        if (days.length > 0) setDayIdx(days.length - 1);
        setBootError(null);
      })
      .catch(() => {
        if (active) setBootError("行情服务暂未连接，请确认本地行情服务已启动。");
      });
    return () => {
      active = false;
    };
  }, [setRollingDays, setDayIdx]);

  // Hydrate authenticated session silently via HttpOnly Refresh Token cookie on page load
  useEffect(() => {
    if (accessToken) return;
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
      });
    return () => {
      active = false;
    };
  }, [accessToken, setAuth, setResearchPool]);

  useEffect(() => {
    if (!accessToken) {
      setResearchPool([]);
      return;
    }
    let active = true;
    Promise.all([
      api.me(accessToken),
      api.getRiskBook(accessToken),
      api.getWatchlist(accessToken),
      api.getMonitorRules(accessToken),
      api.getResearchPool(accessToken),
    ])
      .then(([meRes, rb, wl, rules, pool]) => {
        if (!active) return;
        setAuth(meRes.user, accessToken);
        applyRiskBook(rb);
        setWatchlist(wl.groups, wl.items);
        setMonitorRules(rules);
        setResearchPool(pool);
      })
      .catch(() => {
        if (active) logoutLocal();
      });
    return () => {
      active = false;
    };
  }, [accessToken, setAuth, applyRiskBook, setWatchlist, setMonitorRules, setResearchPool, logoutLocal]);

  return (
    <div className="flex min-h-screen flex-col text-ink1">
      <TopWorkstationBar />

      {bootError && (
        <div className="border-b border-up/40 bg-up/10 px-4 py-1.5 text-center text-xs text-up">
          {bootError}
        </div>
      )}

      <main key={activeView} className="pgc-view-enter min-w-0 flex-1">
        {activeView === "watch" && <TradingWorkstation />}
        {activeView === "screener" && <StockScreenerWorkspace />}
        {activeView === "theme" && <ThemeRadarWorkstation />}
        {activeView === "echelon" && <EchelonWorkspace />}
        {activeView === "review" && <DeductionWorkspace />}
      </main>

      <MiniTickerDock />
      <StockQuickViewModal />
      <SeatDossierModal />
      <KlineDrillModal />
      <CommandPaletteModal />
      <ShortcutsHelpModal />
      <StockContextMenu />
      <SettingsModal />
      <ToastViewport />
    </div>
  );
}
