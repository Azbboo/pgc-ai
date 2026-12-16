import type { ApiBarrageMention } from "@pgc-ai/api-contract";
import { useTerminalStore, type TerminalStore } from "@/stores/useTerminalStore";
import { useBarrageStore } from "@/stores/useBarrageStore";

type View = { routeView: TerminalStore["activeView"]; marketMode: TerminalStore["marketMode"] };

export function openBarrageSymbol({ symbol, market }: ApiBarrageMention, { routeView, marketMode }: View) {
  const terminal = useTerminalStore.getState();
  if (terminal.hideSymbols || terminal.hideResearch || terminal.privacyMode) return;
  useBarrageStore.getState().closeDrawer();
  if (market !== marketMode) {
    terminal.setMarketMode(market);
    terminal.setActiveView(market === "US" ? "us_options" : "watch");
  }
  if (market === "US" && (market !== marketMode || routeView === "us_options")) {
    terminal.setUsSelectedSymbol(symbol);
  } else if (market === "CN_A" && (market !== marketMode || routeView === "watch")) {
    terminal.selectStock(symbol, false);
  } else {
    terminal.openQuickView(symbol);
  }
}
