import { useMemo } from "react";
import { ApiError } from "./httpClient";
import { create } from "zustand";
import { mainlandSymbol } from "@/stores/stockPreview";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { isReadOnlySession } from "./authSession";
import { api } from "./api";
import { useQuery, type QueryClient } from "@tanstack/react-query";
import { changeTodayPlan, todayPlanQuery } from "./todayPlan";

export type StockList = "watch" | "plan";
type Pending = { owner: string; symbol: string };
export const usePendingList = create<Partial<Record<StockList, Pending>>>(() => ({}));

export function useTodayPlanSymbols(active = true) {
  const owner = useAuthStore((s) => s.authUser?.user_id ?? "");
  const token = useAuthStore((s) => s.accessToken ?? "");
  const enabled = useTerminalStore((s) => s.marketMode === "CN_A" && !s.hideSymbols && !s.hideResearch && !s.privacyMode);
  const picks = useTerminalStore((s) => s.sopPicks);
  const slots = useTerminalStore((s) => s.slots);
  const pool = useTerminalStore((s) => s.researchPool);
  const query = useQuery({
    ...todayPlanQuery(owner, token), enabled: active && !isReadOnlySession(owner, token) && enabled,
  });
  return useMemo(() => {
    if (!enabled) return new Set<string>();
    const symbols = query.data?.items.map((item) => item.symbol) ?? [
      ...picks, ...slots.map((s) => s.symbol),
      ...pool.filter((p) => !["EXITED", "ELIMINATED"].includes(p.lifecycle_stage ?? "")).map((p) => p.symbol),
    ];
    return new Set(symbols.filter(Boolean).map((s) => s.toUpperCase()));
  }, [enabled, query.data, picks, slots, pool]);
}

export function useInTodayPlan(symbol: string) {
  return useTodayPlanSymbols(!!symbol).has(symbol.toUpperCase());
}

/** Each response contains the whole list. Don't let a slow response replace a newer list. */
export async function updateStockList(kind: StockList, raw: string, name?: string, cache?: QueryClient, remove = false, originTag = "手动秒加") {
  const symbol = mainlandSymbol(raw);
  const s = useTerminalStore.getState();
  if (!symbol || s.marketMode !== "CN_A" || s.hideSymbols || s.hideResearch || s.privacyMode) return;
  const { accessToken: token, authUser } = useAuthStore.getState();
  const owner = authUser?.user_id;
  if (isReadOnlySession(owner, token) || !token || !owner) {
    s.openGuestAuthGate("登录后可以保存自选和今日预案");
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
    } else if (cache) {
      // Keep the operation the user saw, even if the query refreshes between pointer down and save.
      const result = await changeTodayPlan(cache, owner, remove
        ? { kind: "remove", symbol }
        : { kind: "add", body: { symbols: [symbol], origin_tag: originTag } });
      say(result.message);
    }
  } catch (error) {
    if (current() && !useTerminalStore.getState().privacyMode) {
      const title = error instanceof ApiError && error.status < 500
        ? error.message : label + " 未能确认保存，请刷新核对";
      s.pushToast({ title, tone: "warn" });
    }
  } finally {
    if (usePendingList.getState()[kind] === pending) usePendingList.setState({ [kind]: undefined });
  }
}
