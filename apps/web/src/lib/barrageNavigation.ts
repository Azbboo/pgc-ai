import type { ApiBarrageMention } from "@pgc-ai/api-contract";
import { useTerminalStore, type TerminalStore } from "@/stores/useTerminalStore";
import { useBarrageStore } from "@/stores/useBarrageStore";

type View = {
  routeView: TerminalStore["activeView"];
  marketMode: TerminalStore["marketMode"];
};

export function openBarrageSymbol({ symbol, market }: ApiBarrageMention, { routeView, marketMode }: View) {
  const terminal = useTerminalStore.getState();
  if (terminal.hideSymbols || terminal.hideResearch || terminal.privacyMode) return;
  if (market === "US") {
    terminal.pushToast({ title: "当前工作台仅支持 A 股标的查看", tone: "info" });
    return;
  }
  useBarrageStore.getState().closeDrawer();
  if (market !== marketMode) {
    terminal.setMarketMode("CN_A");
    terminal.setActiveView("watch");
  }
  if (market !== marketMode || routeView === "watch") {
    terminal.selectStock(symbol, false);
  } else {
    terminal.openQuickView(symbol);
  }
}
