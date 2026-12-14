import { chainLayout } from "@/lib/usChainLayout";
import type { ApiProfileChange } from "@pgc-ai/api-contract";
import { layoutPreferences, type QuoteColumns } from "./layoutPreferences";
import type { TerminalStore } from "./useTerminalStore";

export type SavedDisplay = ApiProfileChange["layout"];

export function captureDisplay(s: TerminalStore): SavedDisplay {
  const { density, professional, fontLevel, usKlinePeriod, usCycleFilter, usRightTab, usShowGexOverlay } = s;
  if (s.marketMode === "US")
    return {
      ...chainLayout(s),
      density,
      professional,
      fontLevel,
      usKlinePeriod,
      usCycleFilter,
      usRightTab,
      usShowGexOverlay,
    };
  return { ...layoutPreferences(s), deskStart: s.deskStart, fontLevel, professional };
}

export function applyDisplay(s: TerminalStore, display: SavedDisplay): Partial<TerminalStore> {
  if ((s.marketMode === "US") !== "usKlinePeriod" in display) return {};
  const next = { ...captureDisplay(s) };
  // Only copy known layout keys. Even a stale response cannot replace live state or store actions.
  for (const key of Object.keys(next)) {
    if (Object.hasOwn(display, key)) Reflect.set(next, key, Reflect.get(display, key));
  }
  if ("usKlinePeriod" in next) return { ...next, ...chainLayout(next) };
  const quadSymbols =
    next.chartLayoutMode === "quad" && !s.quadSymbols.includes(s.activeSymbol)
      ? [s.activeSymbol, ...s.quadSymbols.slice(1)]
      : s.quadSymbols;
  return {
    ...next,
    quoteColumns: (next.quoteColumns ?? {}) as QuoteColumns,
    quadSymbols,
    pickMode: null,
    mobileWatchPane: "chart",
    lockedCopilotSymbol: null,
  };
}

const labels: Record<string, string> = {
  usChainMetrics: "合约列与顺序",
  usChainView: "期权视图",
  usChainRange: "行权价范围",
  usChainSide: "期权方向",
  density: "密度",
  professional: "工作模式",
  fontLevel: "字号",
  usKlinePeriod: "主图周期",
  usCycleFilter: "到期筛选",
  usRightTab: "右栏",
  usShowGexOverlay: "墙位叠加",
  deskStart: "默认首页",
  leftPaneCollapsed: "左栏折叠",
  rightPaneCollapsed: "右栏折叠",
  leftPaneWidth: "左栏宽度",
  rightPaneWidth: "右栏宽度",
  leftTab: "股票列表",
  rightTab: "副驾驶",
  chartLayoutMode: "主图布局",
  klinePeriod: "主图周期",
  subIndicator: "副图",
  klineRange: "时间范围",
  klineAdjustMode: "复权",
  showBoll: "布林带",
  showChip: "筹码",
  showKlineMarkers: "游资足迹",
  showMA: "均线",
  watchPanel: "看盘页",
  focusMode: "专注",
  quoteColumns: "行情列",
};

function normalize(x: unknown): unknown {
  if (Array.isArray(x)) return x.map(normalize);
  if (!x || typeof x !== "object") return x;
  return Object.fromEntries(
    Object.entries(x)
      .filter(([, v]) => v != null)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([k, v]) => [k, normalize(v)])
  );
}

export function compareDisplays(local: SavedDisplay, saved: SavedDisplay) {
  return Object.entries(labels)
    .filter(
      ([key]) =>
        JSON.stringify(normalize(Reflect.get(local, key))) !==
        JSON.stringify(normalize(Reflect.get(saved, key)))
    )
    .map(([, name]) => name);
}
