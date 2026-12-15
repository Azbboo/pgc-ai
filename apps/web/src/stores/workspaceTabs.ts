import { researchCursor } from "@/lib/marketDate";
import { readPeers } from "@/lib/decisionSource";
import { closedPreview } from "@/stores/stockPreview";
import { ReadingPosition } from "./readingPosition";
import { isUsView, marketModeForView, viewToPath } from "@/lib/routes";
import type { TerminalStore } from "./useTerminalStore";
import { snapshotWatch } from "./watchScenes";

export function captureWorkspace(s: TerminalStore) {
  const {
    activeView,
    reviewLeftTab,
    reviewRightTab,
    previousView,
    reviewRightCollapsed,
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
  const {
    usSelectedSymbol,
    usSelectedExpiration,
    usKlinePeriod,
    usCycleFilter,
    usRightTab,
    usShowGexOverlay,
    usChainMetrics,
    usChainView,
    usChainSide,
    usChainRange,
  } = s;
  return {
    ...snapshotWatch(s),
    usSelectedSymbol,
    usSelectedExpiration,
    usKlinePeriod,
    usCycleFilter,
    usRightTab,
    usShowGexOverlay,
    usChainMetrics,
    usChainView,
    usChainSide,
    usChainRange,
    usPendingContract: s.usSelectedContract?.occ_symbol ?? s.usPendingContract,
    activeSymbol: s.quickViewSymbol && s.previewOrigin ? s.previewOrigin : s.activeSymbol,
    places: s.places,
    activeView,
    reviewLeftTab,
    reviewRightTab,
    previousView,
    reviewRightCollapsed,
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
    usSelectedContract: null,
    usLabDraft: null,
    usPrefillRuleSymbol: null,
    sheetId: t.id,
    pendingTabSearch: t.search ?? "",
    ...closedPreview,
    pendingAgentQuestion: null,
    questionSymbol: null,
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
      activeView: isUsView(current.activeView) ? "us_options" : "watch",
      usPendingContract: null,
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
    "name",
    "q",
    "track",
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
  research: [
    "symbol",
    "tab",
    "day",
    "cutoff",
    "source",
    "observed",
    "sector",
    "level",
    "scene",
    "scope",
    "display",
    "sort",
    "direction",
    "track",
    "horizon",
    "event",
    "job",
    "version",
    "note",
    "metric",
    "order",
    "tier",
    "peers",
    "decisions",
    "cycle",
    "bookPeriod",
    "bookScope",
    "at",
  ],
  review: ["tab", "sub", "day", "horizon", "strategy"],
  trade: ["tab", "focusPlan", "focusStock", "book", "day", "past", "fill", "historyStock"],
  echelon: ["tab"],
  atlas: ["track", "part"],
  intel: ["tab", "symbol", "q"],
  agent: ["mode", "tab", "symbol", "job", "version"],
  us_stocks: ["zone", "us", "cn", "filing"],
  us_review: ["account", "symbol"],
  us_flow: ["us"],
};

function filterSheet(snapshot: Workspace, search: string, separateWindow = false) {
  const { activeView, activeSymbol } = snapshot;
  const params = new URLSearchParams(search);
  if (activeView === "research" && params.has("symbol") && params.get("symbol") !== activeSymbol) {
    for (const key of [
      "source",
      "sector",
      "day",
      "level",
      "symbol",
      "observed",
      "event",
      "note",
      "cutoff",
      "peers",
      "metric",
      "order",
      "tier",
      "cycle",
      "at",
      "reviewAt",
      "job",
      "version",
    ])
      params.delete(key);
  }
  const safe = new URLSearchParams();
  for (const key of filterKeys[activeView] ?? []) {
    if (
      separateWindow &&
      [
        "job",
        "version",
        "event",
        "note",
        "focusPlan",
        "focusStock",
        "q",
        "fill",
        "historyStock",
        "past",
        "decisions",
      ].includes(key)
    )
      continue;
    const value = params.get(key);
    if (!value || value.length > 100) continue;
    if (key === "job" && !/^[a-f0-9]{32}$/.test(value)) continue;
    if (key === "version" && (!safe.has("job") || !/^[1-9]\d{0,8}$/.test(value))) continue;
    if ((key === "cycle" || key === "bookPeriod") && !["short", "trend", "general", "all"].includes(value))
      continue;
    if (key === "bookScope" && value !== "all" && value !== "this") continue;
    if (key === "peers") {
      const peers = readPeers(value, activeView === "research" ? activeSymbol : undefined);
      if (peers.length && params.has("sector")) safe.set(key, peers.join(","));
      continue;
    }
    const pattern = ["name", "sector", "pick", "q", "auctionSector", "part", "track"].includes(key)
      ? /^[\p{Script=Han}\w .·()（）+:&-]+$/u
      : /^[A-Za-z0-9_:.-]+$/;
    if (pattern.test(value)) safe.set(key, value);
  }
  if (activeView === "research") safe.set("symbol", activeSymbol);
  // Never turn an invalid historical request into a current quote.
  if (activeView === "research" && params.has("cutoff"))
    safe.set("cutoff", params.get("cutoff") === "1" ? "1" : "0");
  const cursor = activeView === "research" ? researchCursor(params) : null;
  if (cursor) safe.set("reviewAt", cursor);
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
  if (view === "us_options" || view === "us_lab") {
    params.set("us", snapshot.usSelectedSymbol);
    if (snapshot.usSelectedExpiration) params.set("expiry", snapshot.usSelectedExpiration);
  }
  if (view === "us_stocks" && (!params.has("zone") || params.get("zone") === "chart"))
    params.set("us", snapshot.usSelectedSymbol);
  return viewToPath(view) + (params.size ? "?" + params : "");
}
