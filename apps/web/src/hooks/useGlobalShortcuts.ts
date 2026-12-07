"use client";

import { useEffect } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { WorkstationView } from "@/types/terminal";

const CN_VIEW_KEYS: Record<string, WorkstationView> = {
  "1": "watch",
  "2": "agent",
  "3": "screener",
  "4": "theme",
  "5": "echelon",
  "6": "review",
  "7": "atlas",
};

const US_VIEW_KEYS: Record<string, WorkstationView> = {
  "1": "us_options",
  "2": "us_flow",
  "3": "us_lab",
};

/**
 * Global Pro-Trader Keyboard Ergonomics (Raycast Command Flow · Zero Accidental Triggers):
 * - ⌘K / Ctrl+K / / : Open centered Command Palette (游资键盘精灵)
 * - 1~5             : Switch primary views
 * - F               : Toggle Focus Chart Mode (hide sidebars)
 * - ?               : Open Keyboard Shortcuts Cheat Sheet
 * - ↑ / ↓           : Flip watchlist stocks when on Watch screen
 * - ESC             : Layered dismiss (ContextMenu -> CommandPalette -> ShortcutsHelp -> QuickView -> FocusMode)
 */
export function useGlobalShortcuts() {
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toUpperCase() || "";
      const isEditable =
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        Boolean(target?.isContentEditable);

      const store = useTerminalStore.getState();

      // ⌘K / Ctrl+K works even from inside inputs
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        store.setCommandPaletteOpen(!store.commandPaletteOpen);
        return;
      }

      // Layered ESC dismissal
      if (e.key === "Escape") {
        if (store.stockContextMenu) {
          store.closeStockContextMenu();
          return;
        }
        if (store.commandPaletteOpen) {
          store.setCommandPaletteOpen(false);
          return;
        }
        if (store.shortcutsHelpOpen) {
          store.setShortcutsHelpOpen(false);
          return;
        }
        if (store.settingsModalOpen) {
          store.setSettingsModalOpen(false);
          return;
        }
        if (store.seatDossierTrader) {
          store.closeSeatDossier();
          return;
        }
        if (store.drillModalOpen) {
          store.closeDrillModal();
          return;
        }
        if (store.quickViewSymbol) {
          store.closeQuickView();
          return;
        }
        if (store.focusMode) {
          store.setFocusMode(false);
          return;
        }
        if (isEditable && target) target.blur();
        return;
      }

      // Ignore global single-key shortcuts when typing or when an overlay modal owns focus
      if (isEditable || e.metaKey || e.ctrlKey || e.altKey) return;
      if (
        store.commandPaletteOpen ||
        store.shortcutsHelpOpen ||
        store.settingsModalOpen ||
        store.seatDossierTrader ||
        store.drillModalOpen ||
        store.quickViewSymbol
      ) {
        return;
      }

      if (e.key === "/") {
        e.preventDefault();
        store.setCommandPaletteOpen(true);
        return;
      }

      if (e.key === "?") {
        e.preventDefault();
        store.setShortcutsHelpOpen(true);
        return;
      }

      if (e.key === "[") {
        e.preventDefault();
        store.toggleNavRail();
        return;
      }

      if (e.key.toLowerCase() === "f") {
        e.preventDefault();
        if (store.activeView === "watch" || store.activeView === "us_options") {
          store.toggleFocusMode();
        } else if (store.activeView === "review") {
          store.toggleReviewRight();
        }
        return;
      }

      const viewMap = store.marketMode === "US" ? US_VIEW_KEYS : CN_VIEW_KEYS;
      if (viewMap[e.key]) {
        e.preventDefault();
        store.setActiveView(viewMap[e.key]);
        return;
      }

      // Up/Down flips through US elite pool on us_options, or watchlist stocks on CN_A watch screen
      if ((e.key === "ArrowDown" || e.key === "ArrowUp") && store.activeView === "us_options") {
        const list = store.usUniverse.filter((u) => u.enabled !== false);
        if (list.length === 0) return;
        e.preventDefault();
        const curIdx = list.findIndex((x) => x.symbol === store.usSelectedSymbol);
        const delta = e.key === "ArrowDown" ? 1 : -1;
        const nextIdx = curIdx < 0 ? 0 : (curIdx + delta + list.length) % list.length;
        store.setUsSelectedSymbol(list[nextIdx].symbol);
        return;
      }

      if ((e.key === "ArrowDown" || e.key === "ArrowUp") && store.activeView === "watch") {
        const list = store.watchlistItems;
        if (list.length === 0) return;
        e.preventDefault();
        const curIdx = list.findIndex((x) => x.symbol === store.activeSymbol);
        const delta = e.key === "ArrowDown" ? 1 : -1;
        const nextIdx = curIdx < 0 ? 0 : (curIdx + delta + list.length) % list.length;
        store.selectStock(list[nextIdx].symbol, false);
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);
}
