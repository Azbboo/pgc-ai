"use client";

import { useQueryClient } from "@tanstack/react-query";
import { toggleTactical } from "@/components/workstation/useTacticalChart";
import { US_NAV_ITEMS } from "@/components/layout/navItems";
import { composing } from "@/lib/composition";
import { useEffect } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { useBarrageStore } from "@/stores/useBarrageStore";
import type { WorkstationView } from "@/types/terminal";

const CN_VIEW_KEYS: Record<string, WorkstationView> = {
  "0": "intel",
  "1": "watch",
  "2": "theme",
  "3": "screener",
  "4": "agent",
  "5": "trade",
  "6": "review",
  "7": "echelon",
  "8": "atlas",
  "9": "replay",
};

const US_VIEW_KEYS = Object.fromEntries(US_NAV_ITEMS.map(({ keyHint, id }) => [keyHint, id]));

/**
 * Global Pro-Trader Keyboard Ergonomics (Raycast Command Flow · Zero Accidental Triggers):
 * - ⌘K / Ctrl+K / / : Open centered Command Palette (游资键盘精灵)
 * - 0~9             : Switch views (1~5 for US)
 * - B, [, ]         : Record a fill, toggle the left or right watch pane
 * - F               : Toggle Focus Chart Mode (hide sidebars)
 * - ?               : Open Keyboard Shortcuts Cheat Sheet
 * - ↑ / ↓           : Flip watchlist stocks when on Watch screen
 * - ESC             : Layered dismiss (ContextMenu -> CommandPalette -> ShortcutsHelp -> QuickView -> FocusMode)
 */
export function useGlobalShortcuts() {
  const client = useQueryClient();
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || composing(e)) return;
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toUpperCase() || "";
      const isEditable =
        tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(target?.isContentEditable);

      const store = useTerminalStore.getState();
      const barrage = useBarrageStore.getState();
      if (e.key === "Escape" && barrage.drawerOpen) {
        e.preventDefault();
        barrage.closeDrawer();
        return;
      }
      if (e.key.toLowerCase() === "d" && !e.repeat && !isEditable && !e.altKey && !e.ctrlKey && !e.metaKey &&
        !store.privacyMode && !store.hideSymbols && !store.hideResearch && !store.planDraft &&
        !store.quickFillOpen && !store.notificationDrawerOpen && !store.guestAuthGate && !store.stockContextMenu &&
        !store.commandPaletteOpen && !store.shortcutsHelpOpen && !store.settingsModalOpen &&
        !store.seatDossierTrader && !store.drillModalOpen && !store.quickViewSymbol &&
        !target?.closest('[role="menu"], [role="listbox"]') &&
        !document.querySelector('[role="dialog"]:not([data-barrage-drawer]), [role="alertdialog"], [aria-modal="true"]:not([data-barrage-drawer])')
      ) {
        e.preventDefault();
        barrage.toggleDrawer();
        return;
      }
      if (barrage.drawerOpen) return;
      if (store.hideSymbols || store.planDraft || target?.closest('[role="menu"]')) return;

      // A dialog owns its keyboard events, including Escape and form shortcuts.
      if (target?.closest('[role="dialog"]') && !store.commandPaletteOpen) return;
      if (store.activeView === "replay" && !store.guestAuthGate && !store.settingsModalOpen) return;
      // ⌘K / Ctrl+K works even from inside inputs
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        store.setCommandPaletteOpen(!store.commandPaletteOpen);
        return;
      }

      // Layered ESC dismissal
      if (e.key === "Escape") {
        if (store.quickFillOpen) {
          store.setQuickFillOpen(false);
          return;
        }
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
        if (store.pickMode) {
          store.setPickMode(null);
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
        store.quickFillOpen ||
        store.guestAuthGate ||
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

      if (e.key === "]" && store.activeView === "watch") {
        e.preventDefault();
        store.toggleRightPane();
        return;
      }
      if (e.key === "[" && store.activeView === "watch") {
        e.preventDefault();
        store.toggleLeftPane();
        return;
      }
      if (
        e.key.toLowerCase() === "b" && !e.repeat && store.marketMode === "CN_A" &&
        (store.activeView === "watch" || store.activeView === "theme") &&
        !store.hideResearch && !store.privacyMode
      ) {
        e.preventDefault();
        store.setQuickFillOpen(true);
        return;
      }

      if (
        e.key.toLowerCase() === "t" && !e.repeat && store.marketMode === "CN_A" &&
        store.activeView === "watch" && !store.hideResearch && !store.privacyMode &&
        !store.notificationDrawerOpen && !store.stockContextMenu &&
        !document.querySelector('[role="dialog"], [role="alertdialog"], [aria-modal="true"]')
      ) {
        e.preventDefault();
        toggleTactical(client);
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

      // Traverse only the current search and asset filter, in the order shown.
      if (
        (e.key === "ArrowDown" || e.key === "ArrowUp") &&
        (store.activeView === "us_options" || store.activeView === "us_stocks")
      ) {
        const rows = Array.from(
          document.querySelectorAll<HTMLButtonElement>(
            'main [data-preview-list="核心标的"] button[data-us-preview]'
          )
        ).filter((row) => row.offsetWidth > 0 && !row.disabled);
        if (!rows.length) return;
        e.preventDefault();
        const index = rows.findIndex((row) => row.dataset.usPreview === store.usSelectedSymbol);
        const step = e.key === "ArrowDown" ? 1 : -1;
        const row = rows[index < 0 ? 0 : (index + step + rows.length) % rows.length];
        if (target?.closest("[data-us-preview]")) row.focus({ preventScroll: true });
        row.click();
        row.scrollIntoView({ block: "nearest" });
        return;
      }

      if ((e.key === "ArrowDown" || e.key === "ArrowUp") && store.activeView === "watch") {
        const rows = Array.from(
          document.querySelectorAll<HTMLButtonElement>("button[data-stock-symbol]")
        ).filter((row) => row.offsetWidth > 0 && !row.disabled);
        if (rows.length) {
          e.preventDefault();
          const current = rows.findIndex((row) => row.dataset.stockSymbol === store.activeSymbol);
          const step = e.key === "ArrowDown" ? 1 : -1;
          const row = rows[current < 0 ? 0 : (current + step + rows.length) % rows.length];
          if (target?.closest("[data-stock-symbol]")) row.focus({ preventScroll: true });
          row.click();
          row.scrollIntoView({ block: "nearest" });
          return;
        }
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
  }, [client]);
}
