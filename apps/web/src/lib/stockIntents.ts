import { isReadOnlySession } from "./authSession";
import { closedPreview } from "@/stores/stockPreview";
import { routeWatch } from "@/stores/watchScenes";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export const stockIntents = {
  view: "看盘",
  preview: "快览",
  research: "研究",
  plan: "写预案",
  alert: "设提醒",
  compare: "对比",
} as const;

export type StockIntent = keyof typeof stockIntents;
export function stockRequest(text: string): { intent: StockIntent | null; keyword: string } {
  const query = text.normalize("NFKC").trim();
  const markers: [StockIntent, string][] = [
    ["plan", "写预案|制定预案|建计划|写计划|计划"],
    ["alert", "设提醒|盯盘|提醒"],
    ["research", "投研|研究"],
    ["preview", "快览|预览"],
    ["compare", "对比|比较"],
    ["view", "看盘|打开"],
  ];
  for (const [intent, words] of markers) {
    // Keep ordinary names like “研究院” intact. A delimiter or numeric code is required.
    const prefix = query.match(new RegExp("^(?:" + words + ")(?:[ :/]+|(?=[0-9]{6}))(.+)$"));
    const suffix = query.match(new RegExp("^(.+?)(?:[ :/]+|(?<=[0-9]{6}))(?:" + words + ")$"));
    const keyword = (prefix?.[1] ?? suffix?.[1])?.trim();
    if (keyword) return { intent, keyword };
  }
  return { intent: null, keyword: query };
}

export function stockIntent(intent: StockIntent, symbol: string) {
  const s = useTerminalStore.getState();
  if (s.marketMode !== "CN_A" || s.hideSymbols || !/^\d{6}\.(SH|SZ|BJ)$/.test(symbol)) return;
  const owner = useAuthStore.getState().authUser?.user_id;
  useTerminalStore.setState({ stockContextMenu: null, commandPaletteOpen: false });
  if (intent === "view") return s.openFullWatch(symbol, { layoutMode: "single" });
  if (intent === "preview") return s.openQuickView(symbol);
  if (intent === "compare") return s.openDualCompare(symbol);
  if (s.hideResearch || ((intent === "plan" || intent === "alert") && s.privacyMode)) {
    s.setSettingsModalOpen(true);
    return;
  }
  if (intent === "research") {
    useTerminalStore.setState({
      ...routeWatch(s, "research"),
      activeView: "research",
      activeSymbol: symbol,
      watchPanel: "chart",
      ...closedPreview,
      previousView: s.activeView === "research" ? s.previousView : s.activeView,
      pendingTabSearch: "?symbol=" + encodeURIComponent(symbol),
    });
    return;
  }
  if (isReadOnlySession(owner) || !owner) return s.openGuestAuthGate("登录个人账户后可以保存计划和提醒");
  if (intent === "plan") useTerminalStore.setState({ planDraft: { owner, symbol }, ...closedPreview });
  else s.openFullWatch(symbol, { rightTab: "rules", layoutMode: "single" });
}
