"use client";
import { useCallback } from "react";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import type { ApiSelectionRef } from "@pgc-ai/api-contract";
import { ApiError } from "@/lib/httpClient";
import { api } from "@/lib/api";

export function useSectorActions() {
  const accessToken = useAuthStore((s) => s.accessToken);
  const openGuestAuthGate = useGuestAuthGate();
  const pushToast = useTerminalStore((s) => s.pushToast);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const handleAddWatchlist = useCallback(
    async (symbol: string, name: string) => {
      if (!accessToken) {
        openGuestAuthGate("登录后可将题材核心标的加入自选池");
        return;
      }
      try {
        const res = await api.addWatchlist(accessToken, symbol);
        if (res?.items) setWatchlist(res.groups ?? [], res.items);
        pushToast({ title: `已将 ${name} 加入自选`, tone: "success" });
      } catch {
        pushToast({ title: "加入自选失败", description: "请稍后重试", tone: "danger" });
      }
    },
    [accessToken, openGuestAuthGate, pushToast, setWatchlist]
  );

  const handleAddBattlePlan = useCallback(
    async (symbol: string, name: string, selection?: ApiSelectionRef) => {
      if (!accessToken) {
        openGuestAuthGate(selection ? "登录后可将股票和入选依据加入计划" : "登录后可将股票加入计划");
        return;
      }
      const member = useAuthStore.getState().authUser?.user_id;
      try {
        // SUB codes are outside the dated sector selection contract.
        const pool = selection
          ? await api.addResearchPool(accessToken, [symbol], "板块研究", { selection })
          : await api.addResearchPool(accessToken, [symbol], "细分赛道加入");
        if (useAuthStore.getState().authUser?.user_id !== member) return;
        setResearchPool(pool);
        pushToast({ title: name + (selection ? " 已加入计划，已保留板块依据" : " 已加入计划"), tone: "success" });
      } catch (err) {
        if (useAuthStore.getState().authUser?.user_id !== member) return;
        pushToast({ title: err instanceof ApiError ? err.message : "加入计划失败，请稍后重试", tone: "danger" });
      }
    },
    [accessToken, openGuestAuthGate, pushToast, setResearchPool]
  );

  return { handleAddWatchlist, handleAddBattlePlan };
}
