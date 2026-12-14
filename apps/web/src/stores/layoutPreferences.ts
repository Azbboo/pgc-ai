import type { TerminalStore } from "./useTerminalStore";
import type { LeftPaneTab } from "@/types/terminal";

export interface QuoteFields {
  trends?: boolean;
  details?: boolean;
  changeFirst?: boolean;
}

export type QuoteColumns = Partial<Record<LeftPaneTab, QuoteFields>>;

const defaults: QuoteFields = {};

export function currentQuoteFields(s: Pick<TerminalStore, "leftTab" | "quoteColumns">) {
  return s.quoteColumns?.[s.leftTab] ?? defaults;
}

export function layoutPreferences(s: TerminalStore) {
  const { leftPaneCollapsed, rightPaneCollapsed, leftPaneWidth, rightPaneWidth, leftTab, rightTab,
    chartLayoutMode, klinePeriod, subIndicator, klineRange, klineAdjustMode, showBoll, showChip,
    showKlineMarkers, showMA, density, watchPanel, focusMode } = s;
  return { leftPaneCollapsed, rightPaneCollapsed, leftPaneWidth, rightPaneWidth, leftTab, rightTab,
    chartLayoutMode, klinePeriod, subIndicator, klineRange, klineAdjustMode, showBoll, showChip,
    showKlineMarkers, showMA, density, watchPanel, focusMode, quoteColumns: s.quoteColumns };
}

// Earlier saved layouts and built-in presets leave each list's columns alone.
export type LayoutPreferences = Omit<ReturnType<typeof layoutPreferences>, "quoteColumns"> & {
  quoteColumns?: QuoteColumns;
};

