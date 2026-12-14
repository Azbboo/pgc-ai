import { create } from "zustand";
import { mainlandSymbol } from "@/stores/stockPreview";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { api } from "./api";
import { persistSopPicks } from "./sopSync";

export type StockList = "watch" | "plan" | "pool";
type Pending = { owner: string; symbol: string };
export const usePendingList = create<Partial<Record<StockList, Pending>>>(() => ({}));

/** Each response contains the whole list. Don't let a slow response replace a newer list. */
export async function updateStockList(kind: StockList, raw: string, name?: string) {
  const symbol = mainlandSymbol(raw);
  const s = useTerminalStore.getState();
  if (!symbol || s.marketMode !== "CN_A" || s.hideSymbols || s.hideResearch || s.privacyMode) return;
  const { accessToken: token, authUser } = useAuthStore.getState();
  const owner = authUser?.user_id;
  if (!token || !owner || owner === "user-demo-trader") {
    s.openGuestAuthGate("登录后可以保存自选、明日观察和研究池");
    return;
  }
  if (usePendingList.getState()[kind]?.owner === owner) {
    s.pushToast({ title: "上一笔修改正在保存", tone: "info" });
    return;
  }
  const pending = { owner, symbol };
  const current = () => {
    const auth = useAuthStore.getState();
    return (
      auth.accessToken === token &&
      auth.authUser?.user_id === owner &&
      usePendingList.getState()[kind] === pending
    );
  };
  const label = name?.trim() || symbol.split(".")[0];
  const say = (message: string) => {
    if (current() && !useTerminalStore.getState().privacyMode)
      s.pushToast({ title: label + " " + message, tone: "success" });
  };
  usePendingList.setState({ [kind]: pending });
  try {
    if (kind === "watch") {
      const remove = s.watchlistItems.some((w) => w.symbol === symbol);
      const next = remove
        ? await api.removeWatchlist(token, symbol)
        : await api.addWatchlist(token, symbol, "主线核心");
      if (!current()) return;
      s.setWatchlist(next.groups, next.items);
      if (next.items.some((w) => w.symbol === symbol) === remove) throw Error();
      say(remove ? "已移出自选" : "已加入自选");
    } else if (kind === "pool") {
      if (s.researchPool.some((item) => item.symbol === symbol)) return say("已在研究池");
      const pool = await api.addResearchPool(token, [symbol], "快览加入");
      if (!current()) return;
      if (!pool.some((item) => item.symbol === symbol)) throw Error();
      s.setResearchPool(pool);
      say("已加入研究池");
    } else {
      const remove = s.sopPicks.includes(symbol);
      if (!(await persistSopPicks(token, remove ? [] : [symbol], remove ? [symbol] : []))) throw Error();
      say(remove ? "已移出明日观察" : "已加入明日观察");
    }
  } catch {
    if (current() && !useTerminalStore.getState().privacyMode) {
      s.pushToast({ title: label + " 未能确认保存，请刷新核对", tone: "warn" });
    }
  } finally {
    if (usePendingList.getState()[kind] === pending) usePendingList.setState({ [kind]: undefined });
  }
}
