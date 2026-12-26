import { closedPreview } from "@/stores/stockPreview";
import { distinctQuad, otherStock } from "./compareSymbols";
import type { LeftPaneTab, WorkstationView } from "@/types/terminal";
import type { AuctionMode, BrokenFilter } from "@/components/workstation/LeftAuctionList";
import type { QuoteOrder } from "@/components/workstation/watchlistOrder";
import type { TerminalStore } from "./useTerminalStore";

export interface ListControls {
  orders: Partial<Record<LeftPaneTab, QuoteOrder>>;
  group: string;
  source: string;
  mode: AuctionMode;
  broken: BrokenFilter;
}

export const initialList: ListControls = {
  orders: {},
  group: "全部",
  source: "ALL",
  mode: "matrix",
  broken: "selected",
};

// Never include live quotes, member records, alerts, privacy or action handlers in a saved view.
const watchKeys = [
  "activeSymbol",
  "mainline",
  "mainlineLevel",
  "lockedCopilotSymbol",
  "leftTab",
  "rightTab",
  "chartLayoutMode",
  "compareSymbol",
  "quadSymbols",
  "klinePeriod",
  "klineRange",
  "klineAdjustMode",
  "subIndicator",
  "showBoll",
  "showChip",
  "showTd9",
  "showChan",
  "showMA",
  "showKlineMarkers",
  "chartPlan",
  "chartAlertVersion",
  "showRiskSandbox",
  "customTrigPrice",
  "customStopPrice",
  "customTargetPrice",
  "customPricesPinned",
  "customPricesSymbol",
  "customPoolId",
  "focusMode",
  "leftPaneCollapsed",
  "rightPaneCollapsed",
  "leftPaneWidth",
  "rightPaneWidth",
  "watchPanel",
  "mobileWatchPane",
  "listControls",
] as const;

export type WatchSnapshot = Pick<TerminalStore, (typeof watchKeys)[number]>;
type ChartScene = "single" | "auction" | "compare";
export type WatchScene = ChartScene | "overview";
export type WatchTarget = WatchScene | "dual" | "quad";
export type WatchScenes = Partial<Record<ChartScene, WatchSnapshot>>;

export function snapshotWatch(s: TerminalStore): WatchSnapshot {
  return Object.fromEntries(watchKeys.map((key) => [key, s[key]])) as WatchSnapshot;
}

function chartScene(s: Pick<WatchSnapshot, "chartLayoutMode" | "leftTab">): ChartScene {
  if (s.chartLayoutMode !== "single") return "compare";
  return s.leftTab === "auction" ? "auction" : "single";
}

export function watchScene(s: WatchSnapshot): WatchScene {
  return s.watchPanel === "overview" ? "overview" : chartScene(s);
}

/** The overview overlays the chart only. Preserve the working side lists beneath it. */
export function changeScene(
  st: TerminalStore,
  target: WatchTarget,
  fallback: LeftPaneTab = "watchlist"
): Partial<TerminalStore> {
  const cleared = { pickMode: null, ...closedPreview, stockContextMenu: null };
  if (target === "overview") return { ...cleared, watchPanel: "overview", mobileWatchPane: "chart" };
  const from = chartScene(st);
  const to: ChartScene = target === "dual" || target === "quad" ? "compare" : target;
  const watchScenes =
    from === to
      ? st.watchScenes
      : {
          ...st.watchScenes,
          [from]: { ...snapshotWatch(st), watchPanel: "chart" as const },
        };
  const entry = from === to ? st : watchScenes[to];
  const scene = entry ?? st;
  const leftTab =
    to === "auction"
      ? "auction"
      : scene.leftTab === "auction"
        ? (watchScenes.single?.leftTab ?? fallback)
        : scene.leftTab;
  const layout =
    to !== "compare"
      ? "single"
      : target === "quad" || (target === "compare" && scene.chartLayoutMode === "quad")
        ? "quad"
        : "dual";
  const quad = distinctQuad(scene.quadSymbols);
  const symbol = scene.activeSymbol;
  const compare = otherStock(symbol, [scene.compareSymbol, ...quad]);
  return {
    ...(entry && from !== to ? entry : {}),
    ...cleared,
    watchScenes,
    leftTab,
    watchPanel: "chart",
    chartLayoutMode: layout,
    ...(leftTab !== "mainline" ? { mainline: null } : {}),
    ...(to === "auction" ? { leftPaneCollapsed: false, focusMode: false } : {}),
    mobileWatchPane: to === "auction" ? "list" : "chart",
    ...(layout === "dual" && compare ? { compareSymbol: compare } : {}),
    ...(layout === "quad" ? { quadSymbols: quad.includes(symbol) ? quad : [symbol, ...quad.slice(1)] } : {}),
  };
}

/** An explicit expand or chart action carries the chosen stock into the destination. */
export function chartForStock(st: TerminalStore, symbol: string, target: "single" | "auction" | "dual" | "quad") {
  const scene = changeScene(st, target);
  const quad = scene.quadSymbols ?? st.quadSymbols;
  const same = (scene.activeSymbol ?? st.activeSymbol) === symbol;
  return {
    ...scene,
    activeSymbol: symbol,
    ...(target === "dual"
      ? {
          compareSymbol: otherStock(symbol, [
            scene.compareSymbol ?? st.compareSymbol,
            st.activeSymbol,
            ...quad,
          ]),
        }
      : {}),
    ...(!same ? { mainline: null, chartPlan: null, chartAlertVersion: null } : {}),
    ...(target === "quad" && !quad.includes(symbol) ? { quadSymbols: [symbol, ...quad.slice(1)] } : {}),
  };
}

/** A preview in the market or journal may change the local stock. Returning via
 * navigation restores the parked chart. Explicit “看盘” actions still bring their own stock. */
export function routeWatch(st: TerminalStore, next: WorkstationView): Partial<TerminalStore> {
  if (next === st.activeView) return {};
  if (st.activeView === "watch") return { parkedWatch: snapshotWatch(st) };
  if (next === "watch" && st.parkedWatch) return { ...st.parkedWatch, parkedWatch: null };
  return {};
}

export function atWatch(st: TerminalStore): TerminalStore {
  return st.parkedWatch && st.activeView !== "watch" ? { ...st, ...st.parkedWatch, parkedWatch: null } : st;
}
