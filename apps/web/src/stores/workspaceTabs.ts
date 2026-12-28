import { readPeers } from "@/lib/decisionSource";
import { closedPreview } from "@/stores/stockPreview";
import { ReadingPosition } from "./readingPosition";
import { marketModeForView, viewToPath } from "@/lib/routes";
import type { TerminalStore } from "./useTerminalStore";
import { snapshotWatch } from "./watchScenes";

export function captureWorkspace(s: TerminalStore) {
  const {
    activeView,
    previousView,
    reviewRightWidth,
    parkedWatch,
    watchScenes,
    overviewDay,
    activeThemeId,
    flashFilter,
    echelonMode,
    safetySpaceFocusSymbol,
  } = s;
  const historicalDay = s.dayIdx < s.rollingDays.length - 1 ? (s.rollingDays[s.dayIdx]?.iso ?? null) : null;
  return {
    ...snapshotWatch(s),
    activeSymbol: s.quickViewSymbol && s.previewOrigin ? s.previewOrigin : s.activeSymbol,
    places: s.places,
    activeView,
    previousView,
    reviewRightWidth,
    parkedWatch,
    watchScenes,
    overviewDay,
    activeThemeId,
    flashFilter,
    echelonMode,
    safetySpaceFocusSymbol,
    historicalDay,
  };
}

export type Workspace = ReturnType<typeof captureWorkspace>;
export type Sheet = { id: number; pinned: boolean; snapshot: Workspace; search?: string };

export function tabState(t: Sheet): Partial<TerminalStore> {
  const fields: Omit<Workspace, "historicalDay"> & { historicalDay?: string | null } = { ...t.snapshot };
  delete fields.historicalDay;
  return {
    ...fields,
    marketMode: marketModeForView(t.snapshot.activeView),
    sheetId: t.id,
    pendingTabSearch: t.search ?? "",
    ...closedPreview,
    pendingAgentQuestion: null,
    questionSymbol: null,
    questionContextDay: null,
    stockContextMenu: null,
    pickMode: null,
    targetThemeQuery: null,
  };
}

export function restoreDay(st: TerminalStore, iso: string | null) {
  const index = iso ? st.rollingDays.findIndex((d) => d.iso === iso) : -1;
  const next = index < 0 ? st.rollingDays.length - 1 : index;
  if (next >= 0 && next !== st.dayIdx) st.setDayIdx(next);
}

export function newTab(current: Workspace, id: number): Sheet {
  return {
    id,
    pinned: false,
    snapshot: {
      ...current,
      places: new ReadingPosition(),
      activeView: "watch",
      previousView: null,
      parkedWatch: null,
      watchScenes: {},
      overviewDay: null,
      historicalDay: null,
      watchPanel: "chart",
      chartLayoutMode: "single",
      mobileWatchPane: "chart",
      lockedCopilotSymbol: null,
      chartPlan: null,
      chartAlertVersion: null,
      showRiskSandbox: false,
      customPricesPinned: false,
      customPricesSymbol: null,
      customPoolId: null,
    },
  };
}

// Only durable filters can be saved. Draft text, amounts, entry/submit actions and initializers never replay.
const filterKeys: Partial<Record<Workspace["activeView"], readonly string[]>> = {
  theme: [
    "day",
    "level",
    "sector",
    "pick",
    "panel",
    "subtheme",
    "tab",
    "track",
    "part",
    "name",
    "q",
    "sort",
    "horizon",
    "metric",
    "order",
    "tier",
    "peers",
    "observed",
    "at",
  ],
  screener: [
    "pool",
    "day",
    "observed",
    "level",
    "sector",
    "name",
    "mode",
    "scene",
    "scope",
    "display",
    "sort",
    "direction",
    "auctionScene",
    "auctionSector",
  ],
  review: ["tab", "sub", "day", "horizon", "strategy"],
  trade: ["tab", "symbol", "focusPlan", "focusStock", "book", "day", "past", "fill", "historyStock"],
  agent: ["mode", "tab", "symbol", "q"],
};

function filterSheet(snapshot: Workspace, search: string, separateWindow = false) {
  const { activeView } = snapshot;
  const params = new URLSearchParams(search);
  const safe = new URLSearchParams();
  for (const key of filterKeys[activeView] ?? []) {
    if (separateWindow && ["focusPlan", "focusStock", "q", "fill", "historyStock", "past"].includes(key)) {
      continue;
    }
    const value = params.get(key);
    if (!value || value.length > 100) continue;
    if (key === "peers") {
      const peers = readPeers(value);
      if (peers.length && params.has("sector")) safe.set(key, peers.join(","));
      continue;
    }
    const pattern = ["name", "sector", "pick", "q", "auctionSector", "part", "track", "subtheme"].includes(key)
      ? /^[\p{Script=Han}\w .·()（）+:&-]+$/u
      : /^[A-Za-z0-9_:.-]+$/;
    if (pattern.test(value)) safe.set(key, value);
  }
  return safe;
}

export function remember(
  sheet: Sheet,
  location: Pick<Location, "pathname" | "search"> = window.location
): Sheet {
  if (location.pathname !== viewToPath(sheet.snapshot.activeView)) return sheet;
  const params = filterSheet(sheet.snapshot, location.search);
  return { ...sheet, search: params.size ? "?" + params : "" };
}

export function windowHref(snapshot: Workspace, search: string) {
  const view = snapshot.activeView;
  const params = filterSheet(snapshot, search, true);
  if (view === "watch") {
    if (snapshot.watchPanel === "overview") params.set("panel", "overview");
    else {
      params.set("symbol", snapshot.activeSymbol);
      params.set("period", snapshot.klinePeriod);
      params.set("range", snapshot.klineRange);
      params.set("adjust", snapshot.klineAdjustMode);
    }
  }
  return viewToPath(view) + (params.size ? "?" + params : "");
}
